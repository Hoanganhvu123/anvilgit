"""Pydantic v2 request and response schemas for AnvilGit API v2 hubs and MCP orchestration."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TrailStatusLit = Literal["open", "evaluating", "approved", "blocked", "queued", "merged", "closed"]
GateDecisionLit = Literal["pending", "pass", "warn", "fail", "waived"]
RadiusTierLit = Literal["low", "medium", "high", "critical"]
WaiverStatusLit = Literal["pending", "approved", "rejected", "expired"]
StackStatusLit = Literal["draft", "active", "ci_running", "queued", "merged", "abandoned"]
BatchStatusLit = Literal["queued", "running", "bisecting", "merged", "failed", "partial"]
QueueItemStatusLit = Literal["waiting", "batched", "bisecting", "merged", "ejected", "cancelled"]
BisectStatusLit = Literal["running", "culprit_found", "inconclusive", "aborted"]
PipelineStatusLit = Literal["queued", "running", "passed", "failed", "cancelled", "skipped"]
EcosystemLit = Literal["pypi", "npm", "oci", "cargo", "generic"]
MirrorDirectionLit = Literal["pull", "push", "bidirectional"]
FindingSeverityLit = Literal["low", "medium", "high", "critical"]
ExportFormatLit = Literal["csv", "jsonl", "ndjson", "json", "sarif"]

_SAFE_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/\-]{0,179}$")
_SAFE_NODE_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
_SUPPORTED_DIAG_CHECKS = frozenset({"db", "audit_chain", "ssrf_guard", "engines", "mcp"})


def _normalize_branch_name(value: str) -> str:
    cleaned = (value or "main").strip()
    if not cleaned or ".." in cleaned or "\\" in cleaned:
        raise ValueError("Invalid branch name")
    if not _SAFE_BRANCH_RE.match(cleaned):
        raise ValueError("Branch name contains forbidden characters")
    return cleaned


def _normalize_node_type(value: str) -> str:
    cleaned = (value or "trail").strip().lower()
    if not _SAFE_NODE_TYPE_RE.match(cleaned):
        raise ValueError(f"Invalid graph node type: {value!r}")
    return cleaned


class V2EnvelopeBase(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True, str_strip_whitespace=True)


class PaginationQuery(V2EnvelopeBase):
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)

    def as_slice(self) -> tuple[int, int]:
        return self.offset, self.offset + self.limit


class TrailEvaluateRequest(V2EnvelopeBase):
    trail_id: str | None = None
    repo_id: str | None = None
    diff_text: str = ""
    declared_globs: list[str] = Field(default_factory=list)
    target_branch: str = "main"
    title: str = ""
    description: str = ""
    change_id: str | None = None
    min_score_override: float | None = Field(default=None, ge=0.0, le=100.0)
    active_waivers: list[str] = Field(default_factory=list)
    persist: bool = False

    @field_validator("target_branch")
    @classmethod
    def _check_branch(cls, value: str) -> str:
        return _normalize_branch_name(value)

    @field_validator("declared_globs")
    @classmethod
    def _clean_globs(cls, value: list[str]) -> list[str]:
        return [g.strip() for g in value[:64] if isinstance(g, str) and g.strip()]

    @field_validator("active_waivers")
    @classmethod
    def _clean_waivers(cls, value: list[str]) -> list[str]:
        return [w.strip().lower() for w in value[:16] if isinstance(w, str) and w.strip()]


class TrailBatchEvaluateRequest(V2EnvelopeBase):
    repo_id: str | None = None
    trail_ids: list[str] = Field(default_factory=list)
    status_filter: list[TrailStatusLit] = Field(default_factory=list)
    persist: bool = False
    limit: int = Field(default=25, ge=1, le=100)

    @field_validator("trail_ids")
    @classmethod
    def _dedupe_ids(cls, value: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for raw in value[:100]:
            tid = raw.strip()
            if tid and tid not in seen:
                seen.add(tid)
                out.append(tid)
        return out


class TrailThresholdSweepRequest(V2EnvelopeBase):
    trail_id: str | None = None
    diff_text: str = ""
    declared_globs: list[str] = Field(default_factory=list)
    target_branch: str = "main"
    thresholds: list[float] = Field(default_factory=lambda: [60.0, 70.0, 75.0, 80.0, 85.0, 90.0])
    block_assertion_tamper: bool = True

    @field_validator("thresholds")
    @classmethod
    def _bound_thresholds(cls, value: list[float]) -> list[float]:
        bounded = sorted({round(max(0.0, min(100.0, float(v))), 2) for v in value[:12]})
        return bounded or [60.0, 75.0, 85.0]

    @field_validator("target_branch")
    @classmethod
    def _check_target_branch(cls, value: str) -> str:
        return _normalize_branch_name(value)


class TamperScanRequest(V2EnvelopeBase):
    trail_id: str | None = None
    diff_text: str = ""
    suppressed_fingerprints: list[str] = Field(default_factory=list)
    ignored_rules: list[str] = Field(default_factory=list)
    include_extended: bool = True
    emit_sarif: bool = False
    persist: bool = False

    @field_validator("ignored_rules")
    @classmethod
    def _lower_rules(cls, value: list[str]) -> list[str]:
        return [r.strip().lower() for r in value[:40] if r.strip()]


class AstTamperCompareRequest(V2EnvelopeBase):
    file_path: str = "tests/test_sample.py"
    old_source: str = "def test_ok():\n    assert 1 + 1 == 2\n"
    new_source: str = "def test_ok():\n    assert 1 + 1 == 2\n"

    @field_validator("file_path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        clean = (value or "tests/test_sample.py").replace("\\", "/").lstrip("/")
        if ".." in clean:
            raise ValueError("Parent traversal not allowed in file_path")
        return clean


class WaiverEligibilityRequest(V2EnvelopeBase):
    trail_id: str | None = None
    diff_text: str = ""
    waiver_type: str = "edit_radius"
    justification: str = "Approved after manual security and regression verification by maintainer."
    approver_role: str = "reviewer"
    target_branch: str = "main"

    @field_validator("approver_role")
    @classmethod
    def _normalize_role(cls, value: str) -> str:
        return (value or "reviewer").strip().lower()


class GateAxisScoreDTO(V2EnvelopeBase):
    ast_quality_score: float
    test_integrity_score: float
    scope_discipline_score: float
    security_score: float
    overall_score: float
    slop_score: float
    deductions: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)


class GateEvaluationResponse(V2EnvelopeBase):
    evaluator_version: str
    policy_tier: str
    verdict: GateDecisionLit
    target_trail_status: TrailStatusLit
    axes: GateAxisScoreDTO
    blocking_reasons: list[str] = Field(default_factory=list)
    warning_reasons: list[str] = Field(default_factory=list)
    tamper_count: int = 0
    secret_count: int = 0
    radius_tier: RadiusTierLit = "low"
    collateral_ratio: float = 0.0
    files_changed: int = 0
    duration_ms: int = 1
    waiver_eligible: bool = True
    recommendations: list[str] = Field(default_factory=list)
    eval_run_id: str | None = None


class QueueSimulationRequest(V2EnvelopeBase):
    repo_id: str | None = None
    target_branch: str = "main"
    batch_size: int = Field(default=4, ge=1, le=16)
    failure_probability: float = Field(default=0.15, ge=0.0, le=0.95)
    avg_ci_minutes: float = Field(default=6.5, ge=0.5, le=120.0)

    @field_validator("target_branch")
    @classmethod
    def _validate_queue_branch(cls, value: str) -> str:
        return _normalize_branch_name(value)


class BisectSimulationRequest(V2EnvelopeBase):
    batch_id: str | None = None
    item_ids: list[str] = Field(default_factory=list)
    failing_item_ids: list[str] = Field(default_factory=list)
    max_iterations: int = Field(default=12, ge=1, le=32)
    persist: bool = False
    apply_ejection: bool = False

    @model_validator(mode="after")
    def _validate_explicit_failure_bounds(self) -> BisectSimulationRequest:
        if "failing_item_ids" in self.model_fields_set and "item_ids" in self.model_fields_set:
            if self.item_ids and self.failing_item_ids:
                missing = [fid for fid in self.failing_item_ids if fid not in self.item_ids]
                if missing:
                    raise ValueError(f"failing_item_ids not present in item_ids: {missing[:5]}")
        return self


class StackRebasePlanRequest(V2EnvelopeBase):
    stack_id: str | None = None
    new_base_sha: str = ""
    modified_layer_order: int = Field(default=1, ge=1, le=5)

    @field_validator("new_base_sha")
    @classmethod
    def _check_sha(cls, value: str) -> str:
        cleaned = (value or "").strip().lower()
        if cleaned and not re.fullmatch(r"[0-9a-f]{7,64}", cleaned):
            raise ValueError("new_base_sha must be 7-64 hexadecimal characters")
        return cleaned


class StackDepthCheckRequest(V2EnvelopeBase):
    stack_id: str | None = None
    current_layers: int = Field(default=0, ge=0, le=50)
    adding: int = Field(default=1, ge=0, le=20)
    max_depth: int = Field(default=5, ge=1, le=5)


class QueueLockVerifyRequest(V2EnvelopeBase):
    item_id: str | None = None
    lock_token: str = ""


class BatchPlanRequest(V2EnvelopeBase):
    repo_id: str | None = None
    target_branch: str = "main"
    max_batch_size: int = Field(default=8, ge=1, le=32)
    base_sha: str = ""

    @field_validator("target_branch")
    @classmethod
    def _validate_batch_branch(cls, value: str) -> str:
        return _normalize_branch_name(value)


class StackSplitPreviewRequest(V2EnvelopeBase):
    stack_id: str | None = None
    max_depth: int = Field(default=5, ge=1, le=5)


class MemorySubgraphRequest(V2EnvelopeBase):
    repo_id: str | None = None
    root_type: str = "trail"
    root_id: str = ""
    depth: int = Field(default=2, ge=1, le=5)
    max_nodes: int = Field(default=60, ge=1, le=250)
    allowed_relations: list[str] = Field(default_factory=list)
    direction: Literal["in", "out", "both"] = "both"
    include_implicit: bool = True

    @field_validator("root_type")
    @classmethod
    def _check_root_type(cls, value: str) -> str:
        return _normalize_node_type(value)


class MemoryShortestPathRequest(V2EnvelopeBase):
    repo_id: str | None = None
    source_type: str = "session"
    source_id: str = ""
    target_type: str = "commit"
    target_id: str = ""
    directed: bool = False
    max_depth: int = Field(default=8, ge=1, le=16)

    @field_validator("source_type", "target_type")
    @classmethod
    def _check_endpoint_types(cls, value: str) -> str:
        return _normalize_node_type(value)


class MemoryBlastRadiusRequest(V2EnvelopeBase):
    repo_id: str | None = None
    target_type: str = "commit"
    target_id: str = ""
    max_depth: int = Field(default=3, ge=1, le=6)

    @field_validator("target_type")
    @classmethod
    def _check_target_type(cls, value: str) -> str:
        return _normalize_node_type(value)


class MemoryContextPackRequest(V2EnvelopeBase):
    repo_id: str | None = None
    root_type: str = "trail"
    root_id: str = ""
    token_budget: int = Field(default=1200, ge=120, le=16000)

    @field_validator("root_type")
    @classmethod
    def _check_pack_root(cls, value: str) -> str:
        return _normalize_node_type(value)


class MemoryEdgeCreateV2(V2EnvelopeBase):
    repo_id: str | None = None
    session_id: str | None = None
    source_type: str = "commit"
    source_id: str = "head"
    relation: str = "referenced_by"
    target_type: str = "trail"
    target_id: str = "latest"
    weight: float = Field(default=1.0, gt=0.0, le=100.0)
    evidence_json: dict[str, Any] = Field(default_factory=dict)

    @field_validator("source_type", "target_type")
    @classmethod
    def _check_edge_types(cls, value: str) -> str:
        return _normalize_node_type(value)

    @field_validator("relation")
    @classmethod
    def _clean_relation(cls, value: str) -> str:
        cleaned = (value or "referenced_by").strip().lower().replace(" ", "_")
        if not re.fullmatch(r"[a-z0-9_.-]{2,48}", cleaned):
            raise ValueError("Invalid relation label")
        return cleaned


class DagStageInput(V2EnvelopeBase):
    name: str
    depends_on: list[str] = Field(default_factory=list)
    estimated_seconds: float = Field(default=60.0, gt=0.0, le=14400.0)
    cpu_cores: int = Field(default=2, ge=1, le=128)
    memory_mb: int = Field(default=2048, ge=256, le=524288)
    labels: list[str] = Field(default_factory=lambda: ["linux"])
    path_globs: list[str] = Field(default_factory=lambda: ["**/*"])
    stack_fast_keep: bool = True

    @field_validator("name")
    @classmethod
    def _clean_stage_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]{2,96}", cleaned):
            raise ValueError(f"Invalid CI stage name: {value!r}")
        return cleaned


class CiDagPlanRequest(V2EnvelopeBase):
    repo_id: str | None = None
    org_id: str | None = None
    trigger_mode: str = "selective_stack"
    changed_paths: list[str] = Field(default_factory=list)
    commit_sha: str = ""
    stages: list[DagStageInput] = Field(default_factory=list)
    force_full_on_critical: bool = True
    persist_pipeline_run: bool = False
    branch_name: str = "main"

    @field_validator("branch_name")
    @classmethod
    def _check_ci_branch(cls, value: str) -> str:
        return _normalize_branch_name(value)

    @field_validator("changed_paths")
    @classmethod
    def _clean_paths(cls, value: list[str]) -> list[str]:
        return [p.replace("\\", "/").lstrip("/") for p in value[:200] if isinstance(p, str) and p.strip()]


class CiRetryPolicyRequest(V2EnvelopeBase):
    attempt: int = Field(default=1, ge=1, le=10)
    base_seconds: float = Field(default=10.0, gt=0.0, le=600.0)
    cap_seconds: float = Field(default=300.0, gt=0.0, le=3600.0)
    flake_rate: float = Field(default=0.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _ensure_cap_ge_base(self) -> CiRetryPolicyRequest:
        if "cap_seconds" in self.model_fields_set and "base_seconds" in self.model_fields_set:
            if self.cap_seconds < self.base_seconds:
                raise ValueError("cap_seconds must be >= base_seconds")
        return self


class SemverResolveRequest(V2EnvelopeBase):
    package_id: str | None = None
    constraint: str = "*"
    allow_yanked: bool = False
    allow_prerelease: bool = False


class PackageCoordinateCheckRequest(V2EnvelopeBase):
    ecosystem: EcosystemLit = "pypi"
    name: str = "anvilgit-sdk"
    version: str = "1.0.0"


class ArtifactIntegrityRequest(V2EnvelopeBase):
    payload_text: str = "anvilgit"
    expected_sha256: str = ""

    @field_validator("expected_sha256")
    @classmethod
    def _lower_digest(cls, value: str) -> str:
        return (value or "").strip().lower()


class UrlValidationRequest(V2EnvelopeBase):
    url: str = ""
    allow_http: bool = True


class BatchUrlAuditRequest(V2EnvelopeBase):
    urls: list[str] = Field(default_factory=list)
    allow_http: bool = True

    @field_validator("urls")
    @classmethod
    def _cap_urls(cls, value: list[str]) -> list[str]:
        return [str(u) for u in value[:100]]


class MirrorSyncPlanRequest(V2EnvelopeBase):
    mirror_id: str | None = None
    remote_url: str | None = None
    local_refs: dict[str, str] = Field(default_factory=lambda: {"main": "1" * 40})
    remote_refs: dict[str, str] = Field(default_factory=lambda: {"main": "1" * 40})
    dry_run: bool = True


class WebhookEnvelopePreviewRequest(V2EnvelopeBase):
    endpoint_id: str | None = None
    org_id: str | None = None
    repo_id: str | None = None
    event_type: str = "trail.evaluated"
    payload: dict[str, Any] = Field(default_factory=dict)
    secret: str = "preview-signing-key"


class WebhookSignatureVerifyRequest(V2EnvelopeBase):
    secret: str = "preview-signing-key"
    body_text: str = "{}"
    timestamp_header: str = "0"
    signature_header: str = ""
    tolerance_seconds: int = Field(default=300, ge=10, le=86400)


class AuditChainVerifyRequest(V2EnvelopeBase):
    org_id: str | None = None
    framework: str = "SOC2"
    include_anomalies: bool = True

    @field_validator("framework")
    @classmethod
    def _upper_fw(cls, value: str) -> str:
        return (value or "SOC2").strip().upper()[:32]


class AuditTamperSimRequest(V2EnvelopeBase):
    org_id: str | None = None
    target_sequence: int = Field(default=1, ge=1)


class SecretScanRequest(V2EnvelopeBase):
    file_path: str = "config/sample.env"
    content: str = ""
    entropy_threshold: float = Field(default=4.65, ge=2.0, le=7.5)
    persist_repo_id: str | None = None


class UnifiedSearchRequest(V2EnvelopeBase):
    query: str = ""
    org_id: str | None = None
    repo_id: str | None = None
    scopes: list[str] = Field(default_factory=list)
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
    include_facets: bool = True


class ExportJobRequest(V2EnvelopeBase):
    dataset: Literal[
        "trails",
        "tamper_findings",
        "audit_logs",
        "repositories",
        "commits",
        "merge_queue",
        "pipelines",
        "packages",
        "secret_findings",
        "webhooks",
        "mirrors",
        "memory_edges",
    ] = "trails"
    format: ExportFormatLit = "csv"
    org_id: str | None = None
    repo_id: str | None = None
    limit: int = Field(default=200, ge=1, le=1000)
    filename: str | None = None
    neutralize_formulas: bool = True


class McpInvokeRequest(V2EnvelopeBase):
    tool_name: str = ""
    arguments: dict[str, Any] = Field(default_factory=dict)
    org_id: str | None = None
    session_id: str | None = None
    dry_run: bool = False


class McpBatchInvokeRequest(V2EnvelopeBase):
    calls: list[McpInvokeRequest] = Field(default_factory=list)
    stop_on_error: bool = False

    @model_validator(mode="after")
    def _cap_batch_size(self) -> McpBatchInvokeRequest:
        if len(self.calls) > 20:
            raise ValueError("MCP batch invocation supports at most 20 calls")
        return self


class McpSearchToolsRequest(V2EnvelopeBase):
    query: str = ""
    category: str | None = None
    risk_tier: str | None = None
    read_only: bool | None = None
    limit: int = Field(default=64, ge=1, le=100)


class CapabilityMatrixResponse(V2EnvelopeBase):
    version: str
    api_surface: str
    engine_count: int
    mcp_tool_count: int
    max_stack_depth: int
    ssrf_guard_active: bool
    audit_chain_algorithm: str
    owasp_csv_neutralization: bool
    features: dict[str, bool] = Field(default_factory=dict)
    route_groups: list[str] = Field(default_factory=list)


class FleetDiagnosticsRequest(V2EnvelopeBase):
    org_id: str | None = None
    repo_id: str | None = None
    checks: list[str] = Field(default_factory=lambda: ["db", "audit_chain", "ssrf_guard", "engines", "mcp"])

    @field_validator("checks")
    @classmethod
    def _filter_checks(cls, value: list[str]) -> list[str]:
        cleaned = [c.strip().lower() for c in value if c.strip().lower() in _SUPPORTED_DIAG_CHECKS]
        return cleaned or sorted(_SUPPORTED_DIAG_CHECKS)


class WebhookCircuitEvalRequest(V2EnvelopeBase):
    endpoint_id: str | None = None
    failure_count: int = Field(default=0, ge=0, le=1000)
    open_threshold: int = Field(default=5, ge=1, le=100)
    half_open_cooldown_s: int = Field(default=300, ge=10, le=86400)
    seconds_since_last_attempt: int | None = Field(default=None, ge=0)
    attempt_number: int = Field(default=1, ge=1, le=10)
    seed: str = "anvil"


class SavedSearchPreset(V2EnvelopeBase):
    name: str = "open_blocked_trails"
    query: str = ""
    scopes: list[str] = Field(default_factory=list)
    repo_id: str | None = None

    @field_validator("name")
    @classmethod
    def _clean_preset_name(cls, value: str) -> str:
        cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", (value or "custom").strip()).strip("_").lower()
        return cleaned[:48] or "custom_preset"


class DiffInspectRequest(V2EnvelopeBase):
    diff_text: str = ""
    old_text: str = ""
    new_text: str = ""
    declared_globs: list[str] = Field(default_factory=list)


class HookPreReceiveSimRequest(V2EnvelopeBase):
    org_slug: str = "anvil-labs"
    repo_slug: str = "anvilgit-core"
    ref_name: str = "refs/heads/main"
    old_oid: str = "0" * 40
    new_oid: str = "1" * 40
    actor: str = "agent-sim"
    actor_role: str = "developer"
    stack_depth: int = Field(default=1, ge=0, le=20)
    is_fast_forward: bool = True
    trail_gate_passed: bool = True
    commits_signed: bool = True
    blobs_by_path: dict[str, str] = Field(default_factory=dict)
    blob_sizes: dict[str, int] = Field(default_factory=dict)

    @field_validator("ref_name")
    @classmethod
    def _check_ref(cls, value: str) -> str:
        cleaned = (value or "refs/heads/main").strip()
        if ".." in cleaned or "\\" in cleaned:
            raise ValueError("Invalid ref_name")
        return cleaned


class MirrorComplianceCheckRequest(V2EnvelopeBase):
    repo_id: str | None = None
    include_backoff_preview: bool = True
    base_interval_minutes: int = Field(default=15, ge=1, le=1440)


class BatchExportManifestRequest(V2EnvelopeBase):
    datasets: list[str] = Field(default_factory=lambda: ["trails", "tamper_findings", "audit_logs"])
    org_id: str | None = None
    repo_id: str | None = None
    format: ExportFormatLit = "csv"


class RegistryCoordinateBatchRequest(V2EnvelopeBase):
    items: list[PackageCoordinateCheckRequest] = Field(default_factory=list)


class TrailCompareRunsRequest(V2EnvelopeBase):
    previous_run_id: str
    current_run_id: str
