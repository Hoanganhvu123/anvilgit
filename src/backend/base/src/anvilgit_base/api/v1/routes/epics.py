"""API v1 router for hierarchical EpicRecord management, cycle-safe trees, rollups, and FSM transitions."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.issue_board_engine import (
    compute_epic_tree_rollup,
    compute_label_and_weight_rollups,
    recompute_epic_rollup,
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
    map_epic,
    map_issue,
    parse_optional_iso_dt,
    project_gitlab_csv_rows,
    verify_optional_fk_row,
)
from anvilgit_base.api.v1.schemas.gitlab_parity import (
    EPIC_STATUS_TRANSITIONS,
    EpicCreate,
    EpicUpdate,
    can_transition_epic_status,
)
from anvilgit_base.db.models import User
from anvilgit_base.db.models_gitlab import (
    GITLAB_STATUS_ENUMS,
    EpicRecord,
    IssueItem,
    compute_progress_percentage,
)
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/epics", tags=["epics"])

_EPIC_CSV_HEADERS: tuple[str, ...] = (
    "id",
    "org_id",
    "repo_id",
    "parent_epic_id",
    "epic_code",
    "title",
    "status",
    "color_hex",
    "labels_json",
    "weight_total",
    "completed_weight",
    "remaining_weight",
    "issue_count",
    "closed_issue_count",
    "progress_pct",
    "overdue",
    "confidential",
    "start_date",
    "due_date",
)

_MAX_EPIC_HIERARCHY_DEPTH = 12


def _require_epic_row(db: Session, epic_id: str) -> EpicRecord:
    row = db.execute(select(EpicRecord).where(EpicRecord.id == epic_id)).scalars().first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Epic '{epic_id}' not found",
        )
    return row


def _resolve_org_repo_scope(
    db: Session,
    *,
    org_id: str | None,
    repo_id: str | None,
) -> tuple[str, str | None]:
    if repo_id:
        repo = ensure_repo_or_404(db, repo_id)
        org = ensure_org_or_404(db, org_id) if org_id else ensure_org_or_404(db, repo.org_id)
        return org.id, repo.id
    org = ensure_org_or_404(db, org_id)
    return org.id, None


def _ensure_no_epic_cycle(
    db: Session,
    *,
    epic_id: str,
    candidate_parent_id: str | None,
) -> None:
    if not candidate_parent_id:
        return
    if candidate_parent_id == epic_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An epic cannot be assigned as its own parent",
        )
    cursor_id: str | None = candidate_parent_id
    visited: set[str] = {epic_id}
    depth = 0
    while cursor_id is not None:
        if cursor_id in visited:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Circular epic hierarchy detected involving '{cursor_id}'",
            )
        if depth >= _MAX_EPIC_HIERARCHY_DEPTH:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Epic hierarchy depth cannot exceed {_MAX_EPIC_HIERARCHY_DEPTH} levels",
            )
        visited.add(cursor_id)
        parent = db.execute(select(EpicRecord).where(EpicRecord.id == cursor_id)).scalars().first()
        if parent is None:
            break
        cursor_id = parent.parent_epic_id
        depth += 1


def _assert_epic_dates(start_dt: datetime | None, due_dt: datetime | None) -> None:
    if start_dt and due_dt:
        s_utc = start_dt if start_dt.tzinfo else start_dt.replace(tzinfo=timezone.utc)
        d_utc = due_dt if due_dt.tzinfo else due_dt.replace(tzinfo=timezone.utc)
        if d_utc < s_utc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Epic due_date cannot precede start_date",
            )


def _refresh_ancestor_rollups(db: Session, starting_parent_id: str | None) -> list[str]:
    refreshed: list[str] = []
    seen: set[str] = set()
    cursor = starting_parent_id
    while cursor and cursor not in seen and len(seen) < _MAX_EPIC_HIERARCHY_DEPTH:
        seen.add(cursor)
        parent = db.execute(select(EpicRecord).where(EpicRecord.id == cursor)).scalars().first()
        if parent is None:
            break
        recompute_epic_rollup(db, parent.id)
        refreshed.append(parent.epic_code)
        cursor = parent.parent_epic_id
    return refreshed


def _collect_descendant_epic_ids(root_id: str, org_epics: list[EpicRecord]) -> tuple[list[str], bool]:
    children: dict[str, list[str]] = defaultdict(list)
    for ep in org_epics:
        if ep.parent_epic_id:
            children[ep.parent_epic_id].append(ep.id)
    visited: set[str] = set()
    ordered: list[str] = []
    has_cycle = False
    stack = [root_id]
    while stack:
        current = stack.pop()
        if current in visited:
            has_cycle = True
            continue
        visited.add(current)
        ordered.append(current)
        for kid in children.get(current, ()):
            if kid in visited:
                has_cycle = True
            else:
                stack.append(kid)
    return ordered, has_cycle


def _render_epic_tree_node(
    epic_id: str,
    epic_by_id: dict[str, EpicRecord],
    children_map: dict[str, list[str]],
    issues_by_epic: dict[str, list[IssueItem]],
    *,
    seen: set[str],
    depth: int,
    max_depth: int,
) -> dict[str, Any]:
    epic = epic_by_id[epic_id]
    direct_issues = issues_by_epic.get(epic_id, [])
    direct_closed = sum(1 for i in direct_issues if i.state == "closed" or i.board_column == "done")
    direct_weight = sum(max(0, int(i.weight or 0)) for i in direct_issues)
    node: dict[str, Any] = {
        "id": epic.id,
        "epic_code": epic.epic_code,
        "title": epic.title,
        "status": epic.status,
        "color_hex": epic.color_hex,
        "depth": depth,
        "direct_issue_count": len(direct_issues),
        "direct_closed_count": direct_closed,
        "direct_weight": direct_weight,
        "rolled_up_issues": epic.issue_count,
        "rolled_up_weight": epic.weight_total,
        "progress_pct": round(float(epic.progress_pct), 2),
        "cycle_detected": False,
        "children": [],
    }
    if depth >= max_depth:
        return node
    next_seen = seen | {epic_id}
    for kid_id in sorted(children_map.get(epic_id, ()), key=lambda cid: epic_by_id[cid].epic_code):
        if kid_id in next_seen:
            node["cycle_detected"] = True
            node["children"].append(
                {
                    "id": kid_id,
                    "epic_code": epic_by_id[kid_id].epic_code,
                    "title": epic_by_id[kid_id].title,
                    "cycle_detected": True,
                    "children": [],
                }
            )
            continue
        node["children"].append(
            _render_epic_tree_node(
                kid_id,
                epic_by_id,
                children_map,
                issues_by_epic,
                seen=next_seen,
                depth=depth + 1,
                max_depth=max_depth,
            )
        )
    return node


def _build_portfolio_metrics(rows: list[EpicRecord]) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    by_status = Counter(r.status for r in rows)
    by_label: Counter[str] = Counter()
    overdue_count = 0
    confidential_count = 0
    root_count = 0
    total_weight = 0
    done_weight = 0
    total_issues = 0
    for ep in rows:
        due = ep.due_date.replace(tzinfo=timezone.utc) if (ep.due_date and ep.due_date.tzinfo is None) else ep.due_date
        if due and due < now and ep.status != "closed":
            overdue_count += 1
        if ep.confidential:
            confidential_count += 1
        if not ep.parent_epic_id:
            root_count += 1
        total_weight += max(0, int(ep.weight_total or 0))
        done_weight += max(0, int(ep.completed_weight or 0))
        total_issues += max(0, int(ep.issue_count or 0))
        for tag in ep.labels_json or []:
            token = str(tag).strip().lower()
            if token:
                by_label[token] += 1
    return {
        "total_epics": len(rows),
        "root_epics": root_count,
        "child_epics": len(rows) - root_count,
        "overdue_epics": overdue_count,
        "confidential_epics": confidential_count,
        "total_weight": total_weight,
        "completed_weight": done_weight,
        "remaining_weight": max(0, total_weight - done_weight),
        "portfolio_progress_pct": compute_progress_percentage(done_weight, total_weight),
        "avg_issues_per_epic": round(total_issues / len(rows), 2) if rows else 0.0,
        "by_status": dict(by_status),
        "by_label": dict(by_label.most_common(25)),
    }


def _assert_epic_transition(current: str, target: str, *, force: bool) -> None:
    if target not in GITLAB_STATUS_ENUMS["epic_status"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown epic status '{target}'; allowed={GITLAB_STATUS_ENUMS['epic_status']}",
        )
    if not force and not can_transition_epic_status(current, target):
        allowed = sorted(EPIC_STATUS_TRANSITIONS.get(current, frozenset()))
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Illegal epic transition '{current}' -> '{target}'; allowed={allowed}",
        )


def _sort_epic_query(stmt: Any, sort_by: str) -> Any:
    mode = (sort_by or "updated_desc").strip().lower()
    if mode == "due_date_asc":
        return stmt.order_by(asc(EpicRecord.due_date), desc(EpicRecord.updated_at))
    if mode == "progress_desc":
        return stmt.order_by(desc(EpicRecord.progress_pct), desc(EpicRecord.weight_total))
    if mode == "weight_desc":
        return stmt.order_by(desc(EpicRecord.weight_total), desc(EpicRecord.updated_at))
    return stmt.order_by(desc(EpicRecord.updated_at), asc(EpicRecord.epic_code))


@router.get("")
def list_epics(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    parent_epic_id: str | None = Query(default=None),
    root_only: bool = Query(default=False),
    status_filter: str | None = Query(default=None, alias="status"),
    label: str | None = Query(default=None),
    confidential: bool | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    search: str | None = Query(default=None),
    sort_by: str = Query(default="updated_desc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List epics with hierarchy, status, label, overdue, and keyword filtering."""
    stmt = select(EpicRecord)
    if org_id:
        stmt = stmt.where(EpicRecord.org_id == org_id)
    if repo_id:
        stmt = stmt.where(EpicRecord.repo_id == repo_id)
    if parent_epic_id:
        stmt = stmt.where(EpicRecord.parent_epic_id == parent_epic_id)
    if root_only:
        stmt = stmt.where(EpicRecord.parent_epic_id.is_(None))
    if status_filter:
        stmt = stmt.where(EpicRecord.status == status_filter.strip().lower())
    if confidential is not None:
        stmt = stmt.where(EpicRecord.confidential.is_(confidential))
    stmt = _sort_epic_query(stmt, sort_by)
    if not (label or overdue_only or search):
        return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_epic)
    now = datetime.now(timezone.utc)
    needle_label = label.strip().lower() if label else None
    needle_q = search.strip().lower() if search else None
    rows = list(db.execute(stmt).scalars().all())
    kept: list[EpicRecord] = []
    for ep in rows:
        if needle_label and needle_label not in {str(x).strip().lower() for x in (ep.labels_json or [])}:
            continue
        if overdue_only:
            due = ep.due_date.replace(tzinfo=timezone.utc) if (ep.due_date and ep.due_date.tzinfo is None) else ep.due_date
            if not (due and due < now and ep.status != "closed"):
                continue
        if needle_q and needle_q not in f"{ep.epic_code} {ep.title} {ep.description}".lower():
            continue
        kept.append(ep)
    page_slice = kept[offset : offset + limit]
    return {
        "items": [map_epic(r) for r in page_slice],
        "total": len(kept),
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(page_slice)) < len(kept),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_epic(
    payload: EpicCreate = Body(default_factory=EpicCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a strategic epic (empty body allowed) with hierarchy and date validation."""
    org_id, repo_id = _resolve_org_repo_scope(db, org_id=payload.org_id, repo_id=payload.repo_id)
    parent_id = verify_optional_fk_row(db, EpicRecord, payload.parent_epic_id, "Parent Epic")
    author_id = verify_optional_fk_row(db, User, payload.author_id, "User")
    if payload.epic_code is not None and not payload.epic_code.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="epic_code cannot be blank")
    epic_code = (payload.epic_code or generate_gitlab_entity_code("EPC")).strip().upper()
    collision = (
        db.execute(
            select(EpicRecord).where(EpicRecord.org_id == org_id, EpicRecord.epic_code == epic_code)
        )
        .scalars()
        .first()
    )
    if collision is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Epic code '{epic_code}' already exists in organization '{org_id}'",
        )
    start_dt = parse_optional_iso_dt(payload.start_date, field_name="start_date")
    due_dt = parse_optional_iso_dt(payload.due_date, field_name="due_date")
    _assert_epic_dates(start_dt, due_dt)
    epic = EpicRecord(
        org_id=org_id,
        repo_id=repo_id,
        parent_epic_id=parent_id,
        epic_code=epic_code,
        title=payload.title.strip() or "Untitled Epic",
        description=payload.description,
        status=payload.status,
        color_hex=payload.color_hex,
        labels_json=list(payload.labels_json or []),
        confidential=payload.confidential,
        author_id=author_id,
        start_date=start_dt,
        due_date=due_dt,
        metadata_json=dict(payload.metadata_json or {}),
    )
    db.add(epic)
    db.flush()
    _refresh_ancestor_rollups(db, parent_id)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="epic.create",
        resource_type="epic",
        resource_id=epic.id,
        payload={"epic_code": epic.epic_code, "parent_epic_id": parent_id, "status": epic.status},
    )
    db.commit()
    db.refresh(epic)
    return map_epic(epic)


@router.get("/stats")
def get_epic_portfolio_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute portfolio rollup health, overdue epics, confidentiality counts, and label distribution."""
    stmt = select(EpicRecord)
    if org_id:
        stmt = stmt.where(EpicRecord.org_id == org_id)
    if repo_id:
        stmt = stmt.where(EpicRecord.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return _build_portfolio_metrics(rows)


@router.get("/export", response_model=None)
def export_epics(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export portfolio epics as JSON, JSONL, or OWASP-safe CSV."""
    stmt = select(EpicRecord).order_by(asc(EpicRecord.epic_code))
    if org_id:
        stmt = stmt.where(EpicRecord.org_id == org_id)
    if repo_id:
        stmt = stmt.where(EpicRecord.repo_id == repo_id)
    if status_filter:
        stmt = stmt.where(EpicRecord.status == status_filter.strip().lower())
    rows = list(db.execute(stmt).scalars().all())
    fmt_key = fmt.strip().lower()
    if fmt_key == "csv":
        projected = project_gitlab_csv_rows(rows, map_epic, _EPIC_CSV_HEADERS)
        raw_csv = rows_to_csv_bytes(projected, fieldnames=_EPIC_CSV_HEADERS)
        dl_name = sanitize_export_filename("epics_portfolio.csv")
        return Response(
            content=raw_csv,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{dl_name}"'},
        )
    if fmt_key == "jsonl":
        items = [map_epic(r) for r in rows]
        dl_name = sanitize_export_filename("epics_portfolio.jsonl", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(items),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{dl_name}"'},
        )
    return {"format": "json", "count": len(rows), "items": [map_epic(r) for r in rows]}


@router.get("/{epic_id}")
def get_epic_detail(epic_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a single epic enriched with child epic summaries and direct issue counts."""
    epic = _require_epic_row(db, epic_id)
    children = list(
        db.execute(
            select(EpicRecord)
            .where(EpicRecord.parent_epic_id == epic.id)
            .order_by(asc(EpicRecord.epic_code))
        )
        .scalars()
        .all()
    )
    direct_issues = list(
        db.execute(select(IssueItem).where(IssueItem.epic_id == epic.id)).scalars().all()
    )
    detail = map_epic(epic)
    detail["allowed_next_statuses"] = sorted(EPIC_STATUS_TRANSITIONS.get(epic.status, frozenset()))
    detail["child_epics"] = [
        {"id": c.id, "epic_code": c.epic_code, "title": c.title, "status": c.status, "progress_pct": round(float(c.progress_pct), 2)}
        for c in children
    ]
    detail["direct_issue_breakdown"] = dict(Counter(i.state for i in direct_issues))
    return detail


@router.patch("/{epic_id}")
def update_epic(
    epic_id: str,
    payload: EpicUpdate = Body(default_factory=EpicUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update epic fields with cycle-safe reparenting, date checks, and ancestor rollup sync."""
    epic = _require_epic_row(db, epic_id)
    fields = payload.model_fields_set
    old_parent = epic.parent_epic_id
    if "parent_epic_id" in fields:
        new_parent = verify_optional_fk_row(db, EpicRecord, payload.parent_epic_id, "Parent Epic")
        _ensure_no_epic_cycle(db, epic_id=epic.id, candidate_parent_id=new_parent)
        epic.parent_epic_id = new_parent
    if "status" in fields and payload.status is not None:
        _assert_epic_transition(epic.status, payload.status, force=payload.force_transition)
        epic.status = payload.status
    if "title" in fields and payload.title is not None:
        if not payload.title.strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Epic title cannot be blank")
        epic.title = payload.title.strip()
    if "description" in fields and payload.description is not None:
        epic.description = payload.description
    if "color_hex" in fields and payload.color_hex is not None:
        epic.color_hex = payload.color_hex
    if "labels_json" in fields and payload.labels_json is not None:
        epic.labels_json = list(payload.labels_json)
    if "confidential" in fields and payload.confidential is not None:
        epic.confidential = payload.confidential
    if "start_date" in fields:
        epic.start_date = parse_optional_iso_dt(payload.start_date, field_name="start_date")
    if "due_date" in fields:
        epic.due_date = parse_optional_iso_dt(payload.due_date, field_name="due_date")
    _assert_epic_dates(epic.start_date, epic.due_date)
    if "metadata_json" in fields and payload.metadata_json is not None:
        epic.metadata_json = dict(payload.metadata_json)
    db.flush()
    recompute_epic_rollup(db, epic.id)
    refreshed_ancestors = _refresh_ancestor_rollups(db, old_parent)
    if epic.parent_epic_id != old_parent:
        refreshed_ancestors.extend(_refresh_ancestor_rollups(db, epic.parent_epic_id))
    record_chain_audit_entry(
        db,
        org_id=epic.org_id,
        action="epic.update",
        resource_type="epic",
        resource_id=epic.id,
        payload={"changed_fields": sorted(fields), "refreshed_ancestors": refreshed_ancestors},
    )
    db.commit()
    db.refresh(epic)
    return map_epic(epic)


@router.delete("/{epic_id}")
def delete_epic(epic_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete an epic after safely unlinking child epics and attached issues."""
    epic = _require_epic_row(db, epic_id)
    children = list(db.execute(select(EpicRecord).where(EpicRecord.parent_epic_id == epic.id)).scalars().all())
    for child in children:
        child.parent_epic_id = epic.parent_epic_id
    issues = list(db.execute(select(IssueItem).where(IssueItem.epic_id == epic.id)).scalars().all())
    for issue in issues:
        issue.epic_id = None
    info = {
        "deleted": True,
        "id": epic.id,
        "epic_code": epic.epic_code,
        "reparented_children": len(children),
        "detached_issues": len(issues),
    }
    org_id = epic.org_id
    parent_id = epic.parent_epic_id
    db.delete(epic)
    db.flush()
    _refresh_ancestor_rollups(db, parent_id)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="epic.delete",
        resource_type="epic",
        resource_id=info["id"],
        payload={"epic_code": info["epic_code"], "detached_issues": len(issues)},
    )
    db.commit()
    return info


@router.get("/{epic_id}/rollup")
def get_epic_rollup(
    epic_id: str,
    persist: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute cycle-safe hierarchical epic rollup metrics and optionally persist counters."""
    epic = _require_epic_row(db, epic_id)
    org_epics = list(db.execute(select(EpicRecord).where(EpicRecord.org_id == epic.org_id)).scalars().all())
    org_issues = list(db.execute(select(IssueItem).where(IssueItem.org_id == epic.org_id)).scalars().all())
    if persist:
        summary = recompute_epic_rollup(db, epic.id)
        db.commit()
        db.refresh(epic)
    else:
        summary = compute_epic_tree_rollup(epic.id, org_epics, org_issues)
    desc_ids, _ = _collect_descendant_epic_ids(epic.id, org_epics)
    scoped_issues = [i for i in org_issues if i.epic_id in set(desc_ids)]
    return {
        "persisted": persist,
        "rollup": summary.to_dict(),
        "issue_breakdown": compute_label_and_weight_rollups(scoped_issues),
        "epic": map_epic(epic),
    }


@router.get("/{epic_id}/issues")
def list_epic_issues(
    epic_id: str,
    include_descendants: bool = Query(default=False),
    state_filter: str | None = Query(default=None, alias="state"),
    priority: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List issues attached directly to an epic or across its entire sub-epic subtree."""
    epic = _require_epic_row(db, epic_id)
    if include_descendants:
        org_epics = list(db.execute(select(EpicRecord).where(EpicRecord.org_id == epic.org_id)).scalars().all())
        scope_ids, _ = _collect_descendant_epic_ids(epic.id, org_epics)
    else:
        scope_ids = [epic.id]
    stmt = select(IssueItem).where(IssueItem.epic_id.in_(scope_ids)).order_by(asc(IssueItem.issue_iid))
    if state_filter:
        stmt = stmt.where(IssueItem.state == state_filter.strip().lower())
    if priority:
        stmt = stmt.where(IssueItem.priority == priority.strip().lower())
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    result = page.to_dict(map_issue)
    result["epic_id"] = epic.id
    result["include_descendants"] = include_descendants
    result["scoped_epic_count"] = len(scope_ids)
    return result


@router.get("/{epic_id}/tree")
def get_epic_hierarchy_tree(
    epic_id: str,
    max_depth: int = Query(default=6, ge=1, le=12),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return nested cycle-safe sub-epic hierarchy annotated with direct and rolled-up weights."""
    epic = _require_epic_row(db, epic_id)
    org_epics = list(db.execute(select(EpicRecord).where(EpicRecord.org_id == epic.org_id)).scalars().all())
    org_issues = list(db.execute(select(IssueItem).where(IssueItem.org_id == epic.org_id)).scalars().all())
    epic_by_id = {e.id: e for e in org_epics}
    children_map: dict[str, list[str]] = defaultdict(list)
    for item in org_epics:
        if item.parent_epic_id and item.parent_epic_id in epic_by_id:
            children_map[item.parent_epic_id].append(item.id)
    issues_by_epic: dict[str, list[IssueItem]] = defaultdict(list)
    for issue in org_issues:
        if issue.epic_id:
            issues_by_epic[issue.epic_id].append(issue)
    tree = _render_epic_tree_node(
        epic.id,
        epic_by_id,
        children_map,
        issues_by_epic,
        seen=set(),
        depth=0,
        max_depth=max_depth,
    )
    desc_ids, has_cycle = _collect_descendant_epic_ids(epic.id, org_epics)
    return {
        "root_epic_id": epic.id,
        "root_epic_code": epic.epic_code,
        "max_depth": max_depth,
        "total_nodes": len(desc_ids),
        "has_cycle": has_cycle,
        "tree": tree,
    }


@router.post("/{epic_id}/transition")
def transition_epic_status(
    epic_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Transition epic lifecycle status across EPIC_STATUS_TRANSITIONS with open-issue awareness."""
    epic = _require_epic_row(db, epic_id)
    target = str(body.get("target_status") or body.get("status") or "").strip().lower()
    force = bool(body.get("force", False))
    reason = str(body.get("reason") or "").strip()
    if not target:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="target_status is required")
    previous = epic.status
    _assert_epic_transition(previous, target, force=force)
    summary = recompute_epic_rollup(db, epic.id)
    open_remaining = max(0, summary.total_issue_count - summary.closed_issue_count)
    epic.status = target
    if reason:
        meta = dict(epic.metadata_json or {})
        meta["last_transition_reason"] = reason[:500]
        epic.metadata_json = meta
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=epic.org_id,
        action="epic.transition",
        resource_type="epic",
        resource_id=epic.id,
        payload={"from": previous, "to": target, "force": force, "open_remaining": open_remaining},
    )
    db.commit()
    db.refresh(epic)
    return {
        "previous_status": previous,
        "current_status": epic.status,
        "open_issues_warning": open_remaining if target == "closed" else 0,
        "rollup": summary.to_dict(),
        "epic": map_epic(epic),
    }
