"""Pydantic v2 schemas for mirrors, secret scanning, webhooks, deliveries, audit logs, and MCP tool invocations."""

from __future__ import annotations

import math
from collections import Counter
from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from anvilgit_base.api.v1.schemas.trails import FindingSeverity, FindingStatus
from anvilgit_base.db.models import DOMAIN_STATUS_ENUMS


class MirrorDirection(str, Enum):
    PULL = "pull"
    PUSH = "push"
    BIDIRECTIONAL = "bidirectional"


class MirrorStatus(str, Enum):
    SYNCED = "synced"
    SYNCING = "syncing"
    LAGGING = "lagging"
    ERROR = "error"
    PAUSED = "paused"


class DeliveryStatus(str, Enum):
    DELIVERED = "delivered"
    RETRYING = "retrying"
    FAILED = "failed"
    BLOCKED_SSRF = "blocked_ssrf"


assert tuple(x.value for x in MirrorDirection) == DOMAIN_STATUS_ENUMS["mirror_direction"]
assert tuple(x.value for x in MirrorStatus) == DOMAIN_STATUS_ENUMS["mirror_status"]
assert tuple(x.value for x in DeliveryStatus) == DOMAIN_STATUS_ENUMS["delivery_status"]

SUPPORTED_WEBHOOK_EVENTS: frozenset[str] = frozenset(
    {
        "push",
        "branch.created",
        "branch.deleted",
        "tag.created",
        "trail.opened",
        "trail.evaluated",
        "trail.blocked",
        "trail.merged",
        "stack.updated",
        "stack.merged",
        "queue.enqueued",
        "batch.started",
        "batch.bisecting",
        "batch.merged",
        "batch.failed",
        "pipeline.started",
        "pipeline.completed",
        "package.published",
        "secret.detected",
        "mirror.synced",
        "waiver.requested",
        "waiver.decided",
    }
)

MIRROR_PROVIDERS: frozenset[str] = frozenset({"github", "gitlab", "gitea", "bitbucket", "codeberg", "generic"})


def normalize_webhook_events(events: list[str] | None) -> list[str]:
    """Deduplicate webhook event subscriptions while keeping '*' wildcard intact."""
    if not events:
        return ["push", "trail.evaluated"]
    ordered: list[str] = []
    seen: set[str] = set()
    for raw in events:
        clean = raw.strip().lower()
        if clean and clean not in seen:
            seen.add(clean)
            ordered.append(clean)
    return ordered


def estimate_shannon_entropy(sample: str) -> float:
    """Estimate Shannon entropy in bits per character for secret triage."""
    if not sample:
        return 0.0
    counts = Counter(sample)
    total = float(len(sample))
    entropy = 0.0
    for count in counts.values():
        prob = count / total
        entropy -= prob * math.log2(prob)
    return round(entropy, 3)


def mask_secret_preview(value: str) -> str:
    """Redact potential secret literal leaving only short prefix/suffix hints."""
    if not value:
        return ""
    if len(value) <= 6:
        return "*" * len(value)
    return f"{value[:3]}...{value[-2:]}"


def classify_delivery_http_status(code: int | None) -> DeliveryStatus:
    """Translate outbound HTTP response code into DeliveryStatus enum."""
    if code is None:
        return DeliveryStatus.FAILED
    if 200 <= code < 300:
        return DeliveryStatus.DELIVERED
    if code in {408, 429} or 500 <= code < 600:
        return DeliveryStatus.RETRYING
    return DeliveryStatus.FAILED


def compute_retry_backoff_seconds(attempt_number: int) -> int:
    """Compute bounded exponential retry delay in seconds."""
    clamped = max(1, min(attempt_number, 10))
    return min(3600, 15 * (2 ** (clamped - 1)))


def verify_mirror_schedule_bounds(interval_minutes: int) -> bool:
    """Validate mirror polling interval stays inside operational bounds."""
    return 1 <= interval_minutes <= 1440


class SecurityPageMeta(BaseModel):
    model_config = ConfigDict(extra="ignore")
    total: int = 0
    limit: int = 50
    offset: int = 0
    has_more: bool = False


class RepoMirrorCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    provider: str = Field(default="github", max_length=32)
    direction: MirrorDirection = MirrorDirection.BIDIRECTIONAL
    remote_url: str | None = Field(default=None, max_length=512)
    branch_filter: str = Field(default="*", max_length=120)
    status: MirrorStatus = MirrorStatus.SYNCED
    sync_interval_minutes: int = Field(default=15, ge=1, le=1440)
    last_synced_sha: str = Field(default="", max_length=64)
    last_error: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _validate_mirror_create(self) -> RepoMirrorCreate:
        fields = self.model_fields_set
        if "direction" in fields and "sync_interval_minutes" in fields:
            if self.direction == MirrorDirection.BIDIRECTIONAL and self.sync_interval_minutes < 1:
                raise ValueError("bidirectional mirror requires sync_interval_minutes >= 1")
        return self


class RepoMirrorUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    provider: str | None = Field(default=None, max_length=32)
    direction: MirrorDirection | None = None
    remote_url: str | None = Field(default=None, max_length=512)
    branch_filter: str | None = Field(default=None, max_length=120)
    status: MirrorStatus | None = None
    sync_interval_minutes: int | None = Field(default=None, ge=1, le=1440)
    last_synced_sha: str | None = Field(default=None, max_length=64)
    last_error: str | None = Field(default=None, max_length=2000)


class RepoMirrorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    provider: str
    direction: str
    remote_url: str
    branch_filter: str
    status: str
    sync_interval_minutes: int
    last_synced_sha: str
    last_error: str
    last_synced_at: datetime | None = None
    created_at: datetime


class RepoMirrorListResponse(SecurityPageMeta):
    items: list[RepoMirrorResponse] = Field(default_factory=list)


class MirrorSyncRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    direction_override: MirrorDirection | None = None
    dry_run: bool = False
    branch_filter: str | None = None


class MirrorSyncReport(BaseModel):
    model_config = ConfigDict(extra="ignore")
    mirror_id: str
    direction: str
    dry_run: bool
    status: str
    refs_evaluated: int = 0
    last_synced_sha: str = ""
    ssrf_checked: bool = True


class SecretScanFindingCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    commit_sha: str | None = Field(default=None, max_length=64)
    rule_id: str | None = Field(default=None, max_length=64)
    severity: FindingSeverity = FindingSeverity.HIGH
    file_path: str | None = Field(default=None, max_length=512)
    lineno: int = Field(default=1, ge=1)
    preview: str = Field(default="", max_length=64)
    entropy_bits: float = Field(default=0.0, ge=0.0, le=8.0)
    fingerprint: str | None = Field(default=None, max_length=64)
    status: FindingStatus = FindingStatus.OPEN

    @model_validator(mode="after")
    def _validate_secret_finding(self) -> SecretScanFindingCreate:
        fields = self.model_fields_set
        if "entropy_bits" in fields and "severity" in fields:
            if self.entropy_bits == 0.0 and self.severity == FindingSeverity.CRITICAL and "preview" in fields and not self.preview:
                raise ValueError("critical secret finding with preview field set requires entropy or preview")
        return self


class SecretScanFindingUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    severity: FindingSeverity | None = None
    status: FindingStatus | None = None
    preview: str | None = Field(default=None, max_length=64)


class SecretScanFindingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    commit_sha: str
    rule_id: str
    severity: str
    file_path: str
    lineno: int
    preview: str
    entropy_bits: float
    fingerprint: str
    status: str
    created_at: datetime


class SecretScanFindingListResponse(SecurityPageMeta):
    items: list[SecretScanFindingResponse] = Field(default_factory=list)


class SecretScanTriggerRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    commit_sha: str = ""
    content_sample: str = ""
    file_path: str = "scanned.txt"


class SecretScanBatchTriageRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    finding_ids: list[str] = Field(default_factory=list)
    status: FindingStatus = FindingStatus.ACKNOWLEDGED


class SecretRuleCatalogEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    rule_id: str
    severity: FindingSeverity
    description: str
    min_entropy: float = 3.2


class WebhookEndpointCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    name: str | None = Field(default=None, max_length=120)
    target_url: str | None = Field(default=None, max_length=512)
    url: str | None = Field(default=None, max_length=512)
    events_json: list[str] = Field(default_factory=lambda: ["push", "trail.evaluated"])
    events: list[str] | None = None
    secret: str | None = Field(default=None, max_length=256)
    is_active: bool = True
    failure_count: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _validate_webhook_aliases(self) -> WebhookEndpointCreate:
        fields = self.model_fields_set
        if "target_url" in fields and "url" in fields and self.target_url and self.url:
            if self.target_url.strip() != self.url.strip():
                raise ValueError("Conflicting target_url and url fields provided")
        return self


class WebhookEndpointUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = Field(default=None, max_length=120)
    target_url: str | None = Field(default=None, max_length=512)
    url: str | None = Field(default=None, max_length=512)
    events_json: list[str] | None = None
    events: list[str] | None = None
    secret: str | None = Field(default=None, max_length=256)
    is_active: bool | None = None
    failure_count: int | None = Field(default=None, ge=0)


class WebhookEndpointResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    org_id: str
    repo_id: str | None = None
    name: str
    target_url: str
    events_json: list[str]
    is_active: bool
    failure_count: int
    last_delivery_at: datetime | None = None
    created_at: datetime
    has_secret: bool = False


class WebhookEndpointListResponse(SecurityPageMeta):
    items: list[WebhookEndpointResponse] = Field(default_factory=list)


class UrlValidationRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    url: str | None = None
    target_url: str | None = None
    remote_url: str | None = None
    allow_http: bool = True


class SsrfCheckResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    url: str
    allowed: bool
    reason: str
    scheme: str = ""
    hostname: str = ""


class WebhookBatchValidateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    urls: list[str] = Field(default_factory=list)
    allow_http: bool = True


class WebhookBatchValidateResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    checked_count: int = 0
    allowed_count: int = 0
    blocked_count: int = 0
    results: list[SsrfCheckResponse] = Field(default_factory=list)


class WebhookTestFireRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    event_type: str = "push"
    payload: dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = True


class WebhookRotateSecretResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    endpoint_id: str
    rotated: bool = True
    secret_preview: str
    signing_secret: str


class WebhookDeliveryCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    endpoint_id: str | None = Field(default=None, max_length=36)
    event_type: str = Field(default="push", max_length=64)
    request_payload_json: dict[str, Any] = Field(default_factory=dict)
    signature_header: str = Field(default="", max_length=128)
    response_status: int | None = Field(default=None, ge=100, le=599)
    response_body: str = Field(default="", max_length=8000)
    duration_ms: int = Field(default=0, ge=0)
    status: DeliveryStatus = DeliveryStatus.DELIVERED
    attempt_number: int = Field(default=1, ge=1, le=20)

    @model_validator(mode="after")
    def _validate_delivery_create(self) -> WebhookDeliveryCreate:
        fields = self.model_fields_set
        if "status" in fields and "response_status" in fields and self.response_status is not None:
            if self.status == DeliveryStatus.DELIVERED and self.response_status >= 500:
                raise ValueError("delivered webhook cannot have 5xx response_status")
        return self


class WebhookDeliveryUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    response_status: int | None = Field(default=None, ge=100, le=599)
    response_body: str | None = Field(default=None, max_length=8000)
    duration_ms: int | None = Field(default=None, ge=0)
    status: DeliveryStatus | None = None
    attempt_number: int | None = Field(default=None, ge=1, le=20)


class WebhookDeliveryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    endpoint_id: str
    event_type: str
    request_payload_json: dict[str, Any]
    signature_header: str
    response_status: int | None = None
    response_body: str
    duration_ms: int
    status: str
    attempt_number: int
    delivered_at: datetime


class WebhookDeliveryListResponse(SecurityPageMeta):
    items: list[WebhookDeliveryResponse] = Field(default_factory=list)


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    org_id: str
    sequence: int
    actor_id: str | None = None
    actor_label: str
    action: str
    resource_type: str
    resource_id: str
    payload_json: dict[str, Any]
    prev_hash: str
    entry_hash: str
    ip_address: str
    created_at: datetime


class AuditLogListResponse(SecurityPageMeta):
    items: list[AuditLogResponse] = Field(default_factory=list)
    merkle_root: str = ""


class AuditChainVerifyResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    valid: bool
    checked_count: int = 0
    merkle_root: str = ""
    first_tampered_id: str | None = None
    first_tampered_sequence: int | None = None
    detail: str = "chain verified"


class McpToolInvocationCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    session_id: str | None = Field(default=None, max_length=36)
    tool_name: str | None = Field(default=None, max_length=96)
    arguments_json: dict[str, Any] = Field(default_factory=dict)
    result_summary_json: dict[str, Any] = Field(default_factory=dict)
    status: Literal["ok", "error", "blocked", "timeout"] = "ok"
    duration_ms: int = Field(default=0, ge=0)
    error_message: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def _validate_mcp_invocation(self) -> McpToolInvocationCreate:
        fields = self.model_fields_set
        if "status" in fields and "error_message" in fields:
            if self.status == "ok" and self.error_message:
                raise ValueError("ok MCP invocation cannot carry a non-empty error_message")
        return self


class McpToolInvocationUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: Literal["ok", "error", "blocked", "timeout"] | None = None
    result_summary_json: dict[str, Any] | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    error_message: str | None = Field(default=None, max_length=4000)


class McpToolInvocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    org_id: str
    session_id: str | None = None
    tool_name: str
    arguments_json: dict[str, Any]
    result_summary_json: dict[str, Any]
    status: str
    duration_ms: int
    error_message: str
    invoked_at: datetime


class McpToolInvocationListResponse(SecurityPageMeta):
    items: list[McpToolInvocationResponse] = Field(default_factory=list)


__all__ = [
    "AuditChainVerifyResponse",
    "AuditLogListResponse",
    "AuditLogResponse",
    "DeliveryStatus",
    "FindingSeverity",
    "FindingStatus",
    "MIRROR_PROVIDERS",
    "McpToolInvocationCreate",
    "McpToolInvocationListResponse",
    "McpToolInvocationResponse",
    "McpToolInvocationUpdate",
    "MirrorDirection",
    "MirrorStatus",
    "MirrorSyncReport",
    "MirrorSyncRequest",
    "RepoMirrorCreate",
    "RepoMirrorListResponse",
    "RepoMirrorResponse",
    "RepoMirrorUpdate",
    "SUPPORTED_WEBHOOK_EVENTS",
    "SecretRuleCatalogEntry",
    "SecretScanBatchTriageRequest",
    "SecretScanFindingCreate",
    "SecretScanFindingListResponse",
    "SecretScanFindingResponse",
    "SecretScanFindingUpdate",
    "SecretScanTriggerRequest",
    "SecurityPageMeta",
    "SsrfCheckResponse",
    "UrlValidationRequest",
    "WebhookBatchValidateRequest",
    "WebhookBatchValidateResponse",
    "WebhookDeliveryCreate",
    "WebhookDeliveryListResponse",
    "WebhookDeliveryResponse",
    "WebhookDeliveryUpdate",
    "WebhookEndpointCreate",
    "WebhookEndpointListResponse",
    "WebhookEndpointResponse",
    "WebhookEndpointUpdate",
    "WebhookRotateSecretResponse",
    "WebhookTestFireRequest",
    "classify_delivery_http_status",
    "compute_retry_backoff_seconds",
    "estimate_shannon_entropy",
    "mask_secret_preview",
    "normalize_webhook_events",
    "verify_mirror_schedule_bounds",
]
