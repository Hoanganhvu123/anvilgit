"""Domain mappers, FK resolvers, telemetry aggregators, and CSV projectors for AnvilGit v2.0.0 GitLab-parity resources."""

from __future__ import annotations

import secrets
from collections import Counter
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import generate_code
from anvilgit_base.api.v1.schemas.gitlab_parity import calculate_artifact_vuln_score, compute_issue_priority_weight
from anvilgit_base.db.models_gitlab import (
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
    compute_progress_percentage,
)


def _gl_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    return aware.isoformat()


def parse_optional_iso_dt(raw: str | None, *, field_name: str = "date") -> datetime | None:
    """Parse optional ISO-8601 string into timezone-aware UTC datetime or raise HTTP 400."""
    if raw is None or not str(raw).strip():
        return None
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid ISO-8601 datetime for {field_name}: {raw!r}",
        ) from exc
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _resolve_model_or_404(db: Session, model: type[Any], obj_id: str, label: str) -> Any:
    row = db.execute(select(model).where(model.id == obj_id)).scalars().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} '{obj_id}' not found")
    return row


def ensure_epic_or_none(db: Session, epic_id: str | None) -> EpicRecord | None:
    return _resolve_model_or_404(db, EpicRecord, epic_id, "Epic") if epic_id else None


def ensure_milestone_or_none(db: Session, milestone_id: str | None) -> ProjectMilestone | None:
    return _resolve_model_or_404(db, ProjectMilestone, milestone_id, "ProjectMilestone") if milestone_id else None


def ensure_board_or_none(db: Session, board_id: str | None) -> IssueBoard | None:
    return _resolve_model_or_404(db, IssueBoard, board_id, "IssueBoard") if board_id else None


def ensure_issue_or_none(db: Session, issue_id: str | None) -> IssueItem | None:
    return _resolve_model_or_404(db, IssueItem, issue_id, "Issue") if issue_id else None


def ensure_train_car_or_none(db: Session, car_id: str | None) -> MergeTrainCar | None:
    return _resolve_model_or_404(db, MergeTrainCar, car_id, "MergeTrainCar") if car_id else None


def ensure_ci_config_or_404(db: Session, config_id: str) -> GitLabCiConfig:
    return _resolve_model_or_404(db, GitLabCiConfig, config_id, "GitLabCiConfig")


def ensure_wiki_page_or_404(db: Session, page_id: str) -> WikiPage:
    return _resolve_model_or_404(db, WikiPage, page_id, "WikiPage")


def ensure_snippet_or_404(db: Session, snippet_id: str) -> CodeSnippet:
    return _resolve_model_or_404(db, CodeSnippet, snippet_id, "CodeSnippet")


def ensure_artifact_or_404(db: Session, artifact_id: str) -> ContainerHelmArtifact:
    return _resolve_model_or_404(db, ContainerHelmArtifact, artifact_id, "ContainerHelmArtifact")


def ensure_agent_flow_or_404(db: Session, flow_id: str) -> AgentFlowRun:
    return _resolve_model_or_404(db, AgentFlowRun, flow_id, "AgentFlowRun")


def verify_optional_fk_row(db: Session, model: type[Any], obj_id: str | None, label: str) -> str | None:
    """Validate optional foreign key UUID against the database, raising HTTP 404 if missing."""
    if obj_id is None or not str(obj_id).strip():
        return None
    clean_id = str(obj_id).strip()
    _resolve_model_or_404(db, model, clean_id, label)
    return clean_id


def next_issue_iid(db: Session, repo_id: str) -> int:
    """Compute the next monotonically increasing repository-scoped issue IID."""
    current = db.execute(select(func.max(IssueItem.issue_iid)).where(IssueItem.repo_id == repo_id)).scalar_one_or_none()
    return int(current or 0) + 1


def generate_gitlab_entity_code(prefix: str, *, seed: str | None = None) -> str:
    """Generate a unique uppercase domain code compatible with GITLAB_CODE_RE."""
    token = seed or secrets.token_hex(4)
    return generate_code(prefix, seed=token)


def map_epic(row: EpicRecord) -> dict[str, Any]:
    """Serialize EpicRecord with computed remaining weight and overdue indicator."""
    remaining = max(0, row.weight_total - row.completed_weight)
    now = datetime.now(timezone.utc)
    due = row.due_date.replace(tzinfo=timezone.utc) if (row.due_date and row.due_date.tzinfo is None) else row.due_date
    overdue = bool(due and due < now and row.status != "closed")
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "parent_epic_id": row.parent_epic_id,
        "epic_code": row.epic_code,
        "title": row.title,
        "description": row.description,
        "status": row.status,
        "color_hex": row.color_hex,
        "labels_json": list(row.labels_json or []),
        "weight_total": row.weight_total,
        "completed_weight": row.completed_weight,
        "remaining_weight": remaining,
        "issue_count": row.issue_count,
        "closed_issue_count": row.closed_issue_count,
        "progress_pct": round(float(row.progress_pct), 2),
        "overdue": overdue,
        "confidential": bool(row.confidential),
        "author_id": row.author_id,
        "start_date": _gl_iso(row.start_date),
        "due_date": _gl_iso(row.due_date),
        "metadata_json": dict(row.metadata_json or {}),
        "created_at": _gl_iso(row.created_at),
        "updated_at": _gl_iso(row.updated_at),
    }


def map_milestone(row: ProjectMilestone) -> dict[str, Any]:
    """Serialize ProjectMilestone with completion percentages and schedule health."""
    issue_pct = compute_progress_percentage(row.closed_issues, row.total_issues)
    weight_pct = compute_progress_percentage(row.completed_weight, row.total_weight)
    now = datetime.now(timezone.utc)
    due = row.due_date.replace(tzinfo=timezone.utc) if (row.due_date and row.due_date.tzinfo is None) else row.due_date
    days_left = round((due - now).total_seconds() / 86400.0, 1) if due else None
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "milestone_code": row.milestone_code,
        "title": row.title,
        "description": row.description,
        "state": row.state,
        "start_date": _gl_iso(row.start_date),
        "due_date": _gl_iso(row.due_date),
        "days_remaining": days_left,
        "total_issues": row.total_issues,
        "closed_issues": row.closed_issues,
        "total_weight": row.total_weight,
        "completed_weight": row.completed_weight,
        "issue_progress_pct": issue_pct,
        "weight_progress_pct": weight_pct,
        "burndown_snapshot_json": list(row.burndown_snapshot_json or []),
        "owner_id": row.owner_id,
        "created_at": _gl_iso(row.created_at),
        "updated_at": _gl_iso(row.updated_at),
    }


def map_issue_board(row: IssueBoard) -> dict[str, Any]:
    """Serialize IssueBoard configuration with column count and WIP limit totals."""
    cols = list(row.columns_json or [])
    wips = {str(k): int(v) for k, v in (row.wip_limits_json or {}).items()}
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "milestone_id": row.milestone_id,
        "board_code": row.board_code,
        "name": row.name,
        "description": row.description,
        "columns_json": cols,
        "column_count": len(cols),
        "wip_limits_json": wips,
        "total_wip_cap": sum(wips.values()),
        "labels_filter_json": list(row.labels_filter_json or []),
        "assignee_filter": row.assignee_filter,
        "sort_order": row.sort_order,
        "is_default": bool(row.is_default),
        "created_by": row.created_by,
        "created_at": _gl_iso(row.created_at),
        "updated_at": _gl_iso(row.updated_at),
    }


def map_issue(row: IssueItem) -> dict[str, Any]:
    """Serialize IssueItem with derived priority score and time overrun metrics."""
    overrun_sec = max(0, row.time_spent_sec - row.time_estimate_sec) if row.time_estimate_sec > 0 else 0
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "board_id": row.board_id,
        "epic_id": row.epic_id,
        "milestone_id": row.milestone_id,
        "linked_trail_id": row.linked_trail_id,
        "worktree_id": row.worktree_id,
        "issue_iid": row.issue_iid,
        "issue_code": row.issue_code,
        "title": row.title,
        "description": row.description,
        "issue_type": row.issue_type,
        "state": row.state,
        "board_column": row.board_column,
        "priority": row.priority,
        "severity": row.severity,
        "weight": row.weight,
        "priority_score": compute_issue_priority_weight(row.priority, row.weight),
        "labels_json": list(row.labels_json or []),
        "confidential": bool(row.confidential),
        "author_id": row.author_id,
        "assignee_id": row.assignee_id,
        "triage_confidence": round(float(row.triage_confidence), 3),
        "triage_rationale": row.triage_rationale,
        "time_estimate_sec": row.time_estimate_sec,
        "time_spent_sec": row.time_spent_sec,
        "time_overrun_sec": overrun_sec,
        "discussion_count": row.discussion_count,
        "upvotes": row.upvotes,
        "blocked_by_codes_json": list(row.blocked_by_codes_json or []),
        "is_blocked": bool(row.blocked_by_codes_json) or row.state == "blocked",
        "due_date": _gl_iso(row.due_date),
        "closed_at": _gl_iso(row.closed_at),
        "metadata_json": dict(row.metadata_json or {}),
        "created_at": _gl_iso(row.created_at),
        "updated_at": _gl_iso(row.updated_at),
    }


def map_merge_train_car(row: MergeTrainCar) -> dict[str, Any]:
    """Serialize MergeTrainCar with pipeline ref metadata and terminal status indicator."""
    files = list(row.changed_files_json or [])
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "trail_id": row.trail_id,
        "batch_id": row.batch_id,
        "pipeline_run_id": row.pipeline_run_id,
        "worktree_id": row.worktree_id,
        "author_id": row.author_id,
        "car_code": row.car_code,
        "target_branch": row.target_branch,
        "source_branch": row.source_branch,
        "source_sha": row.source_sha,
        "target_sha": row.target_sha,
        "speculative_sha": row.speculative_sha,
        "merged_ref": row.merged_ref,
        "position": row.position,
        "status": row.status,
        "changed_files_json": files,
        "changed_file_count": len(files),
        "auto_merge_enabled": bool(row.auto_merge_enabled),
        "rebase_required": bool(row.rebase_required),
        "conflict_detected": bool(row.conflict_detected),
        "eject_reason": row.eject_reason,
        "duration_seconds": round(float(row.duration_seconds), 2),
        "is_terminal": row.status in {"merged", "ejected", "cancelled"},
        "enqueued_at": _gl_iso(row.enqueued_at),
        "started_at": _gl_iso(row.started_at),
        "completed_at": _gl_iso(row.completed_at),
        "created_at": _gl_iso(row.created_at),
        "updated_at": _gl_iso(row.updated_at),
    }


def map_ci_config(row: GitLabCiConfig, *, include_yaml: bool = True) -> dict[str, Any]:
    """Serialize GitLabCiConfig with error/warning counters and optional YAML body."""
    errors = list(row.validation_errors_json or [])
    warnings = list(row.validation_warnings_json or [])
    payload: dict[str, Any] = {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "pipeline_run_id": row.pipeline_run_id,
        "created_by": row.created_by,
        "config_code": row.config_code,
        "ref_name": row.ref_name,
        "file_path": row.file_path,
        "content_sha256": row.content_sha256,
        "stages_json": list(row.stages_json or []),
        "variables_json": dict(row.variables_json or {}),
        "includes_json": list(row.includes_json or []),
        "compiled_dag_json": dict(row.compiled_dag_json or {}),
        "validation_status": row.validation_status,
        "validation_errors_json": errors,
        "validation_warnings_json": warnings,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "include_count": row.include_count,
        "job_count": row.job_count,
        "version_number": row.version_number,
        "is_active": bool(row.is_active),
        "created_at": _gl_iso(row.created_at),
        "updated_at": _gl_iso(row.updated_at),
    }
    if include_yaml:
        payload["raw_yaml"] = row.raw_yaml
    return payload


def map_wiki_page(row: WikiPage, *, include_content: bool = True) -> dict[str, Any]:
    """Serialize WikiPage with hierarchy depth and estimated reading time."""
    depth = len([seg for seg in (row.canonical_slug or "").split("/") if seg])
    read_minutes = max(1, (int(row.word_count or 0) + 199) // 200)
    payload: dict[str, Any] = {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "author_id": row.author_id,
        "last_editor_id": row.last_editor_id,
        "slug": row.slug,
        "canonical_slug": row.canonical_slug,
        "alias_slugs_json": list(row.alias_slugs_json or []),
        "title": row.title,
        "format": row.format,
        "content_sha256": row.content_sha256,
        "summary": row.summary,
        "parent_slug": row.parent_slug,
        "hierarchy_depth": depth,
        "commit_sha": row.commit_sha,
        "front_matter_json": dict(row.front_matter_json or {}),
        "version_number": row.version_number,
        "word_count": row.word_count,
        "reading_time_min": read_minutes,
        "is_home": bool(row.is_home),
        "is_archived": bool(row.is_archived),
        "created_at": _gl_iso(row.created_at),
        "updated_at": _gl_iso(row.updated_at),
    }
    if include_content:
        payload["content"] = row.content
    return payload


def map_code_snippet(row: CodeSnippet, *, include_content: bool = True) -> dict[str, Any]:
    """Serialize CodeSnippet with file count and secret-flag safety indicator."""
    files = list(row.files_json or [])
    payload: dict[str, Any] = {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "author_id": row.author_id,
        "snippet_code": row.snippet_code,
        "title": row.title,
        "description": row.description,
        "file_name": row.file_name,
        "language": row.language,
        "content_sha256": row.content_sha256,
        "visibility": row.visibility,
        "files_json": files,
        "file_count": max(1, len(files)),
        "labels_json": list(row.labels_json or []),
        "line_count": row.line_count,
        "byte_size": row.byte_size,
        "fork_count": row.fork_count,
        "view_count": row.view_count,
        "secret_flagged": bool(row.secret_flagged),
        "is_archived": bool(row.is_archived),
        "created_at": _gl_iso(row.created_at),
        "updated_at": _gl_iso(row.updated_at),
    }
    if include_content:
        payload["content"] = row.content
    return payload


def map_container_helm_artifact(row: ContainerHelmArtifact) -> dict[str, Any]:
    """Serialize ContainerHelmArtifact with weighted CVE risk score and pull reference."""
    vuln_score = calculate_artifact_vuln_score(row.vuln_critical, row.vuln_high, row.vuln_medium, row.vuln_low)
    total_vulns = row.vuln_critical + row.vuln_high + row.vuln_medium + row.vuln_low
    size_mb = float((Decimal(max(0, row.size_bytes)) / Decimal("1048576")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "pipeline_run_id": row.pipeline_run_id,
        "published_by": row.published_by,
        "artifact_code": row.artifact_code,
        "artifact_kind": row.artifact_kind,
        "repository_path": row.repository_path,
        "tag": row.tag,
        "pull_ref": f"{row.repository_path}:{row.tag}",
        "digest_sha256": row.digest_sha256,
        "media_type": row.media_type,
        "architecture": row.architecture,
        "os_name": row.os_name,
        "size_bytes": row.size_bytes,
        "size_mb": size_mb,
        "layer_count": row.layer_count,
        "manifest_json": dict(row.manifest_json or {}),
        "chart_metadata_json": dict(row.chart_metadata_json or {}),
        "vuln_critical": row.vuln_critical,
        "vuln_high": row.vuln_high,
        "vuln_medium": row.vuln_medium,
        "vuln_low": row.vuln_low,
        "total_vulns": total_vulns,
        "vuln_risk_score": vuln_score,
        "signature_status": row.signature_status,
        "sbom_uri": row.sbom_uri,
        "is_immutable": bool(row.is_immutable),
        "pull_count": row.pull_count,
        "expires_at": _gl_iso(row.expires_at),
        "pushed_at": _gl_iso(row.pushed_at),
        "created_at": _gl_iso(row.created_at),
    }


def map_agent_flow_run(row: AgentFlowRun) -> dict[str, Any]:
    """Serialize AgentFlowRun with live Decimal budget/token utilization percentages."""
    budget_pct = (
        float(((Decimal(str(row.spent_budget_usd)) * Decimal("100")) / Decimal(str(row.max_budget_usd))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        if row.max_budget_usd > 0
        else 0.0
    )
    token_pct = compute_progress_percentage(row.tokens_used, row.max_tokens)
    step_pct = compute_progress_percentage(row.steps_executed, row.max_steps)
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "issue_id": row.issue_id,
        "trail_id": row.trail_id,
        "worktree_id": row.worktree_id,
        "session_id": row.session_id,
        "pipeline_run_id": row.pipeline_run_id,
        "merge_train_car_id": row.merge_train_car_id,
        "triggered_by": row.triggered_by,
        "flow_code": row.flow_code,
        "flow_kind": row.flow_kind,
        "current_stage": row.current_stage,
        "status": row.status,
        "branch_name": row.branch_name,
        "plan_json": dict(row.plan_json or {}),
        "patch_diff": row.patch_diff,
        "patch_line_count": len(row.patch_diff.splitlines()) if row.patch_diff else 0,
        "stage_history_json": list(row.stage_history_json or []),
        "checkpoints_json": list(row.checkpoints_json or []),
        "max_budget_usd": round(float(row.max_budget_usd), 4),
        "spent_budget_usd": round(float(row.spent_budget_usd), 4),
        "budget_utilization_pct": budget_pct,
        "max_tokens": row.max_tokens,
        "tokens_used": row.tokens_used,
        "token_utilization_pct": token_pct,
        "max_steps": row.max_steps,
        "steps_executed": row.steps_executed,
        "step_utilization_pct": step_pct,
        "rollback_ref": row.rollback_ref,
        "error_summary": row.error_summary,
        "started_at": _gl_iso(row.started_at),
        "completed_at": _gl_iso(row.completed_at),
        "created_at": _gl_iso(row.created_at),
        "updated_at": _gl_iso(row.updated_at),
    }


def build_board_kanban_columns(board: IssueBoard, issues: list[IssueItem]) -> dict[str, Any]:
    """Group IssueItem records into board columns with WIP utilization and overflow warnings."""
    columns = list(board.columns_json or ["backlog", "ready", "in_progress", "in_review", "done"])
    wip_limits = {str(k): int(v) for k, v in (board.wip_limits_json or {}).items()}
    buckets: dict[str, list[dict[str, Any]]] = {col: [] for col in columns}
    overflow_warnings: list[dict[str, Any]] = []
    unmapped: list[dict[str, Any]] = []
    for item in issues:
        dto = map_issue(item)
        if item.board_column in buckets:
            buckets[item.board_column].append(dto)
        else:
            unmapped.append(dto)
    column_summaries: list[dict[str, Any]] = []
    for col in columns:
        cards = buckets[col]
        limit = wip_limits.get(col)
        exceeded = bool(limit is not None and limit > 0 and len(cards) > limit)
        if exceeded:
            overflow_warnings.append({"column": col, "count": len(cards), "wip_limit": limit, "excess": len(cards) - int(limit)})
        column_summaries.append(
            {
                "column": col,
                "count": len(cards),
                "wip_limit": limit,
                "wip_exceeded": exceeded,
                "total_weight": sum(c["weight"] for c in cards),
                "issues": cards,
            }
        )
    return {
        "board_id": board.id,
        "board_code": board.board_code,
        "name": board.name,
        "columns": column_summaries,
        "unmapped_count": len(unmapped),
        "wip_overflow_warnings": overflow_warnings,
    }


def build_wiki_navigation_tree(pages: list[WikiPage]) -> list[dict[str, Any]]:
    """Construct nested hierarchical table-of-contents tree from flat WikiPage rows."""
    by_slug = {p.canonical_slug: p for p in pages}
    children_map: dict[str | None, list[WikiPage]] = {}
    for page in sorted(pages, key=lambda item: (0 if item.is_home else 1, item.canonical_slug)):
        parent = page.parent_slug if (page.parent_slug and page.parent_slug in by_slug and page.parent_slug != page.canonical_slug) else None
        children_map.setdefault(parent, []).append(page)

    def _build_node(page: WikiPage, seen: set[str]) -> dict[str, Any]:
        if page.canonical_slug in seen:
            return {"slug": page.canonical_slug, "title": page.title, "is_home": page.is_home, "children": []}
        next_seen = seen | {page.canonical_slug}
        kids = [_build_node(ch, next_seen) for ch in children_map.get(page.canonical_slug, [])]
        return {
            "id": page.id,
            "slug": page.canonical_slug,
            "title": page.title,
            "format": page.format,
            "is_home": bool(page.is_home),
            "word_count": page.word_count,
            "children": kids,
        }

    return [_build_node(root, set()) for root in children_map.get(None, [])]


def aggregate_registry_security_posture(artifacts: list[ContainerHelmArtifact]) -> dict[str, Any]:
    """Summarize vulnerability exposure, signature coverage, and immutable tag adoption."""
    by_kind = Counter(a.artifact_kind for a in artifacts)
    by_sig = Counter(a.signature_status for a in artifacts)
    crit = sum(a.vuln_critical for a in artifacts)
    high = sum(a.vuln_high for a in artifacts)
    med = sum(a.vuln_medium for a in artifacts)
    low = sum(a.vuln_low for a in artifacts)
    signed = sum(1 for a in artifacts if a.signature_status in {"cosign_verified", "kms_signed"})
    immutable = sum(1 for a in artifacts if a.is_immutable)
    total_bytes = sum(a.size_bytes for a in artifacts)
    return {
        "total_artifacts": len(artifacts),
        "signed_count": signed,
        "signed_pct": compute_progress_percentage(signed, len(artifacts)),
        "immutable_count": immutable,
        "total_size_bytes": total_bytes,
        "by_kind": dict(by_kind),
        "by_signature_status": dict(by_sig),
        "vulnerabilities": {"critical": crit, "high": high, "medium": med, "low": low},
        "weighted_risk_score": calculate_artifact_vuln_score(crit, high, med, low),
    }


def project_gitlab_csv_rows(rows: list[Any], mapper_fn: Any, columns: tuple[str, ...]) -> list[dict[str, Any]]:
    """Project ORM rows through a mapper function keeping only explicit ordered CSV columns."""
    projected: list[dict[str, Any]] = []
    for row in rows:
        mapped = mapper_fn(row)
        projected.append({col: mapped.get(col) for col in columns})
    return projected
