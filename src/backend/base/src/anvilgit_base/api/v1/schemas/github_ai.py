"""Pydantic v2 schemas for AnvilGit v3.0.0 GitHub-for-AI resources."""

from __future__ import annotations

import re
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from anvilgit_base.db.models_github_ai import (
    GITHUB_AI_STATUS_ENUMS,
    LFS_OID_HEX_RE,
    SEMVER_TAG_RE,
)


class PrState(str, Enum):
    DRAFT = "draft"
    OPEN = "open"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    QUEUED = "queued"
    MERGED = "merged"
    CLOSED = "closed"


class PrReviewDecision(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    DISMISSED = "dismissed"


class PrMergeMethod(str, Enum):
    SQUASH = "squash"
    MERGE_COMMIT = "merge_commit"
    REBASE = "rebase"
    MERGE_TRAIN = "merge_train"


class ForkSyncStatus(str, Enum):
    IN_SYNC = "in_sync"
    BEHIND = "behind"
    AHEAD = "ahead"
    DIVERGED = "diverged"
    CONFLICT = "conflict"


class ReleaseStatus(str, Enum):
    DRAFT = "draft"
    PRERELEASE = "prerelease"
    PUBLISHED = "published"
    YANKED = "yanked"
    ARCHIVED = "archived"


class DiscussionCategory(str, Enum):
    Q_AND_A = "q_and_a"
    IDEAS = "ideas"
    ANNOUNCEMENTS = "announcements"
    RFC = "rfc"
    AGENT_EVALS = "agent_evals"
    GENERAL = "general"


class DiscussionState(str, Enum):
    OPEN = "open"
    ANSWERED = "answered"
    LOCKED = "locked"
    CLOSED = "closed"


class LfsObjectState(str, Enum):
    PENDING = "pending"
    UPLOADING = "uploading"
    VERIFIED = "verified"
    CORRUPT = "corrupt"
    DELETED = "deleted"


class LfsLockState(str, Enum):
    ACTIVE = "active"
    RELEASED = "released"
    FORCE_UNLOCKED = "force_unlocked"
    EXPIRED = "expired"


class GhaValidationStatus(str, Enum):
    VALID = "valid"
    WARNING = "warning"
    INVALID = "invalid"
    BLOCKED_SSRF = "blocked_ssrf"


class GhaRunStatus(str, Enum):
    QUEUED = "queued"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    WAITING = "waiting"


class GhaRunConclusion(str, Enum):
    PENDING = "pending"
    SUCCESS = "success"
    FAILURE = "failure"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"
    TIMED_OUT = "timed_out"


class SshKeyType(str, Enum):
    ED25519 = "ssh-ed25519"
    RSA = "ssh-rsa"
    ECDSA_P256 = "ecdsa-sha2-nistp256"
    ECDSA_P384 = "ecdsa-sha2-nistp384"
    ECDSA_P521 = "ecdsa-sha2-nistp521"


class SshKeyState(str, Enum):
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"
    PENDING_VERIFY = "pending_verify"


class ReadinessGrade(str, Enum):
    A_PLUS = "A+"
    A = "A"
    B = "B"
    C = "C"
    D = "D"
    F = "F"


class LeaderboardVerification(str, Enum):
    PENDING = "pending"
    VERIFIED = "verified"
    FLAGGED = "flagged"
    DISQUALIFIED = "disqualified"


for _enum_cls, _enum_key in (
    (PrState, "pr_state"),
    (PrReviewDecision, "pr_review_decision"),
    (PrMergeMethod, "pr_merge_method"),
    (ForkSyncStatus, "fork_sync_status"),
    (ReleaseStatus, "release_status"),
    (DiscussionCategory, "discussion_category"),
    (DiscussionState, "discussion_state"),
    (LfsObjectState, "lfs_object_state"),
    (LfsLockState, "lfs_lock_state"),
    (GhaValidationStatus, "gha_validation_status"),
    (GhaRunStatus, "gha_run_status"),
    (GhaRunConclusion, "gha_run_conclusion"),
    (SshKeyType, "ssh_key_type"),
    (SshKeyState, "ssh_key_state"),
    (ReadinessGrade, "readiness_grade"),
    (LeaderboardVerification, "leaderboard_verification"),
):
    assert tuple(item.value for item in _enum_cls) == GITHUB_AI_STATUS_ENUMS[_enum_key]

_SAFE_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,178}$")
_SAFE_WF_PATH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,248}\.ya?ml$")
_DEFAULT_GHA_YAML = (
    "name: CI\n"
    "on:\n  push:\n    branches: [main]\n"
    "permissions:\n  contents: read\n"
    "jobs:\n  test:\n    runs-on: ubuntu-latest\n"
    "    steps:\n      - name: Run tests\n        run: pytest -q\n"
)
_DEFAULT_AGENTS_MD = (
    "# AGENTS.md\n\nLicense: Apache-2.0\n\n"
    "## Verification\n```bash\npytest -q\nruff check .\n```\n\n"
    "## Safety\nEnforce SSRF blocking, path traversal guards, and audit hash chains.\n"
)


def _check_gh_enum(value: str | None, enum_key: str, field_name: str) -> None:
    allowed = GITHUB_AI_STATUS_ENUMS[enum_key]
    if value is not None and value not in allowed:
        raise ValueError(f"{field_name} must be one of {allowed}")


def _validate_branch_token(branch: str, label: str) -> str:
    clean = branch.strip()
    if not clean or ".." in clean or clean.startswith("/") or not _SAFE_BRANCH_RE.fullmatch(clean):
        raise ValueError(f"Invalid {label}: {branch!r}")
    return clean


def _dedupe_labels(raw: list[str] | None, *, cap: int = 24) -> list[str]:
    if not raw:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw[:cap]:
        tok = str(item).strip().lower()
        if tok and tok not in seen:
            seen.add(tok)
            out.append(tok[:48])
    return out


class PullRequestCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    source_repo_id: str | None = Field(default=None, max_length=36)
    linked_trail_id: str | None = Field(default=None, max_length=36)
    linked_merge_train_car_id: str | None = Field(default=None, max_length=36)
    linked_stack_id: str | None = Field(default=None, max_length=36)
    linked_issue_id: str | None = Field(default=None, max_length=36)
    author_id: str | None = Field(default=None, max_length=36)
    pr_code: str | None = Field(default=None, max_length=24)
    title: str = Field(default="Untitled Pull Request", max_length=240)
    body: str = Field(default="", max_length=32000)
    state: str = Field(default="open", max_length=24)
    merge_method: str = Field(default="squash", max_length=24)
    source_branch: str = Field(default="feat/agent-change", max_length=180)
    target_branch: str = Field(default="main", max_length=180)
    head_sha: str = Field(default="", max_length=64)
    base_sha: str = Field(default="", max_length=64)
    is_draft: bool = False
    is_locked: bool = False
    is_cross_fork: bool = False
    required_approvals: int = Field(default=1, ge=0, le=10)
    additions: int = Field(default=0, ge=0)
    deletions: int = Field(default=0, ge=0)
    changed_files_count: int = Field(default=0, ge=0)
    labels_json: list[str] = Field(default_factory=list)
    requested_reviewers_json: list[str] = Field(default_factory=list)
    status_checks_json: list[dict[str, Any]] = Field(default_factory=list)
    auto_merge_enabled: bool = False
    auto_merge_method: str = Field(default="merge_train", max_length=24)

    @model_validator(mode="after")
    def _validate_pr_create(self) -> PullRequestCreate:
        if "state" in self.model_fields_set:
            _check_gh_enum(self.state, "pr_state", "state")
        if "merge_method" in self.model_fields_set:
            _check_gh_enum(self.merge_method, "pr_merge_method", "merge_method")
        if "auto_merge_method" in self.model_fields_set:
            _check_gh_enum(self.auto_merge_method, "pr_merge_method", "auto_merge_method")
        if "source_branch" in self.model_fields_set:
            self.source_branch = _validate_branch_token(self.source_branch, "source_branch")
        if "target_branch" in self.model_fields_set:
            self.target_branch = _validate_branch_token(self.target_branch, "target_branch")
        if "title" in self.model_fields_set and not self.title.strip():
            raise ValueError("PR title cannot be blank")
        if "labels_json" in self.model_fields_set:
            self.labels_json = _dedupe_labels(self.labels_json)
        return self


class PullRequestUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str | None = Field(default=None, max_length=240)
    body: str | None = Field(default=None, max_length=32000)
    state: str | None = Field(default=None, max_length=24)
    merge_method: str | None = Field(default=None, max_length=24)
    is_draft: bool | None = None
    is_locked: bool | None = None
    required_approvals: int | None = Field(default=None, ge=0, le=10)
    additions: int | None = Field(default=None, ge=0)
    deletions: int | None = Field(default=None, ge=0)
    changed_files_count: int | None = Field(default=None, ge=0)
    labels_json: list[str] | None = None
    requested_reviewers_json: list[str] | None = None
    status_checks_json: list[dict[str, Any]] | None = None
    auto_merge_enabled: bool | None = None
    auto_merge_method: str | None = Field(default=None, max_length=24)
    force_transition: bool = False

    @model_validator(mode="after")
    def _validate_pr_update(self) -> PullRequestUpdate:
        if "state" in self.model_fields_set and self.state is not None:
            _check_gh_enum(self.state, "pr_state", "state")
        if "merge_method" in self.model_fields_set and self.merge_method is not None:
            _check_gh_enum(self.merge_method, "pr_merge_method", "merge_method")
        if "auto_merge_method" in self.model_fields_set and self.auto_merge_method is not None:
            _check_gh_enum(self.auto_merge_method, "pr_merge_method", "auto_merge_method")
        if "labels_json" in self.model_fields_set and self.labels_json is not None:
            self.labels_json = _dedupe_labels(self.labels_json)
        return self


class PrReviewRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    reviewer_login: str = Field(default="maintainer-bot", max_length=96)
    verdict: str = Field(default="approved", max_length=32)
    body: str = Field(default="Looks good to merge.", max_length=2000)
    author_login: str = Field(default="", max_length=96)


class PrMergeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    merge_method: str | None = Field(default=None, max_length=24)
    merged_by_id: str | None = Field(default=None, max_length=36)
    author_login: str = Field(default="", max_length=96)


class PrLinkRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    linked_trail_id: str | None = Field(default=None, max_length=36)
    linked_merge_train_car_id: str | None = Field(default=None, max_length=36)
    linked_stack_id: str | None = Field(default=None, max_length=36)
    linked_issue_id: str | None = Field(default=None, max_length=36)


class PrBulkStateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    pr_ids: list[str] = Field(default_factory=list, max_length=100)
    target_state: str = Field(default="closed", max_length=24)
    dry_run: bool = False

    @model_validator(mode="after")
    def _validate_target(self) -> PrBulkStateRequest:
        _check_gh_enum(self.target_state, "pr_state", "target_state")
        return self


class RepoStarCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    user_id: str | None = Field(default=None, max_length=36)
    actor_login: str | None = Field(default=None, max_length=96)
    source_surface: str = Field(default="repo_header", max_length=32)
    list_bucket: str = Field(default="", max_length=64)
    is_active: bool = True

    @model_validator(mode="after")
    def _validate_star(self) -> RepoStarCreate:
        if "actor_login" in self.model_fields_set and self.actor_login is not None and not self.actor_login.strip():
            raise ValueError("actor_login cannot be blank")
        return self


class RepoStarUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    source_surface: str | None = Field(default=None, max_length=32)
    list_bucket: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None


class RepoForkCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    source_repo_id: str | None = Field(default=None, max_length=36)
    fork_repo_id: str | None = Field(default=None, max_length=36)
    forked_by_id: str | None = Field(default=None, max_length=36)
    fork_code: str | None = Field(default=None, max_length=24)
    default_branch: str = Field(default="main", max_length=120)
    sync_status: str = Field(default="in_sync", max_length=24)
    ahead_by: int = Field(default=0, ge=0)
    behind_by: int = Field(default=0, ge=0)
    last_synced_sha: str = Field(default="", max_length=64)
    upstream_head_sha: str = Field(default="", max_length=64)
    auto_sync_enabled: bool = False

    @model_validator(mode="after")
    def _validate_fork(self) -> RepoForkCreate:
        if "sync_status" in self.model_fields_set:
            _check_gh_enum(self.sync_status, "fork_sync_status", "sync_status")
        if "default_branch" in self.model_fields_set:
            self.default_branch = _validate_branch_token(self.default_branch, "default_branch")
        return self


class RepoForkUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    default_branch: str | None = Field(default=None, max_length=120)
    sync_status: str | None = Field(default=None, max_length=24)
    ahead_by: int | None = Field(default=None, ge=0)
    behind_by: int | None = Field(default=None, ge=0)
    last_synced_sha: str | None = Field(default=None, max_length=64)
    upstream_head_sha: str | None = Field(default=None, max_length=64)
    auto_sync_enabled: bool | None = None

    @model_validator(mode="after")
    def _validate_fork_upd(self) -> RepoForkUpdate:
        if "sync_status" in self.model_fields_set and self.sync_status is not None:
            _check_gh_enum(self.sync_status, "fork_sync_status", "sync_status")
        return self


class ForkSyncPlanRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    upstream_commits: list[str] = Field(default_factory=list)
    fork_commits: list[str] = Field(default_factory=list)
    upstream_changed_files: list[str] = Field(default_factory=list)
    fork_changed_files: list[str] = Field(default_factory=list)


class ReleaseCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    tag_id: str | None = Field(default=None, max_length=36)
    author_id: str | None = Field(default=None, max_length=36)
    release_code: str | None = Field(default=None, max_length=24)
    tag_name: str | None = Field(default=None, max_length=120)
    target_commitish: str = Field(default="main", max_length=120)
    name: str = Field(default="AnvilGit Release", max_length=200)
    body_markdown: str = Field(default="", max_length=65536)
    status: str = Field(default="draft", max_length=24)
    is_draft: bool = True
    is_prerelease: bool = False
    is_latest: bool = False
    assets_json: list[dict[str, Any]] = Field(default_factory=list)
    sbom_uri: str = Field(default="", max_length=512)

    @model_validator(mode="after")
    def _validate_release(self) -> ReleaseCreate:
        if "status" in self.model_fields_set:
            _check_gh_enum(self.status, "release_status", "status")
        if "tag_name" in self.model_fields_set and self.tag_name is not None:
            if not SEMVER_TAG_RE.fullmatch(self.tag_name.strip()):
                raise ValueError(f"tag_name must follow SemVer syntax: {self.tag_name!r}")
        if "name" in self.model_fields_set and not self.name.strip():
            raise ValueError("Release name cannot be blank")
        return self


class ReleaseUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = Field(default=None, max_length=200)
    body_markdown: str | None = Field(default=None, max_length=65536)
    status: str | None = Field(default=None, max_length=24)
    is_draft: bool | None = None
    is_prerelease: bool | None = None
    is_latest: bool | None = None
    assets_json: list[dict[str, Any]] | None = None
    sbom_uri: str | None = Field(default=None, max_length=512)

    @model_validator(mode="after")
    def _validate_rel_upd(self) -> ReleaseUpdate:
        if "status" in self.model_fields_set and self.status is not None:
            _check_gh_enum(self.status, "release_status", "status")
        return self


class ReleaseNotesRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    tag_name: str = Field(default="v3.0.0", max_length=120)
    commit_subjects: list[str] = Field(default_factory=lambda: ["feat(hub): add explore trending feed"])
    assets: list[dict[str, Any]] = Field(default_factory=list)
    sbom_uri: str = Field(default="", max_length=512)


class DiscussionCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    author_id: str | None = Field(default=None, max_length=36)
    linked_pr_id: str | None = Field(default=None, max_length=36)
    linked_issue_id: str | None = Field(default=None, max_length=36)
    discussion_code: str | None = Field(default=None, max_length=24)
    category: str = Field(default="q_and_a", max_length=32)
    title: str = Field(default="Untitled Discussion", max_length=240)
    body_markdown: str = Field(default="", max_length=32000)
    state: str = Field(default="open", max_length=24)
    is_pinned: bool = False
    is_locked: bool = False
    labels_json: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_disc(self) -> DiscussionCreate:
        if "category" in self.model_fields_set:
            _check_gh_enum(self.category, "discussion_category", "category")
        if "state" in self.model_fields_set:
            _check_gh_enum(self.state, "discussion_state", "state")
        if "title" in self.model_fields_set and not self.title.strip():
            raise ValueError("Discussion title cannot be blank")
        if "labels_json" in self.model_fields_set:
            self.labels_json = _dedupe_labels(self.labels_json)
        return self


class DiscussionUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    category: str | None = Field(default=None, max_length=32)
    title: str | None = Field(default=None, max_length=240)
    body_markdown: str | None = Field(default=None, max_length=32000)
    state: str | None = Field(default=None, max_length=24)
    is_pinned: bool | None = None
    is_locked: bool | None = None
    labels_json: list[str] | None = None

    @model_validator(mode="after")
    def _validate_disc_upd(self) -> DiscussionUpdate:
        if "category" in self.model_fields_set and self.category is not None:
            _check_gh_enum(self.category, "discussion_category", "category")
        if "state" in self.model_fields_set and self.state is not None:
            _check_gh_enum(self.state, "discussion_state", "state")
        if "labels_json" in self.model_fields_set and self.labels_json is not None:
            self.labels_json = _dedupe_labels(self.labels_json)
        return self


class DiscussionReplyRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    author_label: str = Field(default="community-dev", max_length=96)
    body: str = Field(default="Great question — check AGENTS.md for setup details.", max_length=4000)
    mark_as_answer: bool = False
    answered_by_id: str | None = Field(default=None, max_length=36)


class LfsObjectCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    uploaded_by_id: str | None = Field(default=None, max_length=36)
    oid: str | None = Field(default=None, max_length=80)
    hash_algo: str = Field(default="sha256", max_length=16)
    size_bytes: int = Field(default=1024, ge=0)
    storage_backend: str = Field(default="local_chunked", max_length=32)
    storage_uri: str = Field(default="", max_length=512)
    content_type: str = Field(default="application/octet-stream", max_length=120)
    chunk_count: int = Field(default=1, ge=1)
    chunk_size_bytes: int = Field(default=4_194_304, ge=1024)
    verified: bool = False
    state: str = Field(default="pending", max_length=24)

    @model_validator(mode="after")
    def _validate_lfs_obj(self) -> LfsObjectCreate:
        if "state" in self.model_fields_set:
            _check_gh_enum(self.state, "lfs_object_state", "state")
        if "oid" in self.model_fields_set and self.oid is not None:
            raw = self.oid.strip().lower()
            raw = raw[7:] if raw.startswith("sha256:") else raw
            if not LFS_OID_HEX_RE.fullmatch(raw):
                raise ValueError(f"Invalid SHA-256 LFS OID: {self.oid!r}")
            self.oid = raw
        return self


class LfsObjectUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    storage_backend: str | None = Field(default=None, max_length=32)
    storage_uri: str | None = Field(default=None, max_length=512)
    content_type: str | None = Field(default=None, max_length=120)
    verified: bool | None = None
    state: str | None = Field(default=None, max_length=24)

    @model_validator(mode="after")
    def _validate_lfs_upd(self) -> LfsObjectUpdate:
        if "state" in self.model_fields_set and self.state is not None:
            _check_gh_enum(self.state, "lfs_object_state", "state")
        return self


class LfsBatchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    operation: str = Field(default="download", max_length=16)
    org: str = Field(default="anvil-labs", max_length=64)
    repo: str = Field(default="anvil-core", max_length=64)
    objects: list[dict[str, Any]] = Field(default_factory=list)
    transfers: list[str] = Field(default_factory=lambda: ["basic"])
    hash_algo: str = Field(default="sha256", max_length=16)


class LfsLockCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    owner_id: str | None = Field(default=None, max_length=36)
    lock_code: str | None = Field(default=None, max_length=24)
    path: str | None = Field(default=None, max_length=512)
    refspec: str = Field(default="refs/heads/main", max_length=180)
    owner_name: str = Field(default="anvil-agent", max_length=120)
    state: str = Field(default="active", max_length=24)
    reason: str = Field(default="", max_length=280)
    ttl_hours: int | None = Field(default=None, ge=1, le=720)

    @model_validator(mode="after")
    def _validate_lock(self) -> LfsLockCreate:
        if "state" in self.model_fields_set:
            _check_gh_enum(self.state, "lfs_lock_state", "state")
        if "path" in self.model_fields_set and self.path is not None and not self.path.strip():
            raise ValueError("LFS lock path cannot be blank")
        return self


class LfsLockUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    reason: str | None = Field(default=None, max_length=280)
    state: str | None = Field(default=None, max_length=24)
    ttl_hours: int | None = Field(default=None, ge=1, le=720)

    @model_validator(mode="after")
    def _validate_lock_upd(self) -> LfsLockUpdate:
        if "state" in self.model_fields_set and self.state is not None:
            _check_gh_enum(self.state, "lfs_lock_state", "state")
        return self


class LfsLockVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = Field(default=None, max_length=36)
    actor_name: str = Field(default="anvil-agent", max_length=120)
    refspec: str | None = Field(default=None, max_length=180)
    cursor: str | None = Field(default=None, max_length=32)
    limit: int = Field(default=100, ge=1, le=500)


class GitHubActionCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    created_by_id: str | None = Field(default=None, max_length=36)
    workflow_code: str | None = Field(default=None, max_length=24)
    name: str = Field(default="CI Workflow", max_length=200)
    file_path: str | None = Field(default=None, max_length=256)
    ref_name: str = Field(default="main", max_length=120)
    raw_yaml: str = Field(default=_DEFAULT_GHA_YAML, max_length=262144)
    validation_status: str = Field(default="valid", max_length=24)
    is_active: bool = True
    compile_now: bool = True

    @model_validator(mode="after")
    def _validate_gha(self) -> GitHubActionCreate:
        if "validation_status" in self.model_fields_set:
            _check_gh_enum(self.validation_status, "gha_validation_status", "validation_status")
        if "file_path" in self.model_fields_set and self.file_path is not None:
            if ".." in self.file_path or not _SAFE_WF_PATH_RE.fullmatch(self.file_path.strip()):
                raise ValueError("file_path must be a safe .yml/.yaml path")
        return self


class GitHubActionUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = Field(default=None, max_length=200)
    ref_name: str | None = Field(default=None, max_length=120)
    raw_yaml: str | None = Field(default=None, max_length=262144)
    is_active: bool | None = None
    recompile: bool = True


class GitHubActionLintRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    raw_yaml: str = Field(default=_DEFAULT_GHA_YAML, max_length=262144)
    event_name: str = Field(default="push", max_length=48)
    ref_name: str = Field(default="refs/heads/main", max_length=180)
    actor: str = Field(default="anvil-agent", max_length=96)
    repository: str = Field(default="anvil-labs/anvil-core", max_length=160)
    inputs: dict[str, Any] = Field(default_factory=dict)
    fail_job_ids: list[str] = Field(default_factory=list)


class GitHubActionRunCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    workflow_id: str | None = Field(default=None, max_length=36)
    triggered_by_id: str | None = Field(default=None, max_length=36)
    linked_pr_id: str | None = Field(default=None, max_length=36)
    linked_pipeline_run_id: str | None = Field(default=None, max_length=36)
    run_code: str | None = Field(default=None, max_length=24)
    event_name: str = Field(default="push", max_length=48)
    head_branch: str = Field(default="main", max_length=180)
    head_sha: str = Field(default="", max_length=64)
    status: str = Field(default="queued", max_length=24)
    conclusion: str = Field(default="pending", max_length=24)
    is_dry_run: bool = True
    inputs_json: dict[str, Any] = Field(default_factory=dict)
    duration_seconds: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def _validate_run(self) -> GitHubActionRunCreate:
        if "status" in self.model_fields_set:
            _check_gh_enum(self.status, "gha_run_status", "status")
        if "conclusion" in self.model_fields_set:
            _check_gh_enum(self.conclusion, "gha_run_conclusion", "conclusion")
        return self


class GitHubActionRunUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: str | None = Field(default=None, max_length=24)
    conclusion: str | None = Field(default=None, max_length=24)
    logs_excerpt: str | None = Field(default=None, max_length=32000)
    duration_seconds: float | None = Field(default=None, ge=0.0)
    artifacts_json: list[dict[str, Any]] | None = None

    @model_validator(mode="after")
    def _validate_run_upd(self) -> GitHubActionRunUpdate:
        if "status" in self.model_fields_set and self.status is not None:
            _check_gh_enum(self.status, "gha_run_status", "status")
        if "conclusion" in self.model_fields_set and self.conclusion is not None:
            _check_gh_enum(self.conclusion, "gha_run_conclusion", "conclusion")
        return self


class SshKeyCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    user_id: str | None = Field(default=None, max_length=36)
    key_code: str | None = Field(default=None, max_length=24)
    title: str = Field(default="Agent Ed25519 Key", max_length=160)
    public_key: str | None = Field(default=None, max_length=8192)
    scopes_json: list[str] = Field(default_factory=lambda: ["git:read", "git:write"])
    is_agent_key: bool = False
    is_signing_key: bool = False
    expires_at: str | None = None


class SshKeyUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str | None = Field(default=None, max_length=160)
    scopes_json: list[str] | None = None
    is_agent_key: bool | None = None
    is_signing_key: bool | None = None
    state: str | None = Field(default=None, max_length=24)
    expires_at: str | None = None

    @model_validator(mode="after")
    def _validate_ssh_upd(self) -> SshKeyUpdate:
        if "state" in self.model_fields_set and self.state is not None:
            _check_gh_enum(self.state, "ssh_key_state", "state")
        return self


class SshCommandAuthRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ssh_original_command: str = Field(default="git-upload-pack 'anvil-labs/anvil-core.git'", max_length=512)
    scopes: list[str] = Field(default_factory=lambda: ["git:read"])
    allowed_orgs: list[str] = Field(default_factory=list)


class SshRotateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    new_title: str = Field(default="Rotated Ed25519 Key", max_length=160)
    new_public_key: str | None = Field(default=None, max_length=8192)
    reason: str = Field(default="scheduled_rotation", max_length=240)


class AgentCardCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    updated_by_id: str | None = Field(default=None, max_length=36)
    card_code: str | None = Field(default=None, max_length=24)
    source_file: str = Field(default="AGENTS.md", max_length=48)
    agents_md: str = Field(default=_DEFAULT_AGENTS_MD, max_length=65536)
    skill_md: str = Field(default="", max_length=65536)
    model_card_md: str = Field(default="", max_length=65536)
    is_verified: bool | None = None


class AgentCardUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    agents_md: str | None = Field(default=None, max_length=65536)
    skill_md: str | None = Field(default=None, max_length=65536)
    model_card_md: str | None = Field(default=None, max_length=65536)
    license_spdx: str | None = Field(default=None, max_length=64)
    primary_task: str | None = Field(default=None, max_length=120)
    is_verified: bool | None = None


class EvalLeaderboardCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    repo_id: str | None = Field(default=None, max_length=36)
    agent_card_id: str | None = Field(default=None, max_length=36)
    trail_eval_run_id: str | None = Field(default=None, max_length=36)
    submitted_by_id: str | None = Field(default=None, max_length=36)
    entry_code: str | None = Field(default=None, max_length=24)
    benchmark_suite: str = Field(default="anvil-swe-v3", max_length=64)
    model_name: str = Field(default="anvil-coder-7b", max_length=120)
    agent_harness: str = Field(default="anvil-agent", max_length=96)
    version_tag: str = Field(default="v3.0.0", max_length=48)
    overall_score: float = Field(default=88.5, ge=0.0, le=100.0)
    pass_rate_pct: float = Field(default=84.0, ge=0.0, le=100.0)
    tamper_block_rate_pct: float = Field(default=100.0, ge=0.0, le=100.0)
    avg_latency_sec: float = Field(default=18.2, ge=0.0)
    avg_cost_usd: float = Field(default=0.12, ge=0.0)
    tokens_per_task: int = Field(default=14500, ge=0)
    tasks_total: int = Field(default=100, ge=0)
    tasks_passed: int = Field(default=84, ge=0)
    verification_status: str = Field(default="verified", max_length=24)
    evidence_uri: str = Field(default="", max_length=512)
    metadata_json: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_eval(self) -> EvalLeaderboardCreate:
        if "verification_status" in self.model_fields_set:
            _check_gh_enum(self.verification_status, "leaderboard_verification", "verification_status")
        if self.tasks_passed > self.tasks_total:
            if "tasks_passed" in self.model_fields_set or "tasks_total" in self.model_fields_set:
                raise ValueError("tasks_passed cannot exceed tasks_total")
            self.tasks_passed = self.tasks_total
        return self


class EvalLeaderboardUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    overall_score: float | None = Field(default=None, ge=0.0, le=100.0)
    pass_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    tamper_block_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    avg_latency_sec: float | None = Field(default=None, ge=0.0)
    avg_cost_usd: float | None = Field(default=None, ge=0.0)
    tokens_per_task: int | None = Field(default=None, ge=0)
    tasks_total: int | None = Field(default=None, ge=0)
    tasks_passed: int | None = Field(default=None, ge=0)
    verification_status: str | None = Field(default=None, max_length=24)
    evidence_uri: str | None = Field(default=None, max_length=512)
    metadata_json: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _validate_eval_upd(self) -> EvalLeaderboardUpdate:
        if "verification_status" in self.model_fields_set and self.verification_status is not None:
            _check_gh_enum(self.verification_status, "leaderboard_verification", "verification_status")
        return self


class LeaderboardCompareRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    left_id: str | None = Field(default=None, max_length=36)
    right_id: str | None = Field(default=None, max_length=36)
    left: dict[str, Any] | None = None
    right: dict[str, Any] | None = None
