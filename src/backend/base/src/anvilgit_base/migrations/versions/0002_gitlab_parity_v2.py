"""Add 10 GitLab-parity v2.0.0 ORM tables.

Revision ID: 0002_gitlab_parity_v2
Revises: 0001_initial_schema
Create Date: 2026-12-27 13:15:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_gitlab_parity_v2"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "epics",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=True),
        sa.Column("parent_epic_id", sa.String(length=36), nullable=True),
        sa.Column("epic_code", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("color_hex", sa.String(length=16), nullable=False),
        sa.Column("labels_json", sa.JSON(), nullable=False),
        sa.Column("weight_total", sa.Integer(), nullable=False),
        sa.Column("completed_weight", sa.Integer(), nullable=False),
        sa.Column("issue_count", sa.Integer(), nullable=False),
        sa.Column("closed_issue_count", sa.Integer(), nullable=False),
        sa.Column("progress_pct", sa.Float(), nullable=False),
        sa.Column("confidential", sa.Boolean(), nullable=False),
        sa.Column("author_id", sa.String(length=36), nullable=True),
        sa.Column("start_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("weight_total >= 0", name="ck_epic_weight_total_nonneg"),
        sa.CheckConstraint("completed_weight >= 0", name="ck_epic_completed_weight_nonneg"),
        sa.CheckConstraint("progress_pct >= 0 AND progress_pct <= 100", name="ck_epic_progress_range"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_epic_id"], ["epics.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "epic_code", name="uq_epic_org_code"),
    )
    with op.batch_alter_table("epics", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_epics_epic_code"), ["epic_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_epics_org_id"), ["org_id"], unique=False)
        batch_op.create_index("ix_epics_org_status", ["org_id", "status"], unique=False)
        batch_op.create_index(batch_op.f("ix_epics_parent_epic_id"), ["parent_epic_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_epics_repo_id"), ["repo_id"], unique=False)

    op.create_table(
        "project_milestones",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("milestone_code", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("start_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_issues", sa.Integer(), nullable=False),
        sa.Column("closed_issues", sa.Integer(), nullable=False),
        sa.Column("total_weight", sa.Integer(), nullable=False),
        sa.Column("completed_weight", sa.Integer(), nullable=False),
        sa.Column("burndown_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("total_issues >= 0", name="ck_milestone_total_issues_nonneg"),
        sa.CheckConstraint("closed_issues >= 0", name="ck_milestone_closed_issues_nonneg"),
        sa.CheckConstraint("total_weight >= 0", name="ck_milestone_total_weight_nonneg"),
        sa.CheckConstraint("completed_weight >= 0", name="ck_milestone_completed_weight_nonneg"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "milestone_code", name="uq_milestone_repo_code"),
    )
    with op.batch_alter_table("project_milestones", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_project_milestones_milestone_code"), ["milestone_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_project_milestones_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_project_milestones_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index("ix_milestones_repo_state", ["repo_id", "state"], unique=False)

    op.create_table(
        "issue_boards",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("milestone_id", sa.String(length=36), nullable=True),
        sa.Column("board_code", sa.String(length=24), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("columns_json", sa.JSON(), nullable=False),
        sa.Column("wip_limits_json", sa.JSON(), nullable=False),
        sa.Column("labels_filter_json", sa.JSON(), nullable=False),
        sa.Column("assignee_filter", sa.String(length=64), nullable=True),
        sa.Column("sort_order", sa.String(length=32), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["milestone_id"], ["project_milestones.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "board_code", name="uq_board_repo_code"),
    )
    with op.batch_alter_table("issue_boards", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_issue_boards_board_code"), ["board_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_issue_boards_milestone_id"), ["milestone_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_issue_boards_org_id"), ["org_id"], unique=False)
        batch_op.create_index("ix_boards_repo_default", ["repo_id", "is_default"], unique=False)
        batch_op.create_index(batch_op.f("ix_issue_boards_repo_id"), ["repo_id"], unique=False)

    op.create_table(
        "issues",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("board_id", sa.String(length=36), nullable=True),
        sa.Column("epic_id", sa.String(length=36), nullable=True),
        sa.Column("milestone_id", sa.String(length=36), nullable=True),
        sa.Column("linked_trail_id", sa.String(length=36), nullable=True),
        sa.Column("worktree_id", sa.String(length=36), nullable=True),
        sa.Column("issue_iid", sa.Integer(), nullable=False),
        sa.Column("issue_code", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("issue_type", sa.String(length=24), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("board_column", sa.String(length=48), nullable=False),
        sa.Column("priority", sa.String(length=16), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("weight", sa.Integer(), nullable=False),
        sa.Column("labels_json", sa.JSON(), nullable=False),
        sa.Column("confidential", sa.Boolean(), nullable=False),
        sa.Column("author_id", sa.String(length=36), nullable=True),
        sa.Column("assignee_id", sa.String(length=36), nullable=True),
        sa.Column("triage_confidence", sa.Float(), nullable=False),
        sa.Column("triage_rationale", sa.Text(), nullable=False),
        sa.Column("time_estimate_sec", sa.Integer(), nullable=False),
        sa.Column("time_spent_sec", sa.Integer(), nullable=False),
        sa.Column("discussion_count", sa.Integer(), nullable=False),
        sa.Column("upvotes", sa.Integer(), nullable=False),
        sa.Column("blocked_by_codes_json", sa.JSON(), nullable=False),
        sa.Column("due_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("issue_iid >= 1", name="ck_issue_iid_positive"),
        sa.CheckConstraint("weight >= 0", name="ck_issue_weight_nonneg"),
        sa.CheckConstraint("time_estimate_sec >= 0 AND time_spent_sec >= 0", name="ck_issue_time_nonneg"),
        sa.CheckConstraint("triage_confidence >= 0 AND triage_confidence <= 1", name="ck_issue_triage_conf_range"),
        sa.ForeignKeyConstraint(["assignee_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["board_id"], ["issue_boards.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["epic_id"], ["epics.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["linked_trail_id"], ["agent_trails.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["milestone_id"], ["project_milestones.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["worktree_id"], ["worktrees.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "issue_code", name="uq_issue_repo_code"),
        sa.UniqueConstraint("repo_id", "issue_iid", name="uq_issue_repo_iid"),
    )
    with op.batch_alter_table("issues", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_issues_assignee_id"), ["assignee_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_issues_board_id"), ["board_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_issues_epic_id"), ["epic_id"], unique=False)
        batch_op.create_index("ix_issues_epic_milestone", ["epic_id", "milestone_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_issues_issue_code"), ["issue_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_issues_linked_trail_id"), ["linked_trail_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_issues_milestone_id"), ["milestone_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_issues_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_issues_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index("ix_issues_repo_state_col", ["repo_id", "state", "board_column"], unique=False)
        batch_op.create_index(batch_op.f("ix_issues_worktree_id"), ["worktree_id"], unique=False)

    op.create_table(
        "merge_train_cars",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("trail_id", sa.String(length=36), nullable=True),
        sa.Column("batch_id", sa.String(length=36), nullable=True),
        sa.Column("pipeline_run_id", sa.String(length=36), nullable=True),
        sa.Column("worktree_id", sa.String(length=36), nullable=True),
        sa.Column("author_id", sa.String(length=36), nullable=True),
        sa.Column("car_code", sa.String(length=24), nullable=False),
        sa.Column("target_branch", sa.String(length=120), nullable=False),
        sa.Column("source_branch", sa.String(length=180), nullable=False),
        sa.Column("source_sha", sa.String(length=64), nullable=False),
        sa.Column("target_sha", sa.String(length=64), nullable=False),
        sa.Column("speculative_sha", sa.String(length=64), nullable=False),
        sa.Column("merged_ref", sa.String(length=220), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("changed_files_json", sa.JSON(), nullable=False),
        sa.Column("auto_merge_enabled", sa.Boolean(), nullable=False),
        sa.Column("rebase_required", sa.Boolean(), nullable=False),
        sa.Column("conflict_detected", sa.Boolean(), nullable=False),
        sa.Column("eject_reason", sa.Text(), nullable=False),
        sa.Column("duration_seconds", sa.Float(), nullable=False),
        sa.Column("enqueued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("position >= 1", name="ck_train_car_pos_positive"),
        sa.CheckConstraint("duration_seconds >= 0", name="ck_train_car_duration_nonneg"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["batch_id"], ["merge_batches.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pipeline_run_id"], ["pipeline_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["trail_id"], ["agent_trails.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["worktree_id"], ["worktrees.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "car_code", name="uq_train_car_repo_code"),
    )
    with op.batch_alter_table("merge_train_cars", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_merge_train_cars_batch_id"), ["batch_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_merge_train_cars_car_code"), ["car_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_merge_train_cars_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_merge_train_cars_pipeline_run_id"), ["pipeline_run_id"], unique=False)
        batch_op.create_index("ix_train_cars_repo_branch_pos", ["repo_id", "target_branch", "position"], unique=False)
        batch_op.create_index(batch_op.f("ix_merge_train_cars_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_merge_train_cars_trail_id"), ["trail_id"], unique=False)

    op.create_table(
        "gitlab_ci_configs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("pipeline_run_id", sa.String(length=36), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("config_code", sa.String(length=24), nullable=False),
        sa.Column("ref_name", sa.String(length=120), nullable=False),
        sa.Column("file_path", sa.String(length=256), nullable=False),
        sa.Column("raw_yaml", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("stages_json", sa.JSON(), nullable=False),
        sa.Column("variables_json", sa.JSON(), nullable=False),
        sa.Column("includes_json", sa.JSON(), nullable=False),
        sa.Column("compiled_dag_json", sa.JSON(), nullable=False),
        sa.Column("validation_status", sa.String(length=24), nullable=False),
        sa.Column("validation_errors_json", sa.JSON(), nullable=False),
        sa.Column("validation_warnings_json", sa.JSON(), nullable=False),
        sa.Column("include_count", sa.Integer(), nullable=False),
        sa.Column("job_count", sa.Integer(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version_number >= 1", name="ck_gitlab_ci_version_positive"),
        sa.CheckConstraint("include_count >= 0 AND job_count >= 0", name="ck_gitlab_ci_counts_nonneg"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pipeline_run_id"], ["pipeline_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "config_code", name="uq_gitlab_ci_repo_code"),
    )
    with op.batch_alter_table("gitlab_ci_configs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_gitlab_ci_configs_config_code"), ["config_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_gitlab_ci_configs_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_gitlab_ci_configs_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index("ix_gitlab_ci_repo_ref_active", ["repo_id", "ref_name", "is_active"], unique=False)

    op.create_table(
        "wiki_pages",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("author_id", sa.String(length=36), nullable=True),
        sa.Column("last_editor_id", sa.String(length=36), nullable=True),
        sa.Column("slug", sa.String(length=240), nullable=False),
        sa.Column("canonical_slug", sa.String(length=240), nullable=False),
        sa.Column("alias_slugs_json", sa.JSON(), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("format", sa.String(length=24), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("summary", sa.String(length=280), nullable=False),
        sa.Column("parent_slug", sa.String(length=240), nullable=True),
        sa.Column("commit_sha", sa.String(length=64), nullable=False),
        sa.Column("front_matter_json", sa.JSON(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("word_count", sa.Integer(), nullable=False),
        sa.Column("is_home", sa.Boolean(), nullable=False),
        sa.Column("is_archived", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version_number >= 1", name="ck_wiki_version_positive"),
        sa.CheckConstraint("word_count >= 0", name="ck_wiki_word_count_nonneg"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["last_editor_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "canonical_slug", name="uq_wiki_repo_canonical_slug"),
    )
    with op.batch_alter_table("wiki_pages", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_wiki_pages_canonical_slug"), ["canonical_slug"], unique=False)
        batch_op.create_index(batch_op.f("ix_wiki_pages_org_id"), ["org_id"], unique=False)
        batch_op.create_index("ix_wiki_repo_home_archived", ["repo_id", "is_home", "is_archived"], unique=False)
        batch_op.create_index(batch_op.f("ix_wiki_pages_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_wiki_pages_slug"), ["slug"], unique=False)

    op.create_table(
        "code_snippets",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=True),
        sa.Column("author_id", sa.String(length=36), nullable=True),
        sa.Column("snippet_code", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=220), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("file_name", sa.String(length=180), nullable=False),
        sa.Column("language", sa.String(length=40), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("visibility", sa.String(length=24), nullable=False),
        sa.Column("files_json", sa.JSON(), nullable=False),
        sa.Column("labels_json", sa.JSON(), nullable=False),
        sa.Column("line_count", sa.Integer(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("fork_count", sa.Integer(), nullable=False),
        sa.Column("view_count", sa.Integer(), nullable=False),
        sa.Column("secret_flagged", sa.Boolean(), nullable=False),
        sa.Column("is_archived", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("line_count >= 0 AND byte_size >= 0", name="ck_snippet_size_nonneg"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "snippet_code", name="uq_snippet_org_code"),
    )
    with op.batch_alter_table("code_snippets", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_code_snippets_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_code_snippets_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index("ix_snippets_repo_visibility", ["repo_id", "visibility"], unique=False)
        batch_op.create_index(batch_op.f("ix_code_snippets_snippet_code"), ["snippet_code"], unique=False)

    op.create_table(
        "container_helm_artifacts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("pipeline_run_id", sa.String(length=36), nullable=True),
        sa.Column("published_by", sa.String(length=36), nullable=True),
        sa.Column("artifact_code", sa.String(length=24), nullable=False),
        sa.Column("artifact_kind", sa.String(length=24), nullable=False),
        sa.Column("repository_path", sa.String(length=220), nullable=False),
        sa.Column("tag", sa.String(length=96), nullable=False),
        sa.Column("digest_sha256", sa.String(length=80), nullable=False),
        sa.Column("media_type", sa.String(length=120), nullable=False),
        sa.Column("architecture", sa.String(length=32), nullable=False),
        sa.Column("os_name", sa.String(length=32), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("layer_count", sa.Integer(), nullable=False),
        sa.Column("manifest_json", sa.JSON(), nullable=False),
        sa.Column("chart_metadata_json", sa.JSON(), nullable=False),
        sa.Column("vuln_critical", sa.Integer(), nullable=False),
        sa.Column("vuln_high", sa.Integer(), nullable=False),
        sa.Column("vuln_medium", sa.Integer(), nullable=False),
        sa.Column("vuln_low", sa.Integer(), nullable=False),
        sa.Column("signature_status", sa.String(length=24), nullable=False),
        sa.Column("sbom_uri", sa.String(length=512), nullable=False),
        sa.Column("is_immutable", sa.Boolean(), nullable=False),
        sa.Column("pull_count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("size_bytes >= 0 AND layer_count >= 0", name="ck_oci_helm_size_nonneg"),
        sa.CheckConstraint("vuln_critical >= 0 AND vuln_high >= 0 AND vuln_medium >= 0 AND vuln_low >= 0", name="ck_oci_helm_vuln_nonneg"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pipeline_run_id"], ["pipeline_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["published_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "artifact_kind", "repository_path", "tag", name="uq_oci_helm_repo_kind_path_tag"),
    )
    with op.batch_alter_table("container_helm_artifacts", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_container_helm_artifacts_artifact_code"), ["artifact_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_container_helm_artifacts_digest_sha256"), ["digest_sha256"], unique=False)
        batch_op.create_index(batch_op.f("ix_container_helm_artifacts_org_id"), ["org_id"], unique=False)
        batch_op.create_index("ix_oci_helm_org_kind", ["org_id", "artifact_kind"], unique=False)
        batch_op.create_index(batch_op.f("ix_container_helm_artifacts_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_container_helm_artifacts_repository_path"), ["repository_path"], unique=False)

    op.create_table(
        "agent_flow_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("issue_id", sa.String(length=36), nullable=True),
        sa.Column("trail_id", sa.String(length=36), nullable=True),
        sa.Column("worktree_id", sa.String(length=36), nullable=True),
        sa.Column("session_id", sa.String(length=36), nullable=True),
        sa.Column("pipeline_run_id", sa.String(length=36), nullable=True),
        sa.Column("merge_train_car_id", sa.String(length=36), nullable=True),
        sa.Column("triggered_by", sa.String(length=36), nullable=True),
        sa.Column("flow_code", sa.String(length=24), nullable=False),
        sa.Column("flow_kind", sa.String(length=32), nullable=False),
        sa.Column("current_stage", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("branch_name", sa.String(length=180), nullable=False),
        sa.Column("plan_json", sa.JSON(), nullable=False),
        sa.Column("patch_diff", sa.Text(), nullable=False),
        sa.Column("stage_history_json", sa.JSON(), nullable=False),
        sa.Column("checkpoints_json", sa.JSON(), nullable=False),
        sa.Column("max_budget_usd", sa.Float(), nullable=False),
        sa.Column("spent_budget_usd", sa.Float(), nullable=False),
        sa.Column("max_tokens", sa.Integer(), nullable=False),
        sa.Column("tokens_used", sa.Integer(), nullable=False),
        sa.Column("max_steps", sa.Integer(), nullable=False),
        sa.Column("steps_executed", sa.Integer(), nullable=False),
        sa.Column("rollback_ref", sa.String(length=120), nullable=False),
        sa.Column("error_summary", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("max_budget_usd >= 0 AND spent_budget_usd >= 0", name="ck_agent_flow_budget_nonneg"),
        sa.CheckConstraint("max_tokens >= 0 AND tokens_used >= 0", name="ck_agent_flow_tokens_nonneg"),
        sa.CheckConstraint("max_steps >= 1 AND steps_executed >= 0", name="ck_agent_flow_steps_valid"),
        sa.ForeignKeyConstraint(["issue_id"], ["issues.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["merge_train_car_id"], ["merge_train_cars.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pipeline_run_id"], ["pipeline_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["session_id"], ["agent_sessions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["trail_id"], ["agent_trails.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["triggered_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["worktree_id"], ["worktrees.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "flow_code", name="uq_agent_flow_repo_code"),
    )
    with op.batch_alter_table("agent_flow_runs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_agent_flow_runs_flow_code"), ["flow_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_flow_runs_issue_id"), ["issue_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_flow_runs_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_flow_runs_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index("ix_agent_flows_repo_status_stage", ["repo_id", "status", "current_stage"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_flow_runs_trail_id"), ["trail_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("agent_flow_runs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_agent_flow_runs_trail_id"))
        batch_op.drop_index("ix_agent_flows_repo_status_stage")
        batch_op.drop_index(batch_op.f("ix_agent_flow_runs_repo_id"))
        batch_op.drop_index(batch_op.f("ix_agent_flow_runs_org_id"))
        batch_op.drop_index(batch_op.f("ix_agent_flow_runs_issue_id"))
        batch_op.drop_index(batch_op.f("ix_agent_flow_runs_flow_code"))
    op.drop_table("agent_flow_runs")

    with op.batch_alter_table("container_helm_artifacts", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_container_helm_artifacts_repository_path"))
        batch_op.drop_index(batch_op.f("ix_container_helm_artifacts_repo_id"))
        batch_op.drop_index("ix_oci_helm_org_kind")
        batch_op.drop_index(batch_op.f("ix_container_helm_artifacts_org_id"))
        batch_op.drop_index(batch_op.f("ix_container_helm_artifacts_digest_sha256"))
        batch_op.drop_index(batch_op.f("ix_container_helm_artifacts_artifact_code"))
    op.drop_table("container_helm_artifacts")

    with op.batch_alter_table("code_snippets", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_code_snippets_snippet_code"))
        batch_op.drop_index("ix_snippets_repo_visibility")
        batch_op.drop_index(batch_op.f("ix_code_snippets_repo_id"))
        batch_op.drop_index(batch_op.f("ix_code_snippets_org_id"))
    op.drop_table("code_snippets")

    with op.batch_alter_table("wiki_pages", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_wiki_pages_slug"))
        batch_op.drop_index(batch_op.f("ix_wiki_pages_repo_id"))
        batch_op.drop_index("ix_wiki_repo_home_archived")
        batch_op.drop_index(batch_op.f("ix_wiki_pages_org_id"))
        batch_op.drop_index(batch_op.f("ix_wiki_pages_canonical_slug"))
    op.drop_table("wiki_pages")

    with op.batch_alter_table("gitlab_ci_configs", schema=None) as batch_op:
        batch_op.drop_index("ix_gitlab_ci_repo_ref_active")
        batch_op.drop_index(batch_op.f("ix_gitlab_ci_configs_repo_id"))
        batch_op.drop_index(batch_op.f("ix_gitlab_ci_configs_org_id"))
        batch_op.drop_index(batch_op.f("ix_gitlab_ci_configs_config_code"))
    op.drop_table("gitlab_ci_configs")

    with op.batch_alter_table("merge_train_cars", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_merge_train_cars_trail_id"))
        batch_op.drop_index(batch_op.f("ix_merge_train_cars_repo_id"))
        batch_op.drop_index("ix_train_cars_repo_branch_pos")
        batch_op.drop_index(batch_op.f("ix_merge_train_cars_pipeline_run_id"))
        batch_op.drop_index(batch_op.f("ix_merge_train_cars_org_id"))
        batch_op.drop_index(batch_op.f("ix_merge_train_cars_car_code"))
        batch_op.drop_index(batch_op.f("ix_merge_train_cars_batch_id"))
    op.drop_table("merge_train_cars")

    with op.batch_alter_table("issues", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_issues_worktree_id"))
        batch_op.drop_index("ix_issues_repo_state_col")
        batch_op.drop_index(batch_op.f("ix_issues_repo_id"))
        batch_op.drop_index(batch_op.f("ix_issues_org_id"))
        batch_op.drop_index(batch_op.f("ix_issues_milestone_id"))
        batch_op.drop_index(batch_op.f("ix_issues_linked_trail_id"))
        batch_op.drop_index(batch_op.f("ix_issues_issue_code"))
        batch_op.drop_index("ix_issues_epic_milestone")
        batch_op.drop_index(batch_op.f("ix_issues_epic_id"))
        batch_op.drop_index(batch_op.f("ix_issues_board_id"))
        batch_op.drop_index(batch_op.f("ix_issues_assignee_id"))
    op.drop_table("issues")

    with op.batch_alter_table("issue_boards", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_issue_boards_repo_id"))
        batch_op.drop_index("ix_boards_repo_default")
        batch_op.drop_index(batch_op.f("ix_issue_boards_org_id"))
        batch_op.drop_index(batch_op.f("ix_issue_boards_milestone_id"))
        batch_op.drop_index(batch_op.f("ix_issue_boards_board_code"))
    op.drop_table("issue_boards")

    with op.batch_alter_table("project_milestones", schema=None) as batch_op:
        batch_op.drop_index("ix_milestones_repo_state")
        batch_op.drop_index(batch_op.f("ix_project_milestones_repo_id"))
        batch_op.drop_index(batch_op.f("ix_project_milestones_org_id"))
        batch_op.drop_index(batch_op.f("ix_project_milestones_milestone_code"))
    op.drop_table("project_milestones")

    with op.batch_alter_table("epics", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_epics_repo_id"))
        batch_op.drop_index("ix_epics_org_status")
        batch_op.drop_index(batch_op.f("ix_epics_org_id"))
        batch_op.drop_index(batch_op.f("ix_epics_epic_code"))
        batch_op.drop_index(batch_op.f("ix_epics_parent_epic_id"))
    op.drop_table("epics")
