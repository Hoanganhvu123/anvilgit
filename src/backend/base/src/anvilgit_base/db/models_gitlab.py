"""SQLAlchemy 2.0 ORM schema (10 GitLab-parity tables) for AnvilGit v2.0.0."""

from __future__ import annotations

import hashlib
import re
import uuid
from collections import defaultdict, deque
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import (
    JSON,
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

GITLAB_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,240}$")
GITLAB_CODE_RE = re.compile(r"^[A-Z]{2,6}-[A-Z0-9]{4,12}$")


def _gl_uuid() -> str:
    return str(uuid.uuid4())


def _gl_now() -> datetime:
    return datetime.now(timezone.utc)


def _sha256_text(content: str) -> str:
    return hashlib.sha256((content or "").encode("utf-8")).hexdigest()


class EpicRecord(Base):
    __tablename__ = "epics"
    __table_args__ = (
        UniqueConstraint("org_id", "epic_code", name="uq_epic_org_code"),
        Index("ix_epics_org_status", "org_id", "status"),
        CheckConstraint("weight_total >= 0", name="ck_epic_weight_total_nonneg"),
        CheckConstraint("completed_weight >= 0", name="ck_epic_completed_weight_nonneg"),
        CheckConstraint("progress_pct >= 0 AND progress_pct <= 100", name="ck_epic_progress_range"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gl_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="SET NULL"), index=True, nullable=True)
    parent_epic_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("epics.id", ondelete="SET NULL"), index=True, nullable=True)
    epic_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="open", nullable=False)
    color_hex: Mapped[str] = mapped_column(String(16), default="#3b82f6", nullable=False)
    labels_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    weight_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_weight: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    issue_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    closed_issue_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    progress_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    confidential: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    author_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    start_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, onupdate=_gl_now, nullable=False)


class ProjectMilestone(Base):
    __tablename__ = "project_milestones"
    __table_args__ = (
        UniqueConstraint("repo_id", "milestone_code", name="uq_milestone_repo_code"),
        Index("ix_milestones_repo_state", "repo_id", "state"),
        CheckConstraint("total_issues >= 0", name="ck_milestone_total_issues_nonneg"),
        CheckConstraint("closed_issues >= 0", name="ck_milestone_closed_issues_nonneg"),
        CheckConstraint("total_weight >= 0", name="ck_milestone_total_weight_nonneg"),
        CheckConstraint("completed_weight >= 0", name="ck_milestone_completed_weight_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gl_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    milestone_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    start_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_issues: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    closed_issues: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_weight: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_weight: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    burndown_snapshot_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    owner_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, onupdate=_gl_now, nullable=False)


class IssueBoard(Base):
    __tablename__ = "issue_boards"
    __table_args__ = (
        UniqueConstraint("repo_id", "board_code", name="uq_board_repo_code"),
        Index("ix_boards_repo_default", "repo_id", "is_default"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gl_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    milestone_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("project_milestones.id", ondelete="SET NULL"), index=True, nullable=True)
    board_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    columns_json: Mapped[list[str]] = mapped_column(
        JSON,
        default=lambda: ["backlog", "ready", "in_progress", "in_review", "done"],
        nullable=False,
    )
    wip_limits_json: Mapped[dict[str, int]] = mapped_column(JSON, default=dict, nullable=False)
    labels_filter_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    assignee_filter: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sort_order: Mapped[str] = mapped_column(String(32), default="priority_desc", nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, onupdate=_gl_now, nullable=False)


class IssueItem(Base):
    __tablename__ = "issues"
    __table_args__ = (
        UniqueConstraint("repo_id", "issue_iid", name="uq_issue_repo_iid"),
        UniqueConstraint("repo_id", "issue_code", name="uq_issue_repo_code"),
        Index("ix_issues_repo_state_col", "repo_id", "state", "board_column"),
        Index("ix_issues_epic_milestone", "epic_id", "milestone_id"),
        CheckConstraint("issue_iid >= 1", name="ck_issue_iid_positive"),
        CheckConstraint("weight >= 0", name="ck_issue_weight_nonneg"),
        CheckConstraint("time_estimate_sec >= 0 AND time_spent_sec >= 0", name="ck_issue_time_nonneg"),
        CheckConstraint("triage_confidence >= 0 AND triage_confidence <= 1", name="ck_issue_triage_conf_range"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gl_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    board_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("issue_boards.id", ondelete="SET NULL"), index=True, nullable=True)
    epic_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("epics.id", ondelete="SET NULL"), index=True, nullable=True)
    milestone_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("project_milestones.id", ondelete="SET NULL"), index=True, nullable=True)
    linked_trail_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_trails.id", ondelete="SET NULL"), index=True, nullable=True)
    worktree_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("worktrees.id", ondelete="SET NULL"), index=True, nullable=True)
    issue_iid: Mapped[int] = mapped_column(Integer, nullable=False)
    issue_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    issue_type: Mapped[str] = mapped_column(String(24), default="issue", nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="opened", nullable=False)
    board_column: Mapped[str] = mapped_column(String(48), default="backlog", nullable=False)
    priority: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    weight: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    labels_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    confidential: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    author_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    assignee_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True)
    triage_confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    triage_rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    time_estimate_sec: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    time_spent_sec: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    discussion_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    upvotes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    blocked_by_codes_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, onupdate=_gl_now, nullable=False)


class MergeTrainCar(Base):
    __tablename__ = "merge_train_cars"
    __table_args__ = (
        UniqueConstraint("repo_id", "car_code", name="uq_train_car_repo_code"),
        Index("ix_train_cars_repo_branch_pos", "repo_id", "target_branch", "position"),
        CheckConstraint("position >= 1", name="ck_train_car_pos_positive"),
        CheckConstraint("duration_seconds >= 0", name="ck_train_car_duration_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gl_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    trail_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_trails.id", ondelete="SET NULL"), index=True, nullable=True)
    batch_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("merge_batches.id", ondelete="SET NULL"), index=True, nullable=True)
    pipeline_run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("pipeline_runs.id", ondelete="SET NULL"), index=True, nullable=True)
    worktree_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("worktrees.id", ondelete="SET NULL"), nullable=True)
    author_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    car_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    target_branch: Mapped[str] = mapped_column(String(120), default="main", nullable=False)
    source_branch: Mapped[str] = mapped_column(String(180), nullable=False)
    source_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    target_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    speculative_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    merged_ref: Mapped[str] = mapped_column(String(220), default="", nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="waiting", nullable=False)
    changed_files_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    auto_merge_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    rebase_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    conflict_detected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    eject_reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    enqueued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, onupdate=_gl_now, nullable=False)


class GitLabCiConfig(Base):
    __tablename__ = "gitlab_ci_configs"
    __table_args__ = (
        UniqueConstraint("repo_id", "config_code", name="uq_gitlab_ci_repo_code"),
        Index("ix_gitlab_ci_repo_ref_active", "repo_id", "ref_name", "is_active"),
        CheckConstraint("version_number >= 1", name="ck_gitlab_ci_version_positive"),
        CheckConstraint("include_count >= 0 AND job_count >= 0", name="ck_gitlab_ci_counts_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gl_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    pipeline_run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("pipeline_runs.id", ondelete="SET NULL"), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    config_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    ref_name: Mapped[str] = mapped_column(String(120), default="main", nullable=False)
    file_path: Mapped[str] = mapped_column(String(256), default=".gitlab-ci.yml", nullable=False)
    raw_yaml: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    stages_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    variables_json: Mapped[dict[str, str]] = mapped_column(JSON, default=dict, nullable=False)
    includes_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    compiled_dag_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    validation_status: Mapped[str] = mapped_column(String(24), default="valid", nullable=False)
    validation_errors_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    validation_warnings_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    include_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    job_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, onupdate=_gl_now, nullable=False)


class WikiPage(Base):
    __tablename__ = "wiki_pages"
    __table_args__ = (
        UniqueConstraint("repo_id", "canonical_slug", name="uq_wiki_repo_canonical_slug"),
        Index("ix_wiki_repo_home_archived", "repo_id", "is_home", "is_archived"),
        CheckConstraint("version_number >= 1", name="ck_wiki_version_positive"),
        CheckConstraint("word_count >= 0", name="ck_wiki_word_count_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gl_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    author_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    last_editor_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    slug: Mapped[str] = mapped_column(String(240), index=True, nullable=False)
    canonical_slug: Mapped[str] = mapped_column(String(240), index=True, nullable=False)
    alias_slugs_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    format: Mapped[str] = mapped_column(String(24), default="markdown", nullable=False)
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    summary: Mapped[str] = mapped_column(String(280), default="", nullable=False)
    parent_slug: Mapped[str | None] = mapped_column(String(240), nullable=True)
    commit_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    front_matter_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    word_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_home: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, onupdate=_gl_now, nullable=False)


class CodeSnippet(Base):
    __tablename__ = "code_snippets"
    __table_args__ = (
        UniqueConstraint("org_id", "snippet_code", name="uq_snippet_org_code"),
        Index("ix_snippets_repo_visibility", "repo_id", "visibility"),
        CheckConstraint("line_count >= 0 AND byte_size >= 0", name="ck_snippet_size_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gl_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="SET NULL"), index=True, nullable=True)
    author_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    snippet_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(220), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    file_name: Mapped[str] = mapped_column(String(180), default="snippet.py", nullable=False)
    language: Mapped[str] = mapped_column(String(40), default="python", nullable=False)
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    visibility: Mapped[str] = mapped_column(String(24), default="internal", nullable=False)
    files_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    labels_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    line_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fork_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    view_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    secret_flagged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, onupdate=_gl_now, nullable=False)


class ContainerHelmArtifact(Base):
    __tablename__ = "container_helm_artifacts"
    __table_args__ = (
        UniqueConstraint("repo_id", "artifact_kind", "repository_path", "tag", name="uq_oci_helm_repo_kind_path_tag"),
        Index("ix_oci_helm_org_kind", "org_id", "artifact_kind"),
        CheckConstraint("size_bytes >= 0 AND layer_count >= 0", name="ck_oci_helm_size_nonneg"),
        CheckConstraint("vuln_critical >= 0 AND vuln_high >= 0 AND vuln_medium >= 0 AND vuln_low >= 0", name="ck_oci_helm_vuln_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gl_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    pipeline_run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("pipeline_runs.id", ondelete="SET NULL"), nullable=True)
    published_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    artifact_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    artifact_kind: Mapped[str] = mapped_column(String(24), default="oci_image", nullable=False)
    repository_path: Mapped[str] = mapped_column(String(220), index=True, nullable=False)
    tag: Mapped[str] = mapped_column(String(96), default="latest", nullable=False)
    digest_sha256: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    media_type: Mapped[str] = mapped_column(String(120), default="application/vnd.oci.image.manifest.v1+json", nullable=False)
    architecture: Mapped[str] = mapped_column(String(32), default="amd64", nullable=False)
    os_name: Mapped[str] = mapped_column(String(32), default="linux", nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    layer_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    manifest_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    chart_metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    vuln_critical: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    vuln_high: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    vuln_medium: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    vuln_low: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    signature_status: Mapped[str] = mapped_column(String(24), default="unsigned", nullable=False)
    sbom_uri: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    is_immutable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pull_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pushed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, nullable=False)


class AgentFlowRun(Base):
    __tablename__ = "agent_flow_runs"
    __table_args__ = (
        UniqueConstraint("repo_id", "flow_code", name="uq_agent_flow_repo_code"),
        Index("ix_agent_flows_repo_status_stage", "repo_id", "status", "current_stage"),
        CheckConstraint("max_budget_usd >= 0 AND spent_budget_usd >= 0", name="ck_agent_flow_budget_nonneg"),
        CheckConstraint("max_tokens >= 0 AND tokens_used >= 0", name="ck_agent_flow_tokens_nonneg"),
        CheckConstraint("max_steps >= 1 AND steps_executed >= 0", name="ck_agent_flow_steps_valid"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_gl_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    issue_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("issues.id", ondelete="SET NULL"), index=True, nullable=True)
    trail_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_trails.id", ondelete="SET NULL"), index=True, nullable=True)
    worktree_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("worktrees.id", ondelete="SET NULL"), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_sessions.id", ondelete="SET NULL"), nullable=True)
    pipeline_run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("pipeline_runs.id", ondelete="SET NULL"), nullable=True)
    merge_train_car_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("merge_train_cars.id", ondelete="SET NULL"), nullable=True)
    triggered_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    flow_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    flow_kind: Mapped[str] = mapped_column(String(32), default="issue_to_merge_train", nullable=False)
    current_stage: Mapped[str] = mapped_column(String(32), default="issue", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="queued", nullable=False)
    branch_name: Mapped[str] = mapped_column(String(180), default="", nullable=False)
    plan_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    patch_diff: Mapped[str] = mapped_column(Text, default="", nullable=False)
    stage_history_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    checkpoints_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    max_budget_usd: Mapped[float] = mapped_column(Float, default=5.0, nullable=False)
    spent_budget_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_tokens: Mapped[int] = mapped_column(Integer, default=200000, nullable=False)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_steps: Mapped[int] = mapped_column(Integer, default=24, nullable=False)
    steps_executed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rollback_ref: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    error_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_gl_now, onupdate=_gl_now, nullable=False)


GITLAB_MODEL_REGISTRY: dict[str, type[Base]] = {
    "epics": EpicRecord,
    "project_milestones": ProjectMilestone,
    "issue_boards": IssueBoard,
    "issues": IssueItem,
    "merge_train_cars": MergeTrainCar,
    "gitlab_ci_configs": GitLabCiConfig,
    "wiki_pages": WikiPage,
    "code_snippets": CodeSnippet,
    "container_helm_artifacts": ContainerHelmArtifact,
    "agent_flow_runs": AgentFlowRun,
}

GITLAB_STATUS_ENUMS: dict[str, tuple[str, ...]] = {
    "epic_status": ("open", "in_progress", "blocked", "closed"),
    "milestone_state": ("active", "closed", "planned"),
    "issue_type": ("issue", "incident", "task", "test_case", "objective"),
    "issue_state": ("opened", "in_progress", "in_review", "blocked", "closed"),
    "issue_priority": ("low", "medium", "high", "critical"),
    "merge_train_status": ("waiting", "rebasing", "running", "merged", "ejected", "cancelled"),
    "ci_validation_status": ("valid", "warning", "invalid", "blocked_ssrf"),
    "wiki_format": ("markdown", "rdoc", "asciidoc", "org"),
    "snippet_visibility": ("private", "internal", "public"),
    "artifact_kind": ("oci_image", "helm_chart", "sbom_bundle", "cosign_sig"),
    "artifact_signature_status": ("unsigned", "cosign_verified", "cosign_failed", "kms_signed"),
    "agent_flow_stage": ("issue", "plan", "worktree", "patch", "trail_gate", "merge_train", "completed"),
    "agent_flow_status": ("queued", "running", "paused", "completed", "failed", "rolled_back", "cancelled"),
}

GITLAB_TABLE_DOMAIN_GROUPS: dict[str, tuple[str, ...]] = {
    "gitlab_planning": ("epics", "project_milestones", "issue_boards", "issues"),
    "gitlab_delivery": ("merge_train_cars", "gitlab_ci_configs", "container_helm_artifacts"),
    "gitlab_knowledge": ("wiki_pages", "code_snippets"),
    "gitlab_duo_flows": ("agent_flow_runs",),
}

GITLAB_MODEL_CREATION_ORDER: tuple[str, ...] = (
    "epics",
    "project_milestones",
    "issue_boards",
    "issues",
    "merge_train_cars",
    "gitlab_ci_configs",
    "wiki_pages",
    "code_snippets",
    "container_helm_artifacts",
    "agent_flow_runs",
)


def normalize_wiki_slug(raw_title_or_slug: str) -> str:
    """Normalize a GitLab-style wiki slug preserving nested hierarchy segments."""
    cleaned = (raw_title_or_slug or "").strip().lower().replace("\\", "/")
    segments: list[str] = []
    for part in cleaned.split("/"):
        normalized = re.sub(r"[^a-z0-9._-]+", "-", part).strip("-.")
        if not normalized or normalized in {".", ".."}:
            continue
        segments.append(normalized)
    return "/".join(segments) or "home"


def compute_content_digest(text: str) -> str:
    """Return canonical lowercase SHA-256 hex digest for wiki, CI YAML, or snippet text."""
    return _sha256_text(text)


def compute_wiki_word_count(content: str) -> int:
    """Count meaningful words in wiki markdown after stripping fenced code markers."""
    stripped = re.sub(r"```[a-zA-Z0-9_-]*", " ", content or "")
    return len(re.findall(r"[A-Za-z0-9_]+", stripped))


def compute_snippet_metrics(content: str) -> dict[str, Any]:
    """Compute canonical line count, byte size, and SHA-256 digest for a CodeSnippet."""
    text = content or ""
    lines = text.splitlines() if text else []
    encoded = text.encode("utf-8")
    return {
        "line_count": len(lines),
        "byte_size": len(encoded),
        "content_sha256": _sha256_text(text),
    }


def compute_progress_percentage(completed: int, total: int) -> float:
    """Compute bounded percentage using exact Decimal HALF_UP rounding."""
    if total <= 0:
        return 0.0
    bounded = max(0, min(completed, total))
    pct = (Decimal(bounded) * Decimal("100")) / Decimal(total)
    return float(pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def validate_gitlab_enum_value(enum_name: str, value: str) -> bool:
    """Verify whether a candidate string belongs to a canonical GitLab-parity enum."""
    allowed = GITLAB_STATUS_ENUMS.get(enum_name)
    if allowed is None:
        raise KeyError(f"Unknown GitLab status enum: {enum_name}")
    return value in allowed


def get_gitlab_table_metadata_summary() -> dict[str, Any]:
    """Summarize columns, foreign keys, unique constraints, check constraints, and indexes."""
    summary: dict[str, Any] = {}
    for table_name in GITLAB_MODEL_CREATION_ORDER:
        model_cls = GITLAB_MODEL_REGISTRY[table_name]
        table = model_cls.__table__
        fks = sorted({f"{fk.parent.name}->{fk.target_fullname}" for fk in table.foreign_keys})
        uqs = sorted(
            c.name or "unnamed"
            for c in table.constraints
            if isinstance(c, UniqueConstraint)
        )
        checks = sorted(
            c.name or "unnamed"
            for c in table.constraints
            if isinstance(c, CheckConstraint)
        )
        indexes = sorted(idx.name or "unnamed" for idx in table.indexes)
        summary[table_name] = {
            "column_count": len(table.columns),
            "columns": [col.name for col in table.columns],
            "foreign_keys": fks,
            "unique_constraints": uqs,
            "check_constraints": checks,
            "indexes": indexes,
        }
    return summary


def resolve_gitlab_creation_order() -> list[str]:
    """Topologically sort the 10 GitLab-parity tables by intra-group FK dependencies."""
    group_set = set(GITLAB_MODEL_REGISTRY.keys())
    indegree: dict[str, int] = {name: 0 for name in GITLAB_MODEL_CREATION_ORDER}
    children: dict[str, list[str]] = defaultdict(list)

    for name in GITLAB_MODEL_CREATION_ORDER:
        table = GITLAB_MODEL_REGISTRY[name].__table__
        parents = {fk.column.table.name for fk in table.foreign_keys}
        for parent in parents:
            if parent in group_set and parent != name:
                children[parent].append(name)
                indegree[name] += 1

    queue = deque(name for name in GITLAB_MODEL_CREATION_ORDER if indegree[name] == 0)
    ordered: list[str] = []
    while queue:
        current = queue.popleft()
        ordered.append(current)
        for nxt in children[current]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    if len(ordered) != len(GITLAB_MODEL_CREATION_ORDER):
        raise RuntimeError("Cycle detected among GitLab-parity ORM table foreign keys")
    return ordered


def collect_gitlab_row_counts(session: Session) -> dict[str, int]:
    """Return live row counts across all 10 GitLab-parity tables."""
    counts: dict[str, int] = {}
    for table_name in GITLAB_MODEL_CREATION_ORDER:
        model_cls = GITLAB_MODEL_REGISTRY[table_name]
        counts[table_name] = int(session.execute(select(func.count()).select_from(model_cls)).scalar_one() or 0)
    return counts


def validate_gitlab_schema_alignment() -> dict[str, Any]:
    """Assert that every table in GITLAB_MODEL_REGISTRY is registered on Base.metadata."""
    missing = [name for name in GITLAB_MODEL_REGISTRY if name not in Base.metadata.tables]
    extra_fk_targets: list[str] = []
    for name, cls in GITLAB_MODEL_REGISTRY.items():
        for fk in cls.__table__.foreign_keys:
            target_table = fk.target_fullname.split(".", 1)[0]
            if target_table not in Base.metadata.tables:
                extra_fk_targets.append(f"{name}:{fk.target_fullname}")
    return {
        "gitlab_table_count": len(GITLAB_MODEL_REGISTRY),
        "missing_in_metadata": missing,
        "dangling_fk_targets": extra_fk_targets,
        "creation_order": resolve_gitlab_creation_order(),
        "enum_groups": sorted(GITLAB_STATUS_ENUMS.keys()),
        "domain_groups": {k: len(v) for k, v in GITLAB_TABLE_DOMAIN_GROUPS.items()},
    }


def serialize_gitlab_entity(row: Base, *, exclude: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Convert any GitLab-parity ORM row to a JSON-serializable dict."""
    payload: dict[str, Any] = {}
    for column in row.__table__.columns:
        if column.name in exclude:
            continue
        value = getattr(row, column.name)
        if isinstance(value, datetime):
            payload[column.name] = value.isoformat()
        else:
            payload[column.name] = value
    return payload
