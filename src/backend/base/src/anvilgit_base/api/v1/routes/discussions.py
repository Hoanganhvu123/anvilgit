"""API v1 router for GitHub Discussions threads, Q&A accepted answers, upvotes, hotness ranking, and moderation."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.pr_community_engine import (
    DISCUSSION_TRANSITIONS,
    PrWorkflowError,
    append_discussion_reply,
    score_discussion_activity,
    transition_discussion_state,
)
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.github_ai_mappers import (
    build_gh_export_response,
    delete_gh_row_with_audit,
    make_gh_code,
    map_discussion,
    next_discussion_number,
    resolve_gh_record_404,
    resolve_scope_pair,
    validate_discussion_fk_bundle,
    verify_gh_fk,
)
from anvilgit_base.api.v1.schemas.github_ai import (
    DiscussionCreate,
    DiscussionReplyRequest,
    DiscussionUpdate,
)
from anvilgit_base.db.models import DiscussionThread, User
from anvilgit_base.db.models_github_ai import GITHUB_AI_STATUS_ENUMS
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/discussions", tags=["discussions"])

_DISC_EXPORT_COLS: tuple[str, ...] = (
    "id",
    "repo_id",
    "discussion_number",
    "discussion_code",
    "category",
    "title",
    "state",
    "is_pinned",
    "is_locked",
    "is_answered",
    "upvote_count",
    "comment_count",
    "hotness_score",
    "answered_at",
)

_CATEGORY_META: dict[str, dict[str, Any]] = {
    "q_and_a": {"label": "Q&A", "answerable": True, "description": "Technical questions with accepted answers"},
    "ideas": {"label": "Ideas", "answerable": False, "description": "Feature requests and RFC sketches"},
    "announcements": {"label": "Announcements", "answerable": False, "description": "Release updates and platform notices"},
    "rfc": {"label": "RFC", "answerable": False, "description": "Architecture proposals and governance reviews"},
    "agent_evals": {"label": "Agent Evals", "answerable": True, "description": "Benchmark methodology and leaderboard audits"},
    "general": {"label": "General", "answerable": False, "description": "Open community conversations"},
}


def _disc_filter_stmt(
    *,
    org_id: str | None = None,
    repo_id: str | None = None,
    category: str | None = None,
    state_filter: str | None = None,
    is_answered: bool | None = None,
    is_pinned: bool | None = None,
    is_locked: bool | None = None,
    search: str | None = None,
) -> Any:
    stmt = select(DiscussionThread)
    if org_id:
        stmt = stmt.where(DiscussionThread.org_id == org_id)
    if repo_id:
        stmt = stmt.where(DiscussionThread.repo_id == repo_id)
    if category:
        stmt = stmt.where(DiscussionThread.category == category.strip().lower())
    if state_filter:
        stmt = stmt.where(DiscussionThread.state == state_filter.strip().lower())
    if is_answered is not None:
        stmt = stmt.where(DiscussionThread.is_answered.is_(is_answered))
    if is_pinned is not None:
        stmt = stmt.where(DiscussionThread.is_pinned.is_(is_pinned))
    if is_locked is not None:
        stmt = stmt.where(DiscussionThread.is_locked.is_(is_locked))
    if search and search.strip():
        pat = f"%{search.strip()}%"
        stmt = stmt.where(
            DiscussionThread.title.ilike(pat)
            | DiscussionThread.body_markdown.ilike(pat)
            | DiscussionThread.discussion_code.ilike(pat)
        )
    return stmt


@router.get("")
def list_discussions(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    category: str | None = Query(default=None),
    state_filter: str | None = Query(default=None, alias="state"),
    is_answered: bool | None = Query(default=None),
    is_pinned: bool | None = Query(default=None),
    is_locked: bool | None = Query(default=None),
    label: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List community discussions filtered by category, state, answer status, or label."""
    stmt = _disc_filter_stmt(
        org_id=org_id,
        repo_id=repo_id,
        category=category,
        state_filter=state_filter,
        is_answered=is_answered,
        is_pinned=is_pinned,
        is_locked=is_locked,
        search=search,
    ).order_by(desc(DiscussionThread.is_pinned), desc(DiscussionThread.updated_at))
    if not label:
        return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_discussion)
    needle = label.strip().lower()
    matched = [
        r
        for r in db.execute(stmt).scalars().all()
        if needle in {str(tok).strip().lower() for tok in (r.labels_json or [])}
    ]
    window = matched[offset : offset + limit]
    return {
        "items": [map_discussion(r) for r in window],
        "total": len(matched),
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(window)) < len(matched),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_discussion(
    payload: DiscussionCreate = Body(default_factory=DiscussionCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Start a new community discussion thread (minimal {} supported)."""
    org, repo = resolve_scope_pair(db, payload.org_id, payload.repo_id)
    fks = validate_discussion_fk_bundle(
        db,
        author_id=payload.author_id,
        linked_pr_id=payload.linked_pr_id,
        linked_issue_id=payload.linked_issue_id,
    )
    code = (payload.discussion_code or make_gh_code("DSC")).strip().upper()
    dup = db.execute(
        select(DiscussionThread).where(
            DiscussionThread.repo_id == repo.id,
            DiscussionThread.discussion_code == code,
        )
    ).scalars().first()
    if dup is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Discussion code '{code}' already exists")
    num = next_discussion_number(db, repo.id)
    row = DiscussionThread(
        org_id=org.id,
        repo_id=repo.id,
        author_id=fks["author_id"],
        linked_pr_id=fks["linked_pr_id"],
        linked_issue_id=fks["linked_issue_id"],
        discussion_number=num,
        discussion_code=code,
        category=payload.category,
        title=payload.title.strip() or f"Discussion #{num}",
        body_markdown=payload.body_markdown,
        state="locked" if payload.is_locked else payload.state,
        is_pinned=payload.is_pinned,
        is_locked=payload.is_locked,
        labels_json=list(payload.labels_json or []),
    )
    db.add(row)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="discussion.create",
        resource_type="discussion",
        resource_id=row.id,
        payload={"discussion_code": row.discussion_code, "category": row.category, "number": num},
    )
    db.commit()
    db.refresh(row)
    return map_discussion(row)


@router.get("/stats")
def get_discussion_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize discussion categories, Q&A answer rate, replies, upvotes, and engagement."""
    rows = list(db.execute(_disc_filter_stmt(org_id=org_id, repo_id=repo_id)).scalars().all())
    by_cat = Counter(r.category for r in rows)
    by_state = Counter(r.state for r in rows)
    qa_rows = [r for r in rows if r.category in ("q_and_a", "agent_evals")]
    qa_answered = sum(1 for r in qa_rows if r.is_answered)
    total_upvotes = sum(int(r.upvote_count or 0) for r in rows)
    total_replies = sum(int(r.comment_count or 0) for r in rows)
    pinned = sum(1 for r in rows if r.is_pinned)
    locked = sum(1 for r in rows if r.is_locked)
    avg_hotness = (
        round(
            sum(
                score_discussion_activity(
                    upvotes=int(r.upvote_count or 0),
                    reply_count=len(r.replies_json or []),
                    is_answered=bool(r.is_answered),
                    is_pinned=bool(r.is_pinned),
                )
                for r in rows
            )
            / len(rows),
            2,
        )
        if rows
        else 0.0
    )
    return {
        "total_discussions": len(rows),
        "qa_total": len(qa_rows),
        "qa_answered": qa_answered,
        "qa_answer_rate_pct": round((qa_answered / len(qa_rows)) * 100.0, 2) if qa_rows else 0.0,
        "pinned_count": pinned,
        "locked_count": locked,
        "total_upvotes": total_upvotes,
        "total_replies": total_replies,
        "avg_hotness_score": avg_hotness,
        "by_category": dict(by_cat),
        "by_state": dict(by_state),
    }


@router.get("/export", response_model=None)
def export_discussions(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    category: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export discussions as OWASP formula-neutralized CSV, JSONL, or JSON."""
    stmt = _disc_filter_stmt(org_id=org_id, repo_id=repo_id, category=category).order_by(desc(DiscussionThread.discussion_number))
    rows = list(db.execute(stmt).scalars().all())
    return build_gh_export_response(rows, map_discussion, _DISC_EXPORT_COLS, fmt=fmt, basename="discussions_export")


@router.get("/hot")
def list_hot_discussions(
    repo_id: str | None = Query(default=None),
    category: str | None = Query(default=None),
    limit: int = Query(default=15, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Rank discussions by pinned boost, upvotes, replies, and answered status."""
    rows = [map_discussion(r) for r in db.execute(_disc_filter_stmt(repo_id=repo_id, category=category)).scalars().all()]
    rows.sort(key=lambda item: (-item["hotness_score"], -item["upvote_count"], item["discussion_code"]))
    return {"count": min(len(rows), limit), "items": rows[:limit]}


@router.get("/unanswered")
def list_unanswered_questions(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return open answerable Q&A / Agent Eval discussions awaiting an accepted answer."""
    stmt = select(DiscussionThread).where(
        DiscussionThread.category.in_(("q_and_a", "agent_evals")),
        DiscussionThread.is_answered.is_(False),
        DiscussionThread.state == "open",
    )
    if repo_id:
        stmt = stmt.where(DiscussionThread.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(DiscussionThread.upvote_count))).scalars().all())
    return {"count": len(rows), "items": [map_discussion(r) for r in rows]}


@router.get("/categories")
def get_discussion_categories(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return canonical discussion categories with live thread counts."""
    stmt = select(DiscussionThread.category)
    if repo_id:
        stmt = stmt.where(DiscussionThread.repo_id == repo_id)
    counts = Counter(db.execute(stmt).scalars().all())
    items = [
        {"id": key, **meta, "thread_count": counts.get(key, 0)}
        for key, meta in _CATEGORY_META.items()
    ]
    return {"count": len(items), "categories": items}


@router.get("/activity/contributors")
def get_discussion_top_contributors(
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aggregate reply authors and accepted-answer contributors across discussions."""
    rows = list(db.execute(_disc_filter_stmt(repo_id=repo_id)).scalars().all())
    reply_counts: Counter[str] = Counter()
    answer_counts: Counter[str] = Counter()
    for thread in rows:
        for rep in thread.replies_json or []:
            author = str(rep.get("author") or "anonymous")
            reply_counts[author] += 1
            if rep.get("is_answer"):
                answer_counts[author] += 1
    leaders = [
        {"author": name, "replies": cnt, "accepted_answers": answer_counts.get(name, 0)}
        for name, cnt in reply_counts.most_common(limit)
    ]
    return {"count": len(leaders), "contributors": leaders}


@router.get("/pinned")
def list_pinned_discussions(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return discussions pinned by repository maintainers."""
    stmt = _disc_filter_stmt(repo_id=repo_id, is_pinned=True).order_by(desc(DiscussionThread.updated_at))
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "items": [map_discussion(r) for r in rows]}


@router.get("/locked")
def list_locked_discussions(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return locked discussions closed to further community replies."""
    rows = list(db.execute(_disc_filter_stmt(repo_id=repo_id, is_locked=True)).scalars().all())
    return {"count": len(rows), "items": [map_discussion(r) for r in rows]}


@router.get("/recent-answers")
def list_recently_answered_discussions(limit: int = Query(default=15, ge=1, le=50), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List Q&A discussions with accepted solutions sorted by answered timestamp."""
    rows = list(db.execute(select(DiscussionThread).where(DiscussionThread.is_answered.is_(True)).order_by(desc(DiscussionThread.answered_at)).limit(limit)).scalars().all())
    return {"count": len(rows), "items": [map_discussion(r) for r in rows]}


@router.get("/{discussion_id}")
def get_discussion(discussion_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch one discussion thread with allowed FSM next states."""
    row = resolve_gh_record_404(db, DiscussionThread, discussion_id, "Discussion")
    data = map_discussion(row)
    data["allowed_next_states"] = sorted(DISCUSSION_TRANSITIONS.get(row.state, frozenset()))
    return data


@router.patch("/{discussion_id}")
def update_discussion(
    discussion_id: str,
    payload: DiscussionUpdate = Body(default_factory=DiscussionUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update discussion title, body, category, labels, pin, lock, or FSM state."""
    row = resolve_gh_record_404(db, DiscussionThread, discussion_id, "Discussion")
    fields = payload.model_fields_set
    if "state" in fields and payload.state is not None and payload.state != row.state:
        try:
            row.state = transition_discussion_state(row.state, payload.state)
        except PrWorkflowError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    if "title" in fields and payload.title is not None:
        if not payload.title.strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Discussion title cannot be blank")
        row.title = payload.title.strip()
    for attr in ("category", "body_markdown", "is_pinned", "is_locked"):
        if attr in fields and getattr(payload, attr) is not None:
            setattr(row, attr, getattr(payload, attr))
    if "labels_json" in fields and payload.labels_json is not None:
        row.labels_json = list(payload.labels_json)
    db.commit()
    db.refresh(row)
    return map_discussion(row)


@router.delete("/{discussion_id}")
def delete_discussion(discussion_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a discussion thread and record an immutable audit trail entry."""
    return delete_gh_row_with_audit(
        db,
        model=DiscussionThread,
        obj_id=discussion_id,
        label="Discussion",
        action="discussion.delete",
        resource_type="discussion",
        code_attr="discussion_code",
    )


@router.post("/{discussion_id}/replies")
def post_discussion_reply(
    discussion_id: str,
    payload: DiscussionReplyRequest = Body(default_factory=DiscussionReplyRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Append a reply and optionally accept it as the official Q&A answer."""
    row = resolve_gh_record_404(db, DiscussionThread, discussion_id, "Discussion")
    answered_by = verify_gh_fk(db, User, payload.answered_by_id, "User")
    try:
        outcome = append_discussion_reply(
            db,
            row,
            author_label=payload.author_label,
            body=payload.body,
            mark_as_answer=payload.mark_as_answer,
            answered_by_id=answered_by,
        )
    except PrWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="discussion.reply",
        resource_type="discussion",
        resource_id=row.id,
        payload={"reply_id": outcome["reply"]["reply_id"], "mark_as_answer": payload.mark_as_answer},
    )
    db.commit()
    db.refresh(row)
    return {**outcome, "discussion": map_discussion(row)}


@router.post("/{discussion_id}/upvote")
def upvote_discussion(
    discussion_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Increment or adjust upvote counter on a discussion thread."""
    row = resolve_gh_record_404(db, DiscussionThread, discussion_id, "Discussion")
    delta = int(body.get("delta", 1))
    row.upvote_count = max(0, int(row.upvote_count or 0) + (1 if delta >= 0 else -1))
    db.commit()
    db.refresh(row)
    return {"discussion_id": row.id, "upvote_count": row.upvote_count, "discussion": map_discussion(row)}


@router.post("/{discussion_id}/lock")
def toggle_discussion_lock(
    discussion_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Lock or unlock a discussion thread against further replies."""
    row = resolve_gh_record_404(db, DiscussionThread, discussion_id, "Discussion")
    locked = bool(body.get("locked", not row.is_locked))
    row.is_locked = locked
    if locked and row.state in ("open", "answered"):
        row.state = transition_discussion_state(row.state, "locked")
    elif not locked and row.state == "locked":
        row.state = transition_discussion_state(row.state, "open")
    db.commit()
    db.refresh(row)
    return {"discussion_id": row.id, "is_locked": row.is_locked, "state": row.state}


@router.post("/{discussion_id}/transition")
def transition_single_discussion(
    discussion_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Execute a validated state transition on a discussion thread."""
    row = resolve_gh_record_404(db, DiscussionThread, discussion_id, "Discussion")
    target = str(body.get("target_state") or body.get("state") or "").strip().lower()
    if target not in GITHUB_AI_STATUS_ENUMS["discussion_state"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid discussion state: {target!r}")
    prev = row.state
    try:
        row.state = transition_discussion_state(prev, target)
    except PrWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    if row.state == "locked":
        row.is_locked = True
    elif prev == "locked":
        row.is_locked = False
    db.commit()
    db.refresh(row)
    return {"previous_state": prev, "state": row.state, "discussion": map_discussion(row)}


@router.post("/{discussion_id}/pin")
def toggle_discussion_pin(
    discussion_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Pin or unpin a discussion thread to the top of its repository feed."""
    row = resolve_gh_record_404(db, DiscussionThread, discussion_id, "Discussion")
    row.is_pinned = bool(body.get("pinned", not row.is_pinned))
    db.commit()
    db.refresh(row)
    return {"discussion_id": row.id, "is_pinned": row.is_pinned, "discussion": map_discussion(row)}


@router.post("/{discussion_id}/mark-answered")
def mark_discussion_answered_direct(
    discussion_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Record an accepted answer body on a discussion thread."""
    row = resolve_gh_record_404(db, DiscussionThread, discussion_id, "Discussion")
    answer = str(body.get("answer_body") or "Resolved via documented workflow.").strip()
    row.is_answered = True
    row.answer_body = answer[:2000]
    row.answered_at = datetime.now(timezone.utc)
    if row.state == "open":
        row.state = "answered"
    db.commit()
    db.refresh(row)
    return {"discussion_id": row.id, "is_answered": True, "state": row.state, "discussion": map_discussion(row)}


@router.get("/labels/cloud")
def get_discussion_label_cloud(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute tag frequency cloud across repository discussions."""
    rows = list(db.execute(_disc_filter_stmt(repo_id=repo_id)).scalars().all())
    freq: Counter[str] = Counter()
    for row in rows:
        for lbl in row.labels_json or []:
            freq[str(lbl).strip().lower()] += 1
    items = [{"label": k, "count": v} for k, v in freq.most_common(30)]
    return {"label_count": len(items), "labels": items}
