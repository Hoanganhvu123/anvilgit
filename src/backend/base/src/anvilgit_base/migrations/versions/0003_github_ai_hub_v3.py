"""Add 12 GitHub-for-AI Hub v3.0.0 ORM tables.

Revision ID: 0003_github_ai_hub_v3
Revises: 0002_gitlab_parity_v2
Create Date: 2026-12-27 14:40:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_github_ai_hub_v3"
down_revision: str | Sequence[str] | None = "0002_gitlab_parity_v2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pull_requests",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("source_repo_id", sa.String(length=36), nullable=True),
        sa.Column("linked_trail_id", sa.String(length=36), nullable=True),
        sa.Column("linked_merge_train_car_id", sa.String(length=36), nullable=True),
        sa.Column("linked_stack_id", sa.String(length=36), nullable=True),
        sa.Column("linked_issue_id", sa.String(length=36), nullable=True),
        sa.Column("author_id", sa.String(length=36), nullable=True),
        sa.Column("merged_by_id", sa.String(length=36), nullable=True),
        sa.Column("pr_number", sa.Integer(), nullable=False),
        sa.Column("pr_code", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("merge_method", sa.String(length=24), nullable=False),
        sa.Column("source_branch", sa.String(length=180), nullable=False),
        sa.Column("target_branch", sa.String(length=180), nullable=False),
        sa.Column("head_sha", sa.String(length=64), nullable=False),
        sa.Column("base_sha", sa.String(length=64), nullable=False),
        sa.Column("merge_commit_sha", sa.String(length=64), nullable=False),
        sa.Column("is_draft", sa.Boolean(), nullable=False),
        sa.Column("is_locked", sa.Boolean(), nullable=False),
        sa.Column("is_cross_fork", sa.Boolean(), nullable=False),
        sa.Column("review_decision", sa.String(length=24), nullable=False),
        sa.Column("required_approvals", sa.Integer(), nullable=False),
        sa.Column("approval_count", sa.Integer(), nullable=False),
        sa.Column("change_requests_count", sa.Integer(), nullable=False),
        sa.Column("comment_count", sa.Integer(), nullable=False),
        sa.Column("additions", sa.Integer(), nullable=False),
        sa.Column("deletions", sa.Integer(), nullable=False),
        sa.Column("changed_files_count", sa.Integer(), nullable=False),
        sa.Column("labels_json", sa.JSON(), nullable=False),
        sa.Column("requested_reviewers_json", sa.JSON(), nullable=False),
        sa.Column("approvers_json", sa.JSON(), nullable=False),
        sa.Column("reviews_json", sa.JSON(), nullable=False),
        sa.Column("status_checks_json", sa.JSON(), nullable=False),
        sa.Column("auto_merge_enabled", sa.Boolean(), nullable=False),
        sa.Column("auto_merge_method", sa.String(length=24), nullable=False),
        sa.Column("merged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("pr_number >= 1", name="ck_pr_number_positive"),
        sa.CheckConstraint("required_approvals >= 0", name="ck_pr_required_approvals_nonneg"),
        sa.CheckConstraint("approval_count >= 0 AND change_requests_count >= 0", name="ck_pr_review_counts_nonneg"),
        sa.CheckConstraint("additions >= 0 AND deletions >= 0 AND changed_files_count >= 0", name="ck_pr_diff_stats_nonneg"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["linked_issue_id"], ["issues.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["linked_merge_train_car_id"], ["merge_train_cars.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["linked_stack_id"], ["diff_stacks.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["linked_trail_id"], ["agent_trails.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["merged_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_repo_id"], ["repositories.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "pr_code", name="uq_pr_repo_code"),
        sa.UniqueConstraint("repo_id", "pr_number", name="uq_pr_repo_number"),
    )
    with op.batch_alter_table("pull_requests", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_pull_requests_author_id"), ["author_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_pull_requests_linked_merge_train_car_id"), ["linked_merge_train_car_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_pull_requests_linked_trail_id"), ["linked_trail_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_pull_requests_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_pull_requests_pr_code"), ["pr_code"], unique=False)
        batch_op.create_index("ix_pr_repo_author_state", ["repo_id", "author_id", "state"], unique=False)
        batch_op.create_index(batch_op.f("ix_pull_requests_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index("ix_pr_repo_state_target", ["repo_id", "state", "target_branch"], unique=False)

    op.create_table(
        "repo_stars",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("actor_login", sa.String(length=96), nullable=False),
        sa.Column("source_surface", sa.String(length=32), nullable=False),
        sa.Column("list_bucket", sa.String(length=64), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("starred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "actor_login", name="uq_star_repo_actor"),
    )
    with op.batch_alter_table("repo_stars", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_repo_stars_actor_login"), ["actor_login"], unique=False)
        batch_op.create_index(batch_op.f("ix_repo_stars_org_id"), ["org_id"], unique=False)
        batch_op.create_index("ix_stars_repo_active_time", ["repo_id", "is_active", "starred_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_repo_stars_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_repo_stars_user_id"), ["user_id"], unique=False)

    op.create_table(
        "repo_forks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("source_repo_id", sa.String(length=36), nullable=False),
        sa.Column("fork_repo_id", sa.String(length=36), nullable=False),
        sa.Column("forked_by_id", sa.String(length=36), nullable=True),
        sa.Column("fork_code", sa.String(length=24), nullable=False),
        sa.Column("default_branch", sa.String(length=120), nullable=False),
        sa.Column("sync_status", sa.String(length=24), nullable=False),
        sa.Column("ahead_by", sa.Integer(), nullable=False),
        sa.Column("behind_by", sa.Integer(), nullable=False),
        sa.Column("last_synced_sha", sa.String(length=64), nullable=False),
        sa.Column("upstream_head_sha", sa.String(length=64), nullable=False),
        sa.Column("auto_sync_enabled", sa.Boolean(), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("ahead_by >= 0 AND behind_by >= 0", name="ck_fork_divergence_nonneg"),
        sa.ForeignKeyConstraint(["fork_repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["forked_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "fork_code", name="uq_fork_org_code"),
        sa.UniqueConstraint("source_repo_id", "fork_repo_id", name="uq_fork_source_target"),
    )
    with op.batch_alter_table("repo_forks", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_repo_forks_fork_code"), ["fork_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_repo_forks_fork_repo_id"), ["fork_repo_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_repo_forks_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_repo_forks_source_repo_id"), ["source_repo_id"], unique=False)
        batch_op.create_index("ix_forks_source_sync", ["source_repo_id", "sync_status"], unique=False)

    op.create_table(
        "releases",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("tag_id", sa.String(length=36), nullable=True),
        sa.Column("author_id", sa.String(length=36), nullable=True),
        sa.Column("release_code", sa.String(length=24), nullable=False),
        sa.Column("tag_name", sa.String(length=120), nullable=False),
        sa.Column("target_commitish", sa.String(length=120), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("body_markdown", sa.Text(), nullable=False),
        sa.Column("semver_major", sa.Integer(), nullable=False),
        sa.Column("semver_minor", sa.Integer(), nullable=False),
        sa.Column("semver_patch", sa.Integer(), nullable=False),
        sa.Column("semver_prerelease", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("is_draft", sa.Boolean(), nullable=False),
        sa.Column("is_prerelease", sa.Boolean(), nullable=False),
        sa.Column("is_latest", sa.Boolean(), nullable=False),
        sa.Column("assets_json", sa.JSON(), nullable=False),
        sa.Column("checksum_manifest_sha256", sa.String(length=64), nullable=False),
        sa.Column("sbom_uri", sa.String(length=512), nullable=False),
        sa.Column("download_count", sa.Integer(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("semver_major >= 0 AND semver_minor >= 0 AND semver_patch >= 0", name="ck_release_semver_nonneg"),
        sa.CheckConstraint("download_count >= 0", name="ck_release_downloads_nonneg"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tag_id"], ["git_tags.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "release_code", name="uq_release_repo_code"),
        sa.UniqueConstraint("repo_id", "tag_name", name="uq_release_repo_tag"),
    )
    with op.batch_alter_table("releases", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_releases_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_releases_release_code"), ["release_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_releases_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index("ix_releases_repo_status_latest", ["repo_id", "status", "is_latest"], unique=False)
        batch_op.create_index(batch_op.f("ix_releases_tag_name"), ["tag_name"], unique=False)

    op.create_table(
        "discussion_threads",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("author_id", sa.String(length=36), nullable=True),
        sa.Column("answered_by_id", sa.String(length=36), nullable=True),
        sa.Column("linked_pr_id", sa.String(length=36), nullable=True),
        sa.Column("linked_issue_id", sa.String(length=36), nullable=True),
        sa.Column("discussion_number", sa.Integer(), nullable=False),
        sa.Column("discussion_code", sa.String(length=24), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("body_markdown", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("is_pinned", sa.Boolean(), nullable=False),
        sa.Column("is_locked", sa.Boolean(), nullable=False),
        sa.Column("is_answered", sa.Boolean(), nullable=False),
        sa.Column("answer_body", sa.Text(), nullable=False),
        sa.Column("upvote_count", sa.Integer(), nullable=False),
        sa.Column("comment_count", sa.Integer(), nullable=False),
        sa.Column("labels_json", sa.JSON(), nullable=False),
        sa.Column("replies_json", sa.JSON(), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("discussion_number >= 1", name="ck_discussion_num_positive"),
        sa.CheckConstraint("upvote_count >= 0 AND comment_count >= 0", name="ck_discussion_counts_nonneg"),
        sa.ForeignKeyConstraint(["answered_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["linked_issue_id"], ["issues.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["linked_pr_id"], ["pull_requests.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "discussion_code", name="uq_discussion_repo_code"),
        sa.UniqueConstraint("repo_id", "discussion_number", name="uq_discussion_repo_num"),
    )
    with op.batch_alter_table("discussion_threads", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_discussion_threads_discussion_code"), ["discussion_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_discussion_threads_org_id"), ["org_id"], unique=False)
        batch_op.create_index("ix_discussions_repo_cat_state", ["repo_id", "category", "state"], unique=False)
        batch_op.create_index(batch_op.f("ix_discussion_threads_repo_id"), ["repo_id"], unique=False)

    op.create_table(
        "lfs_objects",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("uploaded_by_id", sa.String(length=36), nullable=True),
        sa.Column("oid", sa.String(length=64), nullable=False),
        sa.Column("hash_algo", sa.String(length=16), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("storage_backend", sa.String(length=32), nullable=False),
        sa.Column("storage_uri", sa.String(length=512), nullable=False),
        sa.Column("content_type", sa.String(length=120), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("chunk_size_bytes", sa.Integer(), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False),
        sa.Column("pointer_version", sa.String(length=80), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("download_count", sa.Integer(), nullable=False),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("size_bytes >= 0", name="ck_lfs_size_nonneg"),
        sa.CheckConstraint("chunk_count >= 0 AND chunk_size_bytes >= 1", name="ck_lfs_chunks_valid"),
        sa.CheckConstraint("download_count >= 0", name="ck_lfs_downloads_nonneg"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["uploaded_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "oid", name="uq_lfs_repo_oid"),
    )
    with op.batch_alter_table("lfs_objects", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_lfs_objects_oid"), ["oid"], unique=False)
        batch_op.create_index(batch_op.f("ix_lfs_objects_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_lfs_objects_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index("ix_lfs_objects_repo_state", ["repo_id", "state"], unique=False)

    op.create_table(
        "lfs_locks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=True),
        sa.Column("unlocked_by_id", sa.String(length=36), nullable=True),
        sa.Column("lock_code", sa.String(length=24), nullable=False),
        sa.Column("path", sa.String(length=512), nullable=False),
        sa.Column("refspec", sa.String(length=180), nullable=False),
        sa.Column("owner_name", sa.String(length=120), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.String(length=280), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unlocked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["unlocked_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "lock_code", name="uq_lfs_lock_repo_code"),
        sa.UniqueConstraint("repo_id", "path", "refspec", name="uq_lfs_lock_repo_path_ref"),
    )
    with op.batch_alter_table("lfs_locks", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_lfs_locks_lock_code"), ["lock_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_lfs_locks_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_lfs_locks_owner_id"), ["owner_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_lfs_locks_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index("ix_lfs_locks_repo_state", ["repo_id", "state"], unique=False)

    op.create_table(
        "github_action_workflows",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("created_by_id", sa.String(length=36), nullable=True),
        sa.Column("workflow_code", sa.String(length=24), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("file_path", sa.String(length=256), nullable=False),
        sa.Column("ref_name", sa.String(length=120), nullable=False),
        sa.Column("raw_yaml", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("triggers_json", sa.JSON(), nullable=False),
        sa.Column("permissions_json", sa.JSON(), nullable=False),
        sa.Column("env_json", sa.JSON(), nullable=False),
        sa.Column("jobs_json", sa.JSON(), nullable=False),
        sa.Column("matrix_summary_json", sa.JSON(), nullable=False),
        sa.Column("compiled_dag_json", sa.JSON(), nullable=False),
        sa.Column("validation_status", sa.String(length=24), nullable=False),
        sa.Column("validation_errors_json", sa.JSON(), nullable=False),
        sa.Column("validation_warnings_json", sa.JSON(), nullable=False),
        sa.Column("job_count", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("job_count >= 0 AND version_number >= 1", name="ck_gha_wf_counts_valid"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "file_path", name="uq_gha_wf_repo_path"),
        sa.UniqueConstraint("repo_id", "workflow_code", name="uq_gha_wf_repo_code"),
    )
    with op.batch_alter_table("github_action_workflows", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_github_action_workflows_org_id"), ["org_id"], unique=False)
        batch_op.create_index("ix_gha_wf_repo_active_val", ["repo_id", "is_active", "validation_status"], unique=False)
        batch_op.create_index(batch_op.f("ix_github_action_workflows_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_github_action_workflows_workflow_code"), ["workflow_code"], unique=False)

    op.create_table(
        "github_action_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=False),
        sa.Column("triggered_by_id", sa.String(length=36), nullable=True),
        sa.Column("linked_pr_id", sa.String(length=36), nullable=True),
        sa.Column("linked_pipeline_run_id", sa.String(length=36), nullable=True),
        sa.Column("run_number", sa.Integer(), nullable=False),
        sa.Column("run_code", sa.String(length=24), nullable=False),
        sa.Column("event_name", sa.String(length=48), nullable=False),
        sa.Column("head_branch", sa.String(length=180), nullable=False),
        sa.Column("head_sha", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("conclusion", sa.String(length=24), nullable=False),
        sa.Column("is_dry_run", sa.Boolean(), nullable=False),
        sa.Column("inputs_json", sa.JSON(), nullable=False),
        sa.Column("matrix_plan_json", sa.JSON(), nullable=False),
        sa.Column("job_results_json", sa.JSON(), nullable=False),
        sa.Column("artifacts_json", sa.JSON(), nullable=False),
        sa.Column("logs_excerpt", sa.Text(), nullable=False),
        sa.Column("duration_seconds", sa.Float(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("run_number >= 1 AND attempt_number >= 1", name="ck_gha_run_nums_positive"),
        sa.CheckConstraint("duration_seconds >= 0", name="ck_gha_run_duration_nonneg"),
        sa.ForeignKeyConstraint(["linked_pipeline_run_id"], ["pipeline_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["linked_pr_id"], ["pull_requests.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["triggered_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workflow_id"], ["github_action_workflows.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("repo_id", "run_code", name="uq_gha_run_repo_code"),
        sa.UniqueConstraint("workflow_id", "run_number", name="uq_gha_run_wf_num"),
    )
    with op.batch_alter_table("github_action_runs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_github_action_runs_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_github_action_runs_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index("ix_gha_runs_repo_status", ["repo_id", "status", "conclusion"], unique=False)
        batch_op.create_index(batch_op.f("ix_github_action_runs_run_code"), ["run_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_github_action_runs_workflow_id"), ["workflow_id"], unique=False)

    op.create_table(
        "ssh_key_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("key_code", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("key_type", sa.String(length=48), nullable=False),
        sa.Column("public_key", sa.Text(), nullable=False),
        sa.Column("fingerprint_sha256", sa.String(length=64), nullable=False),
        sa.Column("comment", sa.String(length=180), nullable=False),
        sa.Column("bit_length", sa.Integer(), nullable=False),
        sa.Column("scopes_json", sa.JSON(), nullable=False),
        sa.Column("authorized_command", sa.String(length=512), nullable=False),
        sa.Column("is_agent_key", sa.Boolean(), nullable=False),
        sa.Column("is_signing_key", sa.Boolean(), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("usage_count", sa.Integer(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoke_reason", sa.String(length=240), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("bit_length >= 0 AND usage_count >= 0", name="ck_ssh_key_metrics_nonneg"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fingerprint_sha256", name="uq_ssh_key_fingerprint"),
        sa.UniqueConstraint("org_id", "key_code", name="uq_ssh_key_org_code"),
    )
    with op.batch_alter_table("ssh_key_records", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_ssh_key_records_fingerprint_sha256"), ["fingerprint_sha256"], unique=False)
        batch_op.create_index(batch_op.f("ix_ssh_key_records_key_code"), ["key_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_ssh_key_records_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_ssh_key_records_user_id"), ["user_id"], unique=False)
        batch_op.create_index("ix_ssh_keys_user_state", ["user_id", "state"], unique=False)

    op.create_table(
        "agent_repo_cards",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("updated_by_id", sa.String(length=36), nullable=True),
        sa.Column("card_code", sa.String(length=24), nullable=False),
        sa.Column("source_file", sa.String(length=48), nullable=False),
        sa.Column("raw_markdown", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("model_or_agent_name", sa.String(length=160), nullable=False),
        sa.Column("primary_task", sa.String(length=120), nullable=False),
        sa.Column("license_spdx", sa.String(length=64), nullable=False),
        sa.Column("capabilities_json", sa.JSON(), nullable=False),
        sa.Column("tools_json", sa.JSON(), nullable=False),
        sa.Column("frameworks_json", sa.JSON(), nullable=False),
        sa.Column("safety_notes_json", sa.JSON(), nullable=False),
        sa.Column("eval_claims_json", sa.JSON(), nullable=False),
        sa.Column("ai_readiness_score", sa.Float(), nullable=False),
        sa.Column("readiness_grade", sa.String(length=8), nullable=False),
        sa.Column("rubric_breakdown_json", sa.JSON(), nullable=False),
        sa.Column("missing_sections_json", sa.JSON(), nullable=False),
        sa.Column("has_agents_md", sa.Boolean(), nullable=False),
        sa.Column("has_skill_md", sa.Boolean(), nullable=False),
        sa.Column("has_model_card", sa.Boolean(), nullable=False),
        sa.Column("is_verified", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("ai_readiness_score >= 0 AND ai_readiness_score <= 100", name="ck_agent_card_score_range"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "card_code", name="uq_agent_card_org_code"),
        sa.UniqueConstraint("repo_id", name="uq_agent_card_repo"),
    )
    with op.batch_alter_table("agent_repo_cards", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_agent_repo_cards_card_code"), ["card_code"], unique=False)
        batch_op.create_index("ix_agent_cards_grade_score", ["readiness_grade", "ai_readiness_score"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_repo_cards_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_repo_cards_repo_id"), ["repo_id"], unique=False)

    op.create_table(
        "eval_leaderboard_entries",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("repo_id", sa.String(length=36), nullable=False),
        sa.Column("agent_card_id", sa.String(length=36), nullable=True),
        sa.Column("trail_eval_run_id", sa.String(length=36), nullable=True),
        sa.Column("submitted_by_id", sa.String(length=36), nullable=True),
        sa.Column("entry_code", sa.String(length=24), nullable=False),
        sa.Column("benchmark_suite", sa.String(length=64), nullable=False),
        sa.Column("model_name", sa.String(length=120), nullable=False),
        sa.Column("agent_harness", sa.String(length=96), nullable=False),
        sa.Column("version_tag", sa.String(length=48), nullable=False),
        sa.Column("overall_score", sa.Float(), nullable=False),
        sa.Column("pass_rate_pct", sa.Float(), nullable=False),
        sa.Column("tamper_block_rate_pct", sa.Float(), nullable=False),
        sa.Column("avg_latency_sec", sa.Float(), nullable=False),
        sa.Column("avg_cost_usd", sa.Float(), nullable=False),
        sa.Column("tokens_per_task", sa.Integer(), nullable=False),
        sa.Column("tasks_total", sa.Integer(), nullable=False),
        sa.Column("tasks_passed", sa.Integer(), nullable=False),
        sa.Column("rank_position", sa.Integer(), nullable=False),
        sa.Column("previous_rank", sa.Integer(), nullable=True),
        sa.Column("rank_delta", sa.Integer(), nullable=False),
        sa.Column("verification_status", sa.String(length=24), nullable=False),
        sa.Column("evidence_uri", sa.String(length=512), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("overall_score >= 0 AND overall_score <= 100", name="ck_eval_lb_score_range"),
        sa.CheckConstraint("pass_rate_pct >= 0 AND pass_rate_pct <= 100", name="ck_eval_lb_pass_rate_range"),
        sa.CheckConstraint("tamper_block_rate_pct >= 0 AND tamper_block_rate_pct <= 100", name="ck_eval_lb_tamper_range"),
        sa.CheckConstraint("tasks_total >= 0 AND tasks_passed >= 0 AND tasks_passed <= tasks_total", name="ck_eval_lb_tasks_valid"),
        sa.CheckConstraint("rank_position >= 1", name="ck_eval_lb_rank_positive"),
        sa.ForeignKeyConstraint(["agent_card_id"], ["agent_repo_cards.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["submitted_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["trail_eval_run_id"], ["trail_eval_runs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "entry_code", name="uq_eval_lb_org_code"),
    )
    with op.batch_alter_table("eval_leaderboard_entries", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_eval_leaderboard_entries_benchmark_suite"), ["benchmark_suite"], unique=False)
        batch_op.create_index(batch_op.f("ix_eval_leaderboard_entries_entry_code"), ["entry_code"], unique=False)
        batch_op.create_index(batch_op.f("ix_eval_leaderboard_entries_org_id"), ["org_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_eval_leaderboard_entries_repo_id"), ["repo_id"], unique=False)
        batch_op.create_index("ix_eval_lb_suite_rank", ["benchmark_suite", "rank_position"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("eval_leaderboard_entries", schema=None) as batch_op:
        batch_op.drop_index("ix_eval_lb_suite_rank")
        batch_op.drop_index(batch_op.f("ix_eval_leaderboard_entries_repo_id"))
        batch_op.drop_index(batch_op.f("ix_eval_leaderboard_entries_org_id"))
        batch_op.drop_index(batch_op.f("ix_eval_leaderboard_entries_entry_code"))
        batch_op.drop_index(batch_op.f("ix_eval_leaderboard_entries_benchmark_suite"))
    op.drop_table("eval_leaderboard_entries")

    with op.batch_alter_table("agent_repo_cards", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_agent_repo_cards_repo_id"))
        batch_op.drop_index(batch_op.f("ix_agent_repo_cards_org_id"))
        batch_op.drop_index("ix_agent_cards_grade_score")
        batch_op.drop_index(batch_op.f("ix_agent_repo_cards_card_code"))
    op.drop_table("agent_repo_cards")

    with op.batch_alter_table("ssh_key_records", schema=None) as batch_op:
        batch_op.drop_index("ix_ssh_keys_user_state")
        batch_op.drop_index(batch_op.f("ix_ssh_key_records_user_id"))
        batch_op.drop_index(batch_op.f("ix_ssh_key_records_org_id"))
        batch_op.drop_index(batch_op.f("ix_ssh_key_records_key_code"))
        batch_op.drop_index(batch_op.f("ix_ssh_key_records_fingerprint_sha256"))
    op.drop_table("ssh_key_records")

    with op.batch_alter_table("github_action_runs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_github_action_runs_workflow_id"))
        batch_op.drop_index(batch_op.f("ix_github_action_runs_run_code"))
        batch_op.drop_index("ix_gha_runs_repo_status")
        batch_op.drop_index(batch_op.f("ix_github_action_runs_repo_id"))
        batch_op.drop_index(batch_op.f("ix_github_action_runs_org_id"))
    op.drop_table("github_action_runs")

    with op.batch_alter_table("github_action_workflows", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_github_action_workflows_workflow_code"))
        batch_op.drop_index(batch_op.f("ix_github_action_workflows_repo_id"))
        batch_op.drop_index("ix_gha_wf_repo_active_val")
        batch_op.drop_index(batch_op.f("ix_github_action_workflows_org_id"))
    op.drop_table("github_action_workflows")

    with op.batch_alter_table("lfs_locks", schema=None) as batch_op:
        batch_op.drop_index("ix_lfs_locks_repo_state")
        batch_op.drop_index(batch_op.f("ix_lfs_locks_repo_id"))
        batch_op.drop_index(batch_op.f("ix_lfs_locks_owner_id"))
        batch_op.drop_index(batch_op.f("ix_lfs_locks_org_id"))
        batch_op.drop_index(batch_op.f("ix_lfs_locks_lock_code"))
    op.drop_table("lfs_locks")

    with op.batch_alter_table("lfs_objects", schema=None) as batch_op:
        batch_op.drop_index("ix_lfs_objects_repo_state")
        batch_op.drop_index(batch_op.f("ix_lfs_objects_repo_id"))
        batch_op.drop_index(batch_op.f("ix_lfs_objects_org_id"))
        batch_op.drop_index(batch_op.f("ix_lfs_objects_oid"))
    op.drop_table("lfs_objects")

    with op.batch_alter_table("discussion_threads", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_discussion_threads_repo_id"))
        batch_op.drop_index("ix_discussions_repo_cat_state")
        batch_op.drop_index(batch_op.f("ix_discussion_threads_org_id"))
        batch_op.drop_index(batch_op.f("ix_discussion_threads_discussion_code"))
    op.drop_table("discussion_threads")

    with op.batch_alter_table("releases", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_releases_tag_name"))
        batch_op.drop_index("ix_releases_repo_status_latest")
        batch_op.drop_index(batch_op.f("ix_releases_repo_id"))
        batch_op.drop_index(batch_op.f("ix_releases_release_code"))
        batch_op.drop_index(batch_op.f("ix_releases_org_id"))
    op.drop_table("releases")

    with op.batch_alter_table("repo_forks", schema=None) as batch_op:
        batch_op.drop_index("ix_forks_source_sync")
        batch_op.drop_index(batch_op.f("ix_repo_forks_source_repo_id"))
        batch_op.drop_index(batch_op.f("ix_repo_forks_org_id"))
        batch_op.drop_index(batch_op.f("ix_repo_forks_fork_repo_id"))
        batch_op.drop_index(batch_op.f("ix_repo_forks_fork_code"))
    op.drop_table("repo_forks")

    with op.batch_alter_table("repo_stars", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_repo_stars_user_id"))
        batch_op.drop_index(batch_op.f("ix_repo_stars_repo_id"))
        batch_op.drop_index("ix_stars_repo_active_time")
        batch_op.drop_index(batch_op.f("ix_repo_stars_org_id"))
        batch_op.drop_index(batch_op.f("ix_repo_stars_actor_login"))
    op.drop_table("repo_stars")

    with op.batch_alter_table("pull_requests", schema=None) as batch_op:
        batch_op.drop_index("ix_pr_repo_state_target")
        batch_op.drop_index(batch_op.f("ix_pull_requests_repo_id"))
        batch_op.drop_index("ix_pr_repo_author_state")
        batch_op.drop_index(batch_op.f("ix_pull_requests_pr_code"))
        batch_op.drop_index(batch_op.f("ix_pull_requests_org_id"))
        batch_op.drop_index(batch_op.f("ix_pull_requests_linked_trail_id"))
        batch_op.drop_index(batch_op.f("ix_pull_requests_linked_merge_train_car_id"))
        batch_op.drop_index(batch_op.f("ix_pull_requests_author_id"))
    op.drop_table("pull_requests")
