"""SQLAlchemy 2.0 ORM schema (12 GitHub-for-AI tables) for AnvilGit v3.0.0."""

from __future__ import annotations

import hashlib
import math
import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    select,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from anvilgit_base.db.session import Base

SEMVER_TAG_RE = re.compile(
    r"^v?(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<pre>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+(?P<build>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
LFS_OID_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
SSH_FINGERPRINT_RE = re.compile(r"^SHA256:[A-Za-z0-9+/]{43}$")
SAFE_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _gh_id() -> str:
    return uuid.uuid4().hex[:8] + "-" + str(uuid.uuid4())[9:]


def _gh_utc() -> datetime:
    return datetime.now(timezone.utc)


class PullRequestRecord(Base):
    __tablename__ = "pull_requests"
    __table_args__ = (
        UniqueConstraint("repo_id", "pr_number", name="uq_pr_repo_number"),
        UniqueConstraint("repo_id", "pr_code", name="uq_pr_repo_code"),
        Index("ix_pr_repo_state_target", "repo_id", "state", "target_branch"),
        Index("ix_pr_repo_author_state", "repo_id", "author_id", "state"),
        CheckConstraint("pr_number >= 1", name="ck_pr_number_positive"),
        CheckConstraint("required_approvals >= 0", name="ck_pr_required_approvals_nonneg"),
        CheckConstraint("approval_count >= 0 AND change_requests_count >= 0", name="ck_pr_review_counts_nonneg"),
        CheckConstraint("additions >= 0 AND deletions >= 0 AND changed_files_count >= 0", name="ck_pr_diff_stats_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gh_id)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    source_repo_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="SET NULL"), nullable=True)
    linked_trail_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_trails.id", ondelete="SET NULL"), index=True, nullable=True)
    linked_merge_train_car_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("merge_train_cars.id", ondelete="SET NULL"), index=True, nullable=True)
    linked_stack_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("diff_stacks.id", ondelete="SET NULL"), nullable=True)
    linked_issue_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("issues.id", ondelete="SET NULL"), nullable=True)
    author_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True)
    merged_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    pr_number: Mapped[int] = mapped_column(Integer, nullable=False)
    pr_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="open", nullable=False)
    merge_method: Mapped[str] = mapped_column(String(24), default="squash", nullable=False)
    source_branch: Mapped[str] = mapped_column(String(180), nullable=False)
    target_branch: Mapped[str] = mapped_column(String(180), default="main", nullable=False)
    head_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    base_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    merge_commit_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    is_draft: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_cross_fork: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    review_decision: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    required_approvals: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    approval_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    change_requests_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comment_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    additions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deletions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    changed_files_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    labels_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    requested_reviewers_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    approvers_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    reviews_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    status_checks_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    auto_merge_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    auto_merge_method: Mapped[str] = mapped_column(String(24), default="merge_train", nullable=False)
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, onupdate=_gh_utc, nullable=False)


class RepoStar(Base):
    __tablename__ = "repo_stars"
    __table_args__ = (
        UniqueConstraint("repo_id", "actor_login", name="uq_star_repo_actor"),
        Index("ix_stars_repo_active_time", "repo_id", "is_active", "starred_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gh_id)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True)
    actor_login: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    source_surface: Mapped[str] = mapped_column(String(32), default="repo_header", nullable=False)
    list_bucket: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    starred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)


class RepoFork(Base):
    __tablename__ = "repo_forks"
    __table_args__ = (
        UniqueConstraint("source_repo_id", "fork_repo_id", name="uq_fork_source_target"),
        UniqueConstraint("org_id", "fork_code", name="uq_fork_org_code"),
        Index("ix_forks_source_sync", "source_repo_id", "sync_status"),
        CheckConstraint("ahead_by >= 0 AND behind_by >= 0", name="ck_fork_divergence_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gh_id)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    source_repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    fork_repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    forked_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    fork_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    default_branch: Mapped[str] = mapped_column(String(120), default="main", nullable=False)
    sync_status: Mapped[str] = mapped_column(String(24), default="in_sync", nullable=False)
    ahead_by: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    behind_by: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_synced_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    upstream_head_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    auto_sync_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, onupdate=_gh_utc, nullable=False)


class ReleaseRecord(Base):
    __tablename__ = "releases"
    __table_args__ = (
        UniqueConstraint("repo_id", "release_code", name="uq_release_repo_code"),
        UniqueConstraint("repo_id", "tag_name", name="uq_release_repo_tag"),
        Index("ix_releases_repo_status_latest", "repo_id", "status", "is_latest"),
        CheckConstraint("semver_major >= 0 AND semver_minor >= 0 AND semver_patch >= 0", name="ck_release_semver_nonneg"),
        CheckConstraint("download_count >= 0", name="ck_release_downloads_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gh_id)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    tag_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("git_tags.id", ondelete="SET NULL"), nullable=True)
    author_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    release_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    tag_name: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    target_commitish: Mapped[str] = mapped_column(String(120), default="main", nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    body_markdown: Mapped[str] = mapped_column(Text, default="", nullable=False)
    semver_major: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    semver_minor: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    semver_patch: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    semver_prerelease: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    is_draft: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_prerelease: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_latest: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    assets_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    checksum_manifest_sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    sbom_uri: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    download_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, onupdate=_gh_utc, nullable=False)


class DiscussionThread(Base):
    __tablename__ = "discussion_threads"
    __table_args__ = (
        UniqueConstraint("repo_id", "discussion_number", name="uq_discussion_repo_num"),
        UniqueConstraint("repo_id", "discussion_code", name="uq_discussion_repo_code"),
        Index("ix_discussions_repo_cat_state", "repo_id", "category", "state"),
        CheckConstraint("discussion_number >= 1", name="ck_discussion_num_positive"),
        CheckConstraint("upvote_count >= 0 AND comment_count >= 0", name="ck_discussion_counts_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gh_id)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    author_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    answered_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    linked_pr_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("pull_requests.id", ondelete="SET NULL"), nullable=True)
    linked_issue_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("issues.id", ondelete="SET NULL"), nullable=True)
    discussion_number: Mapped[int] = mapped_column(Integer, nullable=False)
    discussion_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="q_and_a", nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    body_markdown: Mapped[str] = mapped_column(Text, default="", nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="open", nullable=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_answered: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    answer_body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    upvote_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comment_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    labels_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    replies_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, onupdate=_gh_utc, nullable=False)


class LfsObject(Base):
    __tablename__ = "lfs_objects"
    __table_args__ = (
        UniqueConstraint("repo_id", "oid", name="uq_lfs_repo_oid"),
        Index("ix_lfs_objects_repo_state", "repo_id", "state"),
        CheckConstraint("size_bytes >= 0", name="ck_lfs_size_nonneg"),
        CheckConstraint("chunk_count >= 0 AND chunk_size_bytes >= 1", name="ck_lfs_chunks_valid"),
        CheckConstraint("download_count >= 0", name="ck_lfs_downloads_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gh_id)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    uploaded_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    oid: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    hash_algo: Mapped[str] = mapped_column(String(16), default="sha256", nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(32), default="local_chunked", nullable=False)
    storage_uri: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), default="application/octet-stream", nullable=False)
    chunk_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    chunk_size_bytes: Mapped[int] = mapped_column(Integer, default=4_194_304, nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pointer_version: Mapped[str] = mapped_column(String(80), default="https://git-lfs.github.com/spec/v1", nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    download_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, onupdate=_gh_utc, nullable=False)


class LfsLock(Base):
    __tablename__ = "lfs_locks"
    __table_args__ = (
        UniqueConstraint("repo_id", "lock_code", name="uq_lfs_lock_repo_code"),
        UniqueConstraint("repo_id", "path", "refspec", name="uq_lfs_lock_repo_path_ref"),
        Index("ix_lfs_locks_repo_state", "repo_id", "state"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gh_id)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    owner_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True)
    unlocked_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    lock_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    path: Mapped[str] = mapped_column(String(512), nullable=False)
    refspec: Mapped[str] = mapped_column(String(180), default="refs/heads/main", nullable=False)
    owner_name: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    reason: Mapped[str] = mapped_column(String(280), default="", nullable=False)
    locked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    unlocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, onupdate=_gh_utc, nullable=False)


class GitHubActionWorkflow(Base):
    __tablename__ = "github_action_workflows"
    __table_args__ = (
        UniqueConstraint("repo_id", "workflow_code", name="uq_gha_wf_repo_code"),
        UniqueConstraint("repo_id", "file_path", name="uq_gha_wf_repo_path"),
        Index("ix_gha_wf_repo_active_val", "repo_id", "is_active", "validation_status"),
        CheckConstraint("job_count >= 0 AND version_number >= 1", name="ck_gha_wf_counts_valid"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gh_id)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    created_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    workflow_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    file_path: Mapped[str] = mapped_column(String(256), nullable=False)
    ref_name: Mapped[str] = mapped_column(String(120), default="main", nullable=False)
    raw_yaml: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    triggers_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    permissions_json: Mapped[dict[str, str]] = mapped_column(JSON, default=dict, nullable=False)
    env_json: Mapped[dict[str, str]] = mapped_column(JSON, default=dict, nullable=False)
    jobs_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    matrix_summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    compiled_dag_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    validation_status: Mapped[str] = mapped_column(String(24), default="valid", nullable=False)
    validation_errors_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    validation_warnings_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    job_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, onupdate=_gh_utc, nullable=False)


class GitHubActionRun(Base):
    __tablename__ = "github_action_runs"
    __table_args__ = (
        UniqueConstraint("repo_id", "run_code", name="uq_gha_run_repo_code"),
        UniqueConstraint("workflow_id", "run_number", name="uq_gha_run_wf_num"),
        Index("ix_gha_runs_repo_status", "repo_id", "status", "conclusion"),
        CheckConstraint("run_number >= 1 AND attempt_number >= 1", name="ck_gha_run_nums_positive"),
        CheckConstraint("duration_seconds >= 0", name="ck_gha_run_duration_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gh_id)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    workflow_id: Mapped[str] = mapped_column(String(36), ForeignKey("github_action_workflows.id", ondelete="CASCADE"), index=True, nullable=False)
    triggered_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    linked_pr_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("pull_requests.id", ondelete="SET NULL"), nullable=True)
    linked_pipeline_run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("pipeline_runs.id", ondelete="SET NULL"), nullable=True)
    run_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    run_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    event_name: Mapped[str] = mapped_column(String(48), default="push", nullable=False)
    head_branch: Mapped[str] = mapped_column(String(180), default="main", nullable=False)
    head_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="queued", nullable=False)
    conclusion: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    is_dry_run: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    inputs_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    matrix_plan_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    job_results_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    artifacts_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    logs_excerpt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, onupdate=_gh_utc, nullable=False)


class SshKeyRecord(Base):
    __tablename__ = "ssh_key_records"
    __table_args__ = (
        UniqueConstraint("org_id", "key_code", name="uq_ssh_key_org_code"),
        UniqueConstraint("fingerprint_sha256", name="uq_ssh_key_fingerprint"),
        Index("ix_ssh_keys_user_state", "user_id", "state"),
        CheckConstraint("bit_length >= 0 AND usage_count >= 0", name="ck_ssh_key_metrics_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gh_id)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True)
    key_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    key_type: Mapped[str] = mapped_column(String(48), nullable=False)
    public_key: Mapped[str] = mapped_column(Text, nullable=False)
    fingerprint_sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    comment: Mapped[str] = mapped_column(String(180), default="", nullable=False)
    bit_length: Mapped[int] = mapped_column(Integer, default=256, nullable=False)
    scopes_json: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["git:read"], nullable=False)
    authorized_command: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    is_agent_key: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_signing_key: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    usage_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoke_reason: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, onupdate=_gh_utc, nullable=False)


class AgentRepoCard(Base):
    __tablename__ = "agent_repo_cards"
    __table_args__ = (
        UniqueConstraint("repo_id", name="uq_agent_card_repo"),
        UniqueConstraint("org_id", "card_code", name="uq_agent_card_org_code"),
        Index("ix_agent_cards_grade_score", "readiness_grade", "ai_readiness_score"),
        CheckConstraint("ai_readiness_score >= 0 AND ai_readiness_score <= 100", name="ck_agent_card_score_range"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gh_id)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    updated_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    card_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    source_file: Mapped[str] = mapped_column(String(48), default="AGENTS.md", nullable=False)
    raw_markdown: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    model_or_agent_name: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    primary_task: Mapped[str] = mapped_column(String(120), default="coding-agent", nullable=False)
    license_spdx: Mapped[str] = mapped_column(String(64), default="Apache-2.0", nullable=False)
    capabilities_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    tools_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    frameworks_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    safety_notes_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    eval_claims_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    ai_readiness_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    readiness_grade: Mapped[str] = mapped_column(String(8), default="C", nullable=False)
    rubric_breakdown_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    missing_sections_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    has_agents_md: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_skill_md: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_model_card: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, onupdate=_gh_utc, nullable=False)


class EvalLeaderboardEntry(Base):
    __tablename__ = "eval_leaderboard_entries"
    __table_args__ = (
        UniqueConstraint("org_id", "entry_code", name="uq_eval_lb_org_code"),
        Index("ix_eval_lb_suite_rank", "benchmark_suite", "rank_position"),
        CheckConstraint("overall_score >= 0 AND overall_score <= 100", name="ck_eval_lb_score_range"),
        CheckConstraint("pass_rate_pct >= 0 AND pass_rate_pct <= 100", name="ck_eval_lb_pass_rate_range"),
        CheckConstraint("tamper_block_rate_pct >= 0 AND tamper_block_rate_pct <= 100", name="ck_eval_lb_tamper_range"),
        CheckConstraint("tasks_total >= 0 AND tasks_passed >= 0 AND tasks_passed <= tasks_total", name="ck_eval_lb_tasks_valid"),
        CheckConstraint("rank_position >= 1", name="ck_eval_lb_rank_positive"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gh_id)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    agent_card_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_repo_cards.id", ondelete="SET NULL"), nullable=True)
    trail_eval_run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("trail_eval_runs.id", ondelete="SET NULL"), nullable=True)
    submitted_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    entry_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    benchmark_suite: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    agent_harness: Mapped[str] = mapped_column(String(96), default="anvil-agent", nullable=False)
    version_tag: Mapped[str] = mapped_column(String(48), default="v3.0.0", nullable=False)
    overall_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    pass_rate_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    tamper_block_rate_pct: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    avg_latency_sec: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    avg_cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    tokens_per_task: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tasks_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tasks_passed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rank_position: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    previous_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rank_delta: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(24), default="verified", nullable=False)
    evidence_uri: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gh_utc, onupdate=_gh_utc, nullable=False)


GITHUB_AI_MODEL_REGISTRY: dict[str, type[Base]] = {
    "pull_requests": PullRequestRecord,
    "repo_stars": RepoStar,
    "repo_forks": RepoFork,
    "releases": ReleaseRecord,
    "discussion_threads": DiscussionThread,
    "lfs_objects": LfsObject,
    "lfs_locks": LfsLock,
    "github_action_workflows": GitHubActionWorkflow,
    "github_action_runs": GitHubActionRun,
    "ssh_key_records": SshKeyRecord,
    "agent_repo_cards": AgentRepoCard,
    "eval_leaderboard_entries": EvalLeaderboardEntry,
}

GITHUB_AI_STATUS_ENUMS: dict[str, tuple[str, ...]] = {
    "pr_state": ("draft", "open", "in_review", "approved", "changes_requested", "queued", "merged", "closed"),
    "pr_review_decision": ("pending", "approved", "changes_requested", "dismissed"),
    "pr_merge_method": ("squash", "merge_commit", "rebase", "merge_train"),
    "fork_sync_status": ("in_sync", "behind", "ahead", "diverged", "conflict"),
    "release_status": ("draft", "prerelease", "published", "yanked", "archived"),
    "discussion_category": ("q_and_a", "ideas", "announcements", "rfc", "agent_evals", "general"),
    "discussion_state": ("open", "answered", "locked", "closed"),
    "lfs_object_state": ("pending", "uploading", "verified", "corrupt", "deleted"),
    "lfs_lock_state": ("active", "released", "force_unlocked", "expired"),
    "gha_validation_status": ("valid", "warning", "invalid", "blocked_ssrf"),
    "gha_run_status": ("queued", "in_progress", "completed", "cancelled", "waiting"),
    "gha_run_conclusion": ("pending", "success", "failure", "cancelled", "skipped", "timed_out"),
    "ssh_key_type": ("ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521"),
    "ssh_key_state": ("active", "revoked", "expired", "pending_verify"),
    "readiness_grade": ("A+", "A", "B", "C", "D", "F"),
    "leaderboard_verification": ("pending", "verified", "flagged", "disqualified"),
}

GITHUB_AI_TABLE_DOMAIN_GROUPS: dict[str, tuple[str, ...]] = {
    "github_collaboration": ("pull_requests", "repo_stars", "repo_forks", "releases", "discussion_threads"),
    "github_lfs_and_ssh": ("lfs_objects", "lfs_locks", "ssh_key_records"),
    "github_actions": ("github_action_workflows", "github_action_runs"),
    "ai_hub_and_evals": ("agent_repo_cards", "eval_leaderboard_entries"),
}

GITHUB_AI_CREATION_ORDER: tuple[str, ...] = (
    "pull_requests",
    "repo_stars",
    "repo_forks",
    "releases",
    "discussion_threads",
    "lfs_objects",
    "lfs_locks",
    "github_action_workflows",
    "github_action_runs",
    "ssh_key_records",
    "agent_repo_cards",
    "eval_leaderboard_entries",
)


def parse_semver_tag(tag_name: str) -> dict[str, Any]:
    """Parse a SemVer git tag such as v3.0.0-alpha.1 into numeric components."""
    match = SEMVER_TAG_RE.fullmatch((tag_name or "").strip())
    if not match:
        raise ValueError(f"Tag {tag_name!r} is not valid SemVer")
    return {
        "major": int(match.group("major")),
        "minor": int(match.group("minor")),
        "patch": int(match.group("patch")),
        "prerelease": match.group("pre") or "",
        "build": match.group("build") or "",
    }


def compare_semver_tags(left: str, right: str) -> int:
    """Compare two SemVer tags returning -1, 0, or 1 per SemVer 2.0 precedence."""
    a = parse_semver_tag(left)
    b = parse_semver_tag(right)
    core_a = (a["major"], a["minor"], a["patch"])
    core_b = (b["major"], b["minor"], b["patch"])
    if core_a != core_b:
        return -1 if core_a < core_b else 1
    pre_a, pre_b = a["prerelease"], b["prerelease"]
    if pre_a == pre_b:
        return 0
    if not pre_a:
        return 1
    if not pre_b:
        return -1
    parts_a, parts_b = pre_a.split("."), pre_b.split(".")
    for seg_a, seg_b in zip(parts_a, parts_b, strict=False):
        if seg_a == seg_b:
            continue
        num_a, num_b = seg_a.isdigit(), seg_b.isdigit()
        if num_a and num_b:
            return -1 if int(seg_a) < int(seg_b) else 1
        if num_a != num_b:
            return -1 if num_a else 1
        return -1 if seg_a < seg_b else 1
    return -1 if len(parts_a) < len(parts_b) else 1


def format_pr_merge_ref(pr_number: int, *, kind: str = "head") -> str:
    """Build canonical GitHub-compatible PR ref path (refs/pull/{n}/head|merge)."""
    if pr_number < 1:
        raise ValueError("pr_number must be >= 1")
    if kind not in ("head", "merge"):
        raise ValueError(f"Unsupported PR ref kind: {kind}")
    return f"refs/pull/{pr_number}/{kind}"


def validate_lfs_oid(oid: str) -> str:
    """Normalize and validate a lowercase 64-hex SHA-256 Git LFS object ID."""
    cleaned = (oid or "").strip().lower()
    if cleaned.startswith("sha256:"):
        cleaned = cleaned[7:]
    if not LFS_OID_HEX_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid Git LFS SHA-256 OID: {oid!r}")
    return cleaned


def validate_github_ai_enum(enum_key: str, candidate: str) -> bool:
    """Check membership in a canonical v3.0.0 GitHub-for-AI status enum."""
    options = GITHUB_AI_STATUS_ENUMS.get(enum_key)
    if options is None:
        raise KeyError(f"Unknown GitHub-AI enum key: {enum_key}")
    return candidate in options


def compute_readiness_grade(score: float) -> str:
    """Map an AI-readiness rubric score (0..100) to its canonical letter grade."""
    val = Decimal(str(max(0.0, min(100.0, score)))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    thresholds = (
        (Decimal("93"), "A+"),
        (Decimal("85"), "A"),
        (Decimal("75"), "B"),
        (Decimal("60"), "C"),
        (Decimal("45"), "D"),
    )
    for cutoff, grade in thresholds:
        if val >= cutoff:
            return grade
    return "F"


def compute_trending_velocity(
    star_timestamps: list[datetime],
    *,
    now: datetime | None = None,
    half_life_days: float = 7.0,
) -> float:
    """Compute time-decayed star velocity score using exponential half-life decay."""
    anchor = now or _gh_utc()
    if half_life_days <= 0:
        raise ValueError("half_life_days must be positive")
    decay_k = math.log(2.0) / half_life_days
    weighted = 0.0
    for ts in star_timestamps:
        ts_aware = ts if ts.tzinfo is not None else ts.replace(tzinfo=timezone.utc)
        age_days = max(0.0, (anchor - ts_aware).total_seconds() / 86400.0)
        weighted += math.exp(-decay_k * age_days)
    return float(Decimal(str(weighted)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def calculate_rank_deltas(previous_ranks: dict[str, int], current_ranks: dict[str, int]) -> dict[str, int]:
    """Compute positive-means-improved rank deltas across leaderboard snapshots."""
    deltas: dict[str, int] = {}
    for code, cur_rank in current_ranks.items():
        prev = previous_ranks.get(code)
        deltas[code] = 0 if prev is None else (prev - cur_rank)
    return deltas


def inspect_github_ai_fk_matrix() -> dict[str, dict[str, list[str]]]:
    """Inspect inbound and outbound foreign keys partitioned by internal vs legacy parent tables."""
    own_names = set(GITHUB_AI_MODEL_REGISTRY.keys())
    matrix: dict[str, dict[str, list[str]]] = {}
    for tbl_name in GITHUB_AI_CREATION_ORDER:
        tbl = GITHUB_AI_MODEL_REGISTRY[tbl_name].__table__
        internal_parents: list[str] = []
        external_parents: list[str] = []
        for fk in tbl.foreign_keys:
            target_tbl = fk.column.table.name
            entry = f"{fk.parent.name}->{target_tbl}.{fk.column.name}({fk.ondelete or 'NO ACTION'})"
            if target_tbl in own_names:
                internal_parents.append(entry)
            else:
                external_parents.append(entry)
        matrix[tbl_name] = {
            "internal_fks": sorted(internal_parents),
            "external_fks": sorted(external_parents),
        }
    return matrix


def summarize_github_ai_constraints() -> dict[str, dict[str, Any]]:
    """Return nullability, constraint counts, and SHA-256 schema fingerprint per v3 table."""
    report: dict[str, dict[str, Any]] = {}
    for tbl_name in GITHUB_AI_CREATION_ORDER:
        tbl = GITHUB_AI_MODEL_REGISTRY[tbl_name].__table__
        required_cols = [c.name for c in tbl.columns if not c.nullable and c.default is None and not c.primary_key]
        sig_input = "|".join(f"{c.name}:{c.type}" for c in tbl.columns)
        report[tbl_name] = {
            "total_columns": len(tbl.columns),
            "required_without_default": required_cols,
            "unique_constraint_names": sorted(c.name or "" for c in tbl.constraints if isinstance(c, UniqueConstraint)),
            "check_constraint_names": sorted(c.name or "" for c in tbl.constraints if isinstance(c, CheckConstraint)),
            "index_names": sorted(idx.name or "" for idx in tbl.indexes),
            "schema_fingerprint": hashlib.sha256(sig_input.encode("utf-8")).hexdigest()[:16],
        }
    return report


def count_github_ai_rows(session: Session) -> dict[str, int]:
    """Count rows currently persisted in each of the 12 GitHub-for-AI tables."""
    out: dict[str, int] = {}
    for tbl_name in GITHUB_AI_CREATION_ORDER:
        orm_cls = GITHUB_AI_MODEL_REGISTRY[tbl_name]
        stmt = select(func.count()).select_from(orm_cls)
        val = session.execute(stmt).scalar()
        out[tbl_name] = int(val or 0)
    return out


def verify_github_ai_metadata_health() -> dict[str, Any]:
    """Verify all 12 v3 tables are attached to Base.metadata with valid FK targets."""
    meta_tables = Base.metadata.tables
    unregistered = [t for t in GITHUB_AI_CREATION_ORDER if t not in meta_tables]
    broken_fks: list[str] = []
    for tbl_name in GITHUB_AI_CREATION_ORDER:
        tbl = GITHUB_AI_MODEL_REGISTRY[tbl_name].__table__
        for fk in tbl.foreign_keys:
            parent_tbl = fk.column.table.name
            if parent_tbl not in meta_tables:
                broken_fks.append(f"{tbl_name}.{fk.parent.name}->{parent_tbl}")
    return {
        "github_ai_table_count": len(GITHUB_AI_MODEL_REGISTRY),
        "unregistered_tables": unregistered,
        "broken_fks": broken_fks,
        "enum_count": len(GITHUB_AI_STATUS_ENUMS),
        "domain_groups": {k: list(v) for k, v in GITHUB_AI_TABLE_DOMAIN_GROUPS.items()},
        "window_default_cutoff": (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(),
    }


def row_to_public_dict(instance: Base, *, omit_fields: tuple[str, ...] = ()) -> dict[str, Any]:
    """Serialize a v3 ORM instance converting timezone timestamps to ISO-8601 strings."""
    skip = set(omit_fields)
    result: dict[str, Any] = {}
    for col in instance.__table__.columns:
        if col.name in skip:
            continue
        raw = getattr(instance, col.name)
        if isinstance(raw, datetime):
            result[col.name] = raw.isoformat()
        elif isinstance(raw, Decimal):
            result[col.name] = float(raw)
        else:
            result[col.name] = raw
    return result
