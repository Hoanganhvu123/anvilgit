"""Domain mappers, FK resolvers, numbering helpers, and CSV exporters for AnvilGit v3.0.0 GitHub-for-AI resources."""

from __future__ import annotations

import secrets
from collections import Counter
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import HTTPException, Response, status
from sqlalchemy import asc, func, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import generate_code
from anvilgit_base.api.utils.engines.agent_card_leaderboard_engine import (
    detect_leaderboard_anomalies,
    wilson_confidence_interval,
)
from anvilgit_base.api.utils.engines.git_lfs_engine import build_lfs_pointer, plan_chunks
from anvilgit_base.api.utils.engines.pr_community_engine import PR_STATE_TRANSITIONS, score_discussion_activity
from anvilgit_base.api.utils.engines.ssh_git_engine import compute_ssh_fingerprints, is_key_usable
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.v1.mappers.gitlab_mappers import verify_optional_fk_row as verify_gh_fk
from anvilgit_base.db.models import (
    AgentRepoCard,
    AgentTrail,
    DiffStack,
    DiscussionThread,
    EvalLeaderboardEntry,
    GitHubActionRun,
    GitHubActionWorkflow,
    GitTag,
    IssueItem,
    LfsLock,
    LfsObject,
    MergeTrainCar,
    Organization,
    PipelineRun,
    PullRequestRecord,
    ReleaseRecord,
    RepoFork,
    Repository,
    RepoStar,
    SshKeyRecord,
    TrailEvalRun,
    User,
)
from anvilgit_base.db.models_github_ai import format_pr_merge_ref


def iso_utc(value: datetime | None) -> str | None:
    """Format an optional datetime as timezone-aware UTC ISO-8601 string."""
    if value is None:
        return None
    aware = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    return aware.isoformat()


def make_gh_code(prefix: str, *, seed: str | None = None) -> str:
    """Generate a unique uppercase domain entity code."""
    return generate_code(prefix, seed=seed or secrets.token_hex(4))


def resolve_gh_record_404(db: Session, model: type[Any], obj_id: str, label: str) -> Any:
    """Fetch a row by UUID primary key or raise HTTP 404."""
    row = db.execute(select(model).where(model.id == obj_id)).scalars().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} '{obj_id}' not found")
    return row


def resolve_scope_pair(
    db: Session,
    org_id: str | None,
    repo_id: str | None,
) -> tuple[Organization, Repository]:
    """Resolve Organization and Repository rows supporting minimal POST {} defaults."""
    if repo_id:
        repo = resolve_gh_record_404(db, Repository, repo_id, "Repository")
    else:
        repo = db.execute(select(Repository).order_by(asc(Repository.created_at))).scalars().first()
        if repo is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No Repository available")
    if org_id:
        org = resolve_gh_record_404(db, Organization, org_id, "Organization")
    else:
        org = resolve_gh_record_404(db, Organization, repo.org_id, "Organization")
    return org, repo


def resolve_secondary_repo(db: Session, repo_id: str | None, *, exclude_id: str | None = None) -> Repository:
    """Resolve a target fork repository, falling back to an alternate or first repo."""
    if repo_id:
        return resolve_gh_record_404(db, Repository, repo_id, "Repository")
    stmt = select(Repository).order_by(asc(Repository.created_at))
    if exclude_id:
        alt = db.execute(stmt.where(Repository.id != exclude_id)).scalars().first()
        if alt is not None:
            return alt
    found = db.execute(stmt).scalars().first()
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No Repository available for fork")
    return found


def validate_pr_fk_bundle(
    db: Session,
    *,
    source_repo_id: str | None = None,
    linked_trail_id: str | None = None,
    linked_merge_train_car_id: str | None = None,
    linked_stack_id: str | None = None,
    linked_issue_id: str | None = None,
    author_id: str | None = None,
) -> dict[str, str | None]:
    """Validate all optional foreign keys attached to a PullRequestRecord."""
    return {
        "source_repo_id": verify_gh_fk(db, Repository, source_repo_id, "SourceRepository"),
        "linked_trail_id": verify_gh_fk(db, AgentTrail, linked_trail_id, "AgentTrail"),
        "linked_merge_train_car_id": verify_gh_fk(db, MergeTrainCar, linked_merge_train_car_id, "MergeTrainCar"),
        "linked_stack_id": verify_gh_fk(db, DiffStack, linked_stack_id, "DiffStack"),
        "linked_issue_id": verify_gh_fk(db, IssueItem, linked_issue_id, "Issue"),
        "author_id": verify_gh_fk(db, User, author_id, "User"),
    }


def validate_release_fk_bundle(
    db: Session,
    *,
    tag_id: str | None = None,
    author_id: str | None = None,
) -> dict[str, str | None]:
    return {
        "tag_id": verify_gh_fk(db, GitTag, tag_id, "GitTag"),
        "author_id": verify_gh_fk(db, User, author_id, "User"),
    }


def validate_discussion_fk_bundle(
    db: Session,
    *,
    author_id: str | None = None,
    linked_pr_id: str | None = None,
    linked_issue_id: str | None = None,
) -> dict[str, str | None]:
    return {
        "author_id": verify_gh_fk(db, User, author_id, "User"),
        "linked_pr_id": verify_gh_fk(db, PullRequestRecord, linked_pr_id, "PullRequest"),
        "linked_issue_id": verify_gh_fk(db, IssueItem, linked_issue_id, "Issue"),
    }


def validate_action_run_fk_bundle(
    db: Session,
    *,
    workflow_id: str | None = None,
    triggered_by_id: str | None = None,
    linked_pr_id: str | None = None,
    linked_pipeline_run_id: str | None = None,
) -> dict[str, str | None]:
    return {
        "workflow_id": verify_gh_fk(db, GitHubActionWorkflow, workflow_id, "GitHubActionWorkflow"),
        "triggered_by_id": verify_gh_fk(db, User, triggered_by_id, "User"),
        "linked_pr_id": verify_gh_fk(db, PullRequestRecord, linked_pr_id, "PullRequest"),
        "linked_pipeline_run_id": verify_gh_fk(db, PipelineRun, linked_pipeline_run_id, "PipelineRun"),
    }


def validate_leaderboard_fk_bundle(
    db: Session,
    *,
    agent_card_id: str | None = None,
    trail_eval_run_id: str | None = None,
    submitted_by_id: str | None = None,
) -> dict[str, str | None]:
    return {
        "agent_card_id": verify_gh_fk(db, AgentRepoCard, agent_card_id, "AgentRepoCard"),
        "trail_eval_run_id": verify_gh_fk(db, TrailEvalRun, trail_eval_run_id, "TrailEvalRun"),
        "submitted_by_id": verify_gh_fk(db, User, submitted_by_id, "User"),
    }


def next_pr_number(db: Session, repo_id: str) -> int:
    val = db.execute(select(func.max(PullRequestRecord.pr_number)).where(PullRequestRecord.repo_id == repo_id)).scalar_one_or_none()
    return int(val or 0) + 1


def next_discussion_number(db: Session, repo_id: str) -> int:
    val = db.execute(select(func.max(DiscussionThread.discussion_number)).where(DiscussionThread.repo_id == repo_id)).scalar_one_or_none()
    return int(val or 0) + 1


def next_action_run_number(db: Session, workflow_id: str) -> int:
    val = db.execute(select(func.max(GitHubActionRun.run_number)).where(GitHubActionRun.workflow_id == workflow_id)).scalar_one_or_none()
    return int(val or 0) + 1


def resolve_default_workflow(db: Session, repo_id: str, workflow_id: str | None) -> GitHubActionWorkflow:
    if workflow_id:
        return resolve_gh_record_404(db, GitHubActionWorkflow, workflow_id, "GitHubActionWorkflow")
    wf = db.execute(
        select(GitHubActionWorkflow).where(GitHubActionWorkflow.repo_id == repo_id).order_by(asc(GitHubActionWorkflow.created_at))
    ).scalars().first()
    if wf is None:
        wf = db.execute(select(GitHubActionWorkflow).order_by(asc(GitHubActionWorkflow.created_at))).scalars().first()
    if wf is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No GitHubActionWorkflow available")
    return wf


def delete_gh_row_with_audit(
    db: Session,
    *,
    model: type[Any],
    obj_id: str,
    label: str,
    action: str,
    resource_type: str,
    code_attr: str = "id",
) -> dict[str, Any]:
    """Delete a GitHub-AI row and record an append-only audit entry."""
    from anvilgit_base.api.v1.mappers import record_chain_audit_entry

    row = resolve_gh_record_404(db, model, obj_id, label)
    org_id = str(getattr(row, "org_id", ""))
    code_val = str(getattr(row, code_attr, obj_id))
    db.delete(row)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action=action,
        resource_type=resource_type,
        resource_id=obj_id,
        payload={code_attr: code_val},
    )
    db.commit()
    return {"deleted": True, "id": obj_id, "code": code_val}


def build_gh_export_response(
    rows: list[Any],
    mapper_fn: Any,
    columns: tuple[str, ...],
    *,
    fmt: str,
    basename: str,
) -> Response | dict[str, Any]:
    """Serialize ORM records to OWASP-neutralized CSV, JSONL, or structured JSON."""
    mapped_all = [mapper_fn(r) for r in rows]
    projected = [{col: item.get(col) for col in columns} for item in mapped_all]
    mode = (fmt or "json").strip().lower()
    if mode == "csv":
        fname = sanitize_export_filename(f"{basename}.csv", default_ext=".csv")
        return Response(
            content=rows_to_csv_bytes(projected, fieldnames=columns),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    if mode in ("jsonl", "ndjson"):
        fname = sanitize_export_filename(f"{basename}.jsonl", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(projected),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"format": "json", "count": len(mapped_all), "items": mapped_all}


def map_pull_request(row: PullRequestRecord) -> dict[str, Any]:
    """Serialize PullRequestRecord with diff totals, merge refs, and FSM metadata."""
    churn = int(row.additions or 0) + int(row.deletions or 0)
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "source_repo_id": row.source_repo_id,
        "linked_trail_id": row.linked_trail_id,
        "linked_merge_train_car_id": row.linked_merge_train_car_id,
        "linked_stack_id": row.linked_stack_id,
        "linked_issue_id": row.linked_issue_id,
        "author_id": row.author_id,
        "merged_by_id": row.merged_by_id,
        "pr_number": row.pr_number,
        "pr_code": row.pr_code,
        "title": row.title,
        "body": row.body,
        "state": row.state,
        "merge_method": row.merge_method,
        "source_branch": row.source_branch,
        "target_branch": row.target_branch,
        "head_ref": format_pr_merge_ref(row.pr_number, kind="head"),
        "merge_ref": format_pr_merge_ref(row.pr_number, kind="merge"),
        "head_sha": row.head_sha,
        "base_sha": row.base_sha,
        "merge_commit_sha": row.merge_commit_sha,
        "is_draft": bool(row.is_draft),
        "is_locked": bool(row.is_locked),
        "is_cross_fork": bool(row.is_cross_fork),
        "review_decision": row.review_decision,
        "required_approvals": row.required_approvals,
        "approval_count": row.approval_count,
        "change_requests_count": row.change_requests_count,
        "comment_count": row.comment_count,
        "additions": row.additions,
        "deletions": row.deletions,
        "total_churn": churn,
        "changed_files_count": row.changed_files_count,
        "labels_json": list(row.labels_json or []),
        "requested_reviewers_json": list(row.requested_reviewers_json or []),
        "approvers_json": list(row.approvers_json or []),
        "reviews_json": list(row.reviews_json or []),
        "status_checks_json": list(row.status_checks_json or []),
        "auto_merge_enabled": bool(row.auto_merge_enabled),
        "auto_merge_method": row.auto_merge_method,
        "allowed_next_states": sorted(PR_STATE_TRANSITIONS.get(row.state, frozenset())),
        "merged_at": iso_utc(row.merged_at),
        "closed_at": iso_utc(row.closed_at),
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }


def map_repo_star(row: RepoStar) -> dict[str, Any]:
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "user_id": row.user_id,
        "actor_login": row.actor_login,
        "source_surface": row.source_surface,
        "list_bucket": row.list_bucket,
        "is_active": bool(row.is_active),
        "starred_at": iso_utc(row.starred_at),
        "created_at": iso_utc(row.created_at),
    }


def map_repo_fork(row: RepoFork) -> dict[str, Any]:
    return {
        "id": row.id,
        "org_id": row.org_id,
        "source_repo_id": row.source_repo_id,
        "fork_repo_id": row.fork_repo_id,
        "forked_by_id": row.forked_by_id,
        "fork_code": row.fork_code,
        "default_branch": row.default_branch,
        "sync_status": row.sync_status,
        "ahead_by": row.ahead_by,
        "behind_by": row.behind_by,
        "divergence_total": int(row.ahead_by or 0) + int(row.behind_by or 0),
        "last_synced_sha": row.last_synced_sha,
        "upstream_head_sha": row.upstream_head_sha,
        "auto_sync_enabled": bool(row.auto_sync_enabled),
        "last_synced_at": iso_utc(row.last_synced_at),
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }


def map_release(row: ReleaseRecord) -> dict[str, Any]:
    assets = list(row.assets_json or [])
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "tag_id": row.tag_id,
        "author_id": row.author_id,
        "release_code": row.release_code,
        "tag_name": row.tag_name,
        "target_commitish": row.target_commitish,
        "name": row.name,
        "body_markdown": row.body_markdown,
        "semver": f"{row.semver_major}.{row.semver_minor}.{row.semver_patch}"
        + (f"-{row.semver_prerelease}" if row.semver_prerelease else ""),
        "semver_major": row.semver_major,
        "semver_minor": row.semver_minor,
        "semver_patch": row.semver_patch,
        "semver_prerelease": row.semver_prerelease,
        "status": row.status,
        "is_draft": bool(row.is_draft),
        "is_prerelease": bool(row.is_prerelease),
        "is_latest": bool(row.is_latest),
        "assets_json": assets,
        "asset_count": len(assets),
        "checksum_manifest_sha256": row.checksum_manifest_sha256,
        "sbom_uri": row.sbom_uri,
        "download_count": row.download_count,
        "published_at": iso_utc(row.published_at),
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }


def map_discussion(row: DiscussionThread) -> dict[str, Any]:
    replies = list(row.replies_json or [])
    hotness = score_discussion_activity(
        upvotes=int(row.upvote_count or 0),
        reply_count=len(replies),
        is_answered=bool(row.is_answered),
        is_pinned=bool(row.is_pinned),
    )
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "author_id": row.author_id,
        "answered_by_id": row.answered_by_id,
        "linked_pr_id": row.linked_pr_id,
        "linked_issue_id": row.linked_issue_id,
        "discussion_number": row.discussion_number,
        "discussion_code": row.discussion_code,
        "category": row.category,
        "title": row.title,
        "body_markdown": row.body_markdown,
        "state": row.state,
        "is_pinned": bool(row.is_pinned),
        "is_locked": bool(row.is_locked),
        "is_answered": bool(row.is_answered),
        "answer_body": row.answer_body,
        "upvote_count": row.upvote_count,
        "comment_count": row.comment_count,
        "hotness_score": hotness,
        "labels_json": list(row.labels_json or []),
        "replies_json": replies,
        "answered_at": iso_utc(row.answered_at),
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }


def map_lfs_object(row: LfsObject) -> dict[str, Any]:
    size_mb = float((Decimal(max(0, int(row.size_bytes or 0))) / Decimal("1048576")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    pointer = build_lfs_pointer(row.oid, int(row.size_bytes or 0))
    manifest = plan_chunks(row.oid, int(row.size_bytes or 0), chunk_size=max(1024, int(row.chunk_size_bytes or 4_194_304)))
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "uploaded_by_id": row.uploaded_by_id,
        "oid": row.oid,
        "hash_algo": row.hash_algo,
        "size_bytes": row.size_bytes,
        "size_mb": size_mb,
        "storage_backend": row.storage_backend,
        "storage_uri": row.storage_uri,
        "content_type": row.content_type,
        "chunk_count": row.chunk_count,
        "chunk_size_bytes": row.chunk_size_bytes,
        "planned_chunks": len(manifest.chunks),
        "verified": bool(row.verified),
        "pointer_version": row.pointer_version,
        "pointer_text": pointer.encode(),
        "state": row.state,
        "download_count": row.download_count,
        "last_verified_at": iso_utc(row.last_verified_at),
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }


def map_lfs_lock(row: LfsLock) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    exp = row.expires_at.replace(tzinfo=timezone.utc) if (row.expires_at and row.expires_at.tzinfo is None) else row.expires_at
    is_expired = bool(exp is not None and exp <= now and row.state == "active")
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "owner_id": row.owner_id,
        "unlocked_by_id": row.unlocked_by_id,
        "lock_code": row.lock_code,
        "path": row.path,
        "refspec": row.refspec,
        "owner_name": row.owner_name,
        "state": row.state,
        "is_expired": is_expired,
        "reason": row.reason,
        "locked_at": iso_utc(row.locked_at),
        "expires_at": iso_utc(row.expires_at),
        "unlocked_at": iso_utc(row.unlocked_at),
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }


def map_github_action(row: GitHubActionWorkflow, *, include_yaml: bool = True) -> dict[str, Any]:
    errors = list(row.validation_errors_json or [])
    warnings = list(row.validation_warnings_json or [])
    data: dict[str, Any] = {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "created_by_id": row.created_by_id,
        "workflow_code": row.workflow_code,
        "name": row.name,
        "file_path": row.file_path,
        "ref_name": row.ref_name,
        "content_sha256": row.content_sha256,
        "triggers_json": list(row.triggers_json or []),
        "permissions_json": dict(row.permissions_json or {}),
        "env_json": dict(row.env_json or {}),
        "jobs_json": list(row.jobs_json or []),
        "matrix_summary_json": dict(row.matrix_summary_json or {}),
        "compiled_dag_json": dict(row.compiled_dag_json or {}),
        "validation_status": row.validation_status,
        "validation_errors_json": errors,
        "validation_warnings_json": warnings,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "job_count": row.job_count,
        "is_active": bool(row.is_active),
        "version_number": row.version_number,
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }
    if include_yaml:
        data["raw_yaml"] = row.raw_yaml
    return data


def map_github_action_run(row: GitHubActionRun) -> dict[str, Any]:
    jobs = list(row.job_results_json or [])
    passed_jobs = sum(1 for j in jobs if j.get("conclusion") == "success")
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "workflow_id": row.workflow_id,
        "triggered_by_id": row.triggered_by_id,
        "linked_pr_id": row.linked_pr_id,
        "linked_pipeline_run_id": row.linked_pipeline_run_id,
        "run_number": row.run_number,
        "run_code": row.run_code,
        "event_name": row.event_name,
        "head_branch": row.head_branch,
        "head_sha": row.head_sha,
        "status": row.status,
        "conclusion": row.conclusion,
        "is_dry_run": bool(row.is_dry_run),
        "inputs_json": dict(row.inputs_json or {}),
        "matrix_plan_json": list(row.matrix_plan_json or []),
        "job_results_json": jobs,
        "job_count": len(jobs),
        "passed_job_count": passed_jobs,
        "artifacts_json": list(row.artifacts_json or []),
        "logs_excerpt": row.logs_excerpt,
        "duration_seconds": round(float(row.duration_seconds or 0.0), 2),
        "attempt_number": row.attempt_number,
        "started_at": iso_utc(row.started_at),
        "completed_at": iso_utc(row.completed_at),
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }


def map_ssh_key(row: SshKeyRecord, *, include_public_key: bool = True) -> dict[str, Any]:
    fp_ssh = f"SHA256:{row.fingerprint_sha256[:43]}"
    try:
        parts = (row.public_key or "").split()
        if len(parts) >= 2:
            import base64

            raw_blob = base64.b64decode(parts[1].encode("ascii"), validate=False)
            fp_ssh, _ = compute_ssh_fingerprints(raw_blob)
    except Exception:
        pass
    usable = is_key_usable(state=row.state, expires_at=row.expires_at)
    data: dict[str, Any] = {
        "id": row.id,
        "org_id": row.org_id,
        "user_id": row.user_id,
        "key_code": row.key_code,
        "title": row.title,
        "key_type": row.key_type,
        "fingerprint_sha256": row.fingerprint_sha256,
        "fingerprint_display": fp_ssh,
        "comment": row.comment,
        "bit_length": row.bit_length,
        "scopes_json": list(row.scopes_json or []),
        "authorized_command": row.authorized_command,
        "is_agent_key": bool(row.is_agent_key),
        "is_signing_key": bool(row.is_signing_key),
        "state": row.state,
        "is_usable": usable,
        "usage_count": row.usage_count,
        "last_used_at": iso_utc(row.last_used_at),
        "expires_at": iso_utc(row.expires_at),
        "revoked_at": iso_utc(row.revoked_at),
        "revoke_reason": row.revoke_reason,
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }
    if include_public_key:
        data["public_key"] = row.public_key
    return data


def map_agent_card(row: AgentRepoCard, *, include_markdown: bool = True) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "updated_by_id": row.updated_by_id,
        "card_code": row.card_code,
        "source_file": row.source_file,
        "content_sha256": row.content_sha256,
        "model_or_agent_name": row.model_or_agent_name,
        "primary_task": row.primary_task,
        "license_spdx": row.license_spdx,
        "capabilities_json": list(row.capabilities_json or []),
        "tools_json": list(row.tools_json or []),
        "frameworks_json": list(row.frameworks_json or []),
        "safety_notes_json": list(row.safety_notes_json or []),
        "eval_claims_json": list(row.eval_claims_json or []),
        "ai_readiness_score": round(float(row.ai_readiness_score or 0.0), 2),
        "readiness_grade": row.readiness_grade,
        "rubric_breakdown_json": dict(row.rubric_breakdown_json or {}),
        "missing_sections_json": list(row.missing_sections_json or []),
        "has_agents_md": bool(row.has_agents_md),
        "has_skill_md": bool(row.has_skill_md),
        "has_model_card": bool(row.has_model_card),
        "is_verified": bool(row.is_verified),
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }
    if include_markdown:
        data["raw_markdown"] = row.raw_markdown
    return data


def map_eval_leaderboard(row: EvalLeaderboardEntry) -> dict[str, Any]:
    ci_low, ci_high = wilson_confidence_interval(int(row.tasks_passed or 0), int(row.tasks_total or 0))
    entry_payload = {
        "entry_code": row.entry_code,
        "benchmark_suite": row.benchmark_suite,
        "overall_score": row.overall_score,
        "pass_rate_pct": row.pass_rate_pct,
        "tamper_block_rate_pct": row.tamper_block_rate_pct,
        "avg_cost_usd": row.avg_cost_usd,
        "avg_latency_sec": row.avg_latency_sec,
        "tasks_total": row.tasks_total,
        "tasks_passed": row.tasks_passed,
        "verification_status": row.verification_status,
    }
    anomalies = detect_leaderboard_anomalies(entry_payload)
    cost_eff = round(float(row.overall_score or 0.0) / max(0.001, float(row.avg_cost_usd or 0.0)), 2)
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "agent_card_id": row.agent_card_id,
        "trail_eval_run_id": row.trail_eval_run_id,
        "submitted_by_id": row.submitted_by_id,
        "entry_code": row.entry_code,
        "benchmark_suite": row.benchmark_suite,
        "model_name": row.model_name,
        "agent_harness": row.agent_harness,
        "version_tag": row.version_tag,
        "overall_score": round(float(row.overall_score or 0.0), 2),
        "pass_rate_pct": round(float(row.pass_rate_pct or 0.0), 2),
        "pass_rate_ci_95": [ci_low, ci_high],
        "tamper_block_rate_pct": round(float(row.tamper_block_rate_pct or 0.0), 2),
        "avg_latency_sec": round(float(row.avg_latency_sec or 0.0), 2),
        "avg_cost_usd": round(float(row.avg_cost_usd or 0.0), 4),
        "cost_efficiency": cost_eff,
        "tokens_per_task": row.tokens_per_task,
        "tasks_total": row.tasks_total,
        "tasks_passed": row.tasks_passed,
        "rank_position": row.rank_position,
        "previous_rank": row.previous_rank,
        "rank_delta": row.rank_delta,
        "verification_status": row.verification_status,
        "anomalies": anomalies,
        "evidence_uri": row.evidence_uri,
        "metadata_json": dict(row.metadata_json or {}),
        "evaluated_at": iso_utc(row.evaluated_at),
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }


def summarize_pr_trail_train_matrix(db: Session, repo_id: str | None = None) -> dict[str, Any]:
    """Compute cross-link integrity rollup across PullRequests, AgentTrails, and MergeTrainCars."""
    stmt = select(PullRequestRecord)
    if repo_id:
        stmt = stmt.where(PullRequestRecord.repo_id == repo_id)
    prs = list(db.execute(stmt).scalars().all())
    linked_trail = sum(1 for p in prs if p.linked_trail_id)
    linked_train = sum(1 for p in prs if p.linked_merge_train_car_id)
    linked_stack = sum(1 for p in prs if p.linked_stack_id)
    blocked_by_changes = sum(1 for p in prs if p.review_decision == "changes_requested" and p.state != "merged")
    by_state = Counter(p.state for p in prs)
    return {
        "total_prs": len(prs),
        "linked_trail_count": linked_trail,
        "linked_train_count": linked_train,
        "linked_stack_count": linked_stack,
        "blocked_by_changes": blocked_by_changes,
        "by_state": dict(by_state),
        "trail_coverage_pct": round((linked_trail / len(prs)) * 100.0, 2) if prs else 0.0,
    }
