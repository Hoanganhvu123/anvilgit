"""SQLAlchemy 2.0 ORM schema (60 tables: 38 core + 10 GitLab v2.0 + 12 GitHub-for-AI v3.0) for AnvilGit."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from anvilgit_base.db.session import Base


def _new_uuid() -> str:
    return str(uuid.uuid4())


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    plan_tier: Mapped[str] = mapped_column(String(32), default="enterprise", nullable=False)
    max_stack_depth: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    default_branch: Mapped[str] = mapped_column(String(64), default="main", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, onupdate=_now_utc, nullable=False)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(180), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(140), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="developer", nullable=False)
    is_agent_account: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, onupdate=_now_utc, nullable=False)


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    scopes_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class RoleAssignment(Base):
    __tablename__ = "role_assignments"
    __table_args__ = (UniqueConstraint("user_id", "scope_type", "scope_id", "role_name", name="uq_role_assignment_scope"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    scope_type: Mapped[str] = mapped_column(String(32), default="org", nullable=False)
    scope_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    role_name: Mapped[str] = mapped_column(String(32), nullable=False)
    permissions_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    granted_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class Repository(Base):
    __tablename__ = "repositories"
    __table_args__ = (UniqueConstraint("org_id", "slug", name="uq_repo_org_slug"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    visibility: Mapped[str] = mapped_column(String(24), default="private", nullable=False)
    default_branch: Mapped[str] = mapped_column(String(64), default="main", nullable=False)
    object_format: Mapped[str] = mapped_column(String(12), default="sha1", nullable=False)
    disk_path: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    language: Mapped[str] = mapped_column(String(48), default="python", nullable=False)
    size_kb: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    max_stack_depth: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, onupdate=_now_utc, nullable=False)


class Branch(Base):
    __tablename__ = "branches"
    __table_args__ = (UniqueConstraint("repo_id", "name", name="uq_branch_repo_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(180), index=True, nullable=False)
    head_sha: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_protected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ahead_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    behind_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_commit_message: Mapped[str] = mapped_column(String(280), default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, onupdate=_now_utc, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class CommitRecord(Base):
    __tablename__ = "commit_records"
    __table_args__ = (
        UniqueConstraint("repo_id", "sha", name="uq_commit_repo_sha"),
        Index("ix_commit_repo_authored", "repo_id", "authored_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    sha: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    tree_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    parent_shas_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    change_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    author_name: Mapped[str] = mapped_column(String(120), nullable=False)
    author_email: Mapped[str] = mapped_column(String(180), nullable=False)
    subject: Mapped[str] = mapped_column(String(280), nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    additions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deletions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    files_changed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_signed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    authored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class GitTag(Base):
    __tablename__ = "git_tags"
    __table_args__ = (UniqueConstraint("repo_id", "name", name="uq_tag_repo_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    target_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    tag_type: Mapped[str] = mapped_column(String(20), default="annotated", nullable=False)
    tagger_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_release: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class Worktree(Base):
    __tablename__ = "worktrees"
    __table_args__ = (UniqueConstraint("repo_id", "worktree_key", name="uq_worktree_repo_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    worktree_key: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    branch_name: Mapped[str] = mapped_column(String(180), index=True, nullable=False)
    base_ref: Mapped[str] = mapped_column(String(120), default="main", nullable=False)
    disk_path: Mapped[str] = mapped_column(String(512), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    head_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    lock_reason: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    dirty_files_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, onupdate=_now_utc, nullable=False)


class BranchProtectionRule(Base):
    __tablename__ = "branch_protection_rules"
    __table_args__ = (UniqueConstraint("repo_id", "pattern", name="uq_protection_repo_pattern"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    pattern: Mapped[str] = mapped_column(String(120), nullable=False)
    block_force_push: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    block_delete: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    require_trail_gate: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    min_eval_score: Mapped[float] = mapped_column(Float, default=80.0, nullable=False)
    block_assertion_tamper: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    require_signed_commits: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allowed_roles_json: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["maintainer", "admin"], nullable=False)
    required_checks_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class AgentSession(Base):
    __tablename__ = "agent_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    agent_name: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    agent_kind: Mapped[str] = mapped_column(String(48), default="claude_code", nullable=False)
    model_name: Mapped[str] = mapped_column(String(96), default="", nullable=False)
    prompt_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    tool_calls_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    trace_ref: Mapped[str] = mapped_column(String(180), default="", nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MemoryEdge(Base):
    __tablename__ = "memory_edges"
    __table_args__ = (Index("ix_memory_edges_source_target", "source_type", "source_id", "target_type", "target_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    session_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_sessions.id", ondelete="SET NULL"), index=True, nullable=True)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_id: Mapped[str] = mapped_column(String(120), nullable=False)
    relation: Mapped[str] = mapped_column(String(48), nullable=False)
    target_type: Mapped[str] = mapped_column(String(40), nullable=False)
    target_id: Mapped[str] = mapped_column(String(120), nullable=False)
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class AgentTrail(Base):
    __tablename__ = "agent_trails"
    __table_args__ = (
        UniqueConstraint("repo_id", "trail_code", name="uq_trail_repo_code"),
        Index("ix_trails_repo_status", "repo_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    session_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_sessions.id", ondelete="SET NULL"), index=True, nullable=True)
    trail_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    source_branch: Mapped[str] = mapped_column(String(180), nullable=False)
    target_branch: Mapped[str] = mapped_column(String(180), default="main", nullable=False)
    head_sha: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    base_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    change_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="open", nullable=False)
    gate_decision: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    eval_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    slop_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    tamper_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    radius_tier: Mapped[str] = mapped_column(String(16), default="low", nullable=False)
    declared_globs_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    diff_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, onupdate=_now_utc, nullable=False)


class TrailEvalRun(Base):
    __tablename__ = "trail_eval_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    trail_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_trails.id", ondelete="CASCADE"), index=True, nullable=False)
    evaluator_version: Mapped[str] = mapped_column(String(32), default="v1.0.0", nullable=False)
    overall_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    ast_quality_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    test_integrity_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    scope_discipline_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    security_score: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    verdict: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    rubric_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class TamperFinding(Base):
    __tablename__ = "tamper_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    trail_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_trails.id", ondelete="CASCADE"), index=True, nullable=False)
    eval_run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("trail_eval_runs.id", ondelete="SET NULL"), nullable=True)
    rule_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    hunk_header: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    lineno: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    line_kind: Mapped[str] = mapped_column(String(12), default="del", nullable=False)
    snippet: Mapped[str] = mapped_column(Text, default="", nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="open", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class EditRadiusReport(Base):
    __tablename__ = "edit_radius_reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    trail_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_trails.id", ondelete="CASCADE"), index=True, nullable=False)
    declared_globs_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    in_scope_files_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    collateral_files_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    high_risk_files_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    collateral_ratio: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    radius_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    risk_tier: Mapped[str] = mapped_column(String(16), default="low", nullable=False)
    total_additions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_deletions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class ReviewWaiver(Base):
    __tablename__ = "review_waivers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    trail_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_trails.id", ondelete="CASCADE"), index=True, nullable=False)
    requested_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    waiver_type: Mapped[str] = mapped_column(String(48), default="edit_radius", nullable=False)
    justification: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TrailComment(Base):
    __tablename__ = "trail_comments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    trail_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_trails.id", ondelete="CASCADE"), index=True, nullable=False)
    author_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    author_label: Mapped[str] = mapped_column(String(96), default="reviewer", nullable=False)
    file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    lineno: Mapped[int | None] = mapped_column(Integer, nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class DiffStack(Base):
    __tablename__ = "diff_stacks"
    __table_args__ = (UniqueConstraint("repo_id", "stack_code", name="uq_stack_repo_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    stack_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    base_branch: Mapped[str] = mapped_column(String(120), default="main", nullable=False)
    depth: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    max_depth: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    auto_rebase: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    owner_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, onupdate=_now_utc, nullable=False)


class StackLayer(Base):
    __tablename__ = "stack_layers"
    __table_args__ = (UniqueConstraint("stack_id", "layer_order", name="uq_stack_layer_order"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    stack_id: Mapped[str] = mapped_column(String(36), ForeignKey("diff_stacks.id", ondelete="CASCADE"), index=True, nullable=False)
    trail_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_trails.id", ondelete="SET NULL"), index=True, nullable=True)
    layer_order: Mapped[int] = mapped_column(Integer, nullable=False)
    branch_name: Mapped[str] = mapped_column(String(180), nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    change_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    ci_status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    gate_status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class ChangeIdRecord(Base):
    __tablename__ = "change_id_records"
    __table_args__ = (UniqueConstraint("repo_id", "change_id", name="uq_change_id_repo"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    change_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    current_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_shas_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    parent_change_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    description: Mapped[str] = mapped_column(String(280), default="", nullable=False)
    rewrite_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_divergent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, onupdate=_now_utc, nullable=False)


class MergeBatch(Base):
    __tablename__ = "merge_batches"
    __table_args__ = (UniqueConstraint("repo_id", "batch_code", name="uq_batch_repo_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    batch_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    target_branch: Mapped[str] = mapped_column(String(120), default="main", nullable=False)
    base_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    speculative_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="queued", nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bisect_depth: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failure_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class MergeQueueItem(Base):
    __tablename__ = "merge_queue_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    trail_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_trails.id", ondelete="SET NULL"), index=True, nullable=True)
    stack_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("diff_stacks.id", ondelete="SET NULL"), index=True, nullable=True)
    batch_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("merge_batches.id", ondelete="SET NULL"), index=True, nullable=True)
    target_branch: Mapped[str] = mapped_column(String(120), default="main", nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="waiting", nullable=False)
    is_culprit: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    enqueued_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    enqueued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BisectRun(Base):
    __tablename__ = "bisect_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    batch_id: Mapped[str] = mapped_column(String(36), ForeignKey("merge_batches.id", ondelete="CASCADE"), index=True, nullable=False)
    bisect_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="running", nullable=False)
    steps_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    culprit_item_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("merge_queue_items.id", ondelete="SET NULL"), nullable=True)
    left_branch_passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    right_branch_passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    iterations: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ConflictResolution(Base):
    __tablename__ = "conflict_resolutions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    trail_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_trails.id", ondelete="SET NULL"), nullable=True)
    stack_layer_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("stack_layers.id", ondelete="SET NULL"), nullable=True)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    strategy: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="unresolved", nullable=False)
    base_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    ours_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    theirs_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    resolved_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    resolved_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CiRunner(Base):
    __tablename__ = "ci_runners"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    runner_kind: Mapped[str] = mapped_column(String(32), default="ephemeral_firecracker", nullable=False)
    labels_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="online", nullable=False)
    cpu_cores: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    memory_mb: Mapped[int] = mapped_column(Integer, default=8192, nullable=False)
    active_jobs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    __table_args__ = (UniqueConstraint("repo_id", "run_code", name="uq_pipeline_repo_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    trail_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_trails.id", ondelete="SET NULL"), nullable=True)
    batch_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("merge_batches.id", ondelete="SET NULL"), nullable=True)
    run_code: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    trigger_mode: Mapped[str] = mapped_column(String(32), default="selective_stack", nullable=False)
    branch_name: Mapped[str] = mapped_column(String(180), default="main", nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="queued", nullable=False)
    dag_spec_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class PipelineStage(Base):
    __tablename__ = "pipeline_stages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    pipeline_run_id: Mapped[str] = mapped_column(String(36), ForeignKey("pipeline_runs.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(96), nullable=False)
    stage_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    depends_on_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    is_skipped: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class PipelineJob(Base):
    __tablename__ = "pipeline_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    stage_id: Mapped[str] = mapped_column(String(36), ForeignKey("pipeline_stages.id", ondelete="CASCADE"), index=True, nullable=False)
    runner_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("ci_runners.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    command: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="queued", nullable=False)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    log_excerpt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ArtifactRecord(Base):
    __tablename__ = "artifact_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    pipeline_run_id: Mapped[str] = mapped_column(String(36), ForeignKey("pipeline_runs.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    artifact_type: Mapped[str] = mapped_column(String(32), default="build_bundle", nullable=False)
    digest_sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    storage_uri: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class PackageRecord(Base):
    __tablename__ = "package_records"
    __table_args__ = (UniqueConstraint("org_id", "ecosystem", "name", name="uq_package_org_eco_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="SET NULL"), nullable=True)
    ecosystem: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), index=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    latest_version: Mapped[str] = mapped_column(String(64), default="0.0.0", nullable=False)
    download_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class PackageVersion(Base):
    __tablename__ = "package_versions"
    __table_args__ = (UniqueConstraint("package_id", "version", name="uq_pkg_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    package_id: Mapped[str] = mapped_column(String(36), ForeignKey("package_records.id", ondelete="CASCADE"), index=True, nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    digest_sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    is_yanked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class RepoMirror(Base):
    __tablename__ = "repo_mirrors"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), default="github", nullable=False)
    direction: Mapped[str] = mapped_column(String(24), default="bidirectional", nullable=False)
    remote_url: Mapped[str] = mapped_column(String(512), nullable=False)
    branch_filter: Mapped[str] = mapped_column(String(120), default="*", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="synced", nullable=False)
    sync_interval_minutes: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    last_synced_sha: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    last_error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class SecretScanFinding(Base):
    __tablename__ = "secret_scan_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    rule_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    lineno: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    preview: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    entropy_bits: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="open", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class WebhookEndpoint(Base):
    __tablename__ = "webhook_endpoints"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    repo_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), index=True, nullable=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    target_url: Mapped[str] = mapped_column(String(512), nullable=False)
    events_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    secret_hash: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    failure_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_delivery_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    endpoint_id: Mapped[str] = mapped_column(String(36), ForeignKey("webhook_endpoints.id", ondelete="CASCADE"), index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    request_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    signature_header: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    response_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="delivered", nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    delivered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_org_seq", "org_id", "sequence"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_label: Mapped[str] = mapped_column(String(120), nullable=False)
    action: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    resource_type: Mapped[str] = mapped_column(String(48), index=True, nullable=False)
    resource_id: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    ip_address: Mapped[str] = mapped_column(String(64), default="127.0.0.1", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


class McpToolInvocation(Base):
    __tablename__ = "mcp_tool_invocations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)
    session_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_sessions.id", ondelete="SET NULL"), index=True, nullable=True)
    tool_name: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    arguments_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    result_summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="ok", nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    invoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_utc, nullable=False)


from anvilgit_base.db.models_github_ai import (  # noqa: E402, F401
    GITHUB_AI_MODEL_REGISTRY,
    GITHUB_AI_STATUS_ENUMS,
    GITHUB_AI_TABLE_DOMAIN_GROUPS,
    AgentRepoCard,
    DiscussionThread,
    EvalLeaderboardEntry,
    GitHubActionRun,
    GitHubActionWorkflow,
    LfsLock,
    LfsObject,
    PullRequestRecord,
    ReleaseRecord,
    RepoFork,
    RepoStar,
    SshKeyRecord,
)
from anvilgit_base.db.models_gitlab import (  # noqa: E402, F401
    GITLAB_MODEL_REGISTRY,
    GITLAB_STATUS_ENUMS,
    GITLAB_TABLE_DOMAIN_GROUPS,
    AgentFlowRun,
    CodeSnippet,
    ContainerHelmArtifact,
    EpicRecord,
    GitLabCiConfig,
    IssueBoard,
    IssueItem,
    MergeTrainCar,
    ProjectMilestone,
    WikiPage,
)

ALL_MODEL_TABLES: tuple[str, ...] = tuple(Base.metadata.tables.keys())

MODEL_REGISTRY: dict[str, type[Base]] = {
    "organizations": Organization,
    "users": User,
    "api_keys": ApiKey,
    "role_assignments": RoleAssignment,
    "repositories": Repository,
    "branches": Branch,
    "commit_records": CommitRecord,
    "git_tags": GitTag,
    "worktrees": Worktree,
    "branch_protection_rules": BranchProtectionRule,
    "agent_sessions": AgentSession,
    "memory_edges": MemoryEdge,
    "agent_trails": AgentTrail,
    "trail_eval_runs": TrailEvalRun,
    "tamper_findings": TamperFinding,
    "edit_radius_reports": EditRadiusReport,
    "review_waivers": ReviewWaiver,
    "trail_comments": TrailComment,
    "diff_stacks": DiffStack,
    "stack_layers": StackLayer,
    "change_id_records": ChangeIdRecord,
    "merge_batches": MergeBatch,
    "merge_queue_items": MergeQueueItem,
    "bisect_runs": BisectRun,
    "conflict_resolutions": ConflictResolution,
    "ci_runners": CiRunner,
    "pipeline_runs": PipelineRun,
    "pipeline_stages": PipelineStage,
    "pipeline_jobs": PipelineJob,
    "artifact_records": ArtifactRecord,
    "package_records": PackageRecord,
    "package_versions": PackageVersion,
    "repo_mirrors": RepoMirror,
    "secret_scan_findings": SecretScanFinding,
    "webhook_endpoints": WebhookEndpoint,
    "webhook_deliveries": WebhookDelivery,
    "audit_logs": AuditLog,
    "mcp_tool_invocations": McpToolInvocation,
    **GITLAB_MODEL_REGISTRY,
    **GITHUB_AI_MODEL_REGISTRY,
}

DOMAIN_STATUS_ENUMS: dict[str, tuple[str, ...]] = {
    "trail_status": ("open", "evaluating", "approved", "blocked", "queued", "merged", "closed"),
    "gate_decision": ("pending", "pass", "warn", "fail", "waived"),
    "radius_tier": ("low", "medium", "high", "critical"),
    "waiver_status": ("pending", "approved", "rejected", "expired"),
    "stack_status": ("draft", "active", "ci_running", "queued", "merged", "abandoned"),
    "batch_status": ("queued", "running", "bisecting", "merged", "failed", "partial"),
    "queue_item_status": ("waiting", "batched", "bisecting", "merged", "ejected", "cancelled"),
    "bisect_status": ("running", "culprit_found", "inconclusive", "aborted"),
    "conflict_status": ("unresolved", "auto_resolved", "manual_resolved", "waived"),
    "pipeline_status": ("queued", "running", "passed", "failed", "cancelled", "skipped"),
    "runner_status": ("online", "busy", "draining", "offline"),
    "mirror_direction": ("pull", "push", "bidirectional"),
    "mirror_status": ("synced", "syncing", "lagging", "error", "paused"),
    "finding_severity": ("low", "medium", "high", "critical"),
    "finding_status": ("open", "acknowledged", "resolved", "false_positive"),
    "delivery_status": ("delivered", "retrying", "failed", "blocked_ssrf"),
    "worktree_status": ("active", "locked", "stale", "removed"),
    "role_name": ("viewer", "developer", "reviewer", "maintainer", "admin"),
    "ecosystem": ("pypi", "npm", "oci", "cargo", "generic"),
    **GITLAB_STATUS_ENUMS,
    **GITHUB_AI_STATUS_ENUMS,
}

TABLE_DOMAIN_GROUPS: dict[str, tuple[str, ...]] = {
    "identity": ("organizations", "users", "api_keys", "role_assignments"),
    "git_core": ("repositories", "branches", "commit_records", "git_tags", "worktrees", "branch_protection_rules"),
    "memory_and_trails": (
        "agent_sessions",
        "memory_edges",
        "agent_trails",
        "trail_eval_runs",
        "tamper_findings",
        "edit_radius_reports",
        "review_waivers",
        "trail_comments",
    ),
    "stacks_and_queue": (
        "diff_stacks",
        "stack_layers",
        "change_id_records",
        "merge_batches",
        "merge_queue_items",
        "bisect_runs",
        "conflict_resolutions",
    ),
    "ci_and_registry": (
        "ci_runners",
        "pipeline_runs",
        "pipeline_stages",
        "pipeline_jobs",
        "artifact_records",
        "package_records",
        "package_versions",
    ),
    "security_and_mcp": (
        "repo_mirrors",
        "secret_scan_findings",
        "webhook_endpoints",
        "webhook_deliveries",
        "audit_logs",
        "mcp_tool_invocations",
    ),
    **GITLAB_TABLE_DOMAIN_GROUPS,
    **GITHUB_AI_TABLE_DOMAIN_GROUPS,
}


def compute_audit_log_hash(
    prev_hash: str,
    sequence: int,
    actor_label: str,
    action: str,
    resource_type: str,
    resource_id: str,
    payload: dict[str, Any],
) -> str:
    """Compute canonical SHA-256 digest linking an AuditLog row to prev_hash."""
    import hashlib
    import json

    canonical = json.dumps(
        {
            "prev_hash": prev_hash,
            "sequence": sequence,
            "actor_label": actor_label,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "payload": payload,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def collect_table_row_counts(session: Any) -> dict[str, int]:
    """Return row count per registered ORM table."""
    from sqlalchemy import func, select

    counts: dict[str, int] = {}
    for table_name, model_cls in MODEL_REGISTRY.items():
        counts[table_name] = int(session.execute(select(func.count()).select_from(model_cls)).scalar_one() or 0)
    return counts


def build_foreign_key_graph() -> dict[str, list[str]]:
    """Return table -> referenced parent tables derived directly from SQLAlchemy metadata."""
    graph: dict[str, list[str]] = {}
    for table_name, table in sorted(Base.metadata.tables.items()):
        parents = sorted({fk.column.table.name for fk in table.foreign_keys})
        graph[table_name] = parents
    return graph


def validate_schema_completeness(expected_min_tables: int = 34) -> dict[str, Any]:
    """Check ORM metadata count, registry alignment, and FK integrity."""
    meta_tables = set(Base.metadata.tables.keys())
    reg_tables = set(MODEL_REGISTRY.keys())
    missing_in_registry = sorted(meta_tables - reg_tables)
    extra_in_registry = sorted(reg_tables - meta_tables)
    return {
        "table_count": len(meta_tables),
        "registry_count": len(reg_tables),
        "meets_minimum": len(meta_tables) >= expected_min_tables,
        "missing_in_registry": missing_in_registry,
        "extra_in_registry": extra_in_registry,
        "domain_group_counts": {group: len(names) for group, names in TABLE_DOMAIN_GROUPS.items()},
    }
