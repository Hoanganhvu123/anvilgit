"""Typed synchronous SDK resource for AnvilGit /api/v1/agent-trails endpoints."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from ..exceptions import AnvilGitTamperBlockedError
from ..pagination import Page
from .base import (
    BaseSyncResource,
    BulkOperationReport,
    ExportArtifact,
    FilterBuilder,
    ValidationReport,
    coerce_float,
    coerce_int,
    compact_dict,
)

TrailState = Literal["draft", "open", "evaluating", "blocked", "waived", "approved", "queued", "merged", "closed"]
GateOutcome = Literal["pending", "pass", "block", "waived"]

_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"open", "evaluating", "closed"}),
    "open": frozenset({"evaluating", "blocked", "waived", "approved", "closed"}),
    "evaluating": frozenset({"blocked", "waived", "approved", "open"}),
    "blocked": frozenset({"evaluating", "waived", "closed", "open"}),
    "waived": frozenset({"approved", "queued", "closed"}),
    "approved": frozenset({"queued", "merged", "closed"}),
    "queued": frozenset({"merged", "blocked", "open"}),
    "merged": frozenset(),
    "closed": frozenset({"open"}),
}


@dataclass(slots=True)
class AgentTrailDetail:
    """Typed model representing a deterministic Agent Trail."""

    id: str
    trail_code: str = ""
    repo_id: str = ""
    title: str = ""
    status: str = "draft"
    gate_decision: str = "pending"
    rubric_score: float = 0.0
    tamper_count: int = 0
    radius_tier: str = "low"
    change_id: str = ""
    branch_name: str = ""
    base_branch: str = "main"
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_merge_eligible(self) -> bool:
        return self.tamper_count == 0 and self.gate_decision in {"pass", "waived"} and self.rubric_score >= 70.0

    @property
    def allowed_next_states(self) -> tuple[str, ...]:
        return tuple(sorted(_ALLOWED_TRANSITIONS.get(self.status, frozenset())))

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> AgentTrailDetail:
        return cls(
            id=str(data.get("id") or ""),
            trail_code=str(data.get("trail_code") or data.get("code") or ""),
            repo_id=str(data.get("repo_id") or ""),
            title=str(data.get("title") or ""),
            status=str(data.get("status") or "draft"),
            gate_decision=str(data.get("gate_decision") or "pending"),
            rubric_score=coerce_float(data.get("rubric_score"), 0.0),
            tamper_count=coerce_int(data.get("tamper_count"), 0),
            radius_tier=str(data.get("radius_tier") or data.get("edit_radius_tier") or "low"),
            change_id=str(data.get("change_id") or ""),
            branch_name=str(data.get("branch_name") or ""),
            base_branch=str(data.get("base_branch") or "main"),
            raw=dict(data),
        )


@dataclass(slots=True)
class TrailEvaluationVerdict:
    """Result returned by /evaluate or /evaluate-dry-run."""

    trail_id: str
    rubric_score: float = 0.0
    gate_decision: str = "pending"
    tamper_count: int = 0
    radius_tier: str = "low"
    blockers: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return self.gate_decision in {"pass", "waived"} and not self.blockers

    @classmethod
    def from_payload(cls, trail_id: str, data: Mapping[str, Any]) -> TrailEvaluationVerdict:
        blockers = [str(b) for b in (data.get("blockers") or data.get("reasons") or [])]
        recs = [str(r) for r in (data.get("recommendations") or [])]
        return cls(
            trail_id=trail_id,
            rubric_score=coerce_float(data.get("rubric_score", data.get("score")), 0.0),
            gate_decision=str(data.get("gate_decision") or data.get("decision") or "pending"),
            tamper_count=coerce_int(data.get("tamper_count"), 0),
            radius_tier=str(data.get("radius_tier") or data.get("edit_radius_tier") or "low"),
            blockers=blockers,
            recommendations=recs,
            raw=dict(data),
        )


def can_transition_trail(current_status: str, target_status: str) -> bool:
    """Validate Agent Trail FSM transition rules locally."""
    return target_status in _ALLOWED_TRANSITIONS.get(current_status, frozenset())


def compute_trail_readiness_score(trails: Sequence[AgentTrailDetail]) -> dict[str, Any]:
    """Compute portfolio-level gate readiness and tamper blocking distribution."""
    by_status: Counter[str] = Counter()
    by_gate: Counter[str] = Counter()
    scores: list[float] = []
    blocked_for_tamper = 0
    eligible = 0
    for trail in trails:
        by_status[trail.status] += 1
        by_gate[trail.gate_decision] += 1
        scores.append(trail.rubric_score)
        if trail.tamper_count > 0:
            blocked_for_tamper += 1
        if trail.is_merge_eligible:
            eligible += 1
    avg_score = round(sum(scores) / len(scores), 2) if scores else 0.0
    return {
        "total": len(trails),
        "avg_rubric_score": avg_score,
        "merge_eligible": eligible,
        "tamper_blocked": blocked_for_tamper,
        "by_status": dict(by_status),
        "by_gate_decision": dict(by_gate),
    }


class TrailsResource(BaseSyncResource[AgentTrailDetail]):
    """Typed client for Agent Trail CRUD, deterministic evaluation, diff inspection, and FSM."""

    resource_path = "/api/v1/agent-trails"
    resource_name = "agent_trail"
    model_factory = staticmethod(AgentTrailDetail.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        status: str | None = None,
        gate_decision: str | None = None,
        radius_tier: str | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List Agent Trails filtered by repo, FSM state, gate decision, or edit radius."""
        params = (
            FilterBuilder()
            .eq("repo_id", repo_id)
            .eq("status", status)
            .eq("gate_decision", gate_decision)
            .eq("radius_tier", radius_tier)
            .search(query)
            .build()
        )
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def get(self, trail_id: str) -> dict[str, Any]:
        """Fetch raw Agent Trail payload by UUID."""
        return self._expect_dict(self._get_item(trail_id))

    def get_typed(self, trail_id: str) -> AgentTrailDetail:
        """Fetch Agent Trail decoded as AgentTrailDetail."""
        return AgentTrailDetail.from_payload(self.get(trail_id))

    def get_by_code(self, trail_code: str) -> AgentTrailDetail:
        """Resolve an Agent Trail via its human-readable code (e.g., TRL-1001)."""
        return AgentTrailDetail.from_payload(self._expect_dict(self._get(f"by-code/{trail_code.strip()}")))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Create a new Agent Trail."""
        return self._expect_dict(self._post("", body=dict(payload or {})))

    def update(self, trail_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable Agent Trail metadata."""
        return self._expect_dict(self._patch_item(trail_id, "", body=dict(changes)))

    def delete(self, trail_id: str) -> dict[str, Any]:
        """Delete an unmerged Agent Trail (merged trails return 409)."""
        return self._expect_dict(self._delete_item(trail_id))

    def stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Fetch Agent Trail aggregate metrics."""
        return self._expect_dict(self._get("stats", params=compact_dict({"repo_id": repo_id})))

    def summary(self) -> dict[str, Any]:
        """Fetch Agent Trail summary KPIs."""
        return self._expect_dict(self._get("summary"))

    def enums(self) -> dict[str, Any]:
        """Fetch canonical Agent Trail status/gate/radius enums."""
        return self._expect_dict(self._get("enums"))

    def validate(self, payload: Mapping[str, Any]) -> ValidationReport:
        """Validate proposed trail metadata against server rules."""
        return ValidationReport.from_payload("agent_trail", self._post("validate", body=dict(payload)))

    def evaluate_dry_run(self, payload: Mapping[str, Any]) -> TrailEvaluationVerdict:
        """Simulate deterministic trail evaluation without persisting changes."""
        data = self._expect_dict(self._post("evaluate-dry-run", body=dict(payload)))
        return TrailEvaluationVerdict.from_payload(str(payload.get("trail_id") or "dry-run"), data)

    def evaluate(
        self,
        trail_id: str,
        *,
        before_source: str | None = None,
        after_source: str | None = None,
        raise_on_tamper: bool = False,
    ) -> TrailEvaluationVerdict:
        """Run deterministic evaluation on a persisted trail."""
        body = compact_dict({"before_source": before_source, "after_source": after_source})
        verdict = TrailEvaluationVerdict.from_payload(
            trail_id,
            self._expect_dict(self._post_item(trail_id, "evaluate", body=body)),
        )
        if raise_on_tamper and verdict.tamper_count > 0:
            raise AnvilGitTamperBlockedError(
                f"Trail {trail_id} blocked by {verdict.tamper_count} assertion tamper findings",
                status_code=422,
                code="TAMPER_BLOCKED",
                details=verdict.raw,
            )
        return verdict

    def diff_inspect(self, trail_id: str) -> dict[str, Any]:
        """Inspect diff statistics, tamper signals, and edit radius for a trail."""
        return self._expect_dict(self._get_item(trail_id, "diff-inspect"))

    def history_summary(self, trail_id: str) -> dict[str, Any]:
        """Fetch chronological audit/eval summary for a trail."""
        return self._expect_dict(self._get_item(trail_id, "history-summary"))

    def transition(
        self,
        trail_id: str,
        target_status: TrailState,
        *,
        reason: str = "",
        validate_locally: bool = False,
        current_status: str | None = None,
    ) -> dict[str, Any]:
        """Advance an Agent Trail through the strict FSM."""
        if validate_locally and current_status and not can_transition_trail(current_status, target_status):
            raise ValueError(f"Illegal trail transition: {current_status!r} -> {target_status!r}")
        body = compact_dict({"target_status": target_status, "status": target_status, "reason": reason or None})
        return self._expect_dict(self._post_item(trail_id, "transition", body=body))

    def clone(self, trail_id: str, *, title_suffix: str = " (Copy)") -> dict[str, Any]:
        """Clone an existing Agent Trail into a new draft."""
        return self._expect_dict(self._post_item(trail_id, "clone", body={"title_suffix": title_suffix}))

    def bulk_status(self, trail_ids: Sequence[str], target_status: TrailState) -> BulkOperationReport:
        """Apply a bulk status transition to selected trail IDs."""
        payload = {"trail_ids": list(trail_ids), "status": target_status}
        return self._bulk_post("bulk-status", "trail_bulk_status", payload, requested_count=len(trail_ids))

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        """Export trails via /api/v1/agent-trails/export."""
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        """Download OWASP-safe CSV trail export."""
        return self._export_artifact("export/csv", fmt="csv")

    def export_json(self) -> ExportArtifact:
        """Download JSON trail export."""
        return self._export_artifact("export/json", fmt="json")

    def portfolio_readiness(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Aggregate merge eligibility and tamper blockers across all trails."""
        trails = [
            AgentTrailDetail.from_payload(row)
            for row in self._iter_raw_all(page_size=100, params=compact_dict({"repo_id": repo_id}))
        ]
        return compute_trail_readiness_score(trails)

    def evaluate_and_promote(
        self,
        trail_id: str,
        *,
        min_score: float = 70.0,
    ) -> dict[str, Any]:
        """Evaluate a trail and transition it to approved when passing gates cleanly."""
        verdict = self.evaluate(trail_id)
        if verdict.tamper_count > 0 or verdict.rubric_score < min_score or not verdict.passed:
            return {"promoted": False, "verdict": verdict.raw}
        updated = self.transition(trail_id, "approved", reason=f"Auto-promoted at score {verdict.rubric_score:.1f}")
        return {"promoted": True, "verdict": verdict.raw, "trail": updated}


def compute_weighted_rubric_score(
    *,
    tests_pass_score: float = 100.0,
    tamper_penalty: float = 0.0,
    slop_penalty: float = 0.0,
    radius_penalty: float = 0.0,
    docs_score: float = 80.0,
) -> float:
    base = (tests_pass_score * 0.65) + (docs_score * 0.35)
    adjusted = base - max(0.0, tamper_penalty) - max(0.0, slop_penalty) - max(0.0, radius_penalty)
    return round(max(0.0, min(100.0, adjusted)), 2)


def classify_radius_tier_from_metrics(
    *,
    files_changed: int,
    dirs_touched: int,
    lines_changed: int,
) -> str:
    score = (files_changed * 3) + (dirs_touched * 5) + (lines_changed // 25)
    if score >= 60 or files_changed >= 20 or lines_changed >= 1000:
        return "critical"
    if score >= 30 or files_changed >= 10 or lines_changed >= 400:
        return "high"
    if score > 12 or files_changed >= 4 or lines_changed >= 120:
        return "medium"
    return "low"


def decide_gate_verdict(
    *,
    rubric_score: float,
    tamper_count: int,
    radius_tier: str,
    waiver_approved: bool = False,
    min_score: float = 70.0,
) -> dict[str, Any]:
    blockers: list[str] = []
    if tamper_count > 0:
        blockers.append(f"assertion_tamper_detected:{tamper_count}")
    if rubric_score < min_score:
        blockers.append(f"rubric_below_threshold:{rubric_score:.1f}<{min_score:.1f}")
    if radius_tier == "critical":
        blockers.append("edit_radius_critical")
    if not blockers:
        decision = "pass"
    elif waiver_approved and tamper_count == 0:
        decision = "waived"
    else:
        decision = "block"
    return {
        "gate_decision": decision,
        "rubric_score": round(rubric_score, 2),
        "tamper_count": tamper_count,
        "radius_tier": radius_tier,
        "blockers": blockers,
        "waiver_applied": decision == "waived",
    }


def filter_trails_needing_attention(trails: Sequence[AgentTrailDetail]) -> dict[str, list[str]]:
    tamper_blocked: list[str] = []
    low_score: list[str] = []
    high_radius: list[str] = []
    pending_eval: list[str] = []
    for trail in trails:
        if trail.status in {"merged", "closed"}:
            continue
        if trail.tamper_count > 0:
            tamper_blocked.append(trail.id)
        if trail.gate_decision == "pending":
            pending_eval.append(trail.id)
        elif trail.rubric_score < 70.0:
            low_score.append(trail.id)
        if trail.radius_tier in {"high", "critical"}:
            high_radius.append(trail.id)
    return {
        "tamper_blocked": tamper_blocked,
        "pending_eval": pending_eval,
        "low_score": low_score,
        "high_radius": high_radius,
    }


def rank_trails_for_merge_queue(trails: Sequence[AgentTrailDetail]) -> list[AgentTrailDetail]:
    radius_rank = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    eligible = [t for t in trails if t.is_merge_eligible]
    eligible.sort(
        key=lambda t: (
            -t.rubric_score,
            radius_rank.get(t.radius_tier, 4),
            t.trail_code or t.id,
        )
    )
    return eligible


def summarize_radius_distribution(trails: Sequence[AgentTrailDetail]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for trail in trails:
        counts[trail.radius_tier or "unknown"] += 1
    return dict(counts)


def build_transition_audit_note(
    trail: AgentTrailDetail,
    target_status: TrailState,
    *,
    operator: str = "sdk-agent",
    rationale: str = "",
) -> dict[str, Any]:
    allowed = can_transition_trail(trail.status, target_status)
    return {
        "trail_id": trail.id,
        "trail_code": trail.trail_code,
        "from_status": trail.status,
        "to_status": target_status,
        "allowed": allowed,
        "operator": operator,
        "rationale": rationale or f"Transition {trail.status} -> {target_status}",
    }


def compute_score_histogram(trails: Sequence[AgentTrailDetail], *, bin_size: int = 10) -> dict[str, int]:
    step = max(5, min(50, int(bin_size)))
    bins: dict[str, int] = {}
    for start in range(0, 100, step):
        end = min(100, start + step)
        bins[f"{start}-{end}"] = 0
    for trail in trails:
        clamped = max(0.0, min(99.99, trail.rubric_score))
        bucket_idx = int(clamped // step) * step
        key = f"{bucket_idx}-{min(100, bucket_idx + step)}"
        bins[key] = bins.get(key, 0) + 1
    return bins


def validate_trail_create_payload(payload: Mapping[str, Any]) -> list[str]:
    issues: list[str] = []
    title = str(payload.get("title") or "").strip()
    if "title" in payload and len(title) < 3:
        issues.append("title must be at least 3 characters when provided")
    if "rubric_score" in payload:
        score = coerce_float(payload["rubric_score"], -1.0)
        if score < 0.0 or score > 100.0:
            issues.append("rubric_score must be between 0 and 100")
    if "status" in payload and str(payload["status"]) not in _ALLOWED_TRANSITIONS:
        issues.append(f"Unsupported trail status: {payload['status']!r}")
    if "tamper_count" in payload and coerce_int(payload["tamper_count"], -1) < 0:
        issues.append("tamper_count cannot be negative")
    return issues


def diff_trail_snapshots(before: AgentTrailDetail, after: AgentTrailDetail) -> dict[str, Any]:
    changes: dict[str, dict[str, Any]] = {}
    for field_name in ("status", "gate_decision", "rubric_score", "tamper_count", "radius_tier", "branch_name"):
        old_val = getattr(before, field_name)
        new_val = getattr(after, field_name)
        if old_val != new_val:
            changes[field_name] = {"before": old_val, "after": new_val}
    return {
        "trail_id": after.id,
        "changed_fields": sorted(changes.keys()),
        "changes": changes,
        "score_delta": round(after.rubric_score - before.rubric_score, 2),
        "tamper_delta": after.tamper_count - before.tamper_count,
    }


def evaluate_rubric_breakdown(
    *,
    correctness: float,
    test_integrity: float,
    scope_discipline: float,
    security_hygiene: float,
    maintainability: float,
) -> dict[str, Any]:
    weights = {
        "correctness": 0.30,
        "test_integrity": 0.25,
        "scope_discipline": 0.15,
        "security_hygiene": 0.20,
        "maintainability": 0.10,
    }
    raw_dims = {
        "correctness": max(0.0, min(100.0, float(correctness))),
        "test_integrity": max(0.0, min(100.0, float(test_integrity))),
        "scope_discipline": max(0.0, min(100.0, float(scope_discipline))),
        "security_hygiene": max(0.0, min(100.0, float(security_hygiene))),
        "maintainability": max(0.0, min(100.0, float(maintainability))),
    }
    weighted_sum = sum(raw_dims[k] * weights[k] for k in weights)
    weakest = min(raw_dims.items(), key=lambda pair: pair[1])[0]
    return {
        "composite_score": round(weighted_sum, 2),
        "dimensions": raw_dims,
        "weights": weights,
        "weakest_dimension": weakest,
        "passing": weighted_sum >= 70.0 and raw_dims["test_integrity"] >= 60.0 and raw_dims["security_hygiene"] >= 60.0,
    }


def build_trail_summary_line(trail: AgentTrailDetail) -> str:
    gate_badge = trail.gate_decision.upper()
    code = trail.trail_code or trail.id[:8]
    return f"[{code}] {trail.title or '(untitled)'} :: status={trail.status} gate={gate_badge} score={trail.rubric_score:.1f} tamper={trail.tamper_count} radius={trail.radius_tier}"


def group_trails_by_repo(trails: Sequence[AgentTrailDetail]) -> dict[str, list[AgentTrailDetail]]:
    grouped: dict[str, list[AgentTrailDetail]] = {}
    for trail in trails:
        grouped.setdefault(trail.repo_id or "default", []).append(trail)
    return grouped


def compute_gate_pass_rate(trails: Sequence[AgentTrailDetail]) -> dict[str, Any]:
    evaluated = [t for t in trails if t.gate_decision != "pending"]
    if not evaluated:
        return {"evaluated": 0, "passed": 0, "waived": 0, "blocked": 0, "pass_rate": 0.0}
    passed = sum(1 for t in evaluated if t.gate_decision == "pass")
    waived = sum(1 for t in evaluated if t.gate_decision == "waived")
    blocked = sum(1 for t in evaluated if t.gate_decision == "block")
    return {
        "evaluated": len(evaluated),
        "passed": passed,
        "waived": waived,
        "blocked": blocked,
        "pass_rate": round((passed + waived) / len(evaluated), 4),
    }


def detect_stale_evaluating_trails(trails: Sequence[AgentTrailDetail], *, max_pending_allowed: int = 20) -> list[str]:
    stuck = [t.id for t in trails if t.status == "evaluating" and t.gate_decision == "pending"]
    return stuck[:max(1, max_pending_allowed)]


def format_trail_markdown_card(trail: AgentTrailDetail) -> str:
    lines = [
        f"### {trail.trail_code or trail.id} — {trail.title}",
        f"- **Status**: `{trail.status}` | **Gate**: `{trail.gate_decision}`",
        f"- **Rubric**: `{trail.rubric_score:.1f}/100` | **Tamper Findings**: `{trail.tamper_count}` | **Edit Radius**: `{trail.radius_tier}`",
        f"- **Branch**: `{trail.branch_name}` -> `{trail.base_branch}`",
        f"- **Merge Eligible**: `{'yes' if trail.is_merge_eligible else 'no'}`",
    ]
    return "\n".join(lines)
