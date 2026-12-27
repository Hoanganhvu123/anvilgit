"""Pydantic v2 schemas for AnvilGit v2.0.0 GitLab-parity planning, CI, merge trains, wiki, snippets, registry, and Duo flows."""

from __future__ import annotations

import re
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from anvilgit_base.db.models_gitlab import GITLAB_STATUS_ENUMS


class EpicStatus(str, Enum):
    OPEN, IN_PROGRESS, BLOCKED, CLOSED = "open", "in_progress", "blocked", "closed"


class MilestoneState(str, Enum):
    ACTIVE, CLOSED, PLANNED = "active", "closed", "planned"


class IssueType(str, Enum):
    ISSUE, INCIDENT, TASK, TEST_CASE, OBJECTIVE = "issue", "incident", "task", "test_case", "objective"


class IssueState(str, Enum):
    OPENED, IN_PROGRESS, IN_REVIEW, BLOCKED, CLOSED = "opened", "in_progress", "in_review", "blocked", "closed"


class IssuePriority(str, Enum):
    LOW, MEDIUM, HIGH, CRITICAL = "low", "medium", "high", "critical"


class MergeTrainStatus(str, Enum):
    WAITING = "waiting"
    REBASING = "rebasing"
    RUNNING = "running"
    MERGED = "merged"
    EJECTED = "ejected"
    CANCELLED = "cancelled"


class CiValidationStatus(str, Enum):
    VALID = "valid"
    WARNING = "warning"
    INVALID = "invalid"
    BLOCKED_SSRF = "blocked_ssrf"


class WikiFormat(str, Enum):
    MARKDOWN = "markdown"
    RDOC = "rdoc"
    ASCIIDOC = "asciidoc"
    ORG = "org"


class SnippetVisibility(str, Enum):
    PRIVATE = "private"
    INTERNAL = "internal"
    PUBLIC = "public"


class ArtifactKind(str, Enum):
    OCI_IMAGE = "oci_image"
    HELM_CHART = "helm_chart"
    SBOM_BUNDLE = "sbom_bundle"
    COSIGN_SIG = "cosign_sig"


class ArtifactSignatureStatus(str, Enum):
    UNSIGNED = "unsigned"
    COSIGN_VERIFIED = "cosign_verified"
    COSIGN_FAILED = "cosign_failed"
    KMS_SIGNED = "kms_signed"


class AgentFlowStage(str, Enum):
    ISSUE = "issue"
    PLAN = "plan"
    WORKTREE = "worktree"
    PATCH = "patch"
    TRAIL_GATE = "trail_gate"
    MERGE_TRAIN = "merge_train"
    COMPLETED = "completed"


class AgentFlowStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"
    CANCELLED = "cancelled"


for _enum_cls, _enum_key in (
    (EpicStatus, "epic_status"),
    (MilestoneState, "milestone_state"),
    (IssueType, "issue_type"),
    (IssueState, "issue_state"),
    (IssuePriority, "issue_priority"),
    (MergeTrainStatus, "merge_train_status"),
    (CiValidationStatus, "ci_validation_status"),
    (WikiFormat, "wiki_format"),
    (SnippetVisibility, "snippet_visibility"),
    (ArtifactKind, "artifact_kind"),
    (ArtifactSignatureStatus, "artifact_signature_status"),
    (AgentFlowStage, "agent_flow_stage"),
    (AgentFlowStatus, "agent_flow_status"),
):
    assert tuple(x.value for x in _enum_cls) == GITLAB_STATUS_ENUMS[_enum_key]

ISSUE_STATE_TRANSITIONS: dict[str, frozenset[str]] = {
    "opened": frozenset({"in_progress", "in_review", "blocked", "closed"}),
    "in_progress": frozenset({"opened", "in_review", "blocked", "closed"}),
    "in_review": frozenset({"in_progress", "blocked", "closed"}),
    "blocked": frozenset({"opened", "in_progress", "closed"}),
    "closed": frozenset({"opened"}),
}

EPIC_STATUS_TRANSITIONS: dict[str, frozenset[str]] = {
    "open": frozenset({"in_progress", "blocked", "closed"}),
    "in_progress": frozenset({"open", "blocked", "closed"}),
    "blocked": frozenset({"open", "in_progress", "closed"}),
    "closed": frozenset({"open"}),
}

MILESTONE_STATE_TRANSITIONS: dict[str, frozenset[str]] = {
    "planned": frozenset({"active", "closed"}),
    "active": frozenset({"closed", "planned"}),
    "closed": frozenset({"active"}),
}

_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_SAFE_OCI_PATH_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,210}$")
_SAFE_TAG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,95}$")
_SAFE_BOARD_COL_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
_SAFE_DIGEST_RE = re.compile(r"^(?:sha256:)?[0-9a-fA-F]{16,64}$")
_SAFE_CI_FILE_RE = re.compile(r"^[A-Za-z0-9._/-]{1,240}\.ya?ml$")
_DEFAULT_BOARD_COLUMNS: tuple[str, ...] = ("backlog", "ready", "in_progress", "in_review", "done")
_PRIORITY_WEIGHT_MAP: dict[str, int] = {"low": 1, "medium": 2, "high": 4, "critical": 8}


def _check_enum_value(value: str | None, enum_key: str, field_name: str) -> None:
    allowed = GITLAB_STATUS_ENUMS[enum_key]
    if value is not None and value not in allowed:
        raise ValueError(f"{field_name} must be one of {allowed}")


def _clean_labels(values: list[str] | None, *, max_items: int = 32) -> list[str]:
    if not values:
        return []
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in values[:max_items]:
        token = str(raw).strip().lower()
        if token and token not in seen:
            seen.add(token)
            cleaned.append(token[:48])
    return cleaned


def _validate_color_hex(value: str | None) -> str:
    candidate = (value or "#3b82f6").strip()
    if not _HEX_COLOR_RE.fullmatch(candidate):
        raise ValueError("color_hex must be a 6-digit hex color like #3b82f6")
    return candidate.lower()


def _validate_board_columns(columns: list[str]) -> list[str]:
    if not columns:
        return list(_DEFAULT_BOARD_COLUMNS)
    normalized: list[str] = []
    for raw in columns[:16]:
        col = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
        if not _SAFE_BOARD_COL_RE.fullmatch(col):
            raise ValueError(f"Invalid board column name: {raw!r}")
        if col not in normalized:
            normalized.append(col)
    if not normalized:
        raise ValueError("Issue board requires at least one valid column")
    return normalized


def compute_issue_priority_weight(priority: str, weight: int) -> int:
    """Compute composite scheduling score combining priority tier and issue weight."""
    mult = _PRIORITY_WEIGHT_MAP.get((priority or "medium").lower(), 2)
    return max(0, int(weight)) * mult


def can_transition_issue_state(current: str, target: str) -> bool:
    """Return True when the IssueItem lifecycle permits moving from current to target."""
    if current == target:
        return True
    return target in ISSUE_STATE_TRANSITIONS.get(current, frozenset())


def can_transition_epic_status(current: str, target: str) -> bool:
    """Return True when the EpicRecord lifecycle permits moving from current to target."""
    if current == target:
        return True
    return target in EPIC_STATUS_TRANSITIONS.get(current, frozenset())


def can_transition_milestone_state(current: str, target: str) -> bool:
    """Return True when the ProjectMilestone lifecycle permits moving from current to target."""
    if current == target:
        return True
    return target in MILESTONE_STATE_TRANSITIONS.get(current, frozenset())


def calculate_artifact_vuln_score(critical: int, high: int, medium: int, low: int) -> int:
    """Compute weighted CVE risk score for a container image or Helm chart artifact."""
    return max(0, critical) * 15 + max(0, high) * 7 + max(0, medium) * 3 + max(0, low)


def validate_oci_repo_and_tag(repo_path: str, tag: str) -> tuple[str, str]:
    """Normalize and validate OCI repository path and tag syntax."""
    clean_path = (repo_path or "").strip().lower().strip("/")
    clean_tag = (tag or "latest").strip()
    if not clean_path or ".." in clean_path or not _SAFE_OCI_PATH_RE.fullmatch(clean_path):
        raise ValueError(f"Invalid OCI repository_path: {repo_path!r}")
    if not clean_tag or not _SAFE_TAG_RE.fullmatch(clean_tag):
        raise ValueError(f"Invalid OCI tag: {tag!r}")
    return clean_path, clean_tag


class GitLabPageMeta(BaseModel):
    model_config = ConfigDict(extra="ignore")
    total: int = 0
    limit: int = 50
    offset: int = 0
    has_more: bool = False


class EpicCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    parent_epic_id: str | None = Field(default=None, max_length=36)
    epic_code: str | None = Field(default=None, max_length=24)
    title: str = Field(default="Untitled Epic", max_length=240)
    description: str = Field(default="", max_length=16000)
    status: str = Field(default="open", max_length=24)
    color_hex: str = Field(default="#3b82f6", max_length=16)
    labels_json: list[str] = Field(default_factory=list)
    confidential: bool = False
    author_id: str | None = Field(default=None, max_length=36)
    start_date: str | None = None
    due_date: str | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_explicit_fields(self) -> EpicCreate:
        if "status" in self.model_fields_set:
            _check_enum_value(self.status, "epic_status", "status")
        if "color_hex" in self.model_fields_set:
            self.color_hex = _validate_color_hex(self.color_hex)
        if "title" in self.model_fields_set and not self.title.strip():
            raise ValueError("Epic title cannot be blank")
        if "labels_json" in self.model_fields_set:
            self.labels_json = _clean_labels(self.labels_json)
        return self


class EpicUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    parent_epic_id: str | None = Field(default=None, max_length=36)
    title: str | None = Field(default=None, max_length=240)
    description: str | None = Field(default=None, max_length=16000)
    status: str | None = Field(default=None, max_length=24)
    color_hex: str | None = Field(default=None, max_length=16)
    labels_json: list[str] | None = None
    confidential: bool | None = None
    start_date: str | None = None
    due_date: str | None = None
    metadata_json: dict[str, Any] | None = None
    force_transition: bool = False

    @model_validator(mode="after")
    def _validate_updates(self) -> EpicUpdate:
        if "status" in self.model_fields_set and self.status is not None:
            _check_enum_value(self.status, "epic_status", "status")
        if "color_hex" in self.model_fields_set and self.color_hex is not None:
            self.color_hex = _validate_color_hex(self.color_hex)
        if "labels_json" in self.model_fields_set and self.labels_json is not None:
            self.labels_json = _clean_labels(self.labels_json)
        return self


class ProjectMilestoneCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    milestone_code: str | None = Field(default=None, max_length=24)
    title: str = Field(default="Untitled Milestone", max_length=200)
    description: str = Field(default="", max_length=12000)
    state: str = Field(default="active", max_length=24)
    start_date: str | None = None
    due_date: str | None = None
    owner_id: str | None = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def _validate_explicit_fields(self) -> ProjectMilestoneCreate:
        if "state" in self.model_fields_set:
            _check_enum_value(self.state, "milestone_state", "state")
        if "title" in self.model_fields_set and not self.title.strip():
            raise ValueError("Milestone title cannot be blank")
        return self


class ProjectMilestoneUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=12000)
    state: str | None = Field(default=None, max_length=24)
    start_date: str | None = None
    due_date: str | None = None
    owner_id: str | None = Field(default=None, max_length=36)
    force_transition: bool = False

    @model_validator(mode="after")
    def _validate_updates(self) -> ProjectMilestoneUpdate:
        if "state" in self.model_fields_set and self.state is not None:
            _check_enum_value(self.state, "milestone_state", "state")
        return self


class IssueBoardCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    milestone_id: str | None = Field(default=None, max_length=36)
    board_code: str | None = Field(default=None, max_length=24)
    name: str = Field(default="Engineering Kanban", max_length=160)
    description: str = Field(default="", max_length=8000)
    columns_json: list[str] = Field(default_factory=lambda: list(_DEFAULT_BOARD_COLUMNS))
    wip_limits_json: dict[str, int] = Field(default_factory=dict)
    labels_filter_json: list[str] = Field(default_factory=list)
    assignee_filter: str | None = Field(default=None, max_length=64)
    sort_order: str = Field(default="priority_desc", max_length=32)
    is_default: bool = False
    created_by: str | None = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def _validate_explicit_fields(self) -> IssueBoardCreate:
        if "columns_json" in self.model_fields_set:
            self.columns_json = _validate_board_columns(self.columns_json)
        if "wip_limits_json" in self.model_fields_set:
            for col, limit in self.wip_limits_json.items():
                if int(limit) < 0 or int(limit) > 500:
                    raise ValueError(f"WIP limit for '{col}' must be between 0 and 500")
        if "labels_filter_json" in self.model_fields_set:
            self.labels_filter_json = _clean_labels(self.labels_filter_json)
        if "name" in self.model_fields_set and not self.name.strip():
            raise ValueError("Board name cannot be blank")
        return self


class IssueBoardUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    milestone_id: str | None = Field(default=None, max_length=36)
    name: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=8000)
    columns_json: list[str] | None = None
    wip_limits_json: dict[str, int] | None = None
    labels_filter_json: list[str] | None = None
    assignee_filter: str | None = Field(default=None, max_length=64)
    sort_order: str | None = Field(default=None, max_length=32)
    is_default: bool | None = None

    @model_validator(mode="after")
    def _validate_updates(self) -> IssueBoardUpdate:
        if "columns_json" in self.model_fields_set and self.columns_json is not None:
            self.columns_json = _validate_board_columns(self.columns_json)
        if "wip_limits_json" in self.model_fields_set and self.wip_limits_json is not None:
            if any(int(lim) < 0 or int(lim) > 500 for lim in self.wip_limits_json.values()):
                raise ValueError("WIP limits must be between 0 and 500")
        if "labels_filter_json" in self.model_fields_set and self.labels_filter_json is not None:
            self.labels_filter_json = _clean_labels(self.labels_filter_json)
        return self


class IssueCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    board_id: str | None = Field(default=None, max_length=36)
    epic_id: str | None = Field(default=None, max_length=36)
    milestone_id: str | None = Field(default=None, max_length=36)
    linked_trail_id: str | None = Field(default=None, max_length=36)
    worktree_id: str | None = Field(default=None, max_length=36)
    issue_code: str | None = Field(default=None, max_length=24)
    title: str = Field(default="Untitled Issue", max_length=240)
    description: str = Field(default="", max_length=32000)
    issue_type: str = Field(default="issue", max_length=24)
    state: str = Field(default="opened", max_length=24)
    board_column: str = Field(default="backlog", max_length=48)
    priority: str = Field(default="medium", max_length=16)
    severity: str = Field(default="medium", max_length=16)
    weight: int = Field(default=1, ge=0, le=100)
    labels_json: list[str] = Field(default_factory=list)
    confidential: bool = False
    author_id: str | None = Field(default=None, max_length=36)
    assignee_id: str | None = Field(default=None, max_length=36)
    time_estimate_sec: int = Field(default=0, ge=0)
    time_spent_sec: int = Field(default=0, ge=0)
    blocked_by_codes_json: list[str] = Field(default_factory=list)
    due_date: str | None = None
    auto_triage: bool = False
    metadata_json: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_explicit_fields(self) -> IssueCreate:
        checks = (("issue_type", "issue_type"), ("state", "issue_state"), ("priority", "issue_priority"), ("severity", "issue_priority"))
        for attr, enum_key in checks:
            if attr in self.model_fields_set:
                _check_enum_value(getattr(self, attr), enum_key, attr)
        if "labels_json" in self.model_fields_set:
            self.labels_json = _clean_labels(self.labels_json)
        if "title" in self.model_fields_set and not self.title.strip():
            raise ValueError("Issue title cannot be blank")
        return self


class IssueUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    board_id: str | None = Field(default=None, max_length=36)
    epic_id: str | None = Field(default=None, max_length=36)
    milestone_id: str | None = Field(default=None, max_length=36)
    linked_trail_id: str | None = Field(default=None, max_length=36)
    worktree_id: str | None = Field(default=None, max_length=36)
    title: str | None = Field(default=None, max_length=240)
    description: str | None = Field(default=None, max_length=32000)
    issue_type: str | None = Field(default=None, max_length=24)
    state: str | None = Field(default=None, max_length=24)
    board_column: str | None = Field(default=None, max_length=48)
    priority: str | None = Field(default=None, max_length=16)
    severity: str | None = Field(default=None, max_length=16)
    weight: int | None = Field(default=None, ge=0, le=100)
    labels_json: list[str] | None = None
    confidential: bool | None = None
    assignee_id: str | None = Field(default=None, max_length=36)
    time_estimate_sec: int | None = Field(default=None, ge=0)
    time_spent_sec: int | None = Field(default=None, ge=0)
    blocked_by_codes_json: list[str] | None = None
    due_date: str | None = None
    metadata_json: dict[str, Any] | None = None
    force_transition: bool = False

    @model_validator(mode="after")
    def _validate_updates(self) -> IssueUpdate:
        checks = (("issue_type", "issue_type"), ("state", "issue_state"), ("priority", "issue_priority"), ("severity", "issue_priority"))
        for attr, enum_key in checks:
            val = getattr(self, attr)
            if attr in self.model_fields_set and val is not None:
                _check_enum_value(val, enum_key, attr)
        if "labels_json" in self.model_fields_set and self.labels_json is not None:
            self.labels_json = _clean_labels(self.labels_json)
        return self


class IssueBoardMoveRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    board_id: str | None = Field(default=None, max_length=36)
    issue_id: str | None = Field(default=None, max_length=36)
    target_column: str = Field(default="in_progress", max_length=48)
    allow_wip_override: bool = False


class IssueTriageRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str = ""
    description: str = ""
    existing_labels: list[str] = Field(default_factory=list)
    apply_changes: bool = False


class IssueBulkStateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    issue_ids: list[str] = Field(default_factory=list, max_length=100)
    target_state: str = Field(default="in_review", max_length=24)
    dry_run: bool = False
    force: bool = False

    @model_validator(mode="after")
    def _validate_state(self) -> IssueBulkStateRequest:
        _check_enum_value(self.target_state, "issue_state", "target_state")
        return self


class MergeTrainCarCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    trail_id: str | None = Field(default=None, max_length=36)
    batch_id: str | None = Field(default=None, max_length=36)
    pipeline_run_id: str | None = Field(default=None, max_length=36)
    worktree_id: str | None = Field(default=None, max_length=36)
    author_id: str | None = Field(default=None, max_length=36)
    car_code: str | None = Field(default=None, max_length=24)
    target_branch: str = Field(default="main", max_length=120)
    source_branch: str = Field(default="feat/train-car", max_length=180)
    source_sha: str = Field(default="", max_length=64)
    target_sha: str = Field(default="", max_length=64)
    status: str = Field(default="waiting", max_length=24)
    changed_files_json: list[str] = Field(default_factory=list)
    auto_merge_enabled: bool = True
    duration_seconds: float = Field(default=0.0, ge=0.0)
    min_eval_score: float = Field(default=70.0, ge=0.0, le=100.0)

    @model_validator(mode="after")
    def _validate_explicit_fields(self) -> MergeTrainCarCreate:
        if "status" in self.model_fields_set:
            _check_enum_value(self.status, "merge_train_status", "status")
        if "target_branch" in self.model_fields_set and (".." in self.target_branch or not self.target_branch.strip()):
            raise ValueError("Invalid target_branch")
        if "source_branch" in self.model_fields_set and (".." in self.source_branch or not self.source_branch.strip()):
            raise ValueError("Invalid source_branch")
        return self


class MergeTrainCarUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: str | None = Field(default=None, max_length=24)
    auto_merge_enabled: bool | None = None
    rebase_required: bool | None = None
    conflict_detected: bool | None = None
    eject_reason: str | None = Field(default=None, max_length=4000)
    duration_seconds: float | None = Field(default=None, ge=0.0)
    changed_files_json: list[str] | None = None
    force_transition: bool = False

    @model_validator(mode="after")
    def _validate_updates(self) -> MergeTrainCarUpdate:
        if "status" in self.model_fields_set and self.status is not None:
            _check_enum_value(self.status, "merge_train_status", "status")
        return self


class MergeTrainEjectRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    reason: str = Field(default="Speculative CI check failed", max_length=2000)
    base_sha: str = Field(default="", max_length=64)
    dry_run: bool = False


class MergeTrainAdvanceRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    target_branch: str = Field(default="main", max_length=120)
    base_sha: str = Field(default="", max_length=64)


class GitLabCiConfigCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    pipeline_run_id: str | None = Field(default=None, max_length=36)
    created_by: str | None = Field(default=None, max_length=36)
    config_code: str | None = Field(default=None, max_length=24)
    ref_name: str = Field(default="main", max_length=120)
    file_path: str = Field(default=".gitlab-ci.yml", max_length=256)
    raw_yaml: str = Field(
        default="stages:\n  - test\nunit_test:\n  stage: test\n  script:\n    - pytest\n",
        max_length=262144,
    )
    validation_status: str = Field(default="valid", max_length=24)
    is_active: bool = True
    compile_now: bool = True

    @model_validator(mode="after")
    def _validate_explicit_fields(self) -> GitLabCiConfigCreate:
        if "validation_status" in self.model_fields_set:
            _check_enum_value(self.validation_status, "ci_validation_status", "validation_status")
        if "file_path" in self.model_fields_set and (".." in self.file_path or not _SAFE_CI_FILE_RE.fullmatch(self.file_path.strip())):
            raise ValueError("file_path must be a safe .yml/.yaml repository path")
        return self


class GitLabCiConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ref_name: str | None = Field(default=None, max_length=120)
    file_path: str | None = Field(default=None, max_length=256)
    raw_yaml: str | None = Field(default=None, max_length=262144)
    is_active: bool | None = None
    recompile: bool = True

    @model_validator(mode="after")
    def _validate_updates(self) -> GitLabCiConfigUpdate:
        if "file_path" in self.model_fields_set and self.file_path is not None:
            if ".." in self.file_path or not _SAFE_CI_FILE_RE.fullmatch(self.file_path.strip()):
                raise ValueError("file_path must be a safe .yml/.yaml repository path")
        return self


class GitLabCiLintRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    raw_yaml: str = Field(
        default="stages:\n  - build\n  - test\nbuild_job:\n  stage: build\n  script:\n    - echo build\n",
        max_length=262144,
    )
    ref_name: str = Field(default="main", max_length=120)
    changed_files: list[str] = Field(default_factory=list)
    existing_files: list[str] = Field(default_factory=list)
    branches: list[str] = Field(default_factory=lambda: ["main", "feat/demo"])
    local_files: dict[str, str] = Field(default_factory=dict)


class GitLabCiIncludeCheckRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    url: str = Field(default="", max_length=2048)
    raw_yaml: str = Field(default="", max_length=65536)


class WikiPageCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    author_id: str | None = Field(default=None, max_length=36)
    slug: str | None = Field(default=None, max_length=240)
    title: str = Field(default="Untitled Wiki Page", max_length=240)
    format: str = Field(default="markdown", max_length=24)
    content: str = Field(default="# Documentation\n", max_length=131072)
    summary: str = Field(default="", max_length=280)
    parent_slug: str | None = Field(default=None, max_length=240)
    alias_slugs_json: list[str] = Field(default_factory=list)
    front_matter_json: dict[str, Any] = Field(default_factory=dict)
    is_home: bool = False
    is_archived: bool = False

    @model_validator(mode="after")
    def _validate_explicit_fields(self) -> WikiPageCreate:
        if "format" in self.model_fields_set:
            _check_enum_value(self.format, "wiki_format", "format")
        if "title" in self.model_fields_set and not self.title.strip():
            raise ValueError("Wiki page title cannot be blank")
        return self


class WikiPageUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str | None = Field(default=None, max_length=240)
    format: str | None = Field(default=None, max_length=24)
    content: str | None = Field(default=None, max_length=131072)
    summary: str | None = Field(default=None, max_length=280)
    parent_slug: str | None = Field(default=None, max_length=240)
    alias_slugs_json: list[str] | None = None
    front_matter_json: dict[str, Any] | None = None
    is_home: bool | None = None
    is_archived: bool | None = None
    last_editor_id: str | None = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def _validate_updates(self) -> WikiPageUpdate:
        if "format" in self.model_fields_set and self.format is not None:
            _check_enum_value(self.format, "wiki_format", "format")
        return self


class CodeSnippetCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    author_id: str | None = Field(default=None, max_length=36)
    snippet_code: str | None = Field(default=None, max_length=24)
    title: str = Field(default="Untitled Snippet", max_length=220)
    description: str = Field(default="", max_length=8000)
    file_name: str = Field(default="snippet.py", max_length=180)
    language: str = Field(default="python", max_length=40)
    content: str = Field(default="def main() -> None:\n    pass\n", max_length=131072)
    visibility: str = Field(default="internal", max_length=24)
    files_json: list[dict[str, Any]] = Field(default_factory=list)
    labels_json: list[str] = Field(default_factory=list)
    is_archived: bool = False

    @model_validator(mode="after")
    def _validate_explicit_fields(self) -> CodeSnippetCreate:
        if "visibility" in self.model_fields_set:
            _check_enum_value(self.visibility, "snippet_visibility", "visibility")
        if "labels_json" in self.model_fields_set:
            self.labels_json = _clean_labels(self.labels_json)
        if "file_name" in self.model_fields_set and (".." in self.file_name or "/" in self.file_name or "\\" in self.file_name):
            raise ValueError("file_name must be a safe basename without path separators")
        return self


class CodeSnippetUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str | None = Field(default=None, max_length=220)
    description: str | None = Field(default=None, max_length=8000)
    file_name: str | None = Field(default=None, max_length=180)
    language: str | None = Field(default=None, max_length=40)
    content: str | None = Field(default=None, max_length=131072)
    visibility: str | None = Field(default=None, max_length=24)
    files_json: list[dict[str, Any]] | None = None
    labels_json: list[str] | None = None
    is_archived: bool | None = None

    @model_validator(mode="after")
    def _validate_updates(self) -> CodeSnippetUpdate:
        if "visibility" in self.model_fields_set and self.visibility is not None:
            _check_enum_value(self.visibility, "snippet_visibility", "visibility")
        if "labels_json" in self.model_fields_set and self.labels_json is not None:
            self.labels_json = _clean_labels(self.labels_json)
        return self


class ContainerHelmArtifactCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    pipeline_run_id: str | None = Field(default=None, max_length=36)
    published_by: str | None = Field(default=None, max_length=36)
    artifact_code: str | None = Field(default=None, max_length=24)
    artifact_kind: str = Field(default="oci_image", max_length=24)
    repository_path: str | None = Field(default=None, max_length=220)
    tag: str = Field(default="latest", max_length=96)
    digest_sha256: str | None = Field(default=None, max_length=80)
    media_type: str = Field(default="application/vnd.oci.image.manifest.v1+json", max_length=120)
    architecture: str = Field(default="amd64", max_length=32)
    os_name: str = Field(default="linux", max_length=32)
    size_bytes: int = Field(default=0, ge=0)
    layer_count: int = Field(default=1, ge=0)
    manifest_json: dict[str, Any] = Field(default_factory=dict)
    chart_metadata_json: dict[str, Any] = Field(default_factory=dict)
    vuln_critical: int = Field(default=0, ge=0)
    vuln_high: int = Field(default=0, ge=0)
    vuln_medium: int = Field(default=0, ge=0)
    vuln_low: int = Field(default=0, ge=0)
    signature_status: str = Field(default="unsigned", max_length=24)
    sbom_uri: str = Field(default="", max_length=512)
    is_immutable: bool = False

    @model_validator(mode="after")
    def _validate_explicit_fields(self) -> ContainerHelmArtifactCreate:
        if "artifact_kind" in self.model_fields_set:
            _check_enum_value(self.artifact_kind, "artifact_kind", "artifact_kind")
        if "signature_status" in self.model_fields_set:
            _check_enum_value(self.signature_status, "artifact_signature_status", "signature_status")
        if "repository_path" in self.model_fields_set and self.repository_path is not None:
            path, tag = validate_oci_repo_and_tag(self.repository_path, self.tag)
            self.repository_path = path
            self.tag = tag
        if "digest_sha256" in self.model_fields_set and self.digest_sha256 and not _SAFE_DIGEST_RE.fullmatch(self.digest_sha256.strip()):
            raise ValueError("digest_sha256 must be a hex digest optionally prefixed with sha256:")
        return self


class ContainerHelmArtifactUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    vuln_critical: int | None = Field(default=None, ge=0)
    vuln_high: int | None = Field(default=None, ge=0)
    vuln_medium: int | None = Field(default=None, ge=0)
    vuln_low: int | None = Field(default=None, ge=0)
    signature_status: str | None = Field(default=None, max_length=24)
    sbom_uri: str | None = Field(default=None, max_length=512)
    is_immutable: bool | None = None
    manifest_json: dict[str, Any] | None = None
    chart_metadata_json: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _validate_updates(self) -> ContainerHelmArtifactUpdate:
        if "signature_status" in self.model_fields_set and self.signature_status is not None:
            _check_enum_value(self.signature_status, "artifact_signature_status", "signature_status")
        return self


class AgentFlowRunCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    issue_id: str | None = Field(default=None, max_length=36)
    trail_id: str | None = Field(default=None, max_length=36)
    worktree_id: str | None = Field(default=None, max_length=36)
    session_id: str | None = Field(default=None, max_length=36)
    pipeline_run_id: str | None = Field(default=None, max_length=36)
    merge_train_car_id: str | None = Field(default=None, max_length=36)
    triggered_by: str | None = Field(default=None, max_length=36)
    flow_code: str | None = Field(default=None, max_length=24)
    flow_kind: str = Field(default="issue_to_merge_train", max_length=32)
    current_stage: str = Field(default="issue", max_length=32)
    status: str = Field(default="queued", max_length=24)
    branch_name: str = Field(default="", max_length=180)
    max_budget_usd: float = Field(default=5.0, ge=0.0, le=500.0)
    max_tokens: int = Field(default=200000, ge=0, le=10000000)
    max_steps: int = Field(default=24, ge=1, le=200)
    rollback_ref: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def _validate_explicit_fields(self) -> AgentFlowRunCreate:
        if "current_stage" in self.model_fields_set:
            _check_enum_value(self.current_stage, "agent_flow_stage", "current_stage")
        if "status" in self.model_fields_set:
            _check_enum_value(self.status, "agent_flow_status", "status")
        return self


class AgentFlowRunUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    branch_name: str | None = Field(default=None, max_length=180)
    patch_diff: str | None = Field(default=None, max_length=262144)
    max_budget_usd: float | None = Field(default=None, ge=0.0, le=500.0)
    max_tokens: int | None = Field(default=None, ge=0, le=10000000)
    max_steps: int | None = Field(default=None, ge=1, le=200)
    rollback_ref: str | None = Field(default=None, max_length=120)
    error_summary: str | None = Field(default=None, max_length=4000)


class AgentFlowAdvanceRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    target_stage: str = Field(default="plan", max_length=32)
    note: str = Field(default="", max_length=1000)
    delta_usd: float = Field(default=0.0, ge=0.0)
    delta_tokens: int = Field(default=0, ge=0)
    patch_diff: str | None = Field(default=None, max_length=262144)
    worktree_id: str | None = Field(default=None, max_length=36)
    trail_id: str | None = Field(default=None, max_length=36)
    merge_train_car_id: str | None = Field(default=None, max_length=36)
    min_gate_score: float = Field(default=70.0, ge=0.0, le=100.0)

    @model_validator(mode="after")
    def _validate_stage(self) -> AgentFlowAdvanceRequest:
        _check_enum_value(self.target_stage, "agent_flow_stage", "target_stage")
        return self


class AgentFlowRollbackRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    reason: str = Field(default="Manual operator rollback", max_length=2000)
    target_checkpoint_id: str | None = Field(default=None, max_length=64)


class AgentFlowUsageRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    delta_usd: float = Field(default=0.0, ge=0.0)
    delta_tokens: int = Field(default=0, ge=0)
    delta_steps: int = Field(default=1, ge=0)
    auto_rollback_on_exceed: bool = False
