"""API v1 router for IssueItem lifecycle, Kanban moves, AI auto-triage, cycle checks, and stale SLAs."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.issue_board_engine import (
    COLUMN_TO_STATE,
    BoardWipLimitError,
    auto_triage_issue,
    compute_label_and_weight_rollups,
    compute_milestone_burndown,
    detect_blocker_cycles,
    find_stale_issues,
    move_issue_on_board,
    recompute_epic_rollup,
    triage_and_update_issue,
)
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.git_mappers import ensure_org_or_404, ensure_repo_or_404
from anvilgit_base.api.v1.mappers.gitlab_mappers import (
    generate_gitlab_entity_code,
    map_issue,
    next_issue_iid,
    parse_optional_iso_dt,
    project_gitlab_csv_rows,
    verify_optional_fk_row,
)
from anvilgit_base.api.v1.schemas.gitlab_parity import (
    ISSUE_STATE_TRANSITIONS,
    IssueBoardMoveRequest,
    IssueBulkStateRequest,
    IssueCreate,
    IssueTriageRequest,
    IssueUpdate,
    can_transition_issue_state,
    compute_issue_priority_weight,
)
from anvilgit_base.db.models import AgentTrail, User, Worktree
from anvilgit_base.db.models_gitlab import (
    GITLAB_STATUS_ENUMS,
    EpicRecord,
    IssueBoard,
    IssueItem,
    ProjectMilestone,
    compute_progress_percentage,
)
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/issues", tags=["issues"])

_ISSUE_CSV_COLUMNS: tuple[str, ...] = (
    "id", "repo_id", "issue_iid", "issue_code", "title", "issue_type", "state",
    "board_column", "priority", "severity", "weight", "priority_score",
    "labels_json", "assignee_id", "epic_id", "milestone_id", "triage_confidence",
    "time_estimate_sec", "time_spent_sec", "is_blocked", "due_date", "closed_at",
)

_STATE_DEFAULT_COLUMN: dict[str, str] = {
    "opened": "ready", "in_progress": "in_progress", "in_review": "in_review",
    "blocked": "blocked", "closed": "done",
}


def _fetch_issue_or_404(db: Session, issue_id: str) -> IssueItem:
    record = db.execute(select(IssueItem).where(IssueItem.id == issue_id)).scalars().first()
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Issue '{issue_id}' not found")
    return record


def _validate_issue_relations(
    db: Session,
    *,
    board_id: str | None = None,
    epic_id: str | None = None,
    milestone_id: str | None = None,
    linked_trail_id: str | None = None,
    worktree_id: str | None = None,
    author_id: str | None = None,
    assignee_id: str | None = None,
) -> dict[str, str | None]:
    return {
        "board_id": verify_optional_fk_row(db, IssueBoard, board_id, "IssueBoard"),
        "epic_id": verify_optional_fk_row(db, EpicRecord, epic_id, "Epic"),
        "milestone_id": verify_optional_fk_row(db, ProjectMilestone, milestone_id, "ProjectMilestone"),
        "linked_trail_id": verify_optional_fk_row(db, AgentTrail, linked_trail_id, "AgentTrail"),
        "worktree_id": verify_optional_fk_row(db, Worktree, worktree_id, "Worktree"),
        "author_id": verify_optional_fk_row(db, User, author_id, "User"),
        "assignee_id": verify_optional_fk_row(db, User, assignee_id, "User"),
    }


def _normalize_blocker_codes(raw_codes: list[str] | None, *, self_code: str = "") -> list[str]:
    if not raw_codes:
        return []
    result: list[str] = []
    seen: set[str] = set()
    own = self_code.strip().upper()
    for token in raw_codes[:64]:
        cleaned = str(token).strip().upper()
        if not cleaned or cleaned in seen:
            continue
        if own and cleaned == own:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Issue '{own}' cannot list itself as a blocker")
        seen.add(cleaned)
        result.append(cleaned)
    return result


def _recompute_linked_aggregates(db: Session, epic_ids: set[str | None], milestone_ids: set[str | None]) -> None:
    for eid in sorted(x for x in epic_ids if x):
        if db.execute(select(EpicRecord.id).where(EpicRecord.id == eid)).scalars().first() is not None:
            recompute_epic_rollup(db, eid)
    for mid in sorted(x for x in milestone_ids if x):
        if db.execute(select(ProjectMilestone.id).where(ProjectMilestone.id == mid)).scalars().first() is not None:
            compute_milestone_burndown(db, mid, persist_snapshot=True)


def _apply_issue_query_sorting(stmt: Any, sort_by: str) -> Any:
    key = (sort_by or "updated_desc").strip().lower()
    if key == "iid_asc":
        return stmt.order_by(asc(IssueItem.issue_iid))
    if key == "iid_desc":
        return stmt.order_by(desc(IssueItem.issue_iid))
    if key == "weight_desc":
        return stmt.order_by(desc(IssueItem.weight), desc(IssueItem.updated_at))
    if key == "due_date_asc":
        return stmt.order_by(asc(IssueItem.due_date), desc(IssueItem.updated_at))
    if key == "created_desc":
        return stmt.order_by(desc(IssueItem.created_at))
    return stmt.order_by(desc(IssueItem.updated_at), desc(IssueItem.issue_iid))


def _matches_post_filters(
    row: IssueItem, *, label: str | None, blocked_only: bool, overdue_only: bool, search: str | None, now: datetime
) -> bool:
    if label:
        needle = label.strip().lower()
        if needle not in {str(x).strip().lower() for x in (row.labels_json or [])}:
            return False
    if blocked_only and not (row.blocked_by_codes_json or row.state == "blocked"):
        return False
    if overdue_only:
        due = row.due_date.replace(tzinfo=timezone.utc) if (row.due_date and row.due_date.tzinfo is None) else row.due_date
        if not (due and due < now and row.state != "closed"):
            return False
    if search and search.strip().lower() not in f"{row.issue_code} {row.title} {row.description}".lower():
        return False
    return True


def _build_issue_statistics(rows: list[IssueItem]) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    rollups = compute_label_and_weight_rollups(rows)
    by_state = Counter(r.state for r in rows)
    by_severity = Counter(r.severity for r in rows)
    overdue_count = blocked_count = triaged_count = confidential_count = 0
    est_total = spent_total = overrun_total = priority_weight_sum = 0
    conf_sum = 0.0
    for item in rows:
        due = item.due_date.replace(tzinfo=timezone.utc) if (item.due_date and item.due_date.tzinfo is None) else item.due_date
        if due and due < now and item.state != "closed":
            overdue_count += 1
        if item.blocked_by_codes_json or item.state == "blocked":
            blocked_count += 1
        if item.triage_confidence > 0:
            triaged_count += 1
            conf_sum += float(item.triage_confidence)
        if item.confidential:
            confidential_count += 1
        est_total += max(0, int(item.time_estimate_sec or 0))
        spent_total += max(0, int(item.time_spent_sec or 0))
        if item.time_estimate_sec > 0 and item.time_spent_sec > item.time_estimate_sec:
            overrun_total += item.time_spent_sec - item.time_estimate_sec
        priority_weight_sum += compute_issue_priority_weight(item.priority, item.weight)
    closed_cnt = by_state.get("closed", 0)
    return {
        "total_issues": len(rows), "open_count": len(rows) - closed_cnt, "closed_count": closed_cnt,
        "completion_pct": compute_progress_percentage(closed_cnt, len(rows)),
        "overdue_count": overdue_count, "blocked_count": blocked_count, "confidential_count": confidential_count,
        "triaged_count": triaged_count, "avg_triage_confidence": round(conf_sum / triaged_count, 3) if triaged_count else 0.0,
        "total_priority_score": priority_weight_sum,
        "time_tracking": {"estimate_sec": est_total, "spent_sec": spent_total, "overrun_sec": overrun_total},
        "by_state": dict(by_state), "by_severity": dict(by_severity), "rollups": rollups,
    }


def _resolve_target_board_for_issue(db: Session, issue: IssueItem, requested_board_id: str | None) -> IssueBoard:
    if requested_board_id:
        explicit = db.execute(select(IssueBoard).where(IssueBoard.id == requested_board_id)).scalars().first()
        if explicit is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"IssueBoard '{requested_board_id}' not found")
        return explicit
    if issue.board_id:
        linked = db.execute(select(IssueBoard).where(IssueBoard.id == issue.board_id)).scalars().first()
        if linked is not None:
            return linked
    default_board = db.execute(
        select(IssueBoard).where(IssueBoard.repo_id == issue.repo_id).order_by(desc(IssueBoard.is_default), asc(IssueBoard.created_at))
    ).scalars().first()
    if default_board is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No IssueBoard configured for repository '{issue.repo_id}'")
    return default_board


def _inspect_open_blockers(db: Session, issue: IssueItem) -> dict[str, Any]:
    codes = list(issue.blocked_by_codes_json or [])
    if not codes:
        return {"codes": [], "open_blockers": [], "resolved_blockers": [], "missing_codes": []}
    matched = db.execute(select(IssueItem).where(IssueItem.repo_id == issue.repo_id, IssueItem.issue_code.in_(codes))).scalars().all()
    by_code = {row.issue_code: row for row in matched}
    open_blockers: list[dict[str, str]] = []
    resolved_blockers: list[str] = []
    missing_codes: list[str] = []
    for code in codes:
        dep = by_code.get(code)
        if dep is None:
            missing_codes.append(code)
        elif dep.state == "closed":
            resolved_blockers.append(code)
        else:
            open_blockers.append({"issue_code": dep.issue_code, "state": dep.state, "title": dep.title})
    return {"codes": codes, "open_blockers": open_blockers, "resolved_blockers": resolved_blockers, "missing_codes": missing_codes}


def _check_issue_state_gate(current: str, target: str, *, force: bool) -> None:
    if target not in GITLAB_STATUS_ENUMS["issue_state"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid issue state '{target}'; allowed={GITLAB_STATUS_ENUMS['issue_state']}")
    if not force and not can_transition_issue_state(current, target):
        allowed = sorted(ISSUE_STATE_TRANSITIONS.get(current, frozenset()))
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Issue transition '{current}' -> '{target}' blocked; allowed={allowed}")


def _issue_scoped_statement(
    *,
    org_id: str | None = None,
    repo_id: str | None = None,
    board_id: str | None = None,
    epic_id: str | None = None,
    milestone_id: str | None = None,
    state_filter: str | None = None,
    board_column: str | None = None,
    issue_type: str | None = None,
    priority: str | None = None,
    severity: str | None = None,
    assignee_id: str | None = None,
    author_id: str | None = None,
    confidential: bool | None = None,
) -> Any:
    stmt = select(IssueItem)
    eq_filters = (
        (IssueItem.org_id, org_id), (IssueItem.repo_id, repo_id), (IssueItem.board_id, board_id),
        (IssueItem.epic_id, epic_id), (IssueItem.milestone_id, milestone_id),
        (IssueItem.assignee_id, assignee_id), (IssueItem.author_id, author_id),
    )
    for col, val in eq_filters:
        if val:
            stmt = stmt.where(col == val)
    norm_filters = (
        (IssueItem.state, state_filter), (IssueItem.board_column, board_column),
        (IssueItem.issue_type, issue_type), (IssueItem.priority, priority), (IssueItem.severity, severity),
    )
    for col, val in norm_filters:
        if val:
            stmt = stmt.where(col == val.strip().lower())
    if confidential is not None:
        stmt = stmt.where(IssueItem.confidential.is_(confidential))
    return stmt


def _apply_triage_prediction(issue: IssueItem, prediction: Any) -> None:
    issue.issue_type = prediction.issue_type
    issue.priority = prediction.priority
    issue.severity = prediction.severity
    issue.labels_json = prediction.suggested_labels
    issue.weight = prediction.estimated_weight
    issue.triage_confidence = prediction.confidence
    issue.triage_rationale = prediction.rationale
    if issue.board_column == "backlog" and prediction.suggested_board_column != "backlog":
        issue.board_column = prediction.suggested_board_column


@router.get("")
def list_issues(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    board_id: str | None = Query(default=None),
    epic_id: str | None = Query(default=None),
    milestone_id: str | None = Query(default=None),
    state_filter: str | None = Query(default=None, alias="state"),
    board_column: str | None = Query(default=None),
    issue_type: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    assignee_id: str | None = Query(default=None),
    author_id: str | None = Query(default=None),
    label: str | None = Query(default=None),
    confidential: bool | None = Query(default=None),
    blocked_only: bool = Query(default=False),
    overdue_only: bool = Query(default=False),
    search: str | None = Query(default=None),
    sort_by: str = Query(default="updated_desc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List issues with relational, label, blocker, overdue, and text filtering."""
    stmt = _issue_scoped_statement(
        org_id=org_id, repo_id=repo_id, board_id=board_id, epic_id=epic_id,
        milestone_id=milestone_id, state_filter=state_filter, board_column=board_column,
        issue_type=issue_type, priority=priority, severity=severity,
        assignee_id=assignee_id, author_id=author_id, confidential=confidential,
    )
    stmt = _apply_issue_query_sorting(stmt, sort_by)
    if not (label or blocked_only or overdue_only or search):
        return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_issue)
    now = datetime.now(timezone.utc)
    filtered = [
        row for row in db.execute(stmt).scalars().all()
        if _matches_post_filters(row, label=label, blocked_only=blocked_only, overdue_only=overdue_only, search=search, now=now)
    ]
    sliced = filtered[offset : offset + limit]
    return {"items": [map_issue(r) for r in sliced], "total": len(filtered), "limit": limit, "offset": offset, "has_more": (offset + len(sliced)) < len(filtered)}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_issue(payload: IssueCreate = Body(default_factory=IssueCreate), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Create a new issue (minimal empty body allowed) with optional auto-triage and rollup sync."""
    repo = ensure_repo_or_404(db, payload.repo_id)
    org = ensure_org_or_404(db, payload.org_id) if payload.org_id else ensure_org_or_404(db, repo.org_id)
    fks = _validate_issue_relations(
        db, board_id=payload.board_id, epic_id=payload.epic_id, milestone_id=payload.milestone_id,
        linked_trail_id=payload.linked_trail_id, worktree_id=payload.worktree_id,
        author_id=payload.author_id, assignee_id=payload.assignee_id,
    )
    if payload.issue_code is not None and not payload.issue_code.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="issue_code cannot be blank")
    code = (payload.issue_code or generate_gitlab_entity_code("ISS")).strip().upper()
    if db.execute(select(IssueItem).where(IssueItem.repo_id == repo.id, IssueItem.issue_code == code)).scalars().first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Issue code '{code}' already exists in repository '{repo.id}'")
    iid = next_issue_iid(db, repo.id)
    due_dt = parse_optional_iso_dt(payload.due_date, field_name="due_date")
    blockers = _normalize_blocker_codes(payload.blocked_by_codes_json, self_code=code)
    issue_type, priority, severity, weight = payload.issue_type, payload.priority, payload.severity, payload.weight
    labels = list(payload.labels_json or [])
    board_col = (payload.board_column or "backlog").strip().lower()
    triage_conf, triage_note = 0.0, ""
    if payload.auto_triage:
        pred = auto_triage_issue(payload.title, payload.description, labels)
        explicit = payload.model_fields_set
        if "issue_type" not in explicit:
            issue_type = pred.issue_type
        if "priority" not in explicit:
            priority = pred.priority
        if "severity" not in explicit:
            severity = pred.severity
        if "weight" not in explicit:
            weight = pred.estimated_weight
        if "board_column" not in explicit:
            board_col = pred.suggested_board_column
        labels = sorted(set(labels) | set(pred.suggested_labels))
        triage_conf, triage_note = pred.confidence, pred.rationale
    now = datetime.now(timezone.utc)
    issue = IssueItem(
        org_id=org.id, repo_id=repo.id, board_id=fks["board_id"], epic_id=fks["epic_id"],
        milestone_id=fks["milestone_id"], linked_trail_id=fks["linked_trail_id"], worktree_id=fks["worktree_id"],
        issue_iid=iid, issue_code=code, title=payload.title.strip() or f"Issue #{iid}", description=payload.description,
        issue_type=issue_type, state=payload.state, board_column="done" if payload.state == "closed" else board_col,
        priority=priority, severity=severity, weight=weight, labels_json=labels, confidential=payload.confidential,
        author_id=fks["author_id"], assignee_id=fks["assignee_id"], triage_confidence=triage_conf,
        triage_rationale=triage_note, time_estimate_sec=payload.time_estimate_sec, time_spent_sec=payload.time_spent_sec,
        blocked_by_codes_json=blockers, due_date=due_dt, closed_at=now if payload.state == "closed" else None,
        metadata_json=dict(payload.metadata_json or {}),
    )
    db.add(issue)
    db.flush()
    _recompute_linked_aggregates(db, {issue.epic_id}, {issue.milestone_id})
    record_chain_audit_entry(
        db, org_id=org.id, action="issue.create", resource_type="issue", resource_id=issue.id,
        payload={"issue_code": issue.issue_code, "issue_iid": iid, "state": issue.state, "auto_triage": payload.auto_triage},
    )
    db.commit()
    db.refresh(issue)
    return map_issue(issue)


@router.get("/stats")
def get_issue_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    epic_id: str | None = Query(default=None),
    milestone_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute issue lifecycle, SLA, time tracking, triage coverage, and label weight statistics."""
    stmt = _issue_scoped_statement(org_id=org_id, repo_id=repo_id, epic_id=epic_id, milestone_id=milestone_id)
    return _build_issue_statistics(list(db.execute(stmt).scalars().all()))


@router.get("/export", response_model=None)
def export_issues(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    epic_id: str | None = Query(default=None),
    milestone_id: str | None = Query(default=None),
    state_filter: str | None = Query(default=None, alias="state"),
    priority: str | None = Query(default=None),
    label: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export filtered issues as JSON, JSONL, or formula-neutralized OWASP-safe CSV."""
    stmt = _issue_scoped_statement(
        org_id=org_id, repo_id=repo_id, epic_id=epic_id, milestone_id=milestone_id,
        state_filter=state_filter, priority=priority,
    ).order_by(asc(IssueItem.issue_iid))
    rows = list(db.execute(stmt).scalars().all())
    if label:
        needle = label.strip().lower()
        rows = [r for r in rows if needle in {str(x).strip().lower() for x in (r.labels_json or [])}]
    mode = fmt.strip().lower()
    if mode == "csv":
        projected = project_gitlab_csv_rows(rows, map_issue, _ISSUE_CSV_COLUMNS)
        fname = sanitize_export_filename("issues_export.csv")
        return Response(content=rows_to_csv_bytes(projected, fieldnames=_ISSUE_CSV_COLUMNS), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    if mode == "jsonl":
        fname = sanitize_export_filename("issues_export.jsonl", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes([map_issue(r) for r in rows]), media_type="application/x-ndjson; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    return {"format": "json", "count": len(rows), "items": [map_issue(r) for r in rows]}


@router.post("/bulk-state")
def bulk_transition_issues(payload: IssueBulkStateRequest = Body(default_factory=IssueBulkStateRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Transition multiple issues in one request with optional dry-run preview and force override."""
    target = payload.target_state
    unique_ids = list(dict.fromkeys(str(i).strip() for i in payload.issue_ids if str(i).strip()))
    updated: list[str] = []
    skipped: list[str] = []
    conflicts: list[dict[str, str]] = []
    not_found: list[str] = []
    affected_epics: set[str | None] = set()
    affected_milestones: set[str | None] = set()
    audit_org_id: str | None = None
    now = datetime.now(timezone.utc)
    for iid in unique_ids:
        issue = db.execute(select(IssueItem).where(IssueItem.id == iid)).scalars().first()
        if issue is None:
            not_found.append(iid)
            continue
        audit_org_id = audit_org_id or issue.org_id
        if issue.state == target:
            skipped.append(iid)
            continue
        if not payload.force and not can_transition_issue_state(issue.state, target):
            conflicts.append({"id": iid, "issue_code": issue.issue_code, "from": issue.state, "to": target})
            continue
        if not payload.dry_run:
            issue.state = target
            issue.board_column = _STATE_DEFAULT_COLUMN.get(target, issue.board_column)
            issue.closed_at = now if target == "closed" else None
            affected_epics.add(issue.epic_id)
            affected_milestones.add(issue.milestone_id)
        updated.append(iid)
    if not payload.dry_run and updated:
        db.flush()
        _recompute_linked_aggregates(db, affected_epics, affected_milestones)
        record_chain_audit_entry(
            db, org_id=audit_org_id, action="issue.bulk_state", resource_type="issue",
            resource_id=",".join(updated[:8]), payload={"target_state": target, "updated_count": len(updated), "force": payload.force},
        )
        db.commit()
    return {
        "dry_run": payload.dry_run, "target_state": target, "requested_count": len(unique_ids),
        "updated_ids": updated, "skipped_ids": skipped, "conflicts": conflicts, "not_found_ids": not_found,
    }


@router.get("/validate-blocker-cycles")
def validate_issue_blocker_cycles(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Detect circular blocked-by dependencies and dangling blocker references."""
    rows = list(db.execute(_issue_scoped_statement(org_id=org_id, repo_id=repo_id)).scalars().all())
    cycles = detect_blocker_cycles(rows)
    known_codes = {r.issue_code for r in rows}
    dangling = [
        {"issue_code": item.issue_code, "missing_blocker_code": dep}
        for item in rows
        for dep in (item.blocked_by_codes_json or [])
        if dep not in known_codes
    ]
    return {
        "evaluated_issues": len(rows), "is_acyclic": not cycles, "cycle_count": len(cycles),
        "cycles": cycles, "unresolved_references": dangling,
        "blocked_issue_count": sum(1 for r in rows if r.blocked_by_codes_json or r.state == "blocked"),
    }


@router.get("/stale")
def list_stale_issues(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    assignee_id: str | None = Query(default=None),
    stale_after_days: int = Query(default=14, ge=1, le=365),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Identify open issues exceeding the inactivity SLA threshold with aging buckets."""
    rows = list(db.execute(_issue_scoped_statement(org_id=org_id, repo_id=repo_id, priority=priority, assignee_id=assignee_id)).scalars().all())
    stale_rows = find_stale_issues(rows, stale_after_days=stale_after_days)
    buckets = {"under_30d": 0, "30_to_60d": 0, "over_60d": 0}
    for entry in stale_rows:
        age = int(entry["age_days"])
        buckets["under_30d" if age < 30 else ("30_to_60d" if age <= 60 else "over_60d")] += 1
    return {"stale_after_days": stale_after_days, "total_evaluated": len(rows), "stale_count": len(stale_rows), "aging_buckets": buckets, "items": stale_rows}


@router.get("/{issue_id}")
def get_issue_detail(issue_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Retrieve a single issue enriched with blocker resolution and parent entity metadata."""
    issue = _fetch_issue_or_404(db, issue_id)
    data = map_issue(issue)
    data["blockers"] = _inspect_open_blockers(db, issue)
    data["allowed_next_states"] = sorted(ISSUE_STATE_TRANSITIONS.get(issue.state, frozenset()))
    if issue.epic_id:
        epic = db.execute(select(EpicRecord).where(EpicRecord.id == issue.epic_id)).scalars().first()
        data["epic_code"], data["epic_title"] = (epic.epic_code, epic.title) if epic is not None else (None, None)
    if issue.milestone_id:
        ms = db.execute(select(ProjectMilestone).where(ProjectMilestone.id == issue.milestone_id)).scalars().first()
        data["milestone_code"], data["milestone_title"] = (ms.milestone_code, ms.title) if ms is not None else (None, None)
    if issue.board_id:
        board = db.execute(select(IssueBoard).where(IssueBoard.id == issue.board_id)).scalars().first()
        data["board_name"] = board.name if board is not None else None
    return data


@router.patch("/{issue_id}")
def update_issue(issue_id: str, payload: IssueUpdate = Body(default_factory=IssueUpdate), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Partially update an issue with FK checks, FSM enforcement, and parent rollup recomputation."""
    issue = _fetch_issue_or_404(db, issue_id)
    fields = payload.model_fields_set
    fk_checks = _validate_issue_relations(
        db,
        board_id=payload.board_id if "board_id" in fields else None,
        epic_id=payload.epic_id if "epic_id" in fields else None,
        milestone_id=payload.milestone_id if "milestone_id" in fields else None,
        linked_trail_id=payload.linked_trail_id if "linked_trail_id" in fields else None,
        worktree_id=payload.worktree_id if "worktree_id" in fields else None,
        assignee_id=payload.assignee_id if "assignee_id" in fields else None,
    )
    old_epics, old_milestones = {issue.epic_id}, {issue.milestone_id}
    if "state" in fields and payload.state is not None:
        _check_issue_state_gate(issue.state, payload.state, force=payload.force_transition)
        issue.state = payload.state
        issue.closed_at = datetime.now(timezone.utc) if payload.state == "closed" else None
        if "board_column" not in fields:
            issue.board_column = _STATE_DEFAULT_COLUMN.get(payload.state, issue.board_column)
    for fk_key in ("board_id", "epic_id", "milestone_id", "linked_trail_id", "worktree_id", "assignee_id"):
        if fk_key in fields:
            setattr(issue, fk_key, fk_checks[fk_key])
    if "title" in fields and payload.title is not None:
        if not payload.title.strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Issue title cannot be blank")
        issue.title = payload.title.strip()
    for attr in ("description", "issue_type", "priority", "severity", "weight", "confidential", "time_estimate_sec", "time_spent_sec"):
        if attr in fields and getattr(payload, attr) is not None:
            setattr(issue, attr, getattr(payload, attr))
    if "board_column" in fields and payload.board_column is not None:
        issue.board_column = payload.board_column.strip().lower()
    if "labels_json" in fields and payload.labels_json is not None:
        issue.labels_json = list(payload.labels_json)
    if "blocked_by_codes_json" in fields and payload.blocked_by_codes_json is not None:
        issue.blocked_by_codes_json = _normalize_blocker_codes(payload.blocked_by_codes_json, self_code=issue.issue_code)
    if "due_date" in fields:
        issue.due_date = parse_optional_iso_dt(payload.due_date, field_name="due_date")
    if "metadata_json" in fields and payload.metadata_json is not None:
        issue.metadata_json = dict(payload.metadata_json)
    db.flush()
    _recompute_linked_aggregates(db, old_epics | {issue.epic_id}, old_milestones | {issue.milestone_id})
    record_chain_audit_entry(
        db, org_id=issue.org_id, action="issue.update", resource_type="issue",
        resource_id=issue.id, payload={"changed_fields": sorted(fields), "state": issue.state},
    )
    db.commit()
    db.refresh(issue)
    return map_issue(issue)


@router.delete("/{issue_id}")
def delete_issue(issue_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete an issue and recompute rollups for its formerly linked epic and milestone."""
    issue = _fetch_issue_or_404(db, issue_id)
    meta = {"deleted": True, "id": issue.id, "issue_code": issue.issue_code, "issue_iid": issue.issue_iid}
    org_id, epic_ids, milestone_ids = issue.org_id, {issue.epic_id}, {issue.milestone_id}
    db.delete(issue)
    db.flush()
    _recompute_linked_aggregates(db, epic_ids, milestone_ids)
    record_chain_audit_entry(db, org_id=org_id, action="issue.delete", resource_type="issue", resource_id=meta["id"], payload={"issue_code": meta["issue_code"]})
    db.commit()
    return meta


@router.post("/{issue_id}/triage")
def triage_issue(issue_id: str, payload: IssueTriageRequest = Body(default_factory=IssueTriageRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Run deterministic multi-signal AI auto-triage against an issue with optional persistence."""
    issue = _fetch_issue_or_404(db, issue_id)
    if payload.title.strip() or payload.description.strip() or payload.existing_labels:
        prediction = auto_triage_issue(
            payload.title or issue.title, payload.description or issue.description,
            payload.existing_labels or list(issue.labels_json or []),
        )
        if payload.apply_changes:
            _apply_triage_prediction(issue, prediction)
            db.flush()
    else:
        prediction = triage_and_update_issue(db, issue.id, apply_changes=payload.apply_changes)
    if payload.apply_changes:
        record_chain_audit_entry(
            db, org_id=issue.org_id, action="issue.triage", resource_type="issue", resource_id=issue.id,
            payload={"priority": prediction.priority, "weight": prediction.estimated_weight, "confidence": prediction.confidence},
        )
        db.commit()
        db.refresh(issue)
    return {"issue_id": issue.id, "issue_code": issue.issue_code, "applied": payload.apply_changes, "prediction": prediction.to_dict(), "issue": map_issue(issue)}


@router.post("/{issue_id}/move-board")
def move_single_issue_on_board(
    issue_id: str, payload: IssueBoardMoveRequest = Body(default_factory=IssueBoardMoveRequest), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Move an issue between Kanban board columns enforcing column FSM rules and WIP caps."""
    issue = _fetch_issue_or_404(db, issue_id)
    board = _resolve_target_board_for_issue(db, issue, payload.board_id)
    try:
        updated, verdict = move_issue_on_board(
            db, board_id=board.id, issue_id=issue.id,
            target_column=payload.target_column, allow_wip_override=payload.allow_wip_override,
        )
    except BoardWipLimitError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    _recompute_linked_aggregates(db, {updated.epic_id}, {updated.milestone_id})
    record_chain_audit_entry(
        db, org_id=updated.org_id, action="issue.move_board", resource_type="issue", resource_id=updated.id,
        payload={"board_id": board.id, "target_column": verdict.column, "wip_overridden": verdict.overridden},
    )
    db.commit()
    db.refresh(updated)
    return {"board_id": board.id, "board_name": board.name, "wip_evaluation": verdict.to_dict(), "issue": map_issue(updated)}


@router.post("/{issue_id}/transition")
def transition_issue_state(issue_id: str, body: dict[str, Any] = Body(default_factory=dict), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Transition an issue across ISSUE_STATE_TRANSITIONS with optional column alignment."""
    issue = _fetch_issue_or_404(db, issue_id)
    target = str(body.get("target_state") or body.get("state") or "").strip().lower()
    force, reason = bool(body.get("force", False)), str(body.get("reason") or "").strip()
    if not target:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="target_state is required")
    previous = issue.state
    _check_issue_state_gate(previous, target, force=force)
    blocker_info = _inspect_open_blockers(db, issue)
    issue.state = target
    issue.board_column = str(body.get("board_column") or "").strip().lower() or _STATE_DEFAULT_COLUMN.get(target, issue.board_column)
    issue.closed_at = datetime.now(timezone.utc) if target == "closed" else None
    if reason:
        meta = dict(issue.metadata_json or {})
        meta["last_transition_reason"] = reason[:500]
        issue.metadata_json = meta
    db.flush()
    _recompute_linked_aggregates(db, {issue.epic_id}, {issue.milestone_id})
    record_chain_audit_entry(
        db, org_id=issue.org_id, action="issue.transition", resource_type="issue", resource_id=issue.id,
        payload={"from": previous, "to": target, "force": force, "reason": reason[:200]},
    )
    db.commit()
    db.refresh(issue)
    return {"previous_state": previous, "current_state": issue.state, "open_blockers_warning": blocker_info["open_blockers"] if target == "closed" else [], "issue": map_issue(issue)}


@router.post("/{issue_id}/close")
def close_issue(issue_id: str, body: dict[str, Any] = Body(default_factory=dict), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Close an issue, optionally logging final time spent and resolution note."""
    issue = _fetch_issue_or_404(db, issue_id)
    previous = issue.state
    _check_issue_state_gate(previous, "closed", force=bool(body.get("force", False)))
    blocker_info = _inspect_open_blockers(db, issue)
    delta_sec = max(0, int(body.get("time_spent_delta_sec") or 0))
    issue.time_spent_sec = max(0, issue.time_spent_sec + delta_sec)
    issue.state, issue.board_column, issue.closed_at = "closed", "done", datetime.now(timezone.utc)
    resolution = str(body.get("resolution") or body.get("reason") or "completed").strip()[:400]
    meta = dict(issue.metadata_json or {})
    meta["resolution"] = resolution
    issue.metadata_json = meta
    db.flush()
    _recompute_linked_aggregates(db, {issue.epic_id}, {issue.milestone_id})
    record_chain_audit_entry(
        db, org_id=issue.org_id, action="issue.close", resource_type="issue", resource_id=issue.id,
        payload={"from": previous, "resolution": resolution, "time_spent_delta_sec": delta_sec},
    )
    db.commit()
    db.refresh(issue)
    return {"previous_state": previous, "resolution": resolution, "open_blockers_warning": blocker_info["open_blockers"], "issue": map_issue(issue)}


@router.post("/{issue_id}/reopen")
def reopen_issue(issue_id: str, body: dict[str, Any] = Body(default_factory=dict), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Reopen a closed issue and place it back into an active Kanban column."""
    issue = _fetch_issue_or_404(db, issue_id)
    previous = issue.state
    _check_issue_state_gate(previous, "opened", force=bool(body.get("force", False)))
    target_col = str(body.get("target_column") or "ready").strip().lower()
    if target_col == "done":
        target_col = "ready"
    reason = str(body.get("reason") or "reopened").strip()[:400]
    issue.state = COLUMN_TO_STATE.get(target_col, "opened") if target_col in ("backlog", "ready") else "opened"
    issue.board_column, issue.closed_at = target_col, None
    meta = dict(issue.metadata_json or {})
    meta["reopen_reason"] = reason
    issue.metadata_json = meta
    db.flush()
    _recompute_linked_aggregates(db, {issue.epic_id}, {issue.milestone_id})
    record_chain_audit_entry(
        db, org_id=issue.org_id, action="issue.reopen", resource_type="issue", resource_id=issue.id,
        payload={"from": previous, "target_column": target_col, "reason": reason},
    )
    db.commit()
    db.refresh(issue)
    return {"previous_state": previous, "current_state": issue.state, "target_column": issue.board_column, "issue": map_issue(issue)}
