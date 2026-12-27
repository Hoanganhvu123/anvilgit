"""API v1 router for IssueBoard configuration, Kanban lane rendering, WIP checks, and label rollups."""

from __future__ import annotations

from collections import Counter
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.issue_board_engine import (
    DEFAULT_BOARD_COLUMNS,
    BoardWipLimitError,
    check_wip_limit,
    compute_label_and_weight_rollups,
    compute_milestone_burndown,
    move_issue_on_board,
    recompute_epic_rollup,
    validate_board_move,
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
    build_board_kanban_columns,
    generate_gitlab_entity_code,
    map_issue,
    map_issue_board,
    project_gitlab_csv_rows,
    verify_optional_fk_row,
)
from anvilgit_base.api.v1.schemas.gitlab_parity import (
    IssueBoardCreate,
    IssueBoardMoveRequest,
    IssueBoardUpdate,
    compute_issue_priority_weight,
)
from anvilgit_base.db.models import User
from anvilgit_base.db.models_gitlab import (
    EpicRecord,
    IssueBoard,
    IssueItem,
    ProjectMilestone,
    compute_progress_percentage,
)
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/issue-boards", tags=["issue-boards"])

_BOARD_CSV_FIELDS: tuple[str, ...] = (
    "id",
    "org_id",
    "repo_id",
    "milestone_id",
    "board_code",
    "name",
    "columns_json",
    "column_count",
    "wip_limits_json",
    "total_wip_cap",
    "labels_filter_json",
    "assignee_filter",
    "sort_order",
    "is_default",
    "created_at",
    "updated_at",
)


def _lookup_board(db: Session, board_id: str) -> IssueBoard:
    board = db.execute(select(IssueBoard).where(IssueBoard.id == board_id)).scalars().first()
    if board is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"IssueBoard '{board_id}' not found",
        )
    return board


def _demote_other_default_boards(db: Session, repo_id: str, keep_id: str) -> int:
    siblings = list(
        db.execute(
            select(IssueBoard).where(
                IssueBoard.repo_id == repo_id,
                IssueBoard.is_default.is_(True),
                IssueBoard.id != keep_id,
            )
        )
        .scalars()
        .all()
    )
    for row in siblings:
        row.is_default = False
    return len(siblings)


def _order_board_cards(cards: list[IssueItem], sort_order: str) -> list[IssueItem]:
    mode = (sort_order or "priority_desc").strip().lower()
    if mode == "weight_desc":
        return sorted(cards, key=lambda c: (-int(c.weight or 0), c.issue_iid))
    if mode == "iid_asc":
        return sorted(cards, key=lambda c: c.issue_iid)
    if mode == "updated_desc":
        return sorted(cards, key=lambda c: (c.updated_at.timestamp() if c.updated_at else 0.0), reverse=True)
    if mode == "due_date_asc":
        return sorted(cards, key=lambda c: (c.due_date is None, c.due_date.timestamp() if c.due_date else 0.0, c.issue_iid))
    return sorted(cards, key=lambda c: (-compute_issue_priority_weight(c.priority, c.weight), c.issue_iid))


def _load_board_scope_issues(
    db: Session,
    board: IssueBoard,
    *,
    include_repo_scoped: bool = False,
    state_filter: str | None = None,
    priority_filter: str | None = None,
    label_filter: str | None = None,
    assignee_id: str | None = None,
) -> list[IssueItem]:
    stmt = select(IssueItem).where(IssueItem.repo_id == board.repo_id)
    if not include_repo_scoped:
        stmt = stmt.where(IssueItem.board_id == board.id)
    if state_filter:
        stmt = stmt.where(IssueItem.state == state_filter.strip().lower())
    if priority_filter:
        stmt = stmt.where(IssueItem.priority == priority_filter.strip().lower())
    if assignee_id:
        stmt = stmt.where(IssueItem.assignee_id == assignee_id)
    candidates = list(db.execute(stmt).scalars().all())
    board_labels = {str(lbl).strip().lower() for lbl in (board.labels_filter_json or []) if str(lbl).strip()}
    selected: list[IssueItem] = []
    for item in candidates:
        item_labels = {str(lbl).strip().lower() for lbl in (item.labels_json or [])}
        if include_repo_scoped and item.board_id != board.id:
            if board.milestone_id and item.milestone_id != board.milestone_id:
                continue
            if board.assignee_filter and item.assignee_id != board.assignee_filter:
                continue
            if board_labels and not (board_labels & item_labels):
                continue
        if label_filter and label_filter.strip().lower() not in item_labels:
            continue
        selected.append(item)
    return _order_board_cards(selected, board.sort_order)


def _evaluate_board_health(board: IssueBoard, cards: list[IssueItem]) -> dict[str, Any]:
    columns = list(board.columns_json or DEFAULT_BOARD_COLUMNS)
    wip_map = {str(k).strip().lower(): int(v) for k, v in (board.wip_limits_json or {}).items()}
    counts = Counter(c.board_column for c in cards)
    unmapped = sum(1 for c in cards if c.board_column not in columns)
    pressure: list[dict[str, Any]] = []
    bottleneck_col: str | None = None
    highest_util = -1.0
    overflow_lanes = 0
    for col in columns:
        cnt = counts.get(col, 0)
        cap = wip_map.get(col, 0)
        util = compute_progress_percentage(cnt, cap) if cap > 0 else 0.0
        over = bool(cap > 0 and cnt > cap)
        if over:
            overflow_lanes += 1
        if cap > 0 and util > highest_util:
            highest_util = util
            bottleneck_col = col
        pressure.append({"column": col, "count": cnt, "wip_limit": cap or None, "utilization_pct": util, "over_limit": over})
    if bottleneck_col is None and cards:
        bottleneck_col = max(columns, key=lambda name: counts.get(name, 0))
    unassigned = sum(1 for c in cards if not c.assignee_id)
    blocked = sum(1 for c in cards if c.state == "blocked" or c.blocked_by_codes_json)
    return {
        "card_count": len(cards),
        "unmapped_card_count": unmapped,
        "overflow_lane_count": overflow_lanes,
        "bottleneck_column": bottleneck_col,
        "unassigned_count": unassigned,
        "blocked_count": blocked,
        "lane_pressure": pressure,
    }


def _sanitize_wip_limits(raw: dict[str, int] | None) -> dict[str, int]:
    if not raw:
        return {}
    cleaned: dict[str, int] = {}
    for col, limit in raw.items():
        key = str(col).strip().lower().replace("-", "_").replace(" ", "_")
        val = int(limit)
        if val < 0 or val > 500:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"WIP limit for column '{key}' must be between 0 and 500",
            )
        cleaned[key] = val
    return cleaned


def _refresh_card_parents(db: Session, card: IssueItem) -> None:
    if card.epic_id and db.execute(select(EpicRecord.id).where(EpicRecord.id == card.epic_id)).scalars().first() is not None:
        recompute_epic_rollup(db, card.epic_id)
    if card.milestone_id and db.execute(select(ProjectMilestone.id).where(ProjectMilestone.id == card.milestone_id)).scalars().first() is not None:
        compute_milestone_burndown(db, card.milestone_id, persist_snapshot=True)


def _format_label_shares(rollup: dict[str, Any]) -> list[dict[str, Any]]:
    total_w = max(0, int(rollup.get("total_weight") or 0))
    total_c = max(0, int(rollup.get("total_issues") or 0))
    entries: list[dict[str, Any]] = []
    for label_name, stats in rollup.get("by_label", {}).items():
        cnt = int(stats.get("count") or 0)
        wt = int(stats.get("weight") or 0)
        entries.append(
            {
                "label": label_name,
                "count": cnt,
                "weight": wt,
                "count_share_pct": compute_progress_percentage(cnt, total_c),
                "weight_share_pct": compute_progress_percentage(wt, total_w),
            }
        )
    return sorted(entries, key=lambda item: (-item["weight"], -item["count"], item["label"]))


def _summarize_board_fleet(db: Session, boards: list[IssueBoard]) -> dict[str, Any]:
    if not boards:
        return {
            "total_boards": 0,
            "default_boards": 0,
            "milestone_scoped_boards": 0,
            "total_wip_cap": 0,
            "avg_columns_per_board": 0.0,
            "sort_order_breakdown": {},
            "board_card_counts": {},
        }
    board_ids = [b.id for b in boards]
    cards = list(db.execute(select(IssueItem).where(IssueItem.board_id.in_(board_ids))).scalars().all())
    card_counts = Counter(c.board_id for c in cards)
    sort_hist = Counter(b.sort_order for b in boards)
    wip_total = sum(sum(int(v) for v in (b.wip_limits_json or {}).values()) for b in boards)
    col_total = sum(len(b.columns_json or []) for b in boards)
    return {
        "total_boards": len(boards),
        "default_boards": sum(1 for b in boards if b.is_default),
        "milestone_scoped_boards": sum(1 for b in boards if b.milestone_id),
        "total_wip_cap": wip_total,
        "avg_columns_per_board": round(col_total / len(boards), 2),
        "sort_order_breakdown": dict(sort_hist),
        "board_card_counts": {b.board_code: card_counts.get(b.id, 0) for b in boards},
    }


@router.get("")
def list_issue_boards(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    milestone_id: str | None = Query(default=None),
    is_default: bool | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List Kanban issue boards filtered by organization, repository, milestone, or default flag."""
    stmt = select(IssueBoard).order_by(desc(IssueBoard.is_default), asc(IssueBoard.name), desc(IssueBoard.updated_at))
    if org_id:
        stmt = stmt.where(IssueBoard.org_id == org_id)
    if repo_id:
        stmt = stmt.where(IssueBoard.repo_id == repo_id)
    if milestone_id:
        stmt = stmt.where(IssueBoard.milestone_id == milestone_id)
    if is_default is not None:
        stmt = stmt.where(IssueBoard.is_default.is_(is_default))
    if not search:
        return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_issue_board)
    needle = search.strip().lower()
    matched = [
        b
        for b in db.execute(stmt).scalars().all()
        if needle in f"{b.board_code} {b.name} {b.description}".lower()
    ]
    chunk = matched[offset : offset + limit]
    return {
        "items": [map_issue_board(b) for b in chunk],
        "total": len(matched),
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(chunk)) < len(matched),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_issue_board(
    payload: IssueBoardCreate = Body(default_factory=IssueBoardCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a Kanban issue board with validated columns, WIP caps, and optional milestone scope."""
    repo = ensure_repo_or_404(db, payload.repo_id)
    org = ensure_org_or_404(db, payload.org_id) if payload.org_id else ensure_org_or_404(db, repo.org_id)
    ms_id = verify_optional_fk_row(db, ProjectMilestone, payload.milestone_id, "ProjectMilestone")
    creator_id = verify_optional_fk_row(db, User, payload.created_by, "User")
    if payload.board_code is not None and not payload.board_code.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="board_code cannot be blank")
    board_code = (payload.board_code or generate_gitlab_entity_code("BRD")).strip().upper()
    existing = (
        db.execute(
            select(IssueBoard).where(IssueBoard.repo_id == repo.id, IssueBoard.board_code == board_code)
        )
        .scalars()
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Board code '{board_code}' already exists in repository '{repo.id}'",
        )
    columns = list(payload.columns_json or DEFAULT_BOARD_COLUMNS)
    wip_limits = _sanitize_wip_limits(payload.wip_limits_json)
    board = IssueBoard(
        org_id=org.id,
        repo_id=repo.id,
        milestone_id=ms_id,
        board_code=board_code,
        name=payload.name.strip() or "Engineering Kanban",
        description=payload.description,
        columns_json=columns,
        wip_limits_json=wip_limits,
        labels_filter_json=list(payload.labels_filter_json or []),
        assignee_filter=payload.assignee_filter,
        sort_order=(payload.sort_order or "priority_desc").strip().lower(),
        is_default=payload.is_default,
        created_by=creator_id,
    )
    db.add(board)
    db.flush()
    demoted = _demote_other_default_boards(db, repo.id, board.id) if board.is_default else 0
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="issue_board.create",
        resource_type="issue_board",
        resource_id=board.id,
        payload={"board_code": board.board_code, "columns": columns, "demoted_defaults": demoted},
    )
    db.commit()
    db.refresh(board)
    return map_issue_board(board)


@router.get("/stats")
def get_issue_board_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize Kanban board topology, WIP caps, default coverage, and attached card counts."""
    filters = []
    if org_id:
        filters.append(IssueBoard.org_id == org_id)
    if repo_id:
        filters.append(IssueBoard.repo_id == repo_id)
    stmt = select(IssueBoard).order_by(desc(IssueBoard.is_default), asc(IssueBoard.board_code))
    if filters:
        stmt = stmt.where(*filters)
    boards = list(db.execute(stmt).scalars().all())
    summary = _summarize_board_fleet(db, boards)
    summary["wip_capped_boards"] = sum(1 for b in boards if b.wip_limits_json)
    summary["scope"] = {"org_id": org_id, "repo_id": repo_id}
    return summary


@router.get("/export", response_model=None)
def export_issue_boards(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export issue board configurations as JSON, JSONL, or formula-safe CSV."""
    stmt = select(IssueBoard).order_by(asc(IssueBoard.board_code))
    if org_id:
        stmt = stmt.where(IssueBoard.org_id == org_id)
    if repo_id:
        stmt = stmt.where(IssueBoard.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    out_fmt = fmt.strip().lower()
    if out_fmt == "csv":
        projected = project_gitlab_csv_rows(rows, map_issue_board, _BOARD_CSV_FIELDS)
        payload = rows_to_csv_bytes(projected, fieldnames=_BOARD_CSV_FIELDS)
        filename = sanitize_export_filename("issue_boards.csv")
        return Response(
            content=payload,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    if out_fmt == "jsonl":
        serialized = [map_issue_board(r) for r in rows]
        filename = sanitize_export_filename("issue_boards.jsonl", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(serialized),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    return {"format": "json", "count": len(rows), "items": [map_issue_board(r) for r in rows]}


@router.get("/{board_id}")
def get_issue_board_detail(board_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return board metadata enriched with live column pressure and bottleneck telemetry."""
    board = _lookup_board(db, board_id)
    cards = _load_board_scope_issues(db, board)
    payload = map_issue_board(board)
    payload["health"] = _evaluate_board_health(board, cards)
    return payload


@router.patch("/{board_id}")
def update_issue_board(
    board_id: str,
    payload: IssueBoardUpdate = Body(default_factory=IssueBoardUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update board lanes, WIP limits, filters, sorting policy, or default designation."""
    board = _lookup_board(db, board_id)
    fields = payload.model_fields_set
    if "milestone_id" in fields:
        board.milestone_id = verify_optional_fk_row(db, ProjectMilestone, payload.milestone_id, "ProjectMilestone")
    if "name" in fields and payload.name is not None:
        if not payload.name.strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Board name cannot be blank")
        board.name = payload.name.strip()
    if "description" in fields and payload.description is not None:
        board.description = payload.description
    if "columns_json" in fields and payload.columns_json is not None:
        board.columns_json = list(payload.columns_json)
    if "wip_limits_json" in fields and payload.wip_limits_json is not None:
        board.wip_limits_json = _sanitize_wip_limits(payload.wip_limits_json)
    if "labels_filter_json" in fields and payload.labels_filter_json is not None:
        board.labels_filter_json = list(payload.labels_filter_json)
    if "assignee_filter" in fields:
        board.assignee_filter = payload.assignee_filter
    if "sort_order" in fields and payload.sort_order is not None:
        board.sort_order = payload.sort_order.strip().lower()
    demoted = 0
    if "is_default" in fields and payload.is_default is not None:
        board.is_default = payload.is_default
        if board.is_default:
            demoted = _demote_other_default_boards(db, board.repo_id, board.id)
    db.flush()
    cards = _load_board_scope_issues(db, board)
    health = _evaluate_board_health(board, cards)
    record_chain_audit_entry(
        db,
        org_id=board.org_id,
        action="issue_board.update",
        resource_type="issue_board",
        resource_id=board.id,
        payload={"changed_fields": sorted(fields), "demoted_defaults": demoted},
    )
    db.commit()
    db.refresh(board)
    result = map_issue_board(board)
    result["unmapped_issue_warning"] = health["unmapped_card_count"]
    return result


@router.delete("/{board_id}")
def delete_issue_board(board_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete an issue board after safely detaching any directly assigned issue cards."""
    board = _lookup_board(db, board_id)
    attached = list(db.execute(select(IssueItem).where(IssueItem.board_id == board.id)).scalars().all())
    for card in attached:
        card.board_id = None
    summary = {
        "deleted": True,
        "id": board.id,
        "board_code": board.board_code,
        "detached_issues": len(attached),
    }
    org_id = board.org_id
    db.delete(board)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="issue_board.delete",
        resource_type="issue_board",
        resource_id=summary["id"],
        payload={"board_code": summary["board_code"], "detached_issues": len(attached)},
    )
    db.commit()
    return summary


@router.get("/{board_id}/kanban")
def get_board_kanban_view(
    board_id: str,
    include_repo_scoped: bool = Query(default=True),
    state_filter: str | None = Query(default=None, alias="state"),
    priority: str | None = Query(default=None),
    label: str | None = Query(default=None),
    assignee_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Render full Kanban lane buckets, WIP overflow alerts, and bottleneck metrics for a board."""
    board = _lookup_board(db, board_id)
    cards = _load_board_scope_issues(
        db,
        board,
        include_repo_scoped=include_repo_scoped,
        state_filter=state_filter,
        priority_filter=priority,
        label_filter=label,
        assignee_id=assignee_id,
    )
    kanban = build_board_kanban_columns(board, cards)
    kanban["health"] = _evaluate_board_health(board, cards)
    kanban["total_cards"] = len(cards)
    return kanban


@router.post("/{board_id}/move")
def move_card_on_board(
    board_id: str,
    payload: IssueBoardMoveRequest = Body(default_factory=IssueBoardMoveRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Move an issue onto a target column of this board with FSM and WIP enforcement."""
    board = _lookup_board(db, board_id)
    if not payload.issue_id or not payload.issue_id.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="issue_id is required")
    issue = db.execute(select(IssueItem).where(IssueItem.id == payload.issue_id.strip())).scalars().first()
    if issue is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Issue '{payload.issue_id}' not found",
        )
    try:
        moved, verdict = move_issue_on_board(
            db,
            board_id=board.id,
            issue_id=issue.id,
            target_column=payload.target_column,
            allow_wip_override=payload.allow_wip_override,
        )
    except BoardWipLimitError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    _refresh_card_parents(db, moved)
    record_chain_audit_entry(
        db,
        org_id=board.org_id,
        action="issue_board.move_card",
        resource_type="issue_board",
        resource_id=board.id,
        payload={"issue_id": moved.id, "target_column": verdict.column, "overridden": verdict.overridden},
    )
    db.commit()
    db.refresh(moved)
    return {
        "board_id": board.id,
        "board_code": board.board_code,
        "wip_evaluation": verdict.to_dict(),
        "issue": map_issue(moved),
    }


@router.post("/{board_id}/wip-check")
def check_board_wip_capacity(
    board_id: str,
    payload: IssueBoardMoveRequest = Body(default_factory=IssueBoardMoveRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Perform non-mutating WIP capacity and optional FSM move legality check for a column."""
    board = _lookup_board(db, board_id)
    target_col = payload.target_column.strip().lower()
    existing_cards = list(
        db.execute(
            select(IssueItem).where(
                IssueItem.board_id == board.id,
                IssueItem.board_column == target_col,
            )
        )
        .scalars()
        .all()
    )
    move_legal = True
    move_error: str | None = None
    filtered_count = len(existing_cards)
    if payload.issue_id and payload.issue_id.strip():
        candidate = db.execute(select(IssueItem).where(IssueItem.id == payload.issue_id.strip())).scalars().first()
        if candidate is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Issue '{payload.issue_id}' not found",
            )
        filtered_count = sum(1 for c in existing_cards if c.id != candidate.id)
        try:
            validate_board_move(candidate.board_column, target_col, board.columns_json)
        except BoardWipLimitError as exc:
            move_legal = False
            move_error = str(exc)
    elif target_col not in [c.strip().lower() for c in (board.columns_json or DEFAULT_BOARD_COLUMNS)]:
        move_legal = False
        move_error = f"Column '{target_col}' is not configured on board '{board.board_code}'"
    verdict = check_wip_limit(
        board,
        target_col,
        filtered_count,
        allow_override=payload.allow_wip_override,
    )
    return {
        "board_id": board.id,
        "board_code": board.board_code,
        "target_column": target_col,
        "column_cards_count": filtered_count,
        "move_legal": move_legal,
        "move_error": move_error,
        "wip_evaluation": verdict.to_dict(),
        "can_proceed": bool(move_legal and verdict.allowed),
    }


@router.get("/{board_id}/labels-rollup")
def get_board_labels_rollup(
    board_id: str,
    include_repo_scoped: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aggregate issue counts, weights, percentage shares, and assignee load across a board."""
    board = _lookup_board(db, board_id)
    cards = _load_board_scope_issues(db, board, include_repo_scoped=include_repo_scoped)
    rollup = compute_label_and_weight_rollups(cards)
    ranked_labels = _format_label_shares(rollup)
    return {
        "board_id": board.id,
        "board_code": board.board_code,
        "name": board.name,
        "total_issues": rollup["total_issues"],
        "total_weight": rollup["total_weight"],
        "ranked_labels": ranked_labels,
        "by_column": rollup["by_column"],
        "by_priority": rollup["by_priority"],
        "by_type": rollup["by_type"],
        "by_assignee": rollup["by_assignee"],
    }
