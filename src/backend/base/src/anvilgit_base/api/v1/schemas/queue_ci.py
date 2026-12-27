"""Pydantic v2 schemas for diff stacks, change IDs, merge queue, bors-ng batches, bisection, conflicts, CI DAG, artifacts, and package registry."""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from anvilgit_base.db.models import DOMAIN_STATUS_ENUMS

MAX_STACK_DEPTH = 5


class StackStatus(str, Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    CI_RUNNING = "ci_running"
    QUEUED = "queued"
    MERGED = "merged"
    ABANDONED = "abandoned"


class BatchStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    BISECTING = "bisecting"
    MERGED = "merged"
    FAILED = "failed"
    PARTIAL = "partial"


class QueueItemStatus(str, Enum):
    WAITING = "waiting"
    BATCHED = "batched"
    BISECTING = "bisecting"
    MERGED = "merged"
    EJECTED = "ejected"
    CANCELLED = "cancelled"


class BisectStatus(str, Enum):
    RUNNING = "running"
    CULPRIT_FOUND = "culprit_found"
    INCONCLUSIVE = "inconclusive"
    ABORTED = "aborted"


class ConflictStatus(str, Enum):
    UNRESOLVED = "unresolved"
    AUTO_RESOLVED = "auto_resolved"
    MANUAL_RESOLVED = "manual_resolved"
    WAIVED = "waived"


class PipelineStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


class RunnerStatus(str, Enum):
    ONLINE = "online"
    BUSY = "busy"
    DRAINING = "draining"
    OFFLINE = "offline"


class Ecosystem(str, Enum):
    PYPI = "pypi"
    NPM = "npm"
    OCI = "oci"
    CARGO = "cargo"
    GENERIC = "generic"


assert tuple(x.value for x in StackStatus) == DOMAIN_STATUS_ENUMS["stack_status"]
assert tuple(x.value for x in BatchStatus) == DOMAIN_STATUS_ENUMS["batch_status"]
assert tuple(x.value for x in QueueItemStatus) == DOMAIN_STATUS_ENUMS["queue_item_status"]
assert tuple(x.value for x in BisectStatus) == DOMAIN_STATUS_ENUMS["bisect_status"]
assert tuple(x.value for x in ConflictStatus) == DOMAIN_STATUS_ENUMS["conflict_status"]
assert tuple(x.value for x in PipelineStatus) == DOMAIN_STATUS_ENUMS["pipeline_status"]
assert tuple(x.value for x in RunnerStatus) == DOMAIN_STATUS_ENUMS["runner_status"]
assert tuple(x.value for x in Ecosystem) == DOMAIN_STATUS_ENUMS["ecosystem"]

STACK_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"active", "abandoned"}),
    "active": frozenset({"ci_running", "queued", "abandoned"}),
    "ci_running": frozenset({"active", "queued", "abandoned"}),
    "queued": frozenset({"merged", "active", "abandoned"}),
    "merged": frozenset(),
    "abandoned": frozenset({"draft"}),
}

BATCH_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "failed"}),
    "running": frozenset({"merged", "bisecting", "failed"}),
    "bisecting": frozenset({"partial", "failed", "merged"}),
    "partial": frozenset({"merged", "failed"}),
    "merged": frozenset(),
    "failed": frozenset({"queued"}),
}

QUEUE_ITEM_TRANSITIONS: dict[str, frozenset[str]] = {
    "waiting": frozenset({"batched", "cancelled"}),
    "batched": frozenset({"bisecting", "merged", "ejected", "waiting"}),
    "bisecting": frozenset({"merged", "ejected", "waiting"}),
    "merged": frozenset(),
    "ejected": frozenset({"waiting", "cancelled"}),
    "cancelled": frozenset({"waiting"}),
}

PIPELINE_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "cancelled", "skipped"}),
    "running": frozenset({"passed", "failed", "cancelled"}),
    "passed": frozenset(),
    "failed": frozenset({"queued"}),
    "cancelled": frozenset({"queued"}),
    "skipped": frozenset({"queued"}),
}

_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+][A-Za-z0-9.-]+)?$")
SELECTIVE_TRIGGER_MODES = frozenset({"stack-fast", "selective_stack"})
FULL_TRIGGER_MODES = frozenset({"merge-queue", "merge_queue", "nightly", "release"})


def validate_stack_depth(depth: int, limit: int = MAX_STACK_DEPTH) -> bool:
    """Return True when stack depth falls within hard AnvilGit bounds (1..5)."""
    return 1 <= depth <= min(limit, MAX_STACK_DEPTH)


def compute_bisect_midpoint(left: int, right: int) -> int:
    """Calculate midpoint index for speculative binary bisection over [left, right]."""
    if right < left:
        raise ValueError("right bound must be >= left bound")
    return left + ((right - left) // 2)


def classify_trigger_profile(trigger_mode: str) -> str:
    """Map CI trigger mode into fast selective or full merge-queue execution class."""
    key = trigger_mode.strip().lower()
    if key in SELECTIVE_TRIGGER_MODES:
        return "stack-fast"
    if key in FULL_TRIGGER_MODES:
        return "merge-queue"
    return "standard"


def parse_semver_key(version: str) -> tuple[int, int, int, int]:
    """Parse semver string into sortable tuple (major, minor, patch, is_stable)."""
    m = _SEMVER_RE.match((version or "").strip())
    if not m:
        return (0, 0, 0, 0)
    is_stable = 0 if "-" in version else 1
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), is_stable)


def compute_runner_headroom(cpu_cores: int, memory_mb: int, active_jobs: int) -> dict[str, Any]:
    """Estimate remaining concurrent job slots for a CI runner."""
    max_slots = max(1, min(cpu_cores, memory_mb // 2048 or 1))
    available = max(0, max_slots - active_jobs)
    return {"max_slots": max_slots, "available_slots": available, "saturated": available == 0}


class QueueCiPageMeta(BaseModel):
    model_config = ConfigDict(extra="ignore")
    total: int = 0
    limit: int = 50
    offset: int = 0
    has_more: bool = False


class DiffStackCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    stack_code: str | None = Field(default=None, max_length=24)
    title: str | None = Field(default=None, max_length=200)
    base_branch: str = Field(default="main", max_length=120)
    depth: int = Field(default=1, ge=1)
    max_depth: int = Field(default=MAX_STACK_DEPTH, ge=1)
    status: StackStatus = StackStatus.DRAFT
    auto_rebase: bool = True
    owner_id: str | None = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def _validate_stack_bounds(self) -> DiffStackCreate:
        fields = self.model_fields_set
        if "depth" in fields and "max_depth" in fields and self.depth > self.max_depth:
            raise ValueError(f"depth ({self.depth}) cannot exceed max_depth ({self.max_depth})")
        if "max_depth" in fields and self.max_depth > MAX_STACK_DEPTH:
            raise ValueError(f"max_depth cannot exceed hard limit {MAX_STACK_DEPTH}")
        if "depth" in fields and self.depth > MAX_STACK_DEPTH:
            raise ValueError(f"stack depth cannot exceed hard limit {MAX_STACK_DEPTH}")
        return self


class DiffStackUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str | None = Field(default=None, max_length=200)
    base_branch: str | None = Field(default=None, max_length=120)
    depth: int | None = Field(default=None, ge=1)
    max_depth: int | None = Field(default=None, ge=1)
    status: StackStatus | None = None
    auto_rebase: bool | None = None


class DiffStackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    stack_code: str
    title: str
    base_branch: str
    depth: int
    max_depth: int
    status: str
    auto_rebase: bool
    owner_id: str | None = None
    created_at: datetime
    updated_at: datetime


class DiffStackListResponse(QueueCiPageMeta):
    items: list[DiffStackResponse] = Field(default_factory=list)


class StackLayerCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    stack_id: str | None = Field(default=None, max_length=36)
    trail_id: str | None = Field(default=None, max_length=36)
    layer_order: int | None = Field(default=None, ge=1)
    branch_name: str | None = Field(default=None, max_length=180)
    commit_sha: str = Field(default="", max_length=64)
    change_id: str | None = Field(default=None, max_length=32)
    title: str | None = Field(default=None, max_length=200)
    ci_status: str = Field(default="pending", max_length=24)
    gate_status: str = Field(default="pending", max_length=24)

    @model_validator(mode="after")
    def _validate_layer_order(self) -> StackLayerCreate:
        if "layer_order" in self.model_fields_set and self.layer_order is not None:
            if self.layer_order > MAX_STACK_DEPTH:
                raise ValueError(f"layer_order cannot exceed MAX_STACK_DEPTH={MAX_STACK_DEPTH}")
        return self


class StackLayerUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    layer_order: int | None = Field(default=None, ge=1)
    branch_name: str | None = Field(default=None, max_length=180)
    commit_sha: str | None = Field(default=None, max_length=64)
    title: str | None = Field(default=None, max_length=200)
    ci_status: str | None = Field(default=None, max_length=24)
    gate_status: str | None = Field(default=None, max_length=24)


class StackLayerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    stack_id: str
    trail_id: str | None = None
    layer_order: int
    branch_name: str
    commit_sha: str
    change_id: str
    title: str
    ci_status: str
    gate_status: str
    created_at: datetime


class StackLayerListResponse(QueueCiPageMeta):
    items: list[StackLayerResponse] = Field(default_factory=list)


class ChangeIdRecordCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    change_id: str | None = Field(default=None, max_length=32)
    current_sha: str | None = Field(default=None, max_length=64)
    previous_shas_json: list[str] = Field(default_factory=list)
    parent_change_id: str | None = Field(default=None, max_length=32)
    description: str = Field(default="", max_length=280)
    rewrite_count: int = Field(default=0, ge=0)
    is_divergent: bool = False

    @model_validator(mode="after")
    def _validate_change_parent(self) -> ChangeIdRecordCreate:
        fields = self.model_fields_set
        if "change_id" in fields and "parent_change_id" in fields:
            if self.change_id and self.parent_change_id == self.change_id:
                raise ValueError("change_id cannot reference itself as parent_change_id")
        return self


class ChangeIdRecordUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    current_sha: str | None = Field(default=None, max_length=64)
    parent_change_id: str | None = Field(default=None, max_length=32)
    description: str | None = Field(default=None, max_length=280)
    is_divergent: bool | None = None


class ChangeIdRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    change_id: str
    current_sha: str
    previous_shas_json: list[str]
    parent_change_id: str | None = None
    description: str
    rewrite_count: int
    is_divergent: bool
    created_at: datetime
    updated_at: datetime


class ChangeIdRecordListResponse(QueueCiPageMeta):
    items: list[ChangeIdRecordResponse] = Field(default_factory=list)


class MergeBatchCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    batch_code: str | None = Field(default=None, max_length=24)
    target_branch: str = Field(default="main", max_length=120)
    base_sha: str = Field(default="", max_length=64)
    speculative_sha: str | None = Field(default=None, max_length=64)
    status: BatchStatus = BatchStatus.QUEUED
    item_count: int = Field(default=0, ge=0)
    bisect_depth: int = Field(default=0, ge=0)
    failure_summary: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def _validate_batch_state(self) -> MergeBatchCreate:
        fields = self.model_fields_set
        if "status" in fields and "bisect_depth" in fields:
            if self.status == BatchStatus.MERGED and self.bisect_depth > 16:
                raise ValueError("bisect_depth exceeds sanity limit for merged batch")
        return self


class MergeBatchUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    speculative_sha: str | None = Field(default=None, max_length=64)
    status: BatchStatus | None = None
    item_count: int | None = Field(default=None, ge=0)
    bisect_depth: int | None = Field(default=None, ge=0)
    failure_summary: str | None = Field(default=None, max_length=4000)


class MergeBatchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    batch_code: str
    target_branch: str
    base_sha: str
    speculative_sha: str | None = None
    status: str
    item_count: int
    bisect_depth: int
    failure_summary: str
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


class MergeBatchListResponse(QueueCiPageMeta):
    items: list[MergeBatchResponse] = Field(default_factory=list)


class MergeQueueItemCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    trail_id: str | None = Field(default=None, max_length=36)
    stack_id: str | None = Field(default=None, max_length=36)
    batch_id: str | None = Field(default=None, max_length=36)
    target_branch: str = Field(default="main", max_length=120)
    priority: int = Field(default=100, ge=0, le=1000)
    position: int = Field(default=1, ge=1)
    status: QueueItemStatus = QueueItemStatus.WAITING
    is_culprit: bool = False
    enqueued_by: str | None = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def _validate_queue_item(self) -> MergeQueueItemCreate:
        fields = self.model_fields_set
        if "status" in fields and "is_culprit" in fields:
            if self.status == QueueItemStatus.MERGED and self.is_culprit:
                raise ValueError("Culprit item cannot be created in merged state")
        return self


class MergeQueueItemUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    batch_id: str | None = Field(default=None, max_length=36)
    priority: int | None = Field(default=None, ge=0, le=1000)
    position: int | None = Field(default=None, ge=1)
    status: QueueItemStatus | None = None
    is_culprit: bool | None = None
    lock_token: str | None = None
    expected_status: QueueItemStatus | None = None
    expected_position: int | None = None


class MergeQueueItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    trail_id: str | None = None
    stack_id: str | None = None
    batch_id: str | None = None
    target_branch: str
    priority: int
    position: int
    status: str
    is_culprit: bool
    enqueued_by: str | None = None
    enqueued_at: datetime
    resolved_at: datetime | None = None
    lock_token: str = ""


class MergeQueueItemListResponse(QueueCiPageMeta):
    items: list[MergeQueueItemResponse] = Field(default_factory=list)


class BisectRunCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    batch_id: str | None = Field(default=None, max_length=36)
    bisect_code: str | None = Field(default=None, max_length=24)
    status: BisectStatus = BisectStatus.RUNNING
    steps_json: list[dict[str, Any]] = Field(default_factory=list)
    culprit_item_id: str | None = Field(default=None, max_length=36)
    left_branch_passed: bool | None = None
    right_branch_passed: bool | None = None
    iterations: int = Field(default=0, ge=0)
    summary: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def _validate_bisect_create(self) -> BisectRunCreate:
        fields = self.model_fields_set
        if "left_branch_passed" in fields and "right_branch_passed" in fields:
            if self.left_branch_passed is True and self.right_branch_passed is True and self.status == BisectStatus.CULPRIT_FOUND:
                raise ValueError("culprit_found conflicts with both left and right branches passing")
        return self


class BisectRunUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: BisectStatus | None = None
    culprit_item_id: str | None = Field(default=None, max_length=36)
    left_branch_passed: bool | None = None
    right_branch_passed: bool | None = None
    iterations: int | None = Field(default=None, ge=0)
    summary: str | None = Field(default=None, max_length=4000)


class BisectRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    batch_id: str
    bisect_code: str
    status: str
    steps_json: list[dict[str, Any]]
    culprit_item_id: str | None = None
    left_branch_passed: bool | None = None
    right_branch_passed: bool | None = None
    iterations: int
    summary: str
    created_at: datetime
    completed_at: datetime | None = None


class BisectRunListResponse(QueueCiPageMeta):
    items: list[BisectRunResponse] = Field(default_factory=list)


class ConflictResolutionCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    trail_id: str | None = Field(default=None, max_length=36)
    stack_layer_id: str | None = Field(default=None, max_length=36)
    file_path: str | None = Field(default=None, max_length=512)
    strategy: Literal["manual", "ours", "theirs", "union", "auto_ast"] = "manual"
    status: ConflictStatus = ConflictStatus.UNRESOLVED
    base_content: str = ""
    ours_content: str = ""
    theirs_content: str = ""
    resolved_content: str = ""
    resolved_by: str | None = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def _validate_conflict_create(self) -> ConflictResolutionCreate:
        fields = self.model_fields_set
        if "file_path" in fields and self.file_path is not None and ".." in self.file_path.split("/"):
            raise ValueError("file_path must not traverse parent directories")
        return self


class ConflictResolutionUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    strategy: Literal["manual", "ours", "theirs", "union", "auto_ast"] | None = None
    status: ConflictStatus | None = None
    resolved_content: str | None = None
    resolved_by: str | None = Field(default=None, max_length=36)


class ConflictResolutionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    trail_id: str | None = None
    stack_layer_id: str | None = None
    file_path: str
    strategy: str
    status: str
    base_content: str
    ours_content: str
    theirs_content: str
    resolved_content: str
    resolved_by: str | None = None
    created_at: datetime
    resolved_at: datetime | None = None


class ConflictResolutionListResponse(QueueCiPageMeta):
    items: list[ConflictResolutionResponse] = Field(default_factory=list)


class CiRunnerCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    name: str | None = Field(default=None, max_length=120)
    runner_kind: str = Field(default="ephemeral_firecracker", max_length=32)
    labels_json: list[str] = Field(default_factory=list)
    status: RunnerStatus = RunnerStatus.ONLINE
    cpu_cores: int = Field(default=4, ge=1, le=256)
    memory_mb: int = Field(default=8192, ge=512, le=1048576)
    active_jobs: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _validate_runner_create(self) -> CiRunnerCreate:
        fields = self.model_fields_set
        if "status" in fields and "active_jobs" in fields:
            if self.status == RunnerStatus.OFFLINE and self.active_jobs > 0:
                raise ValueError("offline runner cannot report active_jobs > 0")
        return self


class CiRunnerUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    labels_json: list[str] | None = None
    status: RunnerStatus | None = None
    cpu_cores: int | None = Field(default=None, ge=1, le=256)
    memory_mb: int | None = Field(default=None, ge=512, le=1048576)
    active_jobs: int | None = Field(default=None, ge=0)


class CiRunnerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    org_id: str
    name: str
    runner_kind: str
    labels_json: list[str]
    status: str
    cpu_cores: int
    memory_mb: int
    active_jobs: int
    last_heartbeat_at: datetime
    created_at: datetime


class CiRunnerListResponse(QueueCiPageMeta):
    items: list[CiRunnerResponse] = Field(default_factory=list)


class PipelineRunCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    trail_id: str | None = Field(default=None, max_length=36)
    batch_id: str | None = Field(default=None, max_length=36)
    run_code: str | None = Field(default=None, max_length=24)
    trigger_mode: str = Field(default="stack-fast", max_length=32)
    branch_name: str = Field(default="main", max_length=180)
    commit_sha: str = Field(default="", max_length=64)
    status: PipelineStatus = PipelineStatus.QUEUED
    dag_spec_json: dict[str, Any] = Field(default_factory=dict)
    duration_seconds: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def _validate_pipeline_mode(self) -> PipelineRunCreate:
        fields = self.model_fields_set
        if "trigger_mode" in fields and "batch_id" in fields:
            if self.trigger_mode == "stack-fast" and self.batch_id is not None:
                raise ValueError("stack-fast mode cannot be bound to a merge batch")
        return self


class PipelineRunUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: PipelineStatus | None = None
    dag_spec_json: dict[str, Any] | None = None
    duration_seconds: float | None = Field(default=None, ge=0.0)


class PipelineRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    trail_id: str | None = None
    batch_id: str | None = None
    run_code: str
    trigger_mode: str
    branch_name: str
    commit_sha: str
    status: str
    dag_spec_json: dict[str, Any]
    duration_seconds: float
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


class PipelineRunListResponse(QueueCiPageMeta):
    items: list[PipelineRunResponse] = Field(default_factory=list)


class PipelineStageCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    pipeline_run_id: str | None = Field(default=None, max_length=36)
    name: str | None = Field(default=None, max_length=96)
    stage_order: int = Field(default=1, ge=1)
    depends_on_json: list[str] = Field(default_factory=list)
    status: PipelineStatus = PipelineStatus.QUEUED
    is_skipped: bool = False
    duration_seconds: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def _validate_stage_deps(self) -> PipelineStageCreate:
        fields = self.model_fields_set
        if "name" in fields and "depends_on_json" in fields and self.name in self.depends_on_json:
            raise ValueError("stage cannot depend on itself")
        return self


class PipelineStageUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    stage_order: int | None = Field(default=None, ge=1)
    depends_on_json: list[str] | None = None
    status: PipelineStatus | None = None
    is_skipped: bool | None = None
    duration_seconds: float | None = Field(default=None, ge=0.0)


class PipelineStageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    pipeline_run_id: str
    name: str
    stage_order: int
    depends_on_json: list[str]
    status: str
    is_skipped: bool
    duration_seconds: float
    created_at: datetime


class PipelineStageListResponse(QueueCiPageMeta):
    items: list[PipelineStageResponse] = Field(default_factory=list)


class PipelineJobCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    stage_id: str | None = Field(default=None, max_length=36)
    runner_id: str | None = Field(default=None, max_length=36)
    name: str | None = Field(default=None, max_length=120)
    command: str = Field(default="", max_length=512)
    status: PipelineStatus = PipelineStatus.QUEUED
    exit_code: int | None = None
    log_excerpt: str = Field(default="", max_length=16000)
    duration_seconds: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def _validate_job_exit(self) -> PipelineJobCreate:
        fields = self.model_fields_set
        if "status" in fields and "exit_code" in fields:
            if self.status == PipelineStatus.PASSED and self.exit_code not in (None, 0):
                raise ValueError("passed job cannot have non-zero exit_code")
        return self


class PipelineJobUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    runner_id: str | None = Field(default=None, max_length=36)
    status: PipelineStatus | None = None
    exit_code: int | None = None
    log_excerpt: str | None = Field(default=None, max_length=16000)
    duration_seconds: float | None = Field(default=None, ge=0.0)


class PipelineJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    stage_id: str
    runner_id: str | None = None
    name: str
    command: str
    status: str
    exit_code: int | None = None
    log_excerpt: str
    duration_seconds: float
    started_at: datetime | None = None
    completed_at: datetime | None = None


class PipelineJobListResponse(QueueCiPageMeta):
    items: list[PipelineJobResponse] = Field(default_factory=list)


class ArtifactRecordCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    pipeline_run_id: str | None = Field(default=None, max_length=36)
    name: str | None = Field(default=None, max_length=180)
    artifact_type: str = Field(default="build_bundle", max_length=32)
    digest_sha256: str = Field(default="", max_length=64)
    size_bytes: int = Field(default=0, ge=0)
    storage_uri: str = Field(default="", max_length=512)
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_artifact_digest(self) -> ArtifactRecordCreate:
        if "digest_sha256" in self.model_fields_set and self.digest_sha256:
            if not re.fullmatch(r"[0-9a-fA-F]{64}", self.digest_sha256):
                raise ValueError("digest_sha256 must be 64 hexadecimal characters")
        return self


class ArtifactRecordUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    artifact_type: str | None = Field(default=None, max_length=32)
    storage_uri: str | None = Field(default=None, max_length=512)
    expires_at: datetime | None = None


class ArtifactRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    pipeline_run_id: str
    name: str
    artifact_type: str
    digest_sha256: str
    size_bytes: int
    storage_uri: str
    expires_at: datetime | None = None
    created_at: datetime


class ArtifactRecordListResponse(QueueCiPageMeta):
    items: list[ArtifactRecordResponse] = Field(default_factory=list)


class PackageRecordCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    ecosystem: Ecosystem = Ecosystem.PYPI
    name: str | None = Field(default=None, max_length=160)
    description: str = Field(default="", max_length=4000)
    latest_version: str = Field(default="0.1.0", max_length=64)
    download_count: int = Field(default=0, ge=0)
    is_public: bool = False

    @model_validator(mode="after")
    def _validate_pkg_name(self) -> PackageRecordCreate:
        if "name" in self.model_fields_set and self.name is not None:
            if not self.name.strip() or ".." in self.name:
                raise ValueError("package name must be non-empty without '..'")
        return self


class PackageRecordUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    description: str | None = Field(default=None, max_length=4000)
    latest_version: str | None = Field(default=None, max_length=64)
    is_public: bool | None = None


class PackageRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    org_id: str
    repo_id: str | None = None
    ecosystem: str
    name: str
    description: str
    latest_version: str
    download_count: int
    is_public: bool
    created_at: datetime


class PackageRecordListResponse(QueueCiPageMeta):
    items: list[PackageRecordResponse] = Field(default_factory=list)


class PackageVersionCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    package_id: str | None = Field(default=None, max_length=36)
    version: str | None = Field(default=None, max_length=64)
    digest_sha256: str = Field(default="", max_length=64)
    size_bytes: int = Field(default=0, ge=0)
    commit_sha: str = Field(default="", max_length=64)
    is_yanked: bool = False
    metadata_json: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_version_digest(self) -> PackageVersionCreate:
        if "digest_sha256" in self.model_fields_set and self.digest_sha256:
            if not re.fullmatch(r"[0-9a-fA-F]{64}", self.digest_sha256):
                raise ValueError("package version digest_sha256 must be 64 hex chars")
        return self


class PackageVersionUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    is_yanked: bool | None = None
    metadata_json: dict[str, Any] | None = None


class PackageVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    package_id: str
    version: str
    digest_sha256: str
    size_bytes: int
    commit_sha: str
    is_yanked: bool
    metadata_json: dict[str, Any]
    published_at: datetime


class PackageVersionListResponse(QueueCiPageMeta):
    items: list[PackageVersionResponse] = Field(default_factory=list)


__all__ = [
    "ArtifactRecordCreate", "ArtifactRecordListResponse", "ArtifactRecordResponse", "ArtifactRecordUpdate",
    "BATCH_TRANSITIONS", "BatchStatus", "BisectRunCreate", "BisectRunListResponse", "BisectRunResponse",
    "BisectRunUpdate", "BisectStatus", "ChangeIdRecordCreate", "ChangeIdRecordListResponse",
    "ChangeIdRecordResponse", "ChangeIdRecordUpdate", "CiRunnerCreate", "CiRunnerListResponse",
    "CiRunnerResponse", "CiRunnerUpdate", "ConflictResolutionCreate", "ConflictResolutionListResponse",
    "ConflictResolutionResponse", "ConflictResolutionUpdate", "ConflictStatus", "DiffStackCreate",
    "DiffStackListResponse", "DiffStackResponse", "DiffStackUpdate", "Ecosystem", "MAX_STACK_DEPTH",
    "MergeBatchCreate", "MergeBatchListResponse", "MergeBatchResponse", "MergeBatchUpdate",
    "MergeQueueItemCreate", "MergeQueueItemListResponse", "MergeQueueItemResponse", "MergeQueueItemUpdate",
    "PIPELINE_TRANSITIONS", "PackageRecordCreate", "PackageRecordListResponse", "PackageRecordResponse",
    "PackageRecordUpdate", "PackageVersionCreate", "PackageVersionListResponse", "PackageVersionResponse",
    "PackageVersionUpdate", "PipelineJobCreate", "PipelineJobListResponse", "PipelineJobResponse",
    "PipelineJobUpdate", "PipelineRunCreate", "PipelineRunListResponse", "PipelineRunResponse",
    "PipelineRunUpdate", "PipelineStageCreate", "PipelineStageListResponse", "PipelineStageResponse",
    "PipelineStageUpdate", "PipelineStatus", "QUEUE_ITEM_TRANSITIONS", "QueueCiPageMeta",
    "QueueItemStatus", "RunnerStatus", "STACK_TRANSITIONS", "StackLayerCreate", "StackLayerListResponse",
    "StackLayerResponse", "StackLayerUpdate", "StackStatus", "classify_trigger_profile",
    "compute_bisect_midpoint", "compute_runner_headroom", "parse_semver_key", "validate_stack_depth",
]
