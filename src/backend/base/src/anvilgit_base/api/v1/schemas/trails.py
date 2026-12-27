"""Pydantic v2 schemas for agent sessions, commit memory graph, agent trails, evals, tamper, edit radius, waivers, and comments."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from anvilgit_base.db.models import DOMAIN_STATUS_ENUMS


class TrailStatus(str, Enum):
    OPEN = "open"
    EVALUATING = "evaluating"
    APPROVED = "approved"
    BLOCKED = "blocked"
    QUEUED = "queued"
    MERGED = "merged"
    CLOSED = "closed"


class GateDecision(str, Enum):
    PENDING = "pending"
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    WAIVED = "waived"


class RadiusTier(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class WaiverStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class FindingSeverity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class FindingStatus(str, Enum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"
    FALSE_POSITIVE = "false_positive"


assert tuple(x.value for x in TrailStatus) == DOMAIN_STATUS_ENUMS["trail_status"]
assert tuple(x.value for x in GateDecision) == DOMAIN_STATUS_ENUMS["gate_decision"]
assert tuple(x.value for x in RadiusTier) == DOMAIN_STATUS_ENUMS["radius_tier"]
assert tuple(x.value for x in WaiverStatus) == DOMAIN_STATUS_ENUMS["waiver_status"]
assert tuple(x.value for x in FindingSeverity) == DOMAIN_STATUS_ENUMS["finding_severity"]
assert tuple(x.value for x in FindingStatus) == DOMAIN_STATUS_ENUMS["finding_status"]

TRAIL_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "open": frozenset({"evaluating", "approved", "blocked", "closed"}),
    "evaluating": frozenset({"approved", "blocked", "open", "closed"}),
    "blocked": frozenset({"open", "evaluating", "approved", "closed"}),
    "approved": frozenset({"queued", "merged", "evaluating", "closed"}),
    "queued": frozenset({"merged", "blocked", "approved", "closed"}),
    "merged": frozenset(),
    "closed": frozenset({"open"}),
}

WAIVER_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"approved", "rejected", "expired"}),
    "approved": frozenset({"expired"}),
    "rejected": frozenset(),
    "expired": frozenset(),
}

FINDING_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "open": frozenset({"acknowledged", "resolved", "false_positive"}),
    "acknowledged": frozenset({"resolved", "false_positive", "open"}),
    "resolved": frozenset({"open"}),
    "false_positive": frozenset({"open"}),
}

SEVERITY_WEIGHTS: dict[str, int] = {"low": 1, "medium": 3, "high": 7, "critical": 15}


def can_transition_trail(current: str, target: str) -> bool:
    """Return True when AgentTrail FSM allows moving from current to target status."""
    if current == target:
        return True
    return target in TRAIL_ALLOWED_TRANSITIONS.get(current, frozenset())


def compute_weighted_eval_score(ast_q: float, test_q: float, scope_q: float, sec_q: float) -> float:
    """Compute bounded composite trail quality score using AnvilGit weights."""
    raw = (ast_q * 0.25) + (test_q * 0.30) + (scope_q * 0.20) + (sec_q * 0.25)
    return round(min(max(raw, 0.0), 100.0), 2)


def classify_radius_tier(radius_score: int, collateral_ratio: float) -> RadiusTier:
    """Derive qualitative blast-radius tier from numeric score and collateral ratio."""
    if radius_score >= 80 or collateral_ratio >= 0.70:
        return RadiusTier.CRITICAL
    if radius_score >= 55 or collateral_ratio >= 0.45:
        return RadiusTier.HIGH
    if radius_score >= 25 or collateral_ratio >= 0.20:
        return RadiusTier.MEDIUM
    return RadiusTier.LOW


def summarize_severity_counts(severities: list[str]) -> dict[str, Any]:
    """Compute counts and weighted risk index over finding severities."""
    counts = {"low": 0, "medium": 0, "high": 0, "critical": 0}
    risk_index = 0
    for sev in severities:
        key = sev.lower()
        if key in counts:
            counts[key] += 1
            risk_index += SEVERITY_WEIGHTS[key]
    return {"counts": counts, "total": sum(counts.values()), "risk_index": risk_index}


class TrailPageMeta(BaseModel):
    model_config = ConfigDict(extra="ignore")
    total: int = 0
    limit: int = 50
    offset: int = 0
    has_more: bool = False


class AgentSessionCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    agent_name: str | None = Field(default=None, max_length=96)
    agent_kind: str = Field(default="claude_code", max_length=48)
    model_name: str = Field(default="", max_length=96)
    prompt_summary: str = Field(default="", max_length=8000)
    status: str = Field(default="active", max_length=24)
    token_count: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    tool_calls_count: int = Field(default=0, ge=0)
    trace_ref: str = Field(default="", max_length=180)
    metadata_json: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_session_metrics(self) -> AgentSessionCreate:
        fields = self.model_fields_set
        if "token_count" in fields and "cost_usd" in fields:
            if self.token_count == 0 and self.cost_usd > 100.0:
                raise ValueError("cost_usd exceeds sanity bound when token_count is 0")
        return self


class AgentSessionUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: str | None = Field(default=None, max_length=24)
    token_count: int | None = Field(default=None, ge=0)
    cost_usd: float | None = Field(default=None, ge=0.0)
    tool_calls_count: int | None = Field(default=None, ge=0)
    trace_ref: str | None = Field(default=None, max_length=180)
    prompt_summary: str | None = Field(default=None, max_length=8000)
    metadata_json: dict[str, Any] | None = None
    ended_at: datetime | None = None


class AgentSessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    org_id: str
    repo_id: str
    agent_name: str
    agent_kind: str
    model_name: str
    prompt_summary: str
    status: str
    token_count: int
    cost_usd: float
    tool_calls_count: int
    trace_ref: str
    metadata_json: dict[str, Any]
    started_at: datetime
    ended_at: datetime | None = None


class AgentSessionListResponse(TrailPageMeta):
    items: list[AgentSessionResponse] = Field(default_factory=list)


class SessionFinishRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    final_status: Literal["completed", "failed", "cancelled"] = "completed"
    token_count_delta: int = Field(default=0, ge=0)
    cost_usd_delta: float = Field(default=0.0, ge=0.0)


class SessionCostBreakdown(BaseModel):
    model_config = ConfigDict(extra="ignore")
    session_id: str
    token_count: int
    cost_usd: float
    tool_calls_count: int
    cost_per_1k_tokens: float = 0.0
    cost_per_tool_call: float = 0.0


class SessionBatchCloseRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    session_ids: list[str] = Field(default_factory=list)
    final_status: Literal["completed", "cancelled"] = "completed"


class MemoryEdgeCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    session_id: str | None = Field(default=None, max_length=36)
    source_type: str | None = Field(default=None, max_length=40)
    source_id: str | None = Field(default=None, max_length=120)
    relation: str | None = Field(default=None, max_length=48)
    target_type: str | None = Field(default=None, max_length=40)
    target_id: str | None = Field(default=None, max_length=120)
    weight: float = Field(default=1.0, ge=0.0, le=100.0)
    evidence_json: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_edge_endpoints(self) -> MemoryEdgeCreate:
        fields = self.model_fields_set
        if {"source_type", "source_id", "target_type", "target_id"}.issubset(fields):
            if self.source_type == self.target_type and self.source_id == self.target_id:
                raise ValueError("MemoryEdge cannot be a self-loop on the same node")
        return self


class MemoryEdgeUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    relation: str | None = Field(default=None, max_length=48)
    weight: float | None = Field(default=None, ge=0.0, le=100.0)
    evidence_json: dict[str, Any] | None = None


class MemoryEdgeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    session_id: str | None = None
    source_type: str
    source_id: str
    relation: str
    target_type: str
    target_id: str
    weight: float
    evidence_json: dict[str, Any]
    created_at: datetime


class MemoryEdgeListResponse(TrailPageMeta):
    items: list[MemoryEdgeResponse] = Field(default_factory=list)


class MemoryGraphQuery(BaseModel):
    model_config = ConfigDict(extra="ignore")
    node_type: str
    node_id: str
    max_depth: int = Field(default=2, ge=1, le=5)
    min_weight: float = Field(default=0.0, ge=0.0)


class MemoryGraphNode(BaseModel):
    model_config = ConfigDict(extra="ignore")
    node_key: str
    node_type: str
    node_id: str
    depth: int = 0


class MemoryGraphSubgraphResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    root_key: str
    nodes: list[MemoryGraphNode] = Field(default_factory=list)
    edges: list[MemoryEdgeResponse] = Field(default_factory=list)


class AgentTrailCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    session_id: str | None = Field(default=None, max_length=36)
    trail_code: str | None = Field(default=None, max_length=24)
    title: str | None = Field(default=None, max_length=240)
    description: str = Field(default="", max_length=8000)
    source_branch: str | None = Field(default=None, max_length=180)
    target_branch: str = Field(default="main", max_length=180)
    head_sha: str | None = Field(default=None, max_length=64)
    base_sha: str = Field(default="", max_length=64)
    change_id: str | None = Field(default=None, max_length=32)
    status: TrailStatus = TrailStatus.OPEN
    gate_decision: GateDecision = GateDecision.PENDING
    eval_score: float = Field(default=0.0, ge=0.0, le=100.0)
    slop_score: float = Field(default=0.0, ge=0.0, le=100.0)
    tamper_count: int = Field(default=0, ge=0)
    radius_tier: RadiusTier = RadiusTier.LOW
    declared_globs_json: list[str] = Field(default_factory=list)
    diff_text: str = Field(default="", max_length=500000)
    created_by: str | None = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def _validate_trail_create(self) -> AgentTrailCreate:
        fields = self.model_fields_set
        if "source_branch" in fields and "target_branch" in fields:
            if self.source_branch and self.source_branch == self.target_branch:
                raise ValueError("source_branch and target_branch must differ")
        if "status" in fields and "gate_decision" in fields:
            if self.status == TrailStatus.MERGED and self.gate_decision == GateDecision.FAIL:
                raise ValueError("Merged trail cannot have gate_decision='fail'")
        return self


class AgentTrailUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str | None = Field(default=None, max_length=240)
    description: str | None = Field(default=None, max_length=8000)
    target_branch: str | None = Field(default=None, max_length=180)
    head_sha: str | None = Field(default=None, max_length=64)
    status: TrailStatus | None = None
    gate_decision: GateDecision | None = None
    eval_score: float | None = Field(default=None, ge=0.0, le=100.0)
    slop_score: float | None = Field(default=None, ge=0.0, le=100.0)
    tamper_count: int | None = Field(default=None, ge=0)
    radius_tier: RadiusTier | None = None
    declared_globs_json: list[str] | None = None
    diff_text: str | None = Field(default=None, max_length=500000)


class AgentTrailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    session_id: str | None = None
    trail_code: str
    title: str
    description: str
    source_branch: str
    target_branch: str
    head_sha: str
    base_sha: str
    change_id: str | None = None
    status: str
    gate_decision: str
    eval_score: float
    slop_score: float
    tamper_count: int
    radius_tier: str
    declared_globs_json: list[str]
    diff_text: str
    created_by: str | None = None
    created_at: datetime
    updated_at: datetime


class AgentTrailListResponse(TrailPageMeta):
    items: list[AgentTrailResponse] = Field(default_factory=list)


class TrailTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    target_status: TrailStatus
    reason: str = Field(default="", max_length=400)


class TrailDiffSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    diff_text: str
    head_sha: str | None = None
    run_eval: bool = True


class TrailGateSnapshot(BaseModel):
    model_config = ConfigDict(extra="ignore")
    trail_id: str
    trail_code: str
    gate_decision: str
    eval_score: float
    tamper_count: int
    radius_tier: str
    blocking_reasons: list[str] = Field(default_factory=list)


class TrailBatchStatusRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    trail_ids: list[str] = Field(default_factory=list)
    target_status: TrailStatus


class TrailEvalRunCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    trail_id: str | None = Field(default=None, max_length=36)
    evaluator_version: str = Field(default="v1.0.0", max_length=32)
    overall_score: float = Field(default=0.0, ge=0.0, le=100.0)
    ast_quality_score: float = Field(default=0.0, ge=0.0, le=100.0)
    test_integrity_score: float = Field(default=0.0, ge=0.0, le=100.0)
    scope_discipline_score: float = Field(default=0.0, ge=0.0, le=100.0)
    security_score: float = Field(default=100.0, ge=0.0, le=100.0)
    verdict: GateDecision = GateDecision.PENDING
    rubric_json: dict[str, Any] = Field(default_factory=dict)
    duration_ms: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _validate_eval_scores(self) -> TrailEvalRunCreate:
        fields = self.model_fields_set
        if "verdict" in fields and "overall_score" in fields:
            if self.verdict == GateDecision.PASS and self.overall_score < 50.0:
                raise ValueError("Passing verdict requires overall_score >= 50.0")
        return self


class TrailEvalRunUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    verdict: GateDecision | None = None
    overall_score: float | None = Field(default=None, ge=0.0, le=100.0)
    rubric_json: dict[str, Any] | None = None


class TrailEvalRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    trail_id: str
    evaluator_version: str
    overall_score: float
    ast_quality_score: float
    test_integrity_score: float
    scope_discipline_score: float
    security_score: float
    verdict: str
    rubric_json: dict[str, Any]
    duration_ms: int
    executed_at: datetime


class TrailEvalRunListResponse(TrailPageMeta):
    items: list[TrailEvalRunResponse] = Field(default_factory=list)


class EvalComparisonResult(BaseModel):
    model_config = ConfigDict(extra="ignore")
    baseline_id: str
    candidate_id: str
    delta_overall: float
    delta_test_integrity: float
    delta_security: float
    regressed: bool = False


class TamperFindingCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    trail_id: str | None = Field(default=None, max_length=36)
    eval_run_id: str | None = Field(default=None, max_length=36)
    rule_id: str | None = Field(default=None, max_length=64)
    severity: FindingSeverity = FindingSeverity.MEDIUM
    file_path: str | None = Field(default=None, max_length=512)
    hunk_header: str = Field(default="", max_length=120)
    lineno: int = Field(default=1, ge=1)
    line_kind: Literal["add", "del", "ctx"] = "del"
    snippet: str = Field(default="", max_length=4000)
    rationale: str = Field(default="", max_length=2000)
    status: FindingStatus = FindingStatus.OPEN

    @model_validator(mode="after")
    def _validate_tamper_finding(self) -> TamperFindingCreate:
        fields = self.model_fields_set
        if "file_path" in fields and self.file_path is not None and ".." in self.file_path.split("/"):
            raise ValueError("file_path must not contain parent traversal segments")
        return self


class TamperFindingUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    severity: FindingSeverity | None = None
    rationale: str | None = Field(default=None, max_length=2000)
    status: FindingStatus | None = None


class TamperFindingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    trail_id: str
    eval_run_id: str | None = None
    rule_id: str
    severity: str
    file_path: str
    hunk_header: str
    lineno: int
    line_kind: str
    snippet: str
    rationale: str
    status: str
    created_at: datetime


class TamperFindingListResponse(TrailPageMeta):
    items: list[TamperFindingResponse] = Field(default_factory=list)


class TamperBulkStatusRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    finding_ids: list[str] = Field(default_factory=list)
    status: FindingStatus


class EditRadiusReportCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    trail_id: str | None = Field(default=None, max_length=36)
    declared_globs_json: list[str] = Field(default_factory=list)
    in_scope_files_json: list[str] = Field(default_factory=list)
    collateral_files_json: list[str] = Field(default_factory=list)
    high_risk_files_json: list[str] = Field(default_factory=list)
    collateral_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    radius_score: int = Field(default=0, ge=0, le=100)
    risk_tier: RadiusTier = RadiusTier.LOW
    total_additions: int = Field(default=0, ge=0)
    total_deletions: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _validate_radius_report(self) -> EditRadiusReportCreate:
        fields = self.model_fields_set
        if "collateral_ratio" in fields and "risk_tier" in fields:
            if self.collateral_ratio >= 0.90 and self.risk_tier == RadiusTier.LOW:
                raise ValueError("collateral_ratio >= 0.90 contradicts risk_tier='low'")
        return self


class EditRadiusReportUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    declared_globs_json: list[str] | None = None
    collateral_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    radius_score: int | None = Field(default=None, ge=0, le=100)
    risk_tier: RadiusTier | None = None


class EditRadiusReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    trail_id: str
    declared_globs_json: list[str]
    in_scope_files_json: list[str]
    collateral_files_json: list[str]
    high_risk_files_json: list[str]
    collateral_ratio: float
    radius_score: int
    risk_tier: str
    total_additions: int
    total_deletions: int
    created_at: datetime


class EditRadiusReportListResponse(TrailPageMeta):
    items: list[EditRadiusReportResponse] = Field(default_factory=list)


class RadiusSimulationRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    declared_globs: list[str] = Field(default_factory=list)
    touched_files: list[str] = Field(default_factory=list)


class ReviewWaiverCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    trail_id: str | None = Field(default=None, max_length=36)
    requested_by: str | None = Field(default=None, max_length=36)
    approved_by: str | None = Field(default=None, max_length=36)
    waiver_type: str = Field(default="edit_radius", max_length=48)
    justification: str | None = Field(default=None, max_length=4000)
    status: WaiverStatus = WaiverStatus.PENDING
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_waiver_create(self) -> ReviewWaiverCreate:
        fields = self.model_fields_set
        if "status" in fields and "approved_by" in fields:
            if self.status == WaiverStatus.PENDING and self.approved_by is not None:
                raise ValueError("pending waiver cannot already specify approved_by")
        return self


class ReviewWaiverUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    waiver_type: str | None = Field(default=None, max_length=48)
    justification: str | None = Field(default=None, max_length=4000)
    status: WaiverStatus | None = None
    approved_by: str | None = Field(default=None, max_length=36)
    expires_at: datetime | None = None


class ReviewWaiverResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    trail_id: str
    requested_by: str | None = None
    approved_by: str | None = None
    waiver_type: str
    justification: str
    status: str
    expires_at: datetime | None = None
    created_at: datetime
    decided_at: datetime | None = None


class ReviewWaiverListResponse(TrailPageMeta):
    items: list[ReviewWaiverResponse] = Field(default_factory=list)


class WaiverDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    decision: Literal["approved", "rejected"]
    approver_id: str | None = None
    note: str = Field(default="", max_length=1000)


class TrailCommentCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    trail_id: str | None = Field(default=None, max_length=36)
    author_id: str | None = Field(default=None, max_length=36)
    author_label: str = Field(default="reviewer", max_length=96)
    file_path: str | None = Field(default=None, max_length=512)
    lineno: int | None = Field(default=None, ge=1)
    body: str | None = Field(default=None, max_length=8000)
    is_resolved: bool = False

    @model_validator(mode="after")
    def _validate_comment_anchor(self) -> TrailCommentCreate:
        fields = self.model_fields_set
        if "lineno" in fields and "file_path" in fields:
            if self.lineno is not None and not self.file_path:
                raise ValueError("lineno anchor requires file_path")
        return self


class TrailCommentUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    body: str | None = Field(default=None, max_length=8000)
    is_resolved: bool | None = None
    file_path: str | None = Field(default=None, max_length=512)
    lineno: int | None = Field(default=None, ge=1)


class TrailCommentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    trail_id: str
    author_id: str | None = None
    author_label: str
    file_path: str | None = None
    lineno: int | None = None
    body: str
    is_resolved: bool
    created_at: datetime


class TrailCommentListResponse(TrailPageMeta):
    items: list[TrailCommentResponse] = Field(default_factory=list)


class CommentBulkResolveRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    comment_ids: list[str] = Field(default_factory=list)
    resolved: bool = True


class CommentThreadGroup(BaseModel):
    model_config = ConfigDict(extra="ignore")
    file_path: str
    total_comments: int = 0
    unresolved_count: int = 0
    comments: list[TrailCommentResponse] = Field(default_factory=list)


__all__ = [
    "AgentSessionCreate",
    "AgentSessionListResponse",
    "AgentSessionResponse",
    "AgentSessionUpdate",
    "AgentTrailCreate",
    "AgentTrailListResponse",
    "AgentTrailResponse",
    "AgentTrailUpdate",
    "CommentBulkResolveRequest",
    "CommentThreadGroup",
    "EditRadiusReportCreate",
    "EditRadiusReportListResponse",
    "EditRadiusReportResponse",
    "EditRadiusReportUpdate",
    "EvalComparisonResult",
    "FINDING_ALLOWED_TRANSITIONS",
    "FindingSeverity",
    "FindingStatus",
    "GateDecision",
    "MemoryEdgeCreate",
    "MemoryEdgeListResponse",
    "MemoryEdgeResponse",
    "MemoryEdgeUpdate",
    "MemoryGraphNode",
    "MemoryGraphQuery",
    "MemoryGraphSubgraphResponse",
    "RadiusSimulationRequest",
    "RadiusTier",
    "ReviewWaiverCreate",
    "ReviewWaiverListResponse",
    "ReviewWaiverResponse",
    "ReviewWaiverUpdate",
    "SEVERITY_WEIGHTS",
    "SessionBatchCloseRequest",
    "SessionCostBreakdown",
    "SessionFinishRequest",
    "TRAIL_ALLOWED_TRANSITIONS",
    "TamperBulkStatusRequest",
    "TamperFindingCreate",
    "TamperFindingListResponse",
    "TamperFindingResponse",
    "TamperFindingUpdate",
    "TrailBatchStatusRequest",
    "TrailCommentCreate",
    "TrailCommentListResponse",
    "TrailCommentResponse",
    "TrailCommentUpdate",
    "TrailDiffSubmitRequest",
    "TrailEvalRunCreate",
    "TrailEvalRunListResponse",
    "TrailEvalRunResponse",
    "TrailEvalRunUpdate",
    "TrailGateSnapshot",
    "TrailPageMeta",
    "TrailStatus",
    "TrailTransitionRequest",
    "WAIVER_ALLOWED_TRANSITIONS",
    "WaiverDecisionRequest",
    "WaiverStatus",
    "can_transition_trail",
    "classify_radius_tier",
    "compute_weighted_eval_score",
    "summarize_severity_counts",
]
