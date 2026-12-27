"""Trail comments router with inline file threads, blocker/sentiment analysis, mentions, and bulk resolution."""

from __future__ import annotations

import fnmatch
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import (
    rows_to_csv_bytes,
    rows_to_jsonl_bytes,
    sanitize_export_filename,
)
from anvilgit_base.api.utils.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, paginate_query
from anvilgit_base.api.v1.mappers.git_mappers import ensure_user_or_none
from anvilgit_base.api.v1.mappers.security_mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.trail_mappers import (
    analyze_comment_sentiment_signals,
    ensure_trail_or_404,
    group_comments_into_threads,
    map_trail_comment,
    project_trail_comments_csv,
)
from anvilgit_base.api.v1.schemas.trails import (
    CommentBulkResolveRequest,
    TrailCommentCreate,
    TrailCommentUpdate,
)
from anvilgit_base.db.models import AgentTrail, AuditLog, Repository, TrailComment
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/trail-comments", tags=["trail-comments"])

_MENTION_RE = re.compile(r"@([A-Za-z0-9][A-Za-z0-9_.-]{1,39})")
_BLOCKER_KEYWORDS: tuple[str, ...] = ("blocker", "must fix", "blocking", "regression", "security", "vulnerability", "tamper", "broken", "data loss", "deadlock")
_NIT_KEYWORDS: tuple[str, ...] = ("nit:", "nitpick", "minor:", "optional:", "style:", "typo")
_PRAISE_KEYWORDS: tuple[str, ...] = ("lgtm", "looks good", "clean", "nice catch", "great", "approved")
_CSV_COLUMNS = ("id", "trail_id", "author_label", "file_path", "lineno", "body", "is_resolved", "created_at")


class DraftSentimentPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    comments: list[str] = Field(default_factory=list, max_length=200)


class ResolveActionPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    note: str = Field(default="", max_length=500)
    actor_label: str = Field(default="reviewer", max_length=96)


class QuoteReplyPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    body: str = Field(min_length=1, max_length=8000)
    author_label: str = Field(default="reviewer", max_length=96)
    author_id: str | None = Field(default=None, max_length=36)


class BulkDeleteCommentsPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    comment_ids: list[str] = Field(default_factory=list, max_length=200)
    trail_id: str | None = None
    only_resolved: bool = False


class BulkSeedCommentsPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    items: list[TrailCommentCreate] = Field(default_factory=list, max_length=100)


def _extract_mentions(text: str) -> list[str]:
    seen: list[str] = []
    for match in _MENTION_RE.findall(text or ""):
        handle = match.lower().rstrip(".")
        if handle and handle not in seen:
            seen.append(handle)
    return seen


def _classify_comment_tone(text: str) -> dict[str, Any]:
    lowered = (text or "").lower()
    matched_blockers = [kw for kw in _BLOCKER_KEYWORDS if kw in lowered]
    matched_nits = [kw for kw in _NIT_KEYWORDS if kw in lowered]
    matched_praise = [kw for kw in _PRAISE_KEYWORDS if kw in lowered]
    has_question = "?" in lowered
    mentions = _extract_mentions(text or "")
    if matched_blockers:
        tone = "blocker"
        severity_score = min(100, 60 + len(matched_blockers) * 15)
    elif has_question:
        tone = "question"
        severity_score = 35
    elif matched_nits:
        tone = "nit"
        severity_score = 15
    elif matched_praise:
        tone = "approval"
        severity_score = 5
    else:
        tone = "note"
        severity_score = 20
    return {"tone": tone, "severity_score": severity_score, "is_blocker": bool(matched_blockers), "blocker_terms": matched_blockers, "nit_terms": matched_nits, "praise_terms": matched_praise, "has_question": has_question, "mentions": mentions}


def _enrich_comment(row: TrailComment) -> dict[str, Any]:
    base = map_trail_comment(row)
    signal = _classify_comment_tone(row.body)
    base["tone"] = signal["tone"]
    base["severity_score"] = signal["severity_score"]
    base["is_blocker"] = signal["is_blocker"]
    base["mentions"] = signal["mentions"]
    base["has_question"] = signal["has_question"]
    return base


def _resolve_comment_org_id(db: Session, trail_id: str) -> str | None:
    org_id = db.execute(
        select(Repository.org_id).join(AgentTrail, AgentTrail.repo_id == Repository.id).where(AgentTrail.id == trail_id)
    ).scalars().first()
    return org_id


def _fetch_comment_or_404(db: Session, comment_id: str) -> TrailComment:
    record = db.execute(select(TrailComment).where(TrailComment.id == comment_id)).scalars().first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"TrailComment '{comment_id}' not found",
        )
    return record


def _build_filtered_comment_stmt(
    *, trail_id: str | None = None, file_path: str | None = None, author_label: str | None = None,
    is_resolved: bool | None = None, is_inline: bool | None = None, mention: str | None = None,
    q: str | None = None, sort: str = "created_desc",
):
    stmt = select(TrailComment)
    if trail_id:
        stmt = stmt.where(TrailComment.trail_id == trail_id)
    if file_path:
        stmt = stmt.where(TrailComment.file_path.ilike(f"%{file_path.strip()}%"))
    if author_label:
        stmt = stmt.where(TrailComment.author_label.ilike(f"%{author_label.strip()}%"))
    if is_resolved is not None:
        stmt = stmt.where(TrailComment.is_resolved == is_resolved)
    if is_inline is True:
        stmt = stmt.where(TrailComment.file_path.is_not(None))
    elif is_inline is False:
        stmt = stmt.where(TrailComment.file_path.is_(None))
    if mention and (clean_handle := mention.strip().lstrip("@")):
        stmt = stmt.where(TrailComment.body.ilike(f"%@{clean_handle}%"))
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(TrailComment.body.ilike(needle), TrailComment.file_path.ilike(needle), TrailComment.author_label.ilike(needle)))
    order_col = {"created_asc": asc(TrailComment.created_at), "created_desc": desc(TrailComment.created_at), "line_asc": asc(TrailComment.lineno), "author_asc": asc(TrailComment.author_label)}.get(sort, desc(TrailComment.created_at))
    return stmt.order_by(order_col, asc(TrailComment.id))


@router.get("")
def list_trail_comments(
    trail_id: str | None = Query(default=None), file_path: str | None = Query(default=None),
    author_label: str | None = Query(default=None), is_resolved: bool | None = Query(default=None),
    is_inline: bool | None = Query(default=None), mention: str | None = Query(default=None),
    q: str | None = Query(default=None), sort: Literal["created_desc", "created_asc", "line_asc", "author_asc"] = Query(default="created_desc"),
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT), offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = _build_filtered_comment_stmt(trail_id=trail_id, file_path=file_path, author_label=author_label, is_resolved=is_resolved, is_inline=is_inline, mention=mention, q=q, sort=sort)
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    result = page.to_dict(_enrich_comment)
    result["sentiment"] = analyze_comment_sentiment_signals(page.items)
    return result


@router.post("", status_code=status.HTTP_201_CREATED)
def create_trail_comment(
    payload: TrailCommentCreate = Body(default_factory=TrailCommentCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    trail = ensure_trail_or_404(db, payload.trail_id)
    author = ensure_user_or_none(db, payload.author_id)
    if payload.lineno is not None and not (payload.file_path or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Inline comment lineno requires a non-empty file_path",
        )
    normalized_path = payload.file_path.strip().replace("\\", "/") if payload.file_path else None
    if normalized_path and ".." in normalized_path.split("/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Comment file_path cannot contain parent traversal segments",
        )
    body_text = (payload.body or "").strip() or "Automated review checkpoint note."
    label = (payload.author_label or "").strip() or (author.username if author else "reviewer")
    row = TrailComment(
        trail_id=trail.id,
        author_id=author.id if author else None,
        author_label=label[:96],
        file_path=normalized_path,
        lineno=payload.lineno,
        body=body_text,
        is_resolved=payload.is_resolved,
    )
    db.add(row)
    db.flush()
    signals = _classify_comment_tone(row.body)
    record_chain_audit_entry(
        db, org_id=_resolve_comment_org_id(db, trail.id), action="trail_comment.create",
        resource_type="trail_comment", resource_id=row.id, actor_label=row.author_label, actor_id=row.author_id,
        payload={"trail_id": trail.id, "file_path": row.file_path, "lineno": row.lineno, "tone": signals["tone"], "is_blocker": signals["is_blocker"]},
    )
    db.commit()
    db.refresh(row)
    return _enrich_comment(row)


@router.get("/stats")
def get_trail_comment_stats(
    trail_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TrailComment)
    if trail_id:
        ensure_trail_or_404(db, trail_id)
        stmt = stmt.where(TrailComment.trail_id == trail_id)
    rows = list(db.execute(stmt).scalars().all())
    total = len(rows)
    resolved_count = sum(1 for r in rows if r.is_resolved)
    inline_count = sum(1 for r in rows if r.file_path)
    tone_counts: Counter[str] = Counter()
    author_counts: Counter[str] = Counter()
    file_counts: Counter[str] = Counter()
    for r in rows:
        info = _classify_comment_tone(r.body)
        tone_counts[info["tone"]] += 1
        author_counts[r.author_label] += 1
        if r.file_path:
            file_counts[r.file_path] += 1
    resolution_rate = round((resolved_count / total) * 100.0, 2) if total else 100.0
    inline_ratio = round((inline_count / total) * 100.0, 2) if total else 0.0
    return {
        "trail_id": trail_id, "total_comments": total, "resolved_count": resolved_count,
        "unresolved_count": total - resolved_count, "resolution_rate_pct": resolution_rate,
        "inline_count": inline_count, "general_count": total - inline_count, "inline_ratio_pct": inline_ratio,
        "sentiment": analyze_comment_sentiment_signals(rows), "by_tone": dict(tone_counts),
        "top_authors": [{"author_label": k, "count": v} for k, v in author_counts.most_common(10)],
        "hottest_files": [{"file_path": k, "count": v} for k, v in file_counts.most_common(10)],
    }


@router.get("/export", response_model=None)
def export_trail_comments(
    fmt: Literal["json", "jsonl", "csv"] = Query(default="json", alias="format"),
    trail_id: str | None = Query(default=None),
    is_resolved: bool | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    stmt = _build_filtered_comment_stmt(trail_id=trail_id, is_resolved=is_resolved, sort="created_asc")
    rows = list(db.execute(stmt.limit(1000)).scalars().all())
    projected = project_trail_comments_csv(rows)
    if fmt == "csv":
        fname = sanitize_export_filename(f"trail_comments_{trail_id or 'all'}.csv")
        return Response(content=rows_to_csv_bytes(projected, fieldnames=_CSV_COLUMNS), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    if fmt == "jsonl":
        fname = sanitize_export_filename(f"trail_comments_{trail_id or 'all'}.jsonl", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes(projected), media_type="application/x-ndjson; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    return {"count": len(rows), "trail_id": trail_id, "generated_at": datetime.now(timezone.utc).isoformat(), "items": [_enrich_comment(r) for r in rows]}


@router.get("/export.csv", response_model=None)
def export_trail_comments_csv(
    trail_id: str | None = Query(default=None),
    is_resolved: bool | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    stmt = _build_filtered_comment_stmt(trail_id=trail_id, is_resolved=is_resolved, sort="created_asc")
    rows = list(db.execute(stmt.limit(2000)).scalars().all())
    csv_payload = rows_to_csv_bytes(project_trail_comments_csv(rows), fieldnames=_CSV_COLUMNS)
    safe_name = sanitize_export_filename(f"trail_comments_{trail_id or 'ledger'}.csv")
    return Response(content=csv_payload, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{safe_name}"'})


@router.get("/threads")
def list_comment_threads(
    trail_id: str | None = Query(default=None),
    only_unresolved: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TrailComment)
    if trail_id:
        ensure_trail_or_404(db, trail_id)
        stmt = stmt.where(TrailComment.trail_id == trail_id)
    rows = list(db.execute(stmt.order_by(asc(TrailComment.created_at))).scalars().all())
    threads = group_comments_into_threads(rows)
    if only_unresolved:
        threads = [t for t in threads if t["unresolved_count"] > 0]
    unresolved_files = sum(1 for t in threads if t["unresolved_count"] > 0)
    return {
        "trail_id": trail_id,
        "thread_count": len(threads),
        "unresolved_threads": unresolved_files,
        "threads": threads,
    }


@router.get("/mentions")
def aggregate_comment_mentions(
    trail_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TrailComment)
    if trail_id:
        stmt = stmt.where(TrailComment.trail_id == trail_id)
    rows = list(db.execute(stmt).scalars().all())
    buckets: dict[str, dict[str, Any]] = {}
    for row in rows:
        for handle in _extract_mentions(row.body):
            entry = buckets.setdefault(
                handle,
                {"handle": f"@{handle}", "mentions": 0, "unresolved": 0, "blocker_hits": 0, "trail_ids": set()},
            )
            entry["mentions"] += 1
            if not row.is_resolved:
                entry["unresolved"] += 1
            if _classify_comment_tone(row.body)["is_blocker"]:
                entry["blocker_hits"] += 1
            entry["trail_ids"].add(row.trail_id)
    ranked = sorted(
        (
            {
                "handle": info["handle"],
                "mentions": info["mentions"],
                "unresolved": info["unresolved"],
                "blocker_hits": info["blocker_hits"],
                "trail_count": len(info["trail_ids"]),
            }
            for info in buckets.values()
        ),
        key=lambda item: (-item["unresolved"], -item["mentions"], item["handle"]),
    )
    return {"total_handles": len(ranked), "mentions": ranked}


@router.get("/blockers")
def list_blocker_comments(
    trail_id: str | None = Query(default=None),
    include_resolved: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TrailComment)
    if trail_id:
        stmt = stmt.where(TrailComment.trail_id == trail_id)
    if not include_resolved:
        stmt = stmt.where(TrailComment.is_resolved.is_(False))
    rows = list(db.execute(stmt.order_by(desc(TrailComment.created_at))).scalars().all())
    blockers: list[dict[str, Any]] = []
    for row in rows:
        sig = _classify_comment_tone(row.body)
        if not sig["is_blocker"]:
            continue
        item = _enrich_comment(row)
        item["blocker_terms"] = sig["blocker_terms"]
        blockers.append(item)
    blockers.sort(key=lambda item: (-item["severity_score"], item["file_path"] or ""))
    return {"blocker_count": len(blockers), "gate_blocked": any(not b["is_resolved"] for b in blockers), "items": blockers}


@router.get("/search")
def search_trail_comments(
    q: str = Query(default=""),
    mention: str | None = Query(default=None),
    file_glob: str | None = Query(default=None),
    trail_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = _build_filtered_comment_stmt(trail_id=trail_id, mention=mention, q=q or None)
    rows = list(db.execute(stmt.limit(500)).scalars().all())
    needle = (q or "").strip().lower()
    glob_pat = (file_glob or "").strip().replace("\\", "/")
    matched: list[dict[str, Any]] = []
    for row in rows:
        if glob_pat and (not row.file_path or not fnmatch.fnmatchcase(row.file_path, glob_pat)):
            continue
        enriched = _enrich_comment(row)
        if needle and needle in row.body.lower():
            idx = row.body.lower().index(needle)
            start = max(0, idx - 24)
            end = min(len(row.body), idx + len(needle) + 48)
            enriched["excerpt"] = row.body[start:end]
        else:
            enriched["excerpt"] = row.body[:72]
        matched.append(enriched)
        if len(matched) >= limit:
            break
    return {"query": q, "mention": mention, "file_glob": file_glob, "match_count": len(matched), "items": matched}


@router.get("/by-author")
def summarize_comments_by_author(
    trail_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TrailComment)
    if trail_id:
        stmt = stmt.where(TrailComment.trail_id == trail_id)
    rows = list(db.execute(stmt).scalars().all())
    stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {"total": 0, "resolved": 0, "inline": 0, "blockers": 0, "questions": 0}
    )
    for row in rows:
        bucket = stats[row.author_label]
        bucket["total"] += 1
        bucket["resolved"] += 1 if row.is_resolved else 0
        bucket["inline"] += 1 if row.file_path else 0
        sig = _classify_comment_tone(row.body)
        bucket["blockers"] += 1 if sig["is_blocker"] else 0
        bucket["questions"] += 1 if sig["has_question"] else 0
    leaderboard = sorted(
        (
            {
                "author_label": author,
                **counts,
                "unresolved": counts["total"] - counts["resolved"],
                "inline_pct": round((counts["inline"] / counts["total"]) * 100.0, 1),
            }
            for author, counts in stats.items()
        ),
        key=lambda item: (-item["total"], item["author_label"]),
    )
    return {"author_count": len(leaderboard), "authors": leaderboard}


@router.get("/by-file")
def summarize_comments_by_file(
    trail_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TrailComment).where(TrailComment.file_path.is_not(None))
    if trail_id:
        stmt = stmt.where(TrailComment.trail_id == trail_id)
    rows = list(db.execute(stmt).scalars().all())
    grouped: dict[str, list[TrailComment]] = defaultdict(list)
    for row in rows:
        grouped[row.file_path or "__general__"].append(row)
    hotspots: list[dict[str, Any]] = []
    for path, items in grouped.items():
        lines = [it.lineno for it in items if it.lineno is not None]
        unresolved = sum(1 for it in items if not it.is_resolved)
        blockers = sum(1 for it in items if _classify_comment_tone(it.body)["is_blocker"])
        hotspots.append({"file_path": path, "comment_count": len(items), "unresolved_count": unresolved, "blocker_count": blockers, "min_line": min(lines) if lines else None, "max_line": max(lines) if lines else None, "line_span": (max(lines) - min(lines)) if len(lines) >= 2 else 0, "density_score": round(len(items) * 1.0 + unresolved * 1.5 + blockers * 3.0, 2)})
    hotspots.sort(key=lambda item: (-item["density_score"], item["file_path"]))
    return {"file_count": len(hotspots), "files": hotspots}


@router.get("/timeline")
def get_comment_timeline(
    trail_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TrailComment)
    if trail_id:
        stmt = stmt.where(TrailComment.trail_id == trail_id)
    rows = list(db.execute(stmt.order_by(asc(TrailComment.created_at))).scalars().all())
    daily: dict[str, dict[str, int]] = defaultdict(lambda: {"created": 0, "resolved": 0, "blockers": 0})
    for row in rows:
        day = row.created_at.strftime("%Y-%m-%d") if row.created_at else "unknown"
        daily[day]["created"] += 1
        if row.is_resolved:
            daily[day]["resolved"] += 1
        if _classify_comment_tone(row.body)["is_blocker"]:
            daily[day]["blockers"] += 1
    series = [{"date": day, **counts} for day, counts in sorted(daily.items())]
    return {"trail_id": trail_id, "day_count": len(series), "series": series}


@router.get("/readiness-check")
def check_comment_resolution_gate(
    trail_id: str | None = Query(default=None),
    allow_nits: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TrailComment)
    if trail_id:
        ensure_trail_or_404(db, trail_id)
        stmt = stmt.where(TrailComment.trail_id == trail_id)
    rows = list(db.execute(stmt).scalars().all())
    blocking_ids: list[str] = []
    unresolved_non_nit: list[str] = []
    for row in rows:
        if row.is_resolved:
            continue
        tone = _classify_comment_tone(row.body)["tone"]
        if tone == "blocker":
            blocking_ids.append(row.id)
        if not (allow_nits and tone in {"nit", "approval"}):
            unresolved_non_nit.append(row.id)
    return {"trail_id": trail_id, "ready": len(unresolved_non_nit) == 0, "unresolved_blocking_ids": blocking_ids, "unresolved_required_count": len(unresolved_non_nit), "allow_nits": allow_nits}


@router.post("/analyze-sentiment")
def analyze_draft_comment_sentiment(payload: DraftSentimentPayload) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for idx, text in enumerate(payload.comments):
        sig = _classify_comment_tone(text)
        counts[sig["tone"]] += 1
        results.append({"index": idx, "excerpt": text[:80], **sig})
    avg_severity = round(sum(r["severity_score"] for r in results) / len(results), 2) if results else 0.0
    return {"analyzed_count": len(results), "tone_distribution": dict(counts), "avg_severity_score": avg_severity, "items": results}


@router.post("/bulk-resolve")
def bulk_resolve_comments(
    payload: CommentBulkResolveRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not payload.comment_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="comment_ids must not be empty")
    unique_ids = list(dict.fromkeys(payload.comment_ids))
    rows = list(db.execute(select(TrailComment).where(TrailComment.id.in_(unique_ids))).scalars().all())
    found_map = {r.id: r for r in rows}
    missing = [cid for cid in unique_ids if cid not in found_map]
    updated_ids: list[str] = []
    org_cache: dict[str, str | None] = {}
    for cid in unique_ids:
        row = found_map.get(cid)
        if row is None:
            continue
        row.is_resolved = payload.resolved
        updated_ids.append(row.id)
        if row.trail_id not in org_cache:
            org_cache[row.trail_id] = _resolve_comment_org_id(db, row.trail_id)
    if updated_ids:
        first_org = next(iter(org_cache.values()), None)
        record_chain_audit_entry(db, org_id=first_org, action="trail_comment.bulk_resolve", resource_type="trail_comment", resource_id=updated_ids[0], payload={"count": len(updated_ids), "resolved": payload.resolved, "missing": missing})
    db.commit()
    return {"requested": len(unique_ids), "updated_count": len(updated_ids), "resolved": payload.resolved, "updated_ids": updated_ids, "missing_ids": missing}


@router.post("/bulk-delete")
def bulk_delete_comments(
    payload: BulkDeleteCommentsPayload,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not payload.comment_ids and not payload.trail_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide comment_ids or trail_id for bulk delete",
        )
    stmt = select(TrailComment)
    if payload.comment_ids:
        stmt = stmt.where(TrailComment.id.in_(payload.comment_ids))
    if payload.trail_id:
        stmt = stmt.where(TrailComment.trail_id == payload.trail_id)
    if payload.only_resolved:
        stmt = stmt.where(TrailComment.is_resolved.is_(True))
    targets = list(db.execute(stmt).scalars().all())
    deleted_ids = [t.id for t in targets]
    first_org = _resolve_comment_org_id(db, targets[0].trail_id) if targets else None
    for item in targets:
        db.delete(item)
    if deleted_ids:
        record_chain_audit_entry(db, org_id=first_org, action="trail_comment.bulk_delete", resource_type="trail_comment", resource_id=deleted_ids[0], payload={"deleted_count": len(deleted_ids), "only_resolved": payload.only_resolved})
    db.commit()
    return {"deleted_count": len(deleted_ids), "deleted_ids": deleted_ids}


@router.post("/bulk-create", status_code=status.HTTP_201_CREATED)
def bulk_create_comments(
    payload: BulkSeedCommentsPayload,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not payload.items:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="items must contain at least one comment")
    created_rows: list[TrailComment] = []
    for item in payload.items:
        trail = ensure_trail_or_404(db, item.trail_id)
        author = ensure_user_or_none(db, item.author_id)
        clean_file = item.file_path.strip().replace("\\", "/") if item.file_path else None
        if item.lineno is not None and not clean_file:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="lineno requires file_path")
        row = TrailComment(trail_id=trail.id, author_id=author.id if author else None, author_label=(item.author_label or "reviewer")[:96], file_path=clean_file, lineno=item.lineno, body=(item.body or "Batch review annotation.").strip(), is_resolved=item.is_resolved)
        db.add(row)
        created_rows.append(row)
    db.flush()
    db.commit()
    for row in created_rows:
        db.refresh(row)
    return {"created_count": len(created_rows), "items": [_enrich_comment(r) for r in created_rows]}


@router.get("/{comment_id}")
def get_trail_comment(comment_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _fetch_comment_or_404(db, comment_id)
    sibling_stmt = select(func.count()).select_from(TrailComment).where(
        TrailComment.trail_id == row.trail_id,
        TrailComment.file_path == row.file_path,
        TrailComment.id != row.id,
    )
    sibling_count = int(db.execute(sibling_stmt).scalar_one() or 0)
    data = _enrich_comment(row)
    data["sibling_count"] = sibling_count
    data["tone_detail"] = _classify_comment_tone(row.body)
    return data


@router.patch("/{comment_id}")
def update_trail_comment(
    comment_id: str,
    payload: TrailCommentUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _fetch_comment_or_404(db, comment_id)
    changed: list[str] = []
    next_path = row.file_path
    if payload.file_path is not None:
        cleaned = payload.file_path.strip().replace("\\", "/")
        if cleaned and ".." in cleaned.split("/"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid traversal in file_path")
        next_path = cleaned or None
    next_line = payload.lineno if payload.lineno is not None else row.lineno
    if next_line is not None and not next_path:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot anchor lineno without file_path")
    if payload.file_path is not None and next_path != row.file_path:
        row.file_path = next_path
        changed.append("file_path")
    if payload.lineno is not None and payload.lineno != row.lineno:
        row.lineno = payload.lineno
        changed.append("lineno")
    if payload.body is not None:
        trimmed = payload.body.strip()
        if not trimmed:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="body cannot be empty")
        row.body = trimmed
        changed.append("body")
    if payload.is_resolved is not None and payload.is_resolved != row.is_resolved:
        row.is_resolved = payload.is_resolved
        changed.append("is_resolved")
    if changed:
        record_chain_audit_entry(db, org_id=_resolve_comment_org_id(db, row.trail_id), action="trail_comment.update", resource_type="trail_comment", resource_id=row.id, payload={"changed_fields": changed, "is_resolved": row.is_resolved})
    db.commit()
    db.refresh(row)
    return _enrich_comment(row)


@router.delete("/{comment_id}")
def delete_trail_comment(comment_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _fetch_comment_or_404(db, comment_id)
    org_id = _resolve_comment_org_id(db, row.trail_id)
    snapshot = {"deleted": True, "id": row.id, "trail_id": row.trail_id, "file_path": row.file_path}
    db.delete(row)
    record_chain_audit_entry(db, org_id=org_id, action="trail_comment.delete", resource_type="trail_comment", resource_id=comment_id, payload={"trail_id": snapshot["trail_id"], "file_path": snapshot["file_path"]})
    db.commit()
    return snapshot


@router.post("/{comment_id}/resolve")
def resolve_trail_comment(comment_id: str, payload: ResolveActionPayload = Body(default_factory=ResolveActionPayload), db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _fetch_comment_or_404(db, comment_id)
    already = row.is_resolved
    row.is_resolved = True
    note = payload.note.strip()
    if note:
        row.body = f"{row.body}\n\n[resolved by {payload.actor_label}]: {note}"
    record_chain_audit_entry(db, org_id=_resolve_comment_org_id(db, row.trail_id), action="trail_comment.resolve", resource_type="trail_comment", resource_id=row.id, actor_label=payload.actor_label, payload={"was_resolved": already, "note_added": bool(note)})
    db.commit()
    db.refresh(row)
    result = _enrich_comment(row)
    result["was_already_resolved"] = already
    return result


@router.post("/{comment_id}/reopen")
def reopen_trail_comment(comment_id: str, payload: ResolveActionPayload = Body(default_factory=ResolveActionPayload), db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _fetch_comment_or_404(db, comment_id)
    if not row.is_resolved:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"TrailComment '{comment_id}' is already unresolved")
    row.is_resolved = False
    reason = payload.note.strip()
    if reason:
        row.body = f"{row.body}\n\n[reopened by {payload.actor_label}]: {reason}"
    record_chain_audit_entry(db, org_id=_resolve_comment_org_id(db, row.trail_id), action="trail_comment.reopen", resource_type="trail_comment", resource_id=row.id, actor_label=payload.actor_label, payload={"reason": reason})
    db.commit()
    db.refresh(row)
    return _enrich_comment(row)


@router.get("/{comment_id}/thread")
def get_comment_thread(comment_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    anchor = _fetch_comment_or_404(db, comment_id)
    stmt = select(TrailComment).where(
        TrailComment.trail_id == anchor.trail_id,
        TrailComment.file_path == anchor.file_path,
    ).order_by(asc(TrailComment.lineno), asc(TrailComment.created_at))
    peers = list(db.execute(stmt).scalars().all())
    return {
        "anchor_id": anchor.id, "trail_id": anchor.trail_id, "file_path": anchor.file_path or "__general__",
        "thread_size": len(peers), "unresolved_count": sum(1 for p in peers if not p.is_resolved),
        "comments": [_enrich_comment(p) for p in peers],
    }


@router.post("/{comment_id}/quote-reply", status_code=status.HTTP_201_CREATED)
def quote_reply_comment(comment_id: str, payload: QuoteReplyPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    parent = _fetch_comment_or_404(db, comment_id)
    author = ensure_user_or_none(db, payload.author_id)
    quoted = parent.body.splitlines()[0][:120] if parent.body else ""
    reply = TrailComment(trail_id=parent.trail_id, author_id=author.id if author else None, author_label=(payload.author_label or "reviewer")[:96], file_path=parent.file_path, lineno=parent.lineno, body=f"> @{parent.author_label}: {quoted}\n\n{payload.body.strip()}", is_resolved=False)
    db.add(reply)
    db.flush()
    record_chain_audit_entry(db, org_id=_resolve_comment_org_id(db, parent.trail_id), action="trail_comment.reply", resource_type="trail_comment", resource_id=reply.id, actor_label=reply.author_label, payload={"parent_comment_id": parent.id, "file_path": reply.file_path})
    db.commit()
    db.refresh(reply)
    return _enrich_comment(reply)


@router.get("/{comment_id}/audit")
def get_comment_audit_history(comment_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    _fetch_comment_or_404(db, comment_id)
    events = list(db.execute(select(AuditLog).where(AuditLog.resource_type == "trail_comment", AuditLog.resource_id == comment_id).order_by(desc(AuditLog.sequence))).scalars().all())
    return {
        "comment_id": comment_id, "event_count": len(events),
        "events": [{"id": ev.id, "sequence": ev.sequence, "action": ev.action, "actor_label": ev.actor_label, "payload": dict(ev.payload_json or {}), "entry_hash": ev.entry_hash, "created_at": ev.created_at.isoformat() if ev.created_at else None} for ev in events],
    }
