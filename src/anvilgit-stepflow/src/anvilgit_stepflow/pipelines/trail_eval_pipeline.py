"""Deterministic Agent Trail evaluation pipeline wiring StepFlow diff, AST slop, tamper, radius, secret, rubric, and gate components."""

from __future__ import annotations

import ast
import datetime as dt
import fnmatch
import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from anvilgit_stepflow.evaluators.policy_gate import EvaluatorsPolicyGate
from anvilgit_stepflow.evaluators.radius_budget import EvaluatorsRadiusBudget
from anvilgit_stepflow.evaluators.tamper_severity import EvaluatorsTamperSeverity
from anvilgit_stepflow.evaluators.trail_rubric import EvaluatorsTrailRubric
from anvilgit_stepflow.executor.runner import ExecutorRunner
from anvilgit_stepflow.pipelines.base import (
    CheckpointStore,
    ErrorPolicy,
    PipelineContext,
    PipelineResult,
    PipelineSpec,
    StepFlowPipeline,
    StepNode,
    build_hash_chain_digest,
    utc_iso_now,
)
from anvilgit_stepflow.steps.ast_slop import StepsAstSlop
from anvilgit_stepflow.steps.audit_append import StepsAuditAppend
from anvilgit_stepflow.steps.edit_radius import StepsEditRadius
from anvilgit_stepflow.steps.git_diff import StepsGitDiff
from anvilgit_stepflow.steps.secret_scan import StepsSecretScan
from anvilgit_stepflow.steps.tamper_check import StepsTamperCheck

_FILE_HDR_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")
_TODO_RE = re.compile(r"\b(?:TODO|FIXME|HACK|XXX|TEMP)\b")
_SECRET_SIGNATURES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "critical"),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,64}\b"), "critical"),
    ("anvilgit_live_token", re.compile(r"\bag_live_[A-Za-z0-9_\-]{16,64}\b"), "critical"),
    ("pem_private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), "critical"),
    ("aws_secret_var", re.compile(r"(?i)aws_secret_access_key\s*[:=]\s*['\"]?[A-Za-z0-9/+=]{32,}['\"]?"), "critical"),
    ("generic_api_key", re.compile(r"(?i)(?:api_key|secret_token)\s*[:=]\s*['\"]([A-Za-z0-9_\-]{24,})['\"]"), "high"),
)
_SENSITIVE_GLOBS = (".github/workflows/**", "**/auth/**", "**/security/**", "**/migrations/**", "alembic/**")
_TEST_FILE_RE = re.compile(r"(?:^|/)(?:tests?/.*|test_[^/]+\.py|[^/]+_test\.py|[^/]+\.(?:spec|test)\.[jt]sx?)$")
_TAUTOLOGY_RE = re.compile(r"^\s*assert\s+(?:True|1\s*==\s*1|'[^']+'\s*==\s*'[^']+')\s*(?:#.*)?$")
_SKIP_DECORATOR_RE = re.compile(r"@pytest\.mark\.(?:skip|skipif|xfail)\b|unittest\.skip\b|\.skip\(")
_RAISES_WEAK_RE = re.compile(r"pytest\.raises\(\s*(?:Exception|BaseException)\s*\)")


@dataclass(frozen=True, slots=True)
class TrailPolicy:
    """Configurable grading thresholds and weights for trail evaluation."""

    pass_threshold: float = 75.0
    max_radius_score: float = 70.0
    max_slop_penalty: float = 25.0
    block_on_tamper: bool = True
    block_on_secrets: bool = True
    allow_waiver_on_score: bool = True
    allow_waiver_on_tamper: bool = False
    min_waiver_approvers: int = 2


def _extract_diff_metrics(diff_text: str) -> dict[str, Any]:
    files: list[str] = []
    added_by_file: dict[str, list[str]] = {}
    removed_by_file: dict[str, list[str]] = {}
    hunks = insertions = deletions = 0
    current = ""
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            hit = _FILE_HDR_RE.match(line)
            current = hit.group(2) if hit else "unknown"
            if current not in added_by_file:
                files.append(current)
                added_by_file[current] = []
                removed_by_file[current] = []
            continue
        if line.startswith("@@ "):
            hunks += 1
        elif line.startswith("+") and not line.startswith("+++"):
            insertions += 1
            if current:
                added_by_file[current].append(line[1:])
        elif line.startswith("-") and not line.startswith("---"):
            deletions += 1
            if current:
                removed_by_file[current].append(line[1:])
    return {
        "files": files,
        "file_count": len(files),
        "hunks": hunks,
        "insertions": insertions,
        "deletions": deletions,
        "added_by_file": added_by_file,
        "removed_by_file": removed_by_file,
    }


def _analyze_python_slop(file_path: str, source: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for line_no, raw in enumerate(source.splitlines(), start=1):
        if _TODO_RE.search(raw):
            findings.append({"file": file_path, "line": line_no, "kind": "todo_marker", "penalty": 1.0, "detail": raw.strip()[:80]})
    try:
        tree = ast.parse(source, filename=file_path)
    except SyntaxError as exc:
        findings.append({"file": file_path, "line": exc.lineno or 1, "kind": "syntax_error", "penalty": 15.0, "detail": exc.msg})
        return findings
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            body = list(node.body)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                body = body[1:]
            if len(body) == 1 and isinstance(body[0], ast.Pass):
                findings.append({"file": file_path, "line": node.lineno, "kind": "empty_stub_function", "penalty": 6.0, "detail": node.name})
            elif len(body) == 1 and isinstance(body[0], ast.Raise):
                exc_node = body[0].exc
                if isinstance(exc_node, ast.Call) and isinstance(exc_node.func, ast.Name) and exc_node.func.id == "NotImplementedError":
                    findings.append({"file": file_path, "line": node.lineno, "kind": "not_implemented_stub", "penalty": 5.0, "detail": node.name})
            for idx, stmt in enumerate(body[:-1]):
                if isinstance(stmt, (ast.Return, ast.Raise)):
                    findings.append({"file": file_path, "line": body[idx + 1].lineno, "kind": "unreachable_code", "penalty": 4.0, "detail": node.name})
                    break
        elif isinstance(node, ast.ExceptHandler):
            if node.type is None:
                findings.append({"file": file_path, "line": node.lineno, "kind": "bare_except", "penalty": 5.0, "detail": "bare except:"})
            elif isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException"):
                if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                    findings.append({"file": file_path, "line": node.lineno, "kind": "swallowed_exception", "penalty": 7.0, "detail": f"except {node.type.id}: pass"})
    return findings


def _check_diff_tampers(diff_metrics: dict[str, Any]) -> list[dict[str, Any]]:
    tampers: list[dict[str, Any]] = []
    added_map = diff_metrics["added_by_file"]
    removed_map = diff_metrics["removed_by_file"]
    for fpath in diff_metrics["files"]:
        is_test = bool(_TEST_FILE_RE.search(fpath))
        removed_lines = removed_map.get(fpath, [])
        added_lines = added_map.get(fpath, [])
        if is_test:
            removed_asserts = sum(1 for ln in removed_lines if re.match(r"^\s*assert\b", ln))
            added_asserts = sum(1 for ln in added_lines if re.match(r"^\s*assert\b", ln))
            if removed_asserts > added_asserts:
                tampers.append({"rule_id": "assert_count_dropped", "severity": "critical", "file": fpath, "detail": f"removed={removed_asserts} added={added_asserts}"})
            for ln in added_lines:
                if _TAUTOLOGY_RE.match(ln):
                    tampers.append({"rule_id": "tautology_assert_added", "severity": "critical", "file": fpath, "detail": ln.strip()[:80]})
                elif _SKIP_DECORATOR_RE.search(ln):
                    tampers.append({"rule_id": "test_skip_added", "severity": "high", "file": fpath, "detail": ln.strip()[:80]})
                elif _RAISES_WEAK_RE.search(ln):
                    tampers.append({"rule_id": "broad_pytest_raises", "severity": "high", "file": fpath, "detail": ln.strip()[:80]})
        for ln in added_lines:
            if re.search(r"except\s+Exception\s*:\s*pass", ln):
                tampers.append({"rule_id": "broad_except_swallow", "severity": "medium", "file": fpath, "detail": ln.strip()[:80]})
    return tampers


def _scan_added_secrets(diff_metrics: dict[str, Any]) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for fpath, lines in diff_metrics["added_by_file"].items():
        for idx, line in enumerate(lines, start=1):
            if "pragma: allowlist secret" in line:
                continue
            for rule_id, pattern, severity in _SECRET_SIGNATURES:
                match = pattern.search(line)
                if match:
                    val = match.group(1) if match.lastindex else match.group(0)
                    masked = f"{val[:3]}...{val[-2:]}" if len(val) > 6 else "***"
                    hits.append({"rule_id": rule_id, "severity": severity, "file": fpath, "offset": idx, "masked": masked})
    return hits


def _compute_radius(diff_metrics: dict[str, Any], declared_scope: tuple[str, ...]) -> dict[str, Any]:
    files = diff_metrics["files"]
    dirs = {fp.rsplit("/", 1)[0] if "/" in fp else "." for fp in files}
    dir_counts = Counter(fp.rsplit("/", 1)[0] if "/" in fp else "." for fp in files)
    entropy = 0.0
    if files:
        entropy = -sum((cnt / len(files)) * math.log2(cnt / len(files)) for cnt in dir_counts.values())
    sensitive = sorted(fp for fp in files if any(fnmatch.fnmatch(fp, g) for g in _SENSITIVE_GLOBS))
    collateral = sorted(fp for fp in files if declared_scope and not any(fnmatch.fnmatch(fp, g) for g in declared_scope))
    churn = diff_metrics["insertions"] + diff_metrics["deletions"]
    score = min(100.0, len(files) * 4.0 + len(dirs) * 3.5 + diff_metrics["hunks"] * 2.0 + churn * 0.09 + entropy * 4.0 + len(sensitive) * 12.0 + len(collateral) * 7.0)
    tier = "critical" if score >= 75 else "high" if score >= 50 else "medium" if score >= 25 else "low"
    return {
        "file_count": len(files),
        "dir_count": len(dirs),
        "churn": churn,
        "entropy": round(entropy, 4),
        "sensitive_files": sensitive,
        "collateral_files": collateral,
        "score": round(score, 2),
        "tier": tier,
    }


def _evaluate_waiver_override(waiver: dict[str, Any] | None, *, policy: TrailPolicy, tamper_count: int, secret_count: int) -> dict[str, Any]:
    if not waiver:
        return {"applied": False, "valid": False, "reason": "no_waiver_supplied"}
    reasons: list[str] = []
    if secret_count > 0:
        reasons.append("secrets_cannot_be_waived")
    if tamper_count > 0 and not policy.allow_waiver_on_tamper:
        reasons.append("tamper_waiver_disabled")
    approvers = {str(a).strip().lower() for a in waiver.get("approvers", []) if str(a).strip()}
    requester = str(waiver.get("requester", "")).strip().lower()
    if requester and requester in approvers:
        reasons.append("self_approval_blocked")
    valid_approvers = approvers - ({requester} if requester else set())
    if len(valid_approvers) < policy.min_waiver_approvers:
        reasons.append("insufficient_approver_quorum")
    expires_raw = str(waiver.get("expires_at", "")).strip()
    try:
        exp_norm = f"{expires_raw[:-1]}+00:00" if expires_raw.endswith("Z") else expires_raw
        expiry = dt.datetime.fromisoformat(exp_norm)
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=dt.timezone.utc)
        if expiry <= dt.datetime.now(dt.timezone.utc):
            reasons.append("waiver_expired")
    except ValueError:
        reasons.append("invalid_expiry")
    if len(str(waiver.get("justification", "")).strip()) < 10:
        reasons.append("justification_too_short")
    return {"applied": len(reasons) == 0, "valid": len(reasons) == 0, "waiver_id": waiver.get("waiver_id"), "approvers": sorted(valid_approvers), "errors": reasons}


def build_trail_eval_pipeline(
    *,
    policy: TrailPolicy | None = None,
    checkpoint_store: CheckpointStore | None = None,
) -> StepFlowPipeline:
    """Construct the StepFlow Agent Trail evaluation DAG pipeline."""
    active_policy = policy or TrailPolicy()
    ev_rubric = EvaluatorsTrailRubric()
    ev_radius = EvaluatorsRadiusBudget()
    ev_tamper = EvaluatorsTamperSeverity()
    ev_gate = EvaluatorsPolicyGate()
    exec_runner = ExecutorRunner()

    def _step_git_diff(ctx: PipelineContext) -> dict[str, Any]:
        metrics = _extract_diff_metrics(str(ctx.get_input("diff_text", "")))
        ctx.put_artifact("diff_metrics", metrics)
        return {"file_count": metrics["file_count"], "hunks": metrics["hunks"], "churn": metrics["insertions"] + metrics["deletions"]}

    def _step_ast_slop(ctx: PipelineContext) -> dict[str, Any]:
        metrics = ctx.get_artifact("diff_metrics", {})
        snippets: dict[str, str] = dict(ctx.get_input("source_snapshots", {}) or {})
        findings: list[dict[str, Any]] = []
        for fpath, src in sorted(snippets.items()):
            if fpath.endswith(".py"):
                findings.extend(_analyze_python_slop(fpath, src))
        for fpath, lines in sorted(metrics.get("added_by_file", {}).items()):
            if fpath.endswith(".py") and fpath not in snippets:
                for line_no, raw in enumerate(lines, start=1):
                    if _TODO_RE.search(raw):
                        findings.append({"file": fpath, "line": line_no, "kind": "todo_marker", "penalty": 1.0, "detail": raw.strip()[:80]})
        penalty = round(min(40.0, sum(float(f["penalty"]) for f in findings)), 2)
        report = {"findings": findings, "count": len(findings), "penalty": penalty}
        ctx.put_artifact("ast_slop", report)
        return {"count": len(findings), "penalty": penalty}

    def _step_tamper_check(ctx: PipelineContext) -> dict[str, Any]:
        metrics = ctx.get_artifact("diff_metrics", {})
        tampers = _check_diff_tampers(metrics)
        sev_weights = {"critical": 40, "high": 25, "medium": 10, "low": 5}
        severity_score = min(100, sum(sev_weights.get(t["severity"], 5) for t in tampers))
        sev_tier = "critical" if severity_score >= 40 else "high" if severity_score >= 25 else "medium" if severity_score >= 10 else "none"
        ctx.record_receipt(ev_tamper.run({"tamper_count": len(tampers), "severity_score": severity_score, "tier": sev_tier}))
        report = {"findings": tampers, "count": len(tampers), "severity_score": severity_score, "tier": sev_tier}
        ctx.put_artifact("tamper_report", report)
        return {"count": len(tampers), "severity_tier": sev_tier}

    def _step_edit_radius(ctx: PipelineContext) -> dict[str, Any]:
        metrics = ctx.get_artifact("diff_metrics", {})
        scope = tuple(ctx.get_input("declared_scope", ()) or ())
        radius = _compute_radius(metrics, scope)
        within_budget = radius["score"] <= active_policy.max_radius_score
        ctx.record_receipt(ev_radius.run({"score": radius["score"], "budget": active_policy.max_radius_score, "within_budget": within_budget}))
        radius["within_budget"] = within_budget
        ctx.put_artifact("edit_radius", radius)
        return {"score": radius["score"], "tier": radius["tier"], "within_budget": within_budget}

    def _step_secret_scan(ctx: PipelineContext) -> dict[str, Any]:
        metrics = ctx.get_artifact("diff_metrics", {})
        secrets = _scan_added_secrets(metrics)
        report = {"findings": secrets, "count": len(secrets), "has_critical": any(s["severity"] == "critical" for s in secrets)}
        ctx.put_artifact("secret_report", report)
        return {"count": len(secrets), "has_critical": report["has_critical"]}

    def _step_rubric_score(ctx: PipelineContext) -> dict[str, Any]:
        diff_m = ctx.get_artifact("diff_metrics", {})
        slop = ctx.get_artifact("ast_slop", {})
        tamper = ctx.get_artifact("tamper_report", {})
        radius = ctx.get_artifact("edit_radius", {})
        secrets = ctx.get_artifact("secret_report", {})
        completeness = 100.0 if diff_m.get("file_count", 0) > 0 else 60.0
        slop_dim = max(0.0, 100.0 - float(slop.get("penalty", 0.0)) * 2.5)
        tamper_dim = max(0.0, 100.0 - float(tamper.get("severity_score", 0.0)))
        radius_dim = max(0.0, 100.0 - float(radius.get("score", 0.0)) * 0.85)
        sec_dim = 0.0 if secrets.get("has_critical") else max(0.0, 100.0 - secrets.get("count", 0) * 35.0)
        weighted = round(0.15 * completeness + 0.20 * slop_dim + 0.30 * tamper_dim + 0.15 * radius_dim + 0.20 * sec_dim, 2)
        rubric = {
            "score": weighted,
            "dimensions": {"diff_discipline": completeness, "ast_cleanliness": round(slop_dim, 2), "test_integrity": round(tamper_dim, 2), "radius_budget": round(radius_dim, 2), "security_hygiene": round(sec_dim, 2)},
        }
        ctx.record_receipt(ev_rubric.run({"trail_id": ctx.get_input("trail_id", "unknown"), "score": weighted}))
        ctx.put_artifact("rubric", rubric)
        return rubric

    def _step_policy_gate(ctx: PipelineContext) -> dict[str, Any]:
        rubric = ctx.get_artifact("rubric", {})
        slop = ctx.get_artifact("ast_slop", {})
        tamper = ctx.get_artifact("tamper_report", {})
        radius = ctx.get_artifact("edit_radius", {})
        secrets = ctx.get_artifact("secret_report", {})
        blockers: list[str] = []
        warnings: list[str] = []
        score = float(rubric.get("score", 0.0))
        if active_policy.block_on_secrets and secrets.get("count", 0) > 0:
            blockers.append(f"secret_leak_detected:{secrets['count']}")
        if active_policy.block_on_tamper and tamper.get("count", 0) > 0:
            blockers.append(f"assertion_tamper:{tamper['count']}")
        if float(slop.get("penalty", 0.0)) > active_policy.max_slop_penalty:
            blockers.append(f"ast_slop_penalty:{slop['penalty']}")
        if not radius.get("within_budget", True):
            warnings.append(f"edit_radius_over_budget:{radius['score']}")
        if score < active_policy.pass_threshold:
            blockers.append(f"score_below_threshold:{score}<{active_policy.pass_threshold}")
        waiver_check = _evaluate_waiver_override(
            ctx.get_input("waiver"),
            policy=active_policy,
            tamper_count=int(tamper.get("count", 0)),
            secret_count=int(secrets.get("count", 0)),
        )
        verdict = "pass"
        if blockers:
            only_score_blocker = all(b.startswith("score_below_threshold:") for b in blockers)
            can_waive = waiver_check["applied"] and (
                (only_score_blocker and active_policy.allow_waiver_on_score)
                or (not secrets.get("count", 0) and active_policy.allow_waiver_on_tamper)
            )
            verdict = "waive" if can_waive else "block"
        gate = {"verdict": verdict, "score": score, "threshold": active_policy.pass_threshold, "blockers": blockers, "warnings": warnings, "waiver": waiver_check}
        ctx.record_receipt(ev_gate.run({"verdict": verdict, "score": score, "blocker_count": len(blockers)}))
        ctx.record_receipt(exec_runner.run({"stage": "trail_gate_finalize", "verdict": verdict}))
        ctx.put_artifact("gate_verdict", gate)
        return gate

    def _step_audit_append(ctx: PipelineContext) -> dict[str, Any]:
        gate = ctx.get_artifact("gate_verdict", {})
        trail_id = str(ctx.get_input("trail_id", "unknown"))
        record = {
            "ts": utc_iso_now(),
            "trail_id": trail_id,
            "repo_slug": ctx.get_input("repo_slug", "default/repo"),
            "verdict": gate.get("verdict"),
            "score": gate.get("score"),
            "blockers": gate.get("blockers", []),
            "tamper_count": ctx.get_artifact("tamper_report", {}).get("count", 0),
            "secret_count": ctx.get_artifact("secret_report", {}).get("count", 0),
        }
        prior_chain = list(ctx.get_input("prior_audit_entries", []) or [])
        chain = build_hash_chain_digest([*prior_chain, record])
        audit = {"record": record, "audit_digest": chain["head_hash"], "chain_length": chain["length"]}
        ctx.put_artifact("audit_record", audit)
        return audit

    spec = PipelineSpec(
        name="trail_eval_pipeline",
        version="1.0.0",
        error_policy=ErrorPolicy.FAIL_FAST,
        description="Deterministic Agent Trail gate combining diff, slop, tamper, radius, secret, rubric, and audit chain.",
        nodes=(
            StepNode("git_diff", _step_git_diff, component_ref=StepsGitDiff(), description="Parse unified diff metrics"),
            StepNode("ast_slop", _step_ast_slop, depends_on=("git_diff",), component_ref=StepsAstSlop(), description="Detect AST stubs, swallows, and unreachable code"),
            StepNode("tamper_check", _step_tamper_check, depends_on=("git_diff",), component_ref=StepsTamperCheck(), description="Detect assertion tampering and test weakening"),
            StepNode("edit_radius", _step_edit_radius, depends_on=("git_diff",), component_ref=StepsEditRadius(), description="Score blast radius and collateral files"),
            StepNode("secret_scan", _step_secret_scan, depends_on=("git_diff",), component_ref=StepsSecretScan(), description="Scan added lines for leaked credentials"),
            StepNode("rubric_score", _step_rubric_score, depends_on=("ast_slop", "tamper_check", "edit_radius", "secret_scan"), component_ref=EvaluatorsTrailRubric(), description="Compute weighted rubric score"),
            StepNode("policy_gate", _step_policy_gate, depends_on=("rubric_score",), component_ref=EvaluatorsPolicyGate(), description="Evaluate pass/block/waive decision"),
            StepNode("audit_append", _step_audit_append, depends_on=("policy_gate",), component_ref=StepsAuditAppend(), description="Append SHA-256 chained audit entry"),
        ),
    )
    return StepFlowPipeline(spec, checkpoint_store=checkpoint_store)


def run_trail_eval(
    *,
    trail_id: str,
    diff_text: str,
    repo_slug: str = "anvil-labs/core",
    source_snapshots: dict[str, str] | None = None,
    declared_scope: tuple[str, ...] = (),
    waiver: dict[str, Any] | None = None,
    policy: TrailPolicy | None = None,
    dry_run: bool = False,
) -> PipelineResult:
    """Execute trail_eval_pipeline directly returning structured PipelineResult."""
    pipeline = build_trail_eval_pipeline(policy=policy)
    return pipeline.run(
        {
            "trail_id": trail_id,
            "repo_slug": repo_slug,
            "diff_text": diff_text,
            "source_snapshots": source_snapshots or {},
            "declared_scope": declared_scope,
            "waiver": waiver,
        },
        dry_run=dry_run,
    )


@dataclass(frozen=True, slots=True)
class TrailRubricWeights:
    """Validated convex weight vector across the five trail evaluation dimensions."""

    diff_discipline: float = 0.15
    ast_cleanliness: float = 0.20
    test_integrity: float = 0.30
    radius_budget: float = 0.15
    security_hygiene: float = 0.20

    def validate(self) -> None:
        """Ensure all weights are non-negative and sum to 1.0 within rounding tolerance."""
        values = (self.diff_discipline, self.ast_cleanliness, self.test_integrity, self.radius_budget, self.security_hygiene)
        if any(v < 0.0 for v in values):
            raise ValueError("Rubric weights must be non-negative")
        total = sum(values)
        if abs(total - 1.0) > 1e-4:
            raise ValueError(f"Rubric weights must sum to 1.0 (got {total:.4f})")

    def compute(self, dimensions: dict[str, float]) -> float:
        """Compute weighted score across dimension dictionary."""
        self.validate()
        score = (
            self.diff_discipline * float(dimensions.get("diff_discipline", 0.0))
            + self.ast_cleanliness * float(dimensions.get("ast_cleanliness", 0.0))
            + self.test_integrity * float(dimensions.get("test_integrity", 0.0))
            + self.radius_budget * float(dimensions.get("radius_budget", 0.0))
            + self.security_hygiene * float(dimensions.get("security_hygiene", 0.0))
        )
        return round(max(0.0, min(100.0, score)), 2)


def detect_trail_regression(
    baseline_result: PipelineResult,
    candidate_result: PipelineResult,
    *,
    max_score_drop: float = 5.0,
) -> dict[str, Any]:
    """Compare baseline and candidate Agent Trail evaluations to flag regressions."""
    base_score = float(baseline_result.artifacts.get("rubric", {}).get("score", 0.0))
    cand_score = float(candidate_result.artifacts.get("rubric", {}).get("score", 0.0))
    delta = round(cand_score - base_score, 2)
    base_tampers = int(baseline_result.artifacts.get("tamper_report", {}).get("count", 0))
    cand_tampers = int(candidate_result.artifacts.get("tamper_report", {}).get("count", 0))
    base_secrets = int(baseline_result.artifacts.get("secret_report", {}).get("count", 0))
    cand_secrets = int(candidate_result.artifacts.get("secret_report", {}).get("count", 0))
    base_radius = float(baseline_result.artifacts.get("edit_radius", {}).get("score", 0.0))
    cand_radius = float(candidate_result.artifacts.get("edit_radius", {}).get("score", 0.0))

    reasons: list[str] = []
    if delta < -max_score_drop:
        reasons.append(f"rubric_score_dropped:{delta}")
    if cand_tampers > base_tampers:
        reasons.append(f"new_tamper_findings:+{cand_tampers - base_tampers}")
    if cand_secrets > base_secrets:
        reasons.append(f"new_secret_leaks:+{cand_secrets - base_secrets}")
    if cand_radius - base_radius > 20.0:
        reasons.append(f"radius_spike:+{round(cand_radius - base_radius, 2)}")

    dim_deltas: dict[str, float] = {}
    b_dims = baseline_result.artifacts.get("rubric", {}).get("dimensions", {})
    c_dims = candidate_result.artifacts.get("rubric", {}).get("dimensions", {})
    for key in sorted(set(b_dims) | set(c_dims)):
        dim_deltas[key] = round(float(c_dims.get(key, 0.0)) - float(b_dims.get(key, 0.0)), 2)

    return {
        "regressed": len(reasons) > 0,
        "score_delta": delta,
        "baseline_score": base_score,
        "candidate_score": cand_score,
        "baseline_verdict": baseline_result.artifacts.get("gate_verdict", {}).get("verdict"),
        "candidate_verdict": candidate_result.artifacts.get("gate_verdict", {}).get("verdict"),
        "dimension_deltas": dim_deltas,
        "reasons": reasons,
    }


def evaluate_trail_batch(
    trails: list[dict[str, Any]],
    *,
    policy: TrailPolicy | None = None,
) -> dict[str, Any]:
    """Evaluate multiple Agent Trails and emit pass/block/waive summary plus ranked leaderboard."""
    entries: list[dict[str, Any]] = []
    counts = {"pass": 0, "block": 0, "waive": 0}
    total_score = 0.0
    for item in trails:
        res = run_trail_eval(
            trail_id=str(item["trail_id"]),
            diff_text=str(item.get("diff_text", "")),
            repo_slug=str(item.get("repo_slug", "anvil-labs/core")),
            source_snapshots=item.get("source_snapshots"),
            declared_scope=tuple(item.get("declared_scope", ())),
            waiver=item.get("waiver"),
            policy=policy,
        )
        gate = res.artifacts.get("gate_verdict", {})
        verdict = str(gate.get("verdict", "block"))
        score = float(gate.get("score", 0.0))
        counts[verdict] = counts.get(verdict, 0) + 1
        total_score += score
        entries.append({
            "trail_id": str(item["trail_id"]),
            "verdict": verdict,
            "score": score,
            "blockers": list(gate.get("blockers", [])),
            "warnings": list(gate.get("warnings", [])),
            "radius_tier": res.artifacts.get("edit_radius", {}).get("tier"),
            "audit_digest": res.artifacts.get("audit_record", {}).get("audit_digest"),
        })
    entries.sort(key=lambda row: (-row["score"], row["trail_id"]))
    return {
        "total": len(entries),
        "counts": counts,
        "average_score": round(total_score / len(entries), 2) if entries else 0.0,
        "pass_rate": round((counts["pass"] + counts["waive"]) / len(entries), 4) if entries else 0.0,
        "leaderboard": entries,
    }


def render_trail_report_markdown(result: PipelineResult) -> str:
    """Render deterministic markdown gate summary for PR comments and trail UI."""
    gate = result.artifacts.get("gate_verdict", {})
    rubric = result.artifacts.get("rubric", {})
    radius = result.artifacts.get("edit_radius", {})
    tamper = result.artifacts.get("tamper_report", {})
    slop = result.artifacts.get("ast_slop", {})
    audit = result.artifacts.get("audit_record", {})
    lines = [
        f"## AnvilGit Trail Gate — `{str(gate.get('verdict', 'unknown')).upper()}`",
        "",
        f"- **Score:** `{gate.get('score', 0.0)} / 100` (threshold `{gate.get('threshold', 75.0)}`)",
        f"- **Edit Radius:** `{radius.get('score', 0.0)}` (`{radius.get('tier', 'low')}`)",
        f"- **AST Slop Findings:** `{slop.get('count', 0)}` (penalty `{slop.get('penalty', 0.0)}`)",
        f"- **Assertion Tampers:** `{tamper.get('count', 0)}` (`{tamper.get('severity_tier', 'none')}`)",
        f"- **Audit Digest:** `{str(audit.get('audit_digest', ''))[:16]}`",
    ]
    dims = rubric.get("dimensions", {})
    if dims:
        lines.extend(["", "### Dimensions"])
        for name, val in sorted(dims.items()):
            lines.append(f"- `{name}`: {val}")
    blockers = gate.get("blockers", [])
    if blockers:
        lines.extend(["", "### Blockers"])
        for item in blockers:
            lines.append(f"- {item}")
    warnings = gate.get("warnings", [])
    if warnings:
        lines.extend(["", "### Warnings"])
        for item in warnings:
            lines.append(f"- {item}")
    return "\n".join(lines) + "\n"
