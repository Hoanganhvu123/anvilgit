"""Pydantic v2 schemas for repositories, branches, commits, tags, worktrees, and branch protection rules."""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from fnmatch import fnmatchcase
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from anvilgit_base.db.models import DOMAIN_STATUS_ENUMS


class WorktreeStatus(str, Enum):
    """Canonical worktree lifecycle status synced with db/models.py."""

    ACTIVE = "active"
    LOCKED = "locked"
    STALE = "stale"
    REMOVED = "removed"


RepoVisibility = Literal["private", "internal", "public"]
ObjectFormat = Literal["sha1", "sha256"]
TagType = Literal["annotated", "lightweight"]
HookDecision = Literal["allow", "warn", "block"]

assert tuple(s.value for s in WorktreeStatus) == DOMAIN_STATUS_ENUMS["worktree_status"]

WORKTREE_TRANSITIONS: dict[str, frozenset[str]] = {
    "active": frozenset({"locked", "stale", "removed"}),
    "locked": frozenset({"active", "stale"}),
    "stale": frozenset({"active", "removed"}),
    "removed": frozenset(),
}

_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
_FORBIDDEN_REF_TOKENS = ("..", "@{", "//", "\\", " ", "~", "^", ":", "?", "*", "[")


def is_valid_git_ref_name(name: str) -> bool:
    """Validate branch/tag ref name according to simplified git-check-ref-format rules."""
    if not name or name.startswith("/") or name.endswith("/") or name.endswith(".") or name.endswith(".lock"):
        return False
    return not any(tok in name for tok in _FORBIDDEN_REF_TOKENS)


def is_valid_hex_sha(sha: str) -> bool:
    """Check short or full SHA-1/SHA-256 hexadecimal commit digest."""
    return bool(_SHA_RE.fullmatch(sha or ""))


def classify_commit_churn(additions: int, deletions: int, files_changed: int) -> str:
    """Bucket commit diff size into reviewable bands."""
    total_lines = max(0, additions) + max(0, deletions)
    if total_lines <= 30 and files_changed <= 2:
        return "trivial"
    if total_lines <= 200 and files_changed <= 8:
        return "small"
    if total_lines <= 750 and files_changed <= 25:
        return "medium"
    return "large"


def match_branch_protection_pattern(branch_name: str, pattern: str) -> bool:
    """Match a branch name against a git protection glob pattern."""
    clean_branch = branch_name.removeprefix("refs/heads/")
    clean_pattern = pattern.removeprefix("refs/heads/")
    return fnmatchcase(clean_branch, clean_pattern)


def normalize_glob_list(patterns: list[str]) -> list[str]:
    """Deduplicate and strip whitespace from glob pattern lists."""
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in patterns:
        token = raw.strip().replace("\\", "/")
        if token and token not in seen:
            seen.add(token)
            ordered.append(token)
    return ordered


class GitPageMeta(BaseModel):
    model_config = ConfigDict(extra="ignore")
    total: int = 0
    limit: int = 50
    offset: int = 0
    has_more: bool = False


class RepositoryCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    slug: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, max_length=120)
    description: str = Field(default="", max_length=2000)
    visibility: RepoVisibility = "private"
    default_branch: str = Field(default="main", max_length=64)
    object_format: ObjectFormat = "sha1"
    disk_path: str = Field(default="", max_length=512)
    language: str = Field(default="python", max_length=48)
    size_kb: int = Field(default=0, ge=0)
    is_archived: bool = False
    max_stack_depth: int = Field(default=5, ge=1, le=5)
    created_by: str | None = Field(default=None, max_length=36)
    init_bare_repo: bool = True

    @model_validator(mode="after")
    def _validate_repository_create(self) -> RepositoryCreate:
        fields = self.model_fields_set
        if "default_branch" in fields and not is_valid_git_ref_name(self.default_branch):
            raise ValueError(f"Invalid default_branch ref name: {self.default_branch!r}")
        if "slug" in fields and self.slug is not None:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", self.slug) or ".." in self.slug:
                raise ValueError("Repository slug must match URL-safe pattern")
        if "visibility" in fields and "is_archived" in fields:
            if self.visibility == "public" and self.is_archived and not (self.slug or self.name):
                raise ValueError("Archived public repository requires slug or name when explicitly set")
        return self


class RepositoryUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    visibility: RepoVisibility | None = None
    default_branch: str | None = Field(default=None, max_length=64)
    language: str | None = Field(default=None, max_length=48)
    is_archived: bool | None = None
    max_stack_depth: int | None = Field(default=None, ge=1, le=5)


class RepositoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    org_id: str
    slug: str
    name: str
    description: str
    visibility: str
    default_branch: str
    object_format: str
    disk_path: str
    language: str
    size_kb: int
    is_archived: bool
    max_stack_depth: int
    created_by: str | None = None
    created_at: datetime
    updated_at: datetime
    clone_url: str | None = None


class RepositoryListResponse(GitPageMeta):
    items: list[RepositoryResponse] = Field(default_factory=list)


class RepositoryCloneInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str
    org_slug: str
    repo_slug: str
    http_clone_url: str
    object_format: str
    default_branch: str
    smart_http_enabled: bool = True
    disk_exists: bool = False


class RepositoryTransferRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    target_org_id: str
    new_slug: str | None = None


class RepositoryArchiveRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    archived: bool = True
    reason: str = Field(default="", max_length=300)


class RepositoryStatsSnapshot(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str
    branches_count: int = 0
    commits_count: int = 0
    tags_count: int = 0
    active_worktrees: int = 0
    open_trails: int = 0
    protection_rules: int = 0
    size_kb: int = 0


class GitDiskUsageReport(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str
    disk_path: str
    exists: bool
    object_count: int = 0
    total_bytes: int = 0
    pack_count: int = 0


class BranchCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    name: str | None = Field(default=None, max_length=180)
    head_sha: str | None = Field(default=None, max_length=64)
    is_default: bool = False
    is_protected: bool = False
    ahead_count: int = Field(default=0, ge=0)
    behind_count: int = Field(default=0, ge=0)
    last_commit_message: str = Field(default="", max_length=280)

    @model_validator(mode="after")
    def _validate_branch_create(self) -> BranchCreate:
        fields = self.model_fields_set
        if "name" in fields and self.name is not None and not is_valid_git_ref_name(self.name):
            raise ValueError(f"Invalid branch name: {self.name!r}")
        if "head_sha" in fields and self.head_sha is not None and not is_valid_hex_sha(self.head_sha):
            raise ValueError("head_sha must be 7-64 hexadecimal characters")
        if "is_default" in fields and "behind_count" in fields and self.is_default and self.behind_count > 0:
            raise ValueError("Default branch cannot be declared behind itself")
        return self


class BranchUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    head_sha: str | None = Field(default=None, max_length=64)
    is_default: bool | None = None
    is_protected: bool | None = None
    ahead_count: int | None = Field(default=None, ge=0)
    behind_count: int | None = Field(default=None, ge=0)
    last_commit_message: str | None = Field(default=None, max_length=280)


class BranchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    name: str
    head_sha: str
    is_default: bool
    is_protected: bool
    ahead_count: int
    behind_count: int
    last_commit_message: str
    updated_at: datetime
    created_at: datetime


class BranchListResponse(GitPageMeta):
    items: list[BranchResponse] = Field(default_factory=list)


class BranchCompareRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    base_branch: str
    head_branch: str


class BranchCompareResult(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str
    base_branch: str
    head_branch: str
    base_sha: str
    head_sha: str
    identical: bool
    ahead_delta: int
    behind_delta: int
    merge_base_hint: str = ""


class BranchSyncRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    strategy: Literal["fast_forward", "rebase", "merge"] = "rebase"
    target_sha: str | None = None


class BranchProtectionCheck(BaseModel):
    model_config = ConfigDict(extra="ignore")
    branch_name: str
    protected: bool
    matched_rules: list[str] = Field(default_factory=list)
    force_push_blocked: bool = False
    delete_blocked: bool = False
    min_eval_score: float = 0.0


class CommitRecordCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    sha: str | None = Field(default=None, max_length=64)
    tree_sha: str = Field(default="", max_length=64)
    parent_shas_json: list[str] = Field(default_factory=list)
    change_id: str | None = Field(default=None, max_length=32)
    author_name: str | None = Field(default=None, max_length=120)
    author_email: str | None = Field(default=None, max_length=180)
    subject: str | None = Field(default=None, max_length=280)
    body: str = Field(default="", max_length=16000)
    additions: int = Field(default=0, ge=0)
    deletions: int = Field(default=0, ge=0)
    files_changed: int = Field(default=0, ge=0)
    is_signed: bool = False
    authored_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_commit_create(self) -> CommitRecordCreate:
        fields = self.model_fields_set
        if "sha" in fields and self.sha is not None and not is_valid_hex_sha(self.sha):
            raise ValueError("Commit sha must be valid hex digest")
        if "tree_sha" in fields and self.tree_sha and not is_valid_hex_sha(self.tree_sha):
            raise ValueError("tree_sha must be valid hex digest")
        if "files_changed" in fields and "additions" in fields and "deletions" in fields:
            if self.files_changed == 0 and (self.additions > 0 or self.deletions > 0):
                raise ValueError("files_changed must be >= 1 when additions or deletions are positive")
        return self


class CommitRecordUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    change_id: str | None = Field(default=None, max_length=32)
    subject: str | None = Field(default=None, max_length=280)
    body: str | None = Field(default=None, max_length=16000)
    is_signed: bool | None = None


class CommitRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    sha: str
    tree_sha: str
    parent_shas_json: list[str]
    change_id: str | None = None
    author_name: str
    author_email: str
    subject: str
    body: str
    additions: int
    deletions: int
    files_changed: int
    is_signed: bool
    authored_at: datetime
    created_at: datetime


class CommitListResponse(GitPageMeta):
    items: list[CommitRecordResponse] = Field(default_factory=list)


class CommitDiffRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    base_sha: str
    head_sha: str
    context_lines: int = Field(default=3, ge=0, le=20)


class CommitBlameLine(BaseModel):
    model_config = ConfigDict(extra="ignore")
    lineno: int
    commit_sha: str
    author_name: str
    content: str


class CommitStatsAggregate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str
    commit_count: int = 0
    signed_count: int = 0
    total_additions: int = 0
    total_deletions: int = 0
    total_files_changed: int = 0
    unique_authors: int = 0


class CommitSearchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    query: str = ""
    author_email: str | None = None
    change_id: str | None = None
    signed_only: bool = False


class GitTagCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    name: str | None = Field(default=None, max_length=120)
    target_sha: str | None = Field(default=None, max_length=64)
    tag_type: TagType = "annotated"
    tagger_name: str = Field(default="", max_length=120)
    message: str = Field(default="", max_length=4000)
    is_release: bool = False

    @model_validator(mode="after")
    def _validate_tag_create(self) -> GitTagCreate:
        fields = self.model_fields_set
        if "name" in fields and self.name is not None and not is_valid_git_ref_name(self.name):
            raise ValueError(f"Invalid tag name: {self.name!r}")
        if "target_sha" in fields and self.target_sha is not None and not is_valid_hex_sha(self.target_sha):
            raise ValueError("target_sha must be hexadecimal")
        if "tag_type" in fields and "is_release" in fields:
            if self.tag_type == "lightweight" and self.is_release and self.message:
                raise ValueError("Release tag with message must use annotated tag_type")
        return self


class GitTagUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    message: str | None = Field(default=None, max_length=4000)
    is_release: bool | None = None
    tagger_name: str | None = Field(default=None, max_length=120)


class GitTagResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    name: str
    target_sha: str
    tag_type: str
    tagger_name: str
    message: str
    is_release: bool
    created_at: datetime


class TagListResponse(GitPageMeta):
    items: list[GitTagResponse] = Field(default_factory=list)


class TagReleaseNoteRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    previous_tag: str | None = None
    include_unsigned: bool = True


class TagVerifyResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    tag_id: str
    name: str
    target_sha: str
    target_exists_in_db: bool
    is_annotated: bool
    is_release: bool


class WorktreeCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    worktree_key: str | None = Field(default=None, max_length=64)
    branch_name: str | None = Field(default=None, max_length=180)
    base_ref: str = Field(default="main", max_length=120)
    disk_path: str | None = Field(default=None, max_length=512)
    agent_id: str | None = Field(default=None, max_length=96)
    session_id: str | None = Field(default=None, max_length=36)
    head_sha: str | None = Field(default=None, max_length=64)
    status: WorktreeStatus = WorktreeStatus.ACTIVE
    is_locked: bool = False
    lock_reason: str = Field(default="", max_length=200)
    dirty_files_json: list[str] = Field(default_factory=list)
    lease_expires_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_worktree_create(self) -> WorktreeCreate:
        fields = self.model_fields_set
        if "branch_name" in fields and self.branch_name is not None and not is_valid_git_ref_name(self.branch_name):
            raise ValueError("Invalid worktree branch_name")
        if "status" in fields and "is_locked" in fields:
            if self.status == WorktreeStatus.LOCKED and not self.is_locked:
                self.is_locked = True
            if self.status == WorktreeStatus.REMOVED and self.is_locked:
                raise ValueError("Removed worktree cannot remain locked")
        if "disk_path" in fields and self.disk_path is not None and ".." in self.disk_path:
            raise ValueError("disk_path must not contain traversal segments")
        return self


class WorktreeUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    head_sha: str | None = Field(default=None, max_length=64)
    status: WorktreeStatus | None = None
    is_locked: bool | None = None
    lock_reason: str | None = Field(default=None, max_length=200)
    dirty_files_json: list[str] | None = None
    lease_expires_at: datetime | None = None


class WorktreeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    worktree_key: str
    branch_name: str
    base_ref: str
    disk_path: str
    agent_id: str
    session_id: str | None = None
    head_sha: str | None = None
    status: str
    is_locked: bool
    lock_reason: str
    dirty_files_json: list[str]
    lease_expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class WorktreeListResponse(GitPageMeta):
    items: list[WorktreeResponse] = Field(default_factory=list)


class WorktreeLockRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    reason: str = Field(default="agent_checkpoint", max_length=200)


class WorktreeLeaseRenewRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    extend_seconds: int = Field(default=3600, ge=60, le=86400)


class WorktreePruneRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    dry_run: bool = True
    older_than_hours: int = Field(default=24, ge=1, le=720)


class WorktreePruneReport(BaseModel):
    model_config = ConfigDict(extra="ignore")
    dry_run: bool
    candidate_ids: list[str] = Field(default_factory=list)
    pruned_count: int = 0


class BranchProtectionRuleCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    pattern: str | None = Field(default=None, max_length=120)
    block_force_push: bool = True
    block_delete: bool = True
    require_trail_gate: bool = True
    min_eval_score: float = Field(default=80.0, ge=0.0, le=100.0)
    block_assertion_tamper: bool = True
    require_signed_commits: bool = False
    allowed_roles_json: list[str] = Field(default_factory=lambda: ["maintainer", "admin"])
    required_checks_json: list[str] = Field(default_factory=list)
    is_enabled: bool = True

    @model_validator(mode="after")
    def _validate_protection_rule(self) -> BranchProtectionRuleCreate:
        fields = self.model_fields_set
        if "pattern" in fields and self.pattern is not None and not self.pattern.strip():
            raise ValueError("Protection pattern cannot be blank")
        if "require_trail_gate" in fields and "min_eval_score" in fields:
            if not self.require_trail_gate and self.min_eval_score > 100.0:
                raise ValueError("min_eval_score must be <= 100.0")
        return self


class BranchProtectionRuleUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    pattern: str | None = Field(default=None, max_length=120)
    block_force_push: bool | None = None
    block_delete: bool | None = None
    require_trail_gate: bool | None = None
    min_eval_score: float | None = Field(default=None, ge=0.0, le=100.0)
    block_assertion_tamper: bool | None = None
    require_signed_commits: bool | None = None
    allowed_roles_json: list[str] | None = None
    required_checks_json: list[str] | None = None
    is_enabled: bool | None = None


class BranchProtectionRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    repo_id: str
    pattern: str
    block_force_push: bool
    block_delete: bool
    require_trail_gate: bool
    min_eval_score: float
    block_assertion_tamper: bool
    require_signed_commits: bool
    allowed_roles_json: list[str]
    required_checks_json: list[str]
    is_enabled: bool
    created_at: datetime


class ProtectionListResponse(GitPageMeta):
    items: list[BranchProtectionRuleResponse] = Field(default_factory=list)


class ProtectionEvalRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    branch_name: str
    actor_role: str = "developer"
    force_push: bool = False
    is_delete: bool = False
    eval_score: float = 100.0
    tamper_count: int = 0
    is_signed: bool = True


class ProtectionEvalVerdict(BaseModel):
    model_config = ConfigDict(extra="ignore")
    decision: HookDecision
    branch_name: str
    violations: list[str] = Field(default_factory=list)
    matched_rule_ids: list[str] = Field(default_factory=list)


class ProtectionBulkToggleRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    rule_ids: list[str] = Field(default_factory=list)
    is_enabled: bool = True


class ObjectInspectResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str
    sha: str
    object_type: str
    size_bytes: int
    preview: str = ""


class RefUpdateSpec(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ref_name: str
    old_sha: str
    new_sha: str


class HookEvaluationSummary(BaseModel):
    model_config = ConfigDict(extra="ignore")
    decision: HookDecision
    checked_refs: int = 0
    findings: list[dict[str, Any]] = Field(default_factory=list)


__all__ = [
    "BranchCompareRequest",
    "BranchCompareResult",
    "BranchCreate",
    "BranchListResponse",
    "BranchProtectionCheck",
    "BranchProtectionRuleCreate",
    "BranchProtectionRuleResponse",
    "BranchProtectionRuleUpdate",
    "BranchResponse",
    "BranchSyncRequest",
    "BranchUpdate",
    "CommitBlameLine",
    "CommitDiffRequest",
    "CommitListResponse",
    "CommitRecordCreate",
    "CommitRecordResponse",
    "CommitRecordUpdate",
    "CommitSearchRequest",
    "CommitStatsAggregate",
    "GitDiskUsageReport",
    "GitPageMeta",
    "GitTagCreate",
    "GitTagResponse",
    "GitTagUpdate",
    "HookDecision",
    "HookEvaluationSummary",
    "ObjectFormat",
    "ObjectInspectResponse",
    "ProtectionBulkToggleRequest",
    "ProtectionEvalRequest",
    "ProtectionEvalVerdict",
    "ProtectionListResponse",
    "RefUpdateSpec",
    "RepoVisibility",
    "RepositoryArchiveRequest",
    "RepositoryCloneInfo",
    "RepositoryCreate",
    "RepositoryListResponse",
    "RepositoryResponse",
    "RepositoryStatsSnapshot",
    "RepositoryTransferRequest",
    "RepositoryUpdate",
    "TagListResponse",
    "TagReleaseNoteRequest",
    "TagType",
    "TagVerifyResponse",
    "WORKTREE_TRANSITIONS",
    "WorktreeCreate",
    "WorktreeLeaseRenewRequest",
    "WorktreeListResponse",
    "WorktreeLockRequest",
    "WorktreePruneReport",
    "WorktreePruneRequest",
    "WorktreeResponse",
    "WorktreeStatus",
    "WorktreeUpdate",
    "classify_commit_churn",
    "is_valid_git_ref_name",
    "is_valid_hex_sha",
    "match_branch_protection_pattern",
    "normalize_glob_list",
]
