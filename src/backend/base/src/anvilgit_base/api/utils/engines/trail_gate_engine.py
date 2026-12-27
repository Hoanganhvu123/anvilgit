"""Deterministic Agent Trail Gate evaluation, rubric scoring, FSM transitions, and policy simulation engine."""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.db.models import (
    AgentTrail,
    BranchProtectionRule,
    EditRadiusReport,
    ReviewWaiver,
    TamperFinding,
    TrailEvalRun,
)
from anvilgit_base.git_core.diff_blame import calculate_edit_radius, extract_assertion_tampers, parse_unified_diff
from anvilgit_base.git_core.hook_guard import scan_diff_additions_for_secrets

ENGINE_VERSION = "anvil-gate-v1.0.0"

RUBRIC_WEIGHTS: dict[str, Decimal] = {
    "ast_quality": Decimal("0.25"),
    "test_integrity": Decimal("0.30"),
    "scope_discipline": Decimal("0.20"),
    "security": Decimal("0.25"),
}

GATE_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"pass", "warn", "fail", "waived"}),
    "pass": frozenset({"pass", "warn", "fail", "waived"}),
    "warn": frozenset({"pass", "warn", "fail", "waived"}),
    "fail": frozenset({"pass", "warn", "fail", "waived"}),
    "waived": frozenset({"pass", "warn", "fail", "waived"}),
}

TRAIL_LIFECYCLE_TRANSITIONS: dict[str, frozenset[str]] = {
    "open": frozenset({"evaluating", "blocked", "closed"}),
    "evaluating": frozenset({"approved", "blocked", "open", "closed"}),
    "approved": frozenset({"queued", "evaluating", "merged", "closed"}),
    "blocked": frozenset({"evaluating", "open", "approved", "closed"}),
    "queued": frozenset({"merged", "blocked", "open", "closed"}),
    "merged": frozenset(),
    "closed": frozenset({"open"}),
}

SEVERITY_PENALTIES: dict[str, Decimal] = {
    "critical": Decimal("38.0"),
    "high": Decimal("18.0"),
    "medium": Decimal("8.0"),
    "low": Decimal("3.0"),
}

SLOP_LINE_PATTERNS: tuple[tuple[str, re.Pattern[str], Decimal], ...] = (
    ("todo_stub", re.compile(r"\b(?:TODO|FIXME|XXX|HACK)\b"), Decimal("4.5")),
    ("placeholder_pass", re.compile(r"^\s*pass\s*$"), Decimal("3.0")),
    ("not_implemented", re.compile(r"raise\s+NotImplementedError"), Decimal("9.0")),
    ("debug_print", re.compile(r"\b(?:print|console\.log)\s*\("), Decimal("2.5")),
    ("wildcard_import", re.compile(r"^\s*from\s+\S+\s+import\s+\*"), Decimal("6.0")),
    ("eval_exec_call", re.compile(r"\b(?:eval|exec)\s*\("), Decimal("14.0")),
    ("sleep_hack", re.compile(r"\btime\.sleep\s*\(\s*\d"), Decimal("5.0")),
)

TRAILER_CHANGE_ID_RE = re.compile(r"^Change-Id:\s*[k-z]{8,32}$", re.MULTILINE | re.IGNORECASE)
CONVENTIONAL_PREFIX_RE = re.compile(r"^(?:feat|fix|refactor|perf|test|docs|chore|ci|build|security)(?:\([a-z0-9_.-]+\))?!?:\s+.+")


def _q2(value: Decimal | float | int) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _clamp_score(value: Decimal) -> Decimal:
    if value < Decimal("0.00"):
        return Decimal("0.00")
    if value > Decimal("100.00"):
        return Decimal("100.00")
    return _q2(value)


@dataclass(frozen=True)
class GatePolicyConfig:
    """Threshold policy applied when classifying an agent trail."""

    tier_name: str = "default"
    min_overall_score: float = 80.0
    warn_floor_score: float = 65.0
    max_slop_score: float = 35.0
    block_assertion_tamper: bool = True
    block_critical_secrets: bool = True
    max_collateral_ratio: float = 0.45
    require_change_id: bool = False
    require_conventional_title: bool = False
    allow_waiver_on_tamper: bool = True
    allow_waiver_on_secret: bool = False


@dataclass(frozen=True)
class GateAxisBreakdown:
    """Scores and deductions across the four deterministic gate dimensions."""

    ast_quality_score: float
    test_integrity_score: float
    scope_discipline_score: float
    security_score: float
    overall_score: float
    slop_score: float
    deductions: dict[str, list[dict[str, Any]]] = field(default_factory=dict)


@dataclass(frozen=True)
class GateEvaluationResult:
    """Complete immutable output from running the Agent Trail Gate engine."""

    evaluator_version: str
    policy_tier: str
    verdict: str
    target_trail_status: str
    axes: GateAxisBreakdown
    blocking_reasons: tuple[str, ...]
    warning_reasons: tuple[str, ...]
    tamper_count: int
    secret_count: int
    radius_tier: str
    collateral_ratio: float
    files_changed: int
    duration_ms: int
    waiver_eligible: bool
    recommendations: tuple[str, ...]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["blocking_reasons"] = list(self.blocking_reasons)
        payload["warning_reasons"] = list(self.warning_reasons)
        payload["recommendations"] = list(self.recommendations)
        return payload


def select_policy_for_branch(target_branch: str, protection_rule: BranchProtectionRule | None = None) -> GatePolicyConfig:
    """Derive effective gate thresholds from target branch naming and optional DB protection rule."""
    branch = (target_branch or "main").strip()
    if branch in ("main", "master") or branch.startswith("release/"):
        policy = GatePolicyConfig(
            tier_name="protected_main",
            min_overall_score=85.0,
            warn_floor_score=72.0,
            max_slop_score=25.0,
            block_assertion_tamper=True,
            block_critical_secrets=True,
            max_collateral_ratio=0.35,
            require_change_id=True,
            require_conventional_title=False,
            allow_waiver_on_tamper=True,
            allow_waiver_on_secret=False,
        )
    elif branch.startswith("stack/"):
        policy = GatePolicyConfig(
            tier_name="stack_branch",
            min_overall_score=72.0,
            warn_floor_score=58.0,
            max_slop_score=40.0,
            block_assertion_tamper=True,
            block_critical_secrets=True,
            max_collateral_ratio=0.55,
            require_change_id=True,
            allow_waiver_on_tamper=True,
            allow_waiver_on_secret=False,
        )
    else:
        policy = GatePolicyConfig(
            tier_name="feature_branch",
            min_overall_score=65.0,
            warn_floor_score=50.0,
            max_slop_score=50.0,
            block_assertion_tamper=False,
            block_critical_secrets=True,
            max_collateral_ratio=0.70,
            require_change_id=False,
            allow_waiver_on_tamper=True,
            allow_waiver_on_secret=False,
        )
    if protection_rule is not None and protection_rule.is_enabled:
        return GatePolicyConfig(
            tier_name=f"rule:{protection_rule.pattern}",
            min_overall_score=float(protection_rule.min_eval_score),
            warn_floor_score=max(0.0, float(protection_rule.min_eval_score) - 12.0),
            max_slop_score=policy.max_slop_score,
            block_assertion_tamper=bool(protection_rule.block_assertion_tamper),
            block_critical_secrets=True,
            max_collateral_ratio=policy.max_collateral_ratio,
            require_change_id=policy.require_change_id,
            require_conventional_title=policy.require_conventional_title,
            allow_waiver_on_tamper=policy.allow_waiver_on_tamper,
            allow_waiver_on_secret=False,
        )
    return policy


def compute_slop_signals(diff_text: str, *, title: str = "", description: str = "") -> tuple[Decimal, list[dict[str, Any]]]:
    """Compute AI slop score (0-100, lower is better) across added lines and metadata."""
    deductions: list[dict[str, Any]] = []
    slop = Decimal("0.00")
    added_lines_count = 0
    for fdiff in parse_unified_diff(diff_text):
        for hunk in fdiff.hunks:
            for dline in hunk.lines:
                if dline.kind != "add":
                    continue
                added_lines_count += 1
                if len(dline.content) > 180:
                    slop += Decimal("1.50")
                    deductions.append({"code": "long_line", "file": fdiff.path, "line": dline.new_lineno, "points": 1.5})
                for rule_code, pattern, penalty in SLOP_LINE_PATTERNS:
                    if pattern.search(dline.content):
                        slop += penalty
                        deductions.append(
                            {
                                "code": rule_code,
                                "file": fdiff.path,
                                "line": dline.new_lineno,
                                "snippet": dline.content.strip()[:120],
                                "points": float(penalty),
                            }
                        )
    if title and not CONVENTIONAL_PREFIX_RE.match(title.strip()):
        slop += Decimal("2.00")
        deductions.append({"code": "title_style", "file": "<metadata>", "line": 0, "points": 2.0})
    if description and len(description.strip()) < 16:
        slop += Decimal("3.00")
        deductions.append({"code": "thin_description", "file": "<metadata>", "line": 0, "points": 3.0})
    if added_lines_count > 600:
        excess = Decimal(min(20, (added_lines_count - 600) // 40))
        slop += excess
        deductions.append({"code": "diff_churn_bloat", "file": "<diff>", "line": 0, "points": float(excess)})
    return _clamp_score(slop), deductions


def evaluate_ast_quality(diff_text: str, slop_score: Decimal, *, title: str = "", change_id: str | None = None, description: str = "") -> tuple[Decimal, list[dict[str, Any]]]:
    """Score structural diff hygiene based on slop signals, hunk balance, and commit metadata."""
    score = Decimal("100.00") - (slop_score * Decimal("0.75"))
    notes: list[dict[str, Any]] = []
    file_diffs = parse_unified_diff(diff_text)
    if not file_diffs and diff_text.strip():
        score -= Decimal("12.00")
        notes.append({"code": "unparseable_diff", "points": 12.0})
    for fdiff in file_diffs:
        if fdiff.is_binary:
            score -= Decimal("4.00")
            notes.append({"code": "binary_blob_in_trail", "file": fdiff.path, "points": 4.0})
        if fdiff.additions > 300 and not fdiff.is_test_file:
            score -= Decimal("6.00")
            notes.append({"code": "oversized_file_change", "file": fdiff.path, "points": 6.0})
    if not change_id and not TRAILER_CHANGE_ID_RE.search(description):
        score -= Decimal("3.50")
        notes.append({"code": "missing_change_id", "points": 3.5})
    if title and len(title.strip()) < 8:
        score -= Decimal("5.00")
        notes.append({"code": "short_title", "points": 5.0})
    return _clamp_score(score), notes


def evaluate_test_integrity(diff_text: str) -> tuple[Decimal, list[Any], list[dict[str, Any]]]:
    """Evaluate diff for assertion tampering, skip markers, and test coverage accompaniment."""
    tampers = extract_assertion_tampers(diff_text)
    score = Decimal("100.00")
    notes: list[dict[str, Any]] = []
    for hit in tampers:
        penalty = SEVERITY_PENALTIES.get(hit.severity, Decimal("6.0"))
        score -= penalty
        notes.append(
            {
                "code": hit.rule_id,
                "severity": hit.severity,
                "file": hit.file_path,
                "line": hit.lineno,
                "points": float(penalty),
            }
        )
    file_diffs = parse_unified_diff(diff_text)
    prod_changed = any(not fd.is_test_file for fd in file_diffs)
    test_changed = any(fd.is_test_file for fd in file_diffs)
    if prod_changed and not test_changed:
        score -= Decimal("12.00")
        notes.append({"code": "missing_test_updates", "severity": "medium", "points": 12.0})
    return _clamp_score(score), tampers, notes


def evaluate_scope_discipline(diff_text: str, declared_globs: Sequence[str]) -> tuple[Decimal, Any, list[dict[str, Any]]]:
    """Evaluate edit radius against declared globs and penalize high-risk collateral edits."""
    radius = calculate_edit_radius(diff_text, declared_globs)
    score = Decimal("100.00")
    notes: list[dict[str, Any]] = []
    if radius.collateral_ratio > 0:
        col_penalty = _q2(Decimal(str(radius.collateral_ratio)) * Decimal("52.0"))
        score -= col_penalty
        notes.append(
            {
                "code": "collateral_files",
                "count": len(radius.collateral_files),
                "ratio": radius.collateral_ratio,
                "points": float(col_penalty),
            }
        )
    if radius.high_risk_touched:
        hr_penalty = Decimal(min(36, len(radius.high_risk_touched) * 14))
        score -= hr_penalty
        notes.append(
            {
                "code": "high_risk_paths",
                "files": list(radius.high_risk_touched),
                "points": float(hr_penalty),
            }
        )
    if radius.risk_tier == "critical":
        score -= Decimal("10.00")
        notes.append({"code": "critical_radius_tier", "points": 10.0})
    return _clamp_score(score), radius, notes


def evaluate_security_hygiene(diff_text: str) -> tuple[Decimal, list[Any], list[dict[str, Any]]]:
    """Scan added lines for embedded secrets, keys, tokens, and high-entropy credentials."""
    secrets = scan_diff_additions_for_secrets(diff_text)
    score = Decimal("100.00")
    notes: list[dict[str, Any]] = []
    for hit in secrets:
        penalty = Decimal("45.00") if hit.severity == "critical" else Decimal("22.00") if hit.severity == "high" else Decimal("8.00")
        score -= penalty
        notes.append(
            {
                "code": hit.rule_id,
                "severity": hit.severity,
                "file": hit.file_path,
                "line": hit.lineno,
                "preview": hit.preview,
                "points": float(penalty),
            }
        )
    return _clamp_score(score), secrets, notes


def can_transition_trail_status(current: str, target: str) -> bool:
    """Validate FSM transition between AgentTrail lifecycle statuses."""
    allowed = TRAIL_LIFECYCLE_TRANSITIONS.get((current or "").strip().lower(), frozenset())
    return (target or "").strip().lower() in allowed


def can_apply_waiver(
    result: GateEvaluationResult,
    *,
    waiver_type: str,
    justification: str,
    approver_role: str = "reviewer",
    policy: GatePolicyConfig | None = None,
) -> tuple[bool, str]:
    """Determine whether a human waiver may override a blocking trail gate outcome."""
    eff_policy = policy or GatePolicyConfig()
    if len((justification or "").strip()) < 24:
        return False, "Waiver justification must be at least 24 characters"
    if approver_role not in ("reviewer", "maintainer", "admin"):
        return False, f"Role '{approver_role}' lacks waiver approval authority"
    if result.secret_count > 0 and not eff_policy.allow_waiver_on_secret:
        if approver_role != "admin" or waiver_type != "break_glass_secret":
            return False, "Secret findings require credential rotation and cannot be waived without admin break-glass"
    if result.tamper_count > 0 and not eff_policy.allow_waiver_on_tamper and approver_role != "admin":
        return False, "Assertion tamper findings require admin-level waiver under active branch policy"
    if result.axes.overall_score < 20.0 and approver_role != "admin":
        return False, "Critically low eval score (<20) requires admin approval for waiver"
    return True, "eligible"


def _build_recommendations(
    tampers: Sequence[Any],
    secrets: Sequence[Any],
    radius: Any,
    slop_score: Decimal,
    overall: Decimal,
    policy: GatePolicyConfig,
) -> list[str]:
    recs: list[str] = []
    if secrets:
        recs.append("Rotate exposed credentials and remove secret literals from added diff hunks before re-push.")
    if tampers:
        recs.append("Restore deleted assertions, eliminate pytest.skip/tautologies, and re-run verification.")
    if radius.collateral_files:
        recs.append(f"Narrow edit radius or update declared globs to account for {len(radius.collateral_files)} collateral file(s).")
    if float(slop_score) > policy.max_slop_score:
        recs.append("Replace TODO/pass/NotImplementedError stubs and remove debug prints before review.")
    if float(overall) < policy.min_overall_score and not recs:
        recs.append(f"Raise overall rubric score from {overall} to >= {policy.min_overall_score:.2f} by adding targeted tests.")
    if not recs:
        recs.append("Trail satisfies deterministic gate checks and is ready for speculative merge queue.")
    return recs


def evaluate_trail_diff(
    diff_text: str,
    *,
    declared_globs: Sequence[str] = (),
    target_branch: str = "main",
    title: str = "",
    description: str = "",
    change_id: str | None = None,
    protection_rule: BranchProtectionRule | None = None,
    active_waivers: Sequence[str] = (),
    policy_override: GatePolicyConfig | None = None,
) -> GateEvaluationResult:
    """Run complete deterministic Agent Trail Gate evaluation on a unified diff."""
    started = time.perf_counter()
    policy = policy_override or select_policy_for_branch(target_branch, protection_rule)

    slop_score, slop_notes = compute_slop_signals(diff_text, title=title, description=description)
    ast_score, ast_notes = evaluate_ast_quality(diff_text, slop_score, title=title, change_id=change_id, description=description)
    test_score, tampers, test_notes = evaluate_test_integrity(diff_text)
    scope_score, radius, scope_notes = evaluate_scope_discipline(diff_text, declared_globs)
    sec_score, secrets, sec_notes = evaluate_security_hygiene(diff_text)

    weighted = (
        ast_score * RUBRIC_WEIGHTS["ast_quality"]
        + test_score * RUBRIC_WEIGHTS["test_integrity"]
        + scope_score * RUBRIC_WEIGHTS["scope_discipline"]
        + sec_score * RUBRIC_WEIGHTS["security"]
    )
    overall = _clamp_score(weighted)

    blockers: list[str] = []
    warnings: list[str] = []

    critical_secrets = [s for s in secrets if s.severity in ("critical", "high")]
    if policy.block_critical_secrets and critical_secrets:
        blockers.append(f"Detected {len(critical_secrets)} high/critical secret(s) in added lines")
    if policy.block_assertion_tamper and tampers:
        critical_tampers = [t for t in tampers if t.severity in ("critical", "high")]
        if critical_tampers:
            blockers.append(f"Detected {len(critical_tampers)} high/critical assertion tamper finding(s)")
        else:
            warnings.append(f"Detected {len(tampers)} low/medium verification weakening signal(s)")
    if radius.collateral_ratio > policy.max_collateral_ratio:
        warnings.append(f"Collateral ratio {radius.collateral_ratio:.2f} exceeds target {policy.max_collateral_ratio:.2f}")
    if float(slop_score) > policy.max_slop_score:
        warnings.append(f"AI slop score {slop_score} exceeds threshold {policy.max_slop_score:.2f}")
    if policy.require_change_id and not change_id and not TRAILER_CHANGE_ID_RE.search(description):
        warnings.append("Missing Jujutsu-style Change-Id trailer")
    if policy.require_conventional_title and title and not CONVENTIONAL_PREFIX_RE.match(title.strip()):
        warnings.append("Title does not follow conventional commit format")

    if float(overall) < policy.warn_floor_score:
        blockers.append(f"Overall score {overall} below warning floor {policy.warn_floor_score:.2f}")
    elif float(overall) < policy.min_overall_score:
        blockers.append(f"Overall score {overall} below policy minimum {policy.min_overall_score:.2f}")

    waiver_set = {w.lower() for w in active_waivers}
    if blockers:
        can_waive = False
        if "full_override" in waiver_set and not critical_secrets:
            can_waive = True
        elif "tamper" in waiver_set and not critical_secrets and float(overall) >= policy.warn_floor_score:
            can_waive = True
        elif "edit_radius" in waiver_set and not critical_secrets and not tampers:
            can_waive = True
        verdict = "waived" if can_waive else "fail"
        target_status = "approved" if can_waive else "blocked"
    elif warnings:
        verdict = "warn"
        target_status = "approved"
    else:
        verdict = "pass"
        target_status = "approved"

    elapsed_ms = max(1, int((time.perf_counter() - started) * 1000))
    axes = GateAxisBreakdown(
        ast_quality_score=float(ast_score),
        test_integrity_score=float(test_score),
        scope_discipline_score=float(scope_score),
        security_score=float(sec_score),
        overall_score=float(overall),
        slop_score=float(slop_score),
        deductions={
            "slop": slop_notes,
            "ast_quality": ast_notes,
            "test_integrity": test_notes,
            "scope_discipline": scope_notes,
            "security": sec_notes,
        },
    )
    recs = _build_recommendations(tampers, secrets, radius, slop_score, overall, policy)
    return GateEvaluationResult(
        evaluator_version=ENGINE_VERSION,
        policy_tier=policy.tier_name,
        verdict=verdict,
        target_trail_status=target_status,
        axes=axes,
        blocking_reasons=tuple(blockers),
        warning_reasons=tuple(warnings),
        tamper_count=len(tampers),
        secret_count=len(secrets),
        radius_tier=radius.risk_tier,
        collateral_ratio=radius.collateral_ratio,
        files_changed=len(radius.changed_files),
        duration_ms=elapsed_ms,
        waiver_eligible=(len(critical_secrets) == 0),
        recommendations=tuple(recs),
        metadata={
            "in_scope_files": list(radius.in_scope_files),
            "collateral_files": list(radius.collateral_files),
            "high_risk_touched": list(radius.high_risk_touched),
            "total_additions": radius.total_additions,
            "total_deletions": radius.total_deletions,
            "min_overall_score": policy.min_overall_score,
        },
    )


def simulate_threshold_sweep(
    diff_text: str,
    thresholds: Sequence[float] = (60.0, 70.0, 75.0, 80.0, 85.0, 90.0),
    *,
    declared_globs: Sequence[str] = (),
    target_branch: str = "main",
    block_assertion_tamper: bool = True,
) -> list[dict[str, Any]]:
    """Evaluate how the same diff performs across candidate min_eval_score thresholds."""
    outcomes: list[dict[str, Any]] = []
    for min_score in thresholds:
        pol = GatePolicyConfig(
            tier_name=f"sim_{int(min_score)}",
            min_overall_score=float(min_score),
            warn_floor_score=max(0.0, float(min_score) - 12.0),
            block_assertion_tamper=block_assertion_tamper,
        )
        res = evaluate_trail_diff(diff_text, declared_globs=declared_globs, target_branch=target_branch, policy_override=pol)
        outcomes.append(
            {
                "min_overall_score": float(min_score),
                "overall_score": res.axes.overall_score,
                "verdict": res.verdict,
                "blocker_count": len(res.blocking_reasons),
                "blocking_reasons": list(res.blocking_reasons),
            }
        )
    return outcomes


def compare_eval_runs(previous: TrailEvalRun, current: TrailEvalRun) -> dict[str, Any]:
    """Compute score deltas and regression flags between two persisted TrailEvalRun records."""
    overall_delta = round(current.overall_score - previous.overall_score, 2)
    ast_delta = round(current.ast_quality_score - previous.ast_quality_score, 2)
    test_delta = round(current.test_integrity_score - previous.test_integrity_score, 2)
    scope_delta = round(current.scope_discipline_score - previous.scope_discipline_score, 2)
    sec_delta = round(current.security_score - previous.security_score, 2)
    regressed_axes = [
        name
        for name, val in (
            ("ast_quality", ast_delta),
            ("test_integrity", test_delta),
            ("scope_discipline", scope_delta),
            ("security", sec_delta),
        )
        if val < -2.0
    ]
    return {
        "previous_run_id": previous.id,
        "current_run_id": current.id,
        "previous_verdict": previous.verdict,
        "current_verdict": current.verdict,
        "overall_delta": overall_delta,
        "axis_deltas": {
            "ast_quality": ast_delta,
            "test_integrity": test_delta,
            "scope_discipline": scope_delta,
            "security": sec_delta,
        },
        "regressed_axes": regressed_axes,
        "improved": overall_delta > 0 and not regressed_axes,
    }


def evaluate_and_persist_trail(
    db: Session,
    trail: AgentTrail,
    *,
    persist: bool = True,
    override_globs: Sequence[str] | None = None,
    min_score_override: float | None = None,
) -> tuple[GateEvaluationResult, TrailEvalRun | None]:
    """Load DB protection rules and approved waivers, run gate engine, and optionally persist records."""
    rule = db.execute(
        select(BranchProtectionRule).where(
            BranchProtectionRule.repo_id == trail.repo_id,
            BranchProtectionRule.is_enabled.is_(True),
        )
    ).scalars().first()
    waivers = list(
        db.execute(
            select(ReviewWaiver).where(
                ReviewWaiver.trail_id == trail.id,
                ReviewWaiver.status == "approved",
            )
        ).scalars().all()
    )
    active_waiver_types = [w.waiver_type for w in waivers]
    globs = list(override_globs) if override_globs is not None else list(trail.declared_globs_json or [])
    policy = select_policy_for_branch(trail.target_branch, rule)
    if min_score_override is not None:
        policy = GatePolicyConfig(
            tier_name="override",
            min_overall_score=float(min_score_override),
            warn_floor_score=max(0.0, float(min_score_override) - 12.0),
            max_slop_score=policy.max_slop_score,
            block_assertion_tamper=policy.block_assertion_tamper,
            block_critical_secrets=True,
            max_collateral_ratio=policy.max_collateral_ratio,
        )
    result = evaluate_trail_diff(
        trail.diff_text or "",
        declared_globs=globs,
        target_branch=trail.target_branch,
        title=trail.title,
        description=trail.description,
        change_id=trail.change_id,
        active_waivers=active_waiver_types,
        policy_override=policy,
    )
    if not persist:
        return result, None

    eval_run = TrailEvalRun(
        trail_id=trail.id,
        evaluator_version=ENGINE_VERSION,
        overall_score=result.axes.overall_score,
        ast_quality_score=result.axes.ast_quality_score,
        test_integrity_score=result.axes.test_integrity_score,
        scope_discipline_score=result.axes.scope_discipline_score,
        security_score=result.axes.security_score,
        verdict=result.verdict,
        rubric_json={
            "policy_tier": result.policy_tier,
            "blocking_reasons": list(result.blocking_reasons),
            "warning_reasons": list(result.warning_reasons),
            "deductions": result.axes.deductions,
            "recommendations": list(result.recommendations),
        },
        duration_ms=result.duration_ms,
        executed_at=datetime.now(timezone.utc),
    )
    db.add(eval_run)
    db.flush()

    tampers = extract_assertion_tampers(trail.diff_text or "")
    for item in tampers:
        db.add(
            TamperFinding(
                trail_id=trail.id,
                eval_run_id=eval_run.id,
                rule_id=item.rule_id,
                severity=item.severity,
                file_path=item.file_path,
                hunk_header=item.hunk_header,
                lineno=item.lineno,
                line_kind=item.line_kind,
                snippet=item.snippet,
                rationale=item.rationale,
                status="open",
            )
        )

    radius_summary = calculate_edit_radius(trail.diff_text or "", globs)
    db.add(
        EditRadiusReport(
            trail_id=trail.id,
            declared_globs_json=list(radius_summary.declared_globs),
            in_scope_files_json=list(radius_summary.in_scope_files),
            collateral_files_json=list(radius_summary.collateral_files),
            high_risk_files_json=list(radius_summary.high_risk_touched),
            collateral_ratio=radius_summary.collateral_ratio,
            radius_score=radius_summary.radius_score,
            risk_tier=radius_summary.risk_tier,
            total_additions=radius_summary.total_additions,
            total_deletions=radius_summary.total_deletions,
        )
    )

    trail.eval_score = result.axes.overall_score
    trail.slop_score = result.axes.slop_score
    trail.tamper_count = result.tamper_count
    trail.radius_tier = result.radius_tier
    trail.gate_decision = result.verdict
    if trail.status not in ("merged", "closed"):
        trail.status = result.target_trail_status
    db.commit()
    db.refresh(eval_run)
    db.refresh(trail)
    return result, eval_run


def batch_evaluate_trails(
    db: Session,
    trails: Sequence[AgentTrail],
    *,
    persist: bool = False,
) -> dict[str, Any]:
    """Evaluate a batch of AgentTrail rows and return aggregated verdict distribution."""
    verdict_counts: dict[str, int] = {"pass": 0, "warn": 0, "fail": 0, "waived": 0}
    items: list[dict[str, Any]] = []
    score_sum = Decimal("0.00")
    for trail in trails:
        res, eval_run = evaluate_and_persist_trail(db, trail, persist=persist)
        verdict_counts[res.verdict] = verdict_counts.get(res.verdict, 0) + 1
        score_sum += Decimal(str(res.axes.overall_score))
        items.append(
            {
                "trail_id": trail.id,
                "trail_code": trail.trail_code,
                "verdict": res.verdict,
                "overall_score": res.axes.overall_score,
                "slop_score": res.axes.slop_score,
                "tamper_count": res.tamper_count,
                "secret_count": res.secret_count,
                "radius_tier": res.radius_tier,
                "eval_run_id": eval_run.id if eval_run else None,
            }
        )
    avg = float(_q2(score_sum / Decimal(len(trails)))) if trails else 0.0
    return {
        "evaluated_count": len(trails),
        "average_score": avg,
        "verdict_counts": verdict_counts,
        "pass_rate_pct": round(((verdict_counts["pass"] + verdict_counts["waived"]) / len(trails)) * 100.0, 2) if trails else 0.0,
        "results": items,
    }
