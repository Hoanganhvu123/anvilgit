"""API v1 router for ProjectMilestone lifecycle, burndown series, velocity, and issue tracking."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.issue_board_engine import (
    build_milestone_burndown,
    compute_label_and_weight_rollups,
    compute_milestone_burndown,
)
from anvilgit_base.api.utils.exports import (
    rows_to_csv_bytes,
    rows_to_jsonl_bytes,
    sanitize_export_filename,
)
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.git_mappers import ensure_org_or_404, ensure_repo_or_404
from anvilgit_base.api.v1.mappers.gitlab_mappers import (
    generate_gitlab_entity_code,
    map_issue,
    map_milestone,
    parse_optional_iso_dt,
    project_gitlab_csv_rows,
    verify_optional_fk_row,
)
from anvilgit_base.api.v1.schemas.gitlab_parity import (
    MILESTONE_STATE_TRANSITIONS,
    ProjectMilestoneCreate,
    ProjectMilestoneUpdate,
    can_transition_milestone_state,
)
from anvilgit_base.db.models import User
from anvilgit_base.db.models_gitlab import (
    GITLAB_STATUS_ENUMS,
    IssueBoard,
    IssueItem,
    ProjectMilestone,
    compute_progress_percentage,
)
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/project-milestones", tags=["project-milestones"])

_MILESTONE_CSV_COLUMNS: tuple[str, ...] = (
    "id",
    "org_id",
    "repo_id",
    "milestone_code",
    "title",
    "state",
    "start_date",
    "due_date",
    "days_remaining",
    "total_issues",
    "closed_issues",
    "total_weight",
    "completed_weight",
    "issue_progress_pct",
    "weight_progress_pct",
    "owner_id",
    "created_at",
)


def _locate_milestone_or_404(db: Session, milestone_id: str) -> ProjectMilestone:
    record = db.execute(select(ProjectMilestone).where(ProjectMilestone.id == milestone_id)).scalars().first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"ProjectMilestone '{milestone_id}' not found",
        )
    return record


def _check_milestone_dates(start_dt: datetime | None, due_dt: datetime | None) -> None:
    if start_dt and due_dt:
        start_aware = start_dt if start_dt.tzinfo else start_dt.replace(tzinfo=timezone.utc)
        due_aware = due_dt if due_dt.tzinfo else due_dt.replace(tzinfo=timezone.utc)
        if due_aware < start_aware:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Milestone due_date must be on or after start_date",
            )


def _classify_health_band(milestone: ProjectMilestone, burndown: dict[str, Any]) -> dict[str, Any]:
    remaining = int(burndown.get("remaining_weight") or 0)
    total = int(burndown.get("total_weight") or 0)
    days_left = int(burndown.get("days_remaining") or 0)
    if milestone.state == "closed":
        band = "closed"
    elif total > 0 and remaining == 0:
        band = "completed"
    elif not milestone.due_date:
        band = "unscheduled"
    elif burndown.get("at_risk"):
        band = "at_risk"
    elif days_left <= 3 and remaining > 0:
        band = "behind_pace"
    else:
        band = "on_track"
    return {
        "band": band,
        "at_risk": bool(burndown.get("at_risk")),
        "days_remaining": days_left,
        "velocity_weight_per_day": burndown.get("velocity_weight_per_day", 0.0),
        "projected_days_to_complete": burndown.get("projected_days_to_complete"),
    }


def _summarize_milestone_issues(issues: list[IssueItem]) -> dict[str, Any]:
    states = Counter(i.state for i in issues)
    priorities = Counter(i.priority for i in issues)
    columns = Counter(i.board_column for i in issues)
    open_weight = sum(max(0, int(i.weight or 0)) for i in issues if i.state != "closed")
    closed_weight = sum(max(0, int(i.weight or 0)) for i in issues if i.state == "closed")
    blocked_cnt = sum(1 for i in issues if i.state == "blocked" or i.blocked_by_codes_json)
    return {
        "issue_count": len(issues),
        "open_count": len(issues) - states.get("closed", 0),
        "closed_count": states.get("closed", 0),
        "blocked_count": blocked_cnt,
        "open_weight": open_weight,
        "closed_weight": closed_weight,
        "by_state": dict(states),
        "by_priority": dict(priorities),
        "by_column": dict(columns),
    }


def _compute_milestone_portfolio(db: Session, milestones: list[ProjectMilestone]) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=14)
    state_hist = Counter(m.state for m in milestones)
    overdue = 0
    due_soon = 0
    total_issues = 0
    closed_issues = 0
    total_weight = 0
    completed_weight = 0
    day_samples: list[float] = []
    for ms in milestones:
        due = ms.due_date.replace(tzinfo=timezone.utc) if (ms.due_date and ms.due_date.tzinfo is None) else ms.due_date
        if due and ms.state != "closed":
            delta_days = (due - now).total_seconds() / 86400.0
            day_samples.append(delta_days)
            if due < now:
                overdue += 1
            elif due <= horizon:
                due_soon += 1
        total_issues += max(0, int(ms.total_issues or 0))
        closed_issues += max(0, int(ms.closed_issues or 0))
        total_weight += max(0, int(ms.total_weight or 0))
        completed_weight += max(0, int(ms.completed_weight or 0))
    ms_ids = [m.id for m in milestones]
    linked_boards = (
        len(list(db.execute(select(IssueBoard.id).where(IssueBoard.milestone_id.in_(ms_ids))).scalars().all()))
        if ms_ids
        else 0
    )
    return {
        "total_milestones": len(milestones),
        "overdue_count": overdue,
        "due_within_14d_count": due_soon,
        "linked_boards_count": linked_boards,
        "total_issues": total_issues,
        "closed_issues": closed_issues,
        "issue_completion_pct": compute_progress_percentage(closed_issues, total_issues),
        "total_weight": total_weight,
        "completed_weight": completed_weight,
        "weight_completion_pct": compute_progress_percentage(completed_weight, total_weight),
        "avg_days_remaining": round(sum(day_samples) / len(day_samples), 1) if day_samples else None,
        "by_state": dict(state_hist),
    }


def _check_milestone_state_fsm(current: str, target: str, *, force: bool) -> None:
    if target not in GITLAB_STATUS_ENUMS["milestone_state"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid milestone state '{target}'; allowed={GITLAB_STATUS_ENUMS['milestone_state']}",
        )
    if not force and not can_transition_milestone_state(current, target):
        allowed = sorted(MILESTONE_STATE_TRANSITIONS.get(current, frozenset()))
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Milestone transition '{current}' -> '{target}' blocked; allowed={allowed}",
        )


def _apply_milestone_ordering(stmt: Any, sort_by: str) -> Any:
    key = (sort_by or "due_date_asc").strip().lower()
    if key == "updated_desc":
        return stmt.order_by(desc(ProjectMilestone.updated_at))
    if key == "title_asc":
        return stmt.order_by(asc(ProjectMilestone.title))
    if key == "progress_desc":
        return stmt.order_by(desc(ProjectMilestone.completed_weight), desc(ProjectMilestone.closed_issues))
    return stmt.order_by(asc(ProjectMilestone.due_date), desc(ProjectMilestone.updated_at))


@router.get("")
def list_project_milestones(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    state_filter: str | None = Query(default=None, alias="state"),
    owner_id: str | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    search: str | None = Query(default=None),
    sort_by: str = Query(default="due_date_asc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List repository milestones with schedule, state, owner, overdue, and text filters."""
    stmt = select(ProjectMilestone)
    if org_id:
        stmt = stmt.where(ProjectMilestone.org_id == org_id)
    if repo_id:
        stmt = stmt.where(ProjectMilestone.repo_id == repo_id)
    if state_filter:
        stmt = stmt.where(ProjectMilestone.state == state_filter.strip().lower())
    if owner_id:
        stmt = stmt.where(ProjectMilestone.owner_id == owner_id)
    stmt = _apply_milestone_ordering(stmt, sort_by)
    if not (overdue_only or search):
        return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_milestone)
    now = datetime.now(timezone.utc)
    term = search.strip().lower() if search else None
    matched: list[ProjectMilestone] = []
    for ms in db.execute(stmt).scalars().all():
        if overdue_only:
            due = ms.due_date.replace(tzinfo=timezone.utc) if (ms.due_date and ms.due_date.tzinfo is None) else ms.due_date
            if not (due and due < now and ms.state != "closed"):
                continue
        if term and term not in f"{ms.milestone_code} {ms.title} {ms.description}".lower():
            continue
        matched.append(ms)
    window = matched[offset : offset + limit]
    return {
        "items": [map_milestone(r) for r in window],
        "total": len(matched),
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(window)) < len(matched),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_project_milestone(
    payload: ProjectMilestoneCreate = Body(default_factory=ProjectMilestoneCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a project milestone (empty body supported) with schedule validation and snapshot init."""
    repo = ensure_repo_or_404(db, payload.repo_id)
    org = ensure_org_or_404(db, payload.org_id) if payload.org_id else ensure_org_or_404(db, repo.org_id)
    owner_id = verify_optional_fk_row(db, User, payload.owner_id, "User")
    if payload.milestone_code is not None and not payload.milestone_code.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="milestone_code cannot be blank")
    ms_code = (payload.milestone_code or generate_gitlab_entity_code("MLS")).strip().upper()
    dup = (
        db.execute(
            select(ProjectMilestone).where(
                ProjectMilestone.repo_id == repo.id,
                ProjectMilestone.milestone_code == ms_code,
            )
        )
        .scalars()
        .first()
    )
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Milestone code '{ms_code}' already exists in repository '{repo.id}'",
        )
    start_dt = parse_optional_iso_dt(payload.start_date, field_name="start_date")
    due_dt = parse_optional_iso_dt(payload.due_date, field_name="due_date")
    _check_milestone_dates(start_dt, due_dt)
    milestone = ProjectMilestone(
        org_id=org.id,
        repo_id=repo.id,
        milestone_code=ms_code,
        title=payload.title.strip() or "Untitled Milestone",
        description=payload.description,
        state=payload.state,
        start_date=start_dt,
        due_date=due_dt,
        owner_id=owner_id,
    )
    db.add(milestone)
    db.flush()
    if start_dt and due_dt:
        compute_milestone_burndown(db, milestone.id, persist_snapshot=True)
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="milestone.create",
        resource_type="project_milestone",
        resource_id=milestone.id,
        payload={"milestone_code": milestone.milestone_code, "state": milestone.state},
    )
    db.commit()
    db.refresh(milestone)
    return map_milestone(milestone)


@router.get("/stats")
def get_project_milestone_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute portfolio completion, overdue count, 14-day horizon deadlines, and board linkage."""
    stmt = select(ProjectMilestone)
    if org_id:
        stmt = stmt.where(ProjectMilestone.org_id == org_id)
    if repo_id:
        stmt = stmt.where(ProjectMilestone.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return _compute_milestone_portfolio(db, rows)


@router.get("/export", response_model=None)
def export_project_milestones(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    state_filter: str | None = Query(default=None, alias="state"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export project milestones as JSON, JSONL, or OWASP-safe CSV."""
    stmt = select(ProjectMilestone).order_by(asc(ProjectMilestone.milestone_code))
    if org_id:
        stmt = stmt.where(ProjectMilestone.org_id == org_id)
    if repo_id:
        stmt = stmt.where(ProjectMilestone.repo_id == repo_id)
    if state_filter:
        stmt = stmt.where(ProjectMilestone.state == state_filter.strip().lower())
    rows = list(db.execute(stmt).scalars().all())
    selected_fmt = fmt.strip().lower()
    if selected_fmt == "csv":
        projected = project_gitlab_csv_rows(rows, map_milestone, _MILESTONE_CSV_COLUMNS)
        csv_data = rows_to_csv_bytes(projected, fieldnames=_MILESTONE_CSV_COLUMNS)
        fname = sanitize_export_filename("project_milestones.csv")
        return Response(
            content=csv_data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    if selected_fmt == "jsonl":
        records = [map_milestone(r) for r in rows]
        fname = sanitize_export_filename("project_milestones.jsonl", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(records),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"format": "json", "count": len(rows), "items": [map_milestone(r) for r in rows]}


@router.get("/{milestone_id}")
def get_project_milestone_detail(milestone_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch milestone details enriched with live issue breakdown, linked boards, and health band."""
    ms = _locate_milestone_or_404(db, milestone_id)
    issues = list(db.execute(select(IssueItem).where(IssueItem.milestone_id == ms.id)).scalars().all())
    boards = list(db.execute(select(IssueBoard).where(IssueBoard.milestone_id == ms.id)).scalars().all())
    burndown = build_milestone_burndown(ms, issues)
    data = map_milestone(ms)
    data["allowed_next_states"] = sorted(MILESTONE_STATE_TRANSITIONS.get(ms.state, frozenset()))
    data["health"] = _classify_health_band(ms, burndown)
    data["issue_summary"] = _summarize_milestone_issues(issues)
    data["linked_boards"] = [{"id": b.id, "board_code": b.board_code, "name": b.name} for b in boards]
    return data


@router.patch("/{milestone_id}")
def update_project_milestone(
    milestone_id: str,
    payload: ProjectMilestoneUpdate = Body(default_factory=ProjectMilestoneUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update milestone metadata, schedule dates, owner, or state with burndown refresh."""
    ms = _locate_milestone_or_404(db, milestone_id)
    fields = payload.model_fields_set
    if "state" in fields and payload.state is not None:
        _check_milestone_state_fsm(ms.state, payload.state, force=payload.force_transition)
        ms.state = payload.state
    if "title" in fields and payload.title is not None:
        if not payload.title.strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Milestone title cannot be blank")
        ms.title = payload.title.strip()
    if "description" in fields and payload.description is not None:
        ms.description = payload.description
    if "owner_id" in fields:
        ms.owner_id = verify_optional_fk_row(db, User, payload.owner_id, "User")
    schedule_changed = False
    if "start_date" in fields:
        ms.start_date = parse_optional_iso_dt(payload.start_date, field_name="start_date")
        schedule_changed = True
    if "due_date" in fields:
        ms.due_date = parse_optional_iso_dt(payload.due_date, field_name="due_date")
        schedule_changed = True
    _check_milestone_dates(ms.start_date, ms.due_date)
    db.flush()
    if schedule_changed:
        compute_milestone_burndown(db, ms.id, persist_snapshot=True)
    record_chain_audit_entry(
        db,
        org_id=ms.org_id,
        action="milestone.update",
        resource_type="project_milestone",
        resource_id=ms.id,
        payload={"changed_fields": sorted(fields), "schedule_changed": schedule_changed},
    )
    db.commit()
    db.refresh(ms)
    return map_milestone(ms)


@router.delete("/{milestone_id}")
def delete_project_milestone(milestone_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a milestone after detaching all referencing issues and boards."""
    ms = _locate_milestone_or_404(db, milestone_id)
    issues = list(db.execute(select(IssueItem).where(IssueItem.milestone_id == ms.id)).scalars().all())
    for item in issues:
        item.milestone_id = None
    boards = list(db.execute(select(IssueBoard).where(IssueBoard.milestone_id == ms.id)).scalars().all())
    for brd in boards:
        brd.milestone_id = None
    receipt = {
        "deleted": True,
        "id": ms.id,
        "milestone_code": ms.milestone_code,
        "detached_issues": len(issues),
        "detached_boards": len(boards),
    }
    org_id = ms.org_id
    db.delete(ms)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="milestone.delete",
        resource_type="project_milestone",
        resource_id=receipt["id"],
        payload={"milestone_code": receipt["milestone_code"], "detached_issues": len(issues)},
    )
    db.commit()
    return receipt


@router.get("/{milestone_id}/burndown")
def get_milestone_burndown(
    milestone_id: str,
    persist: bool = Query(default=True),
    as_of: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute ideal vs actual daily burndown series, scope creep, velocity, and risk band."""
    ms = _locate_milestone_or_404(db, milestone_id)
    if as_of:
        ref_dt = parse_optional_iso_dt(as_of, field_name="as_of")
        issues = list(db.execute(select(IssueItem).where(IssueItem.milestone_id == ms.id)).scalars().all())
        report = build_milestone_burndown(ms, issues, as_of=ref_dt)
        persisted = False
    else:
        report = compute_milestone_burndown(db, ms.id, persist_snapshot=persist)
        persisted = persist
        if persist:
            db.commit()
            db.refresh(ms)
    report["persisted"] = persisted
    report["health"] = _classify_health_band(ms, report)
    return report


@router.get("/{milestone_id}/issues")
def list_milestone_issues(
    milestone_id: str,
    state_filter: str | None = Query(default=None, alias="state"),
    board_column: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    assignee_id: str | None = Query(default=None),
    label: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List milestone-scoped issues alongside summary rollups and label distribution."""
    ms = _locate_milestone_or_404(db, milestone_id)
    stmt = select(IssueItem).where(IssueItem.milestone_id == ms.id).order_by(asc(IssueItem.issue_iid))
    if state_filter:
        stmt = stmt.where(IssueItem.state == state_filter.strip().lower())
    if board_column:
        stmt = stmt.where(IssueItem.board_column == board_column.strip().lower())
    if priority:
        stmt = stmt.where(IssueItem.priority == priority.strip().lower())
    if assignee_id:
        stmt = stmt.where(IssueItem.assignee_id == assignee_id)
    all_rows = list(db.execute(stmt).scalars().all())
    if label:
        wanted = label.strip().lower()
        all_rows = [r for r in all_rows if wanted in {str(x).strip().lower() for x in (r.labels_json or [])}]
    slice_rows = all_rows[offset : offset + limit]
    return {
        "milestone_id": ms.id,
        "milestone_code": ms.milestone_code,
        "items": [map_issue(r) for r in slice_rows],
        "total": len(all_rows),
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(slice_rows)) < len(all_rows),
        "summary": _summarize_milestone_issues(all_rows),
        "rollups": compute_label_and_weight_rollups(all_rows),
    }


@router.post("/{milestone_id}/transition")
def transition_milestone_state(
    milestone_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Transition a milestone across MILESTONE_STATE_TRANSITIONS and optionally snapshot burndown."""
    ms = _locate_milestone_or_404(db, milestone_id)
    target = str(body.get("target_state") or body.get("state") or "").strip().lower()
    force = bool(body.get("force", False))
    snapshot_burndown = bool(body.get("snapshot_burndown", True))
    reason = str(body.get("reason") or "").strip()
    if not target:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="target_state is required")
    previous = ms.state
    _check_milestone_state_fsm(previous, target, force=force)
    ms.state = target
    db.flush()
    report = compute_milestone_burndown(db, ms.id, persist_snapshot=snapshot_burndown)
    open_left = max(0, int(report["total_issues"]) - int(report["closed_issues"]))
    record_chain_audit_entry(
        db,
        org_id=ms.org_id,
        action="milestone.transition",
        resource_type="project_milestone",
        resource_id=ms.id,
        payload={"from": previous, "to": target, "force": force, "reason": reason[:200], "open_issues_remaining": open_left},
    )
    db.commit()
    db.refresh(ms)
    return {
        "previous_state": previous,
        "current_state": ms.state,
        "open_issues_warning": open_left if target == "closed" else 0,
        "health": _classify_health_band(ms, report),
        "milestone": map_milestone(ms),
    }
