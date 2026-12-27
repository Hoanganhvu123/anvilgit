"""Jujutsu-style reverse-hex change_id records router with lineage tracing, amend history, divergence, and cycle checks."""

from __future__ import annotations

import hashlib
import re
import secrets
from collections import Counter, deque
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import asc, desc, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import generate_change_id
from anvilgit_base.api.utils.engines.stack_bisect_engine import detect_change_id_divergences
from anvilgit_base.api.utils.exports import (
    rows_to_csv_bytes,
    rows_to_jsonl_bytes,
    sanitize_export_filename,
)
from anvilgit_base.api.utils.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, paginate_query
from anvilgit_base.api.v1.mappers.git_mappers import ensure_repo_or_404
from anvilgit_base.api.v1.mappers.queue_ci_mappers import build_change_id_lineage, map_change_id
from anvilgit_base.api.v1.mappers.security_mappers import record_chain_audit_entry
from anvilgit_base.api.v1.schemas.queue_ci import ChangeIdRecordCreate, ChangeIdRecordUpdate
from anvilgit_base.db.models import AuditLog, ChangeIdRecord, Repository
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/change-ids", tags=["change-ids"])

_REV_HEX_RE = re.compile(r"^[k-z]{6,32}$")
_SHA_HEX_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
_CHANGE_CSV_HEADERS = (
    "id",
    "repo_id",
    "change_id",
    "current_sha",
    "parent_change_id",
    "rewrite_count",
    "history_length",
    "is_divergent",
    "description",
)


class AmendChangePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    new_sha: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=280)
    reason: str = Field(default="amend", max_length=200)


class ReparentChangePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    new_parent_change_id: str | None = Field(default=None, max_length=32)


class FlagDivergencePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    conflicting_sha: str | None = Field(default=None, max_length=64)
    reason: str = Field(default="concurrent rewrite detected", max_length=240)


class ResolveDivergencePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    winning_sha: str | None = Field(default=None, max_length=64)
    resolution_note: str = Field(default="kept latest linear revision", max_length=240)


class BulkResolveDivergencePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    record_ids: list[str] = Field(min_length=1, max_length=100)
    note: str = Field(default="bulk reconciled", max_length=200)


class BatchGenerateChangeIdsPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    count: int = Field(default=3, ge=1, le=20)
    chain_parents: bool = True
    prefix_label: str = Field(default="Generated change", max_length=120)


class SimulateAmendPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    current_sha: str = Field(min_length=7, max_length=64)
    previous_shas: list[str] = Field(default_factory=list)
    rewrite_count: int = Field(default=0, ge=0)
    new_sha: str = Field(min_length=7, max_length=64)


def _fetch_change_or_404(db: Session, record_id: str) -> ChangeIdRecord:
    rec = db.execute(select(ChangeIdRecord).where(ChangeIdRecord.id == record_id)).scalars().first()
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"ChangeIdRecord '{record_id}' not found")
    return rec


def _repo_org_for_change(db: Session, repo_id: str) -> str | None:
    repo = db.execute(select(Repository).where(Repository.id == repo_id)).scalars().first()
    return repo.org_id if repo is not None else None


def _would_create_parent_cycle(
    records: list[ChangeIdRecord],
    target_change_id: str,
    candidate_parent_id: str | None,
) -> bool:
    if not candidate_parent_id:
        return False
    if candidate_parent_id == target_change_id:
        return True
    parent_map = {r.change_id: r.parent_change_id for r in records}
    cursor: str | None = candidate_parent_id
    visited: set[str] = set()
    while cursor and cursor not in visited:
        if cursor == target_change_id:
            return True
        visited.add(cursor)
        cursor = parent_map.get(cursor)
    return False


def _collect_descendants(records: list[ChangeIdRecord], root_change_id: str) -> list[dict[str, Any]]:
    children_idx: dict[str, list[ChangeIdRecord]] = {}
    for rec in records:
        if rec.parent_change_id:
            children_idx.setdefault(rec.parent_change_id, []).append(rec)
    queue: deque[tuple[str, int]] = deque([(root_change_id, 0)])
    seen: set[str] = {root_change_id}
    output: list[dict[str, Any]] = []
    while queue:
        cid, depth = queue.popleft()
        for child in sorted(children_idx.get(cid, []), key=lambda x: x.change_id):
            if child.change_id in seen:
                continue
            seen.add(child.change_id)
            item = map_change_id(child)
            item["depth"] = depth + 1
            output.append(item)
            queue.append((child.change_id, depth + 1))
    return output


def _synth_sha(seed_text: str) -> str:
    return hashlib.sha1(seed_text.encode("utf-8"), usedforsecurity=False).hexdigest()


def _change_rows_for_csv(rows: list[ChangeIdRecord]) -> list[dict[str, Any]]:
    return [
        {
            "id": r.id,
            "repo_id": r.repo_id,
            "change_id": r.change_id,
            "current_sha": r.current_sha,
            "parent_change_id": r.parent_change_id or "",
            "rewrite_count": r.rewrite_count,
            "history_length": len(r.previous_shas_json or []) + 1,
            "is_divergent": r.is_divergent,
            "description": r.description,
        }
        for r in rows
    ]


@router.get("")
def list_change_id_records(
    repo_id: str | None = Query(default=None),
    is_divergent: bool | None = Query(default=None),
    parent_change_id: str | None = Query(default=None),
    min_rewrites: int | None = Query(default=None, ge=0),
    has_history: bool | None = Query(default=None),
    q: str | None = Query(default=None),
    sort: Literal["updated_desc", "rewrites_desc", "change_asc"] = Query(default="updated_desc"),
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ChangeIdRecord)
    if repo_id:
        stmt = stmt.where(ChangeIdRecord.repo_id == repo_id)
    if is_divergent is not None:
        stmt = stmt.where(ChangeIdRecord.is_divergent == is_divergent)
    if parent_change_id:
        stmt = stmt.where(ChangeIdRecord.parent_change_id == parent_change_id)
    if min_rewrites is not None:
        stmt = stmt.where(ChangeIdRecord.rewrite_count >= min_rewrites)
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                ChangeIdRecord.change_id.ilike(needle),
                ChangeIdRecord.current_sha.ilike(needle),
                ChangeIdRecord.description.ilike(needle),
            )
        )
    order_col = {
        "updated_desc": desc(ChangeIdRecord.updated_at),
        "rewrites_desc": desc(ChangeIdRecord.rewrite_count),
        "change_asc": asc(ChangeIdRecord.change_id),
    }.get(sort, desc(ChangeIdRecord.updated_at))
    page = paginate_query(db, stmt.order_by(order_col, asc(ChangeIdRecord.id)), limit=limit, offset=offset)
    items = page.items
    if has_history is True:
        items = [r for r in items if len(r.previous_shas_json or []) > 0]
    elif has_history is False:
        items = [r for r in items if len(r.previous_shas_json or []) == 0]
    serialized = []
    for rec in items:
        row_dict = map_change_id(rec)
        row_dict["reverse_hex_valid"] = bool(_REV_HEX_RE.match(rec.change_id))
        serialized.append(row_dict)
    return {"items": serialized, "total": page.total, "limit": page.limit, "offset": page.offset, "has_more": page.has_more}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_change_id_record(
    payload: ChangeIdRecordCreate = Body(default_factory=ChangeIdRecordCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = ensure_repo_or_404(db, payload.repo_id)
    cid = (payload.change_id or generate_change_id(secrets.token_hex(8))).strip().lower()[:32]
    if payload.parent_change_id and payload.parent_change_id.strip().lower() == cid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="change_id cannot be its own parent")
    existing = db.execute(
        select(ChangeIdRecord).where(ChangeIdRecord.repo_id == repo.id, ChangeIdRecord.change_id == cid)
    ).scalars().first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"ChangeId '{cid}' already exists in repository '{repo.id}'",
        )
    sha = (payload.current_sha or _synth_sha(f"jj:{repo.id}:{cid}:{secrets.token_hex(4)}")).strip().lower()[:64]
    parent_cid = payload.parent_change_id.strip().lower()[:32] if payload.parent_change_id else None
    record = ChangeIdRecord(
        repo_id=repo.id,
        change_id=cid,
        current_sha=sha,
        previous_shas_json=list(payload.previous_shas_json or []),
        parent_change_id=parent_cid,
        description=(payload.description or f"Change {cid}")[:280],
        rewrite_count=payload.rewrite_count,
        is_divergent=payload.is_divergent,
    )
    db.add(record)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Duplicate change_id in repository") from exc
    record_chain_audit_entry(
        db,
        org_id=repo.org_id,
        action="change_id.create",
        resource_type="change_id_record",
        resource_id=record.id,
        payload={"change_id": cid, "current_sha": sha, "parent_change_id": parent_cid},
    )
    db.commit()
    db.refresh(record)
    out = map_change_id(record)
    out["reverse_hex_valid"] = bool(_REV_HEX_RE.match(record.change_id))
    return out


@router.get("/stats")
def get_change_id_stats(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ChangeIdRecord)
    if repo_id:
        ensure_repo_or_404(db, repo_id)
        stmt = stmt.where(ChangeIdRecord.repo_id == repo_id)
    records = list(db.execute(stmt).scalars().all())
    cid_set = {r.change_id for r in records}
    total = len(records)
    divergent = sum(1 for r in records if r.is_divergent)
    roots = sum(1 for r in records if not r.parent_change_id)
    orphans = sum(1 for r in records if r.parent_change_id and r.parent_change_id not in cid_set)
    rewrites = [r.rewrite_count for r in records]
    hist_lens = [len(r.previous_shas_json or []) + 1 for r in records]
    reverse_valid = sum(1 for r in records if _REV_HEX_RE.match(r.change_id))
    churn_bands: Counter[str] = Counter()
    for cnt in rewrites:
        band = "stable" if cnt == 0 else ("low" if cnt <= 3 else ("moderate" if cnt <= 9 else "high"))
        churn_bands[band] += 1
    return {
        "repo_id": repo_id,
        "total_records": total,
        "divergent_count": divergent,
        "root_count": roots,
        "orphan_count": orphans,
        "reverse_hex_compliant": reverse_valid,
        "avg_rewrite_count": round(sum(rewrites) / total, 2) if total else 0.0,
        "max_rewrite_count": max(rewrites, default=0),
        "avg_history_length": round(sum(hist_lens) / total, 2) if total else 0.0,
        "churn_bands": dict(churn_bands),
    }


@router.get("/export", response_model=None)
def export_change_ids(
    fmt: Literal["json", "jsonl", "csv"] = Query(default="json", alias="format"),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    stmt = select(ChangeIdRecord)
    if repo_id:
        stmt = stmt.where(ChangeIdRecord.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(asc(ChangeIdRecord.change_id)).limit(1000)).scalars().all())
    if fmt == "csv":
        name = sanitize_export_filename(f"change_ids_{repo_id or 'all'}.csv")
        return Response(
            content=rows_to_csv_bytes(_change_rows_for_csv(rows), fieldnames=_CHANGE_CSV_HEADERS),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )
    if fmt == "jsonl":
        name = sanitize_export_filename(f"change_ids_{repo_id or 'all'}.jsonl", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(_change_rows_for_csv(rows)),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )
    return {"record_count": len(rows), "items": [map_change_id(r) for r in rows]}


@router.get("/export.csv", response_model=None)
def export_change_ids_csv(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(ChangeIdRecord)
    if repo_id:
        stmt = stmt.where(ChangeIdRecord.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(asc(ChangeIdRecord.change_id)).limit(2000)).scalars().all())
    payload = rows_to_csv_bytes(_change_rows_for_csv(rows), fieldnames=_CHANGE_CSV_HEADERS)
    safe = sanitize_export_filename(f"change_ids_{repo_id or 'lineage'}.csv")
    return Response(content=payload, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{safe}"'})


@router.get("/divergences")
def inspect_change_id_divergences(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ChangeIdRecord)
    if repo_id:
        ensure_repo_or_404(db, repo_id)
        stmt = stmt.where(ChangeIdRecord.repo_id == repo_id)
    records = list(db.execute(stmt).scalars().all())
    anomalies = detect_change_id_divergences(records)
    return {
        "scanned": len(records),
        "anomaly_count": len(anomalies),
        "critical_count": sum(1 for a in anomalies if a["severity"] == "critical"),
        "anomalies": anomalies,
    }


@router.get("/roots")
def list_change_id_roots(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ChangeIdRecord)
    if repo_id:
        stmt = stmt.where(ChangeIdRecord.repo_id == repo_id)
    records = list(db.execute(stmt).scalars().all())
    roots = [r for r in records if not r.parent_change_id]
    payload: list[dict[str, Any]] = []
    for root in sorted(roots, key=lambda x: x.change_id):
        descendants = _collect_descendants(records, root.change_id)
        item = map_change_id(root)
        item["descendant_count"] = len(descendants)
        item["max_subtree_depth"] = max((d["depth"] for d in descendants), default=0)
        payload.append(item)
    return {"root_count": len(payload), "roots": payload}


@router.get("/orphans")
def find_orphan_change_ids(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ChangeIdRecord)
    if repo_id:
        stmt = stmt.where(ChangeIdRecord.repo_id == repo_id)
    records = list(db.execute(stmt).scalars().all())
    known_by_repo: dict[str, set[str]] = {}
    for rec in records:
        known_by_repo.setdefault(rec.repo_id, set()).add(rec.change_id)
    orphans = [
        {**map_change_id(rec), "missing_parent": rec.parent_change_id}
        for rec in records
        if rec.parent_change_id and rec.parent_change_id not in known_by_repo.get(rec.repo_id, set())
    ]
    return {"orphan_count": len(orphans), "orphans": orphans}


@router.get("/churn-leaders")
def get_rewrite_churn_leaders(
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ChangeIdRecord)
    if repo_id:
        stmt = stmt.where(ChangeIdRecord.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(ChangeIdRecord.rewrite_count)).limit(limit)).scalars().all())
    leaders = []
    for row in rows:
        item = map_change_id(row)
        item["churn_severity"] = "high" if row.rewrite_count >= 10 else ("medium" if row.rewrite_count >= 4 else "low")
        leaders.append(item)
    return {"count": len(leaders), "leaders": leaders}


@router.get("/by-sha/{sha}")
def lookup_change_by_sha(
    sha: str,
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    needle = sha.strip().lower()
    if len(needle) < 4:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="SHA prefix must be at least 4 characters")
    stmt = select(ChangeIdRecord)
    if repo_id:
        stmt = stmt.where(ChangeIdRecord.repo_id == repo_id)
    records = list(db.execute(stmt).scalars().all())
    matches: list[dict[str, Any]] = []
    for rec in records:
        if rec.current_sha.lower().startswith(needle):
            matches.append({**map_change_id(rec), "match_kind": "current_sha"})
        elif any(prev.lower().startswith(needle) for prev in (rec.previous_shas_json or [])):
            matches.append({**map_change_id(rec), "match_kind": "historical_sha"})
    return {"sha_prefix": needle, "match_count": len(matches), "matches": matches}


@router.post("/validate-lineage")
def validate_repo_lineage_graph(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ChangeIdRecord)
    if repo_id:
        ensure_repo_or_404(db, repo_id)
        stmt = stmt.where(ChangeIdRecord.repo_id == repo_id)
    records = list(db.execute(stmt).scalars().all())
    cycles: list[str] = []
    for rec in records:
        scoped = [r for r in records if r.repo_id == rec.repo_id]
        if _would_create_parent_cycle(scoped, rec.change_id, rec.parent_change_id):
            cycles.append(rec.change_id)
    anomalies = detect_change_id_divergences(records)
    return {
        "valid": len(cycles) == 0,
        "checked_records": len(records),
        "cycle_change_ids": sorted(set(cycles)),
        "anomaly_count": len(anomalies),
        "anomalies": anomalies,
    }


@router.post("/bulk-resolve-divergence")
def bulk_resolve_change_divergence(
    payload: BulkResolveDivergencePayload,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = list(db.execute(select(ChangeIdRecord).where(ChangeIdRecord.id.in_(payload.record_ids))).scalars().all())
    resolved_ids: list[str] = []
    for rec in rows:
        if rec.is_divergent:
            rec.is_divergent = False
            rec.description = f"{rec.description} [{payload.note}]"[:280]
            resolved_ids.append(rec.id)
    if resolved_ids:
        record_chain_audit_entry(
            db,
            org_id=_repo_org_for_change(db, rows[0].repo_id),
            action="change_id.bulk_resolve_divergence",
            resource_type="change_id_record",
            resource_id=resolved_ids[0],
            payload={"resolved_count": len(resolved_ids), "note": payload.note},
        )
    db.commit()
    return {"checked": len(rows), "resolved_count": len(resolved_ids), "resolved_ids": resolved_ids}


@router.post("/generate-batch", status_code=status.HTTP_201_CREATED)
def generate_chained_change_ids(
    payload: BatchGenerateChangeIdsPayload,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = ensure_repo_or_404(db, payload.repo_id)
    created: list[ChangeIdRecord] = []
    prev_cid: str | None = None
    for idx in range(1, payload.count + 1):
        cid = generate_change_id(f"{repo.id}:{secrets.token_hex(6)}:{idx}")
        sha = _synth_sha(f"batch:{repo.id}:{cid}:{idx}")
        rec = ChangeIdRecord(
            repo_id=repo.id,
            change_id=cid,
            current_sha=sha,
            previous_shas_json=[],
            parent_change_id=prev_cid if payload.chain_parents else None,
            description=f"{payload.prefix_label} #{idx}"[:280],
            rewrite_count=0,
            is_divergent=False,
        )
        db.add(rec)
        created.append(rec)
        prev_cid = cid
    db.commit()
    for item in created:
        db.refresh(item)
    return {"repo_id": repo.id, "created_count": len(created), "items": [map_change_id(c) for c in created]}


@router.post("/simulate-amend")
def simulate_change_amend(payload: SimulateAmendPayload) -> dict[str, Any]:
    projected_prev = list(payload.previous_shas)
    if payload.current_sha != payload.new_sha:
        projected_prev.append(payload.current_sha)
        next_rewrites = payload.rewrite_count + 1
    else:
        next_rewrites = payload.rewrite_count
    churn_flag = next_rewrites >= 10
    return {
        "changed": payload.current_sha != payload.new_sha,
        "new_current_sha": payload.new_sha,
        "projected_previous_shas": projected_prev,
        "projected_rewrite_count": next_rewrites,
        "churn_warning": churn_flag,
    }


@router.get("/{record_id}")
def get_change_id_record(record_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    rec = _fetch_change_or_404(db, record_id)
    repo_records = list(db.execute(select(ChangeIdRecord).where(ChangeIdRecord.repo_id == rec.repo_id)).scalars().all())
    lineage = build_change_id_lineage(repo_records, rec.change_id)
    children = [r.change_id for r in repo_records if r.parent_change_id == rec.change_id]
    data = map_change_id(rec)
    data["lineage_depth"] = max(0, len(lineage) - 1)
    data["direct_children"] = sorted(children)
    data["reverse_hex_valid"] = bool(_REV_HEX_RE.match(rec.change_id))
    return data


@router.patch("/{record_id}")
def update_change_id_record(
    record_id: str,
    payload: ChangeIdRecordUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = _fetch_change_or_404(db, record_id)
    scoped = list(db.execute(select(ChangeIdRecord).where(ChangeIdRecord.repo_id == rec.repo_id)).scalars().all())
    if "parent_change_id" in payload.model_fields_set:
        candidate = payload.parent_change_id.strip().lower() if payload.parent_change_id else None
        if _would_create_parent_cycle(scoped, rec.change_id, candidate):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Reparenting '{rec.change_id}' to '{candidate}' would introduce a lineage cycle",
            )
        rec.parent_change_id = candidate
    if payload.current_sha is not None:
        next_sha = payload.current_sha.strip().lower()[:64]
        if next_sha and next_sha != rec.current_sha:
            history = list(rec.previous_shas_json or [])
            history.append(rec.current_sha)
            rec.previous_shas_json = history
            rec.current_sha = next_sha
            rec.rewrite_count += 1
    if payload.description is not None:
        rec.description = payload.description.strip()[:280]
    if payload.is_divergent is not None:
        rec.is_divergent = payload.is_divergent
    record_chain_audit_entry(
        db,
        org_id=_repo_org_for_change(db, rec.repo_id),
        action="change_id.update",
        resource_type="change_id_record",
        resource_id=rec.id,
        payload={"rewrite_count": rec.rewrite_count, "is_divergent": rec.is_divergent},
    )
    db.commit()
    db.refresh(rec)
    return map_change_id(rec)


@router.delete("/{record_id}")
def delete_change_id_record(
    record_id: str,
    reparent_children: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = _fetch_change_or_404(db, record_id)
    org_id = _repo_org_for_change(db, rec.repo_id)
    reparented = 0
    if reparent_children:
        children = list(
            db.execute(
                select(ChangeIdRecord).where(
                    ChangeIdRecord.repo_id == rec.repo_id,
                    ChangeIdRecord.parent_change_id == rec.change_id,
                )
            ).scalars().all()
        )
        for child in children:
            child.parent_change_id = rec.parent_change_id
            reparented += 1
    cid = rec.change_id
    db.delete(rec)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="change_id.delete",
        resource_type="change_id_record",
        resource_id=record_id,
        payload={"change_id": cid, "reparented_children": reparented},
    )
    db.commit()
    return {"deleted": True, "id": record_id, "change_id": cid, "reparented_children": reparented}


@router.get("/{record_id}/lineage")
def trace_change_id_lineage(record_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    rec = _fetch_change_or_404(db, record_id)
    scoped = list(db.execute(select(ChangeIdRecord).where(ChangeIdRecord.repo_id == rec.repo_id)).scalars().all())
    ancestors = build_change_id_lineage(scoped, rec.change_id)
    descendants = _collect_descendants(scoped, rec.change_id)
    return {
        "change_id": rec.change_id,
        "ancestor_depth": max(0, len(ancestors) - 1),
        "ancestors": ancestors,
        "descendant_count": len(descendants),
        "descendants": descendants,
    }


@router.get("/{record_id}/descendants")
def get_change_id_descendants(record_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    rec = _fetch_change_or_404(db, record_id)
    scoped = list(db.execute(select(ChangeIdRecord).where(ChangeIdRecord.repo_id == rec.repo_id)).scalars().all())
    descendants = _collect_descendants(scoped, rec.change_id)
    return {"root_change_id": rec.change_id, "descendant_count": len(descendants), "descendants": descendants}


@router.post("/{record_id}/amend")
def amend_change_id(
    record_id: str,
    payload: AmendChangePayload = Body(default_factory=AmendChangePayload),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = _fetch_change_or_404(db, record_id)
    candidate_sha = (payload.new_sha or _synth_sha(f"amend:{rec.change_id}:{rec.rewrite_count}:{secrets.token_hex(4)}")).strip().lower()[:64]
    if not _SHA_HEX_RE.match(candidate_sha):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="new_sha must be 7..64 hex characters")
    if candidate_sha == rec.current_sha:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="new_sha matches current_sha; nothing to amend")
    history = list(rec.previous_shas_json or [])
    history.append(rec.current_sha)
    old_sha = rec.current_sha
    rec.previous_shas_json = history
    rec.current_sha = candidate_sha
    rec.rewrite_count += 1
    if payload.description is not None:
        rec.description = payload.description.strip()[:280]
    record_chain_audit_entry(
        db,
        org_id=_repo_org_for_change(db, rec.repo_id),
        action="change_id.amend",
        resource_type="change_id_record",
        resource_id=rec.id,
        payload={"change_id": rec.change_id, "from_sha": old_sha, "to_sha": candidate_sha, "reason": payload.reason},
    )
    db.commit()
    db.refresh(rec)
    out = map_change_id(rec)
    out["amended_from_sha"] = old_sha
    return out


@router.post("/{record_id}/reparent")
def reparent_change_id(
    record_id: str,
    payload: ReparentChangePayload,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = _fetch_change_or_404(db, record_id)
    new_parent = payload.new_parent_change_id.strip().lower() if payload.new_parent_change_id else None
    scoped = list(db.execute(select(ChangeIdRecord).where(ChangeIdRecord.repo_id == rec.repo_id)).scalars().all())
    if _would_create_parent_cycle(scoped, rec.change_id, new_parent):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cycle detected: cannot reparent '{rec.change_id}' under '{new_parent}'",
        )
    old_parent = rec.parent_change_id
    rec.parent_change_id = new_parent
    record_chain_audit_entry(
        db,
        org_id=_repo_org_for_change(db, rec.repo_id),
        action="change_id.reparent",
        resource_type="change_id_record",
        resource_id=rec.id,
        payload={"change_id": rec.change_id, "from_parent": old_parent, "to_parent": new_parent},
    )
    db.commit()
    db.refresh(rec)
    out = map_change_id(rec)
    out["previous_parent_change_id"] = old_parent
    return out


@router.post("/{record_id}/flag-divergent")
def flag_change_divergent(
    record_id: str,
    payload: FlagDivergencePayload = Body(default_factory=FlagDivergencePayload),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = _fetch_change_or_404(db, record_id)
    rec.is_divergent = True
    if payload.conflicting_sha:
        history = list(rec.previous_shas_json or [])
        conflict = payload.conflicting_sha.strip().lower()[:64]
        if conflict not in history and conflict != rec.current_sha:
            history.append(conflict)
            rec.previous_shas_json = history
    record_chain_audit_entry(
        db,
        org_id=_repo_org_for_change(db, rec.repo_id),
        action="change_id.flag_divergent",
        resource_type="change_id_record",
        resource_id=rec.id,
        payload={"change_id": rec.change_id, "reason": payload.reason},
    )
    db.commit()
    db.refresh(rec)
    return map_change_id(rec)


@router.post("/{record_id}/resolve-divergence")
def resolve_change_divergent(
    record_id: str,
    payload: ResolveDivergencePayload = Body(default_factory=ResolveDivergencePayload),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = _fetch_change_or_404(db, record_id)
    if not rec.is_divergent:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"ChangeId '{rec.change_id}' is not currently marked divergent",
        )
    if payload.winning_sha:
        winner = payload.winning_sha.strip().lower()[:64]
        if winner != rec.current_sha:
            history = list(rec.previous_shas_json or [])
            history.append(rec.current_sha)
            rec.previous_shas_json = history
            rec.current_sha = winner
            rec.rewrite_count += 1
    rec.is_divergent = False
    record_chain_audit_entry(
        db,
        org_id=_repo_org_for_change(db, rec.repo_id),
        action="change_id.resolve_divergence",
        resource_type="change_id_record",
        resource_id=rec.id,
        payload={"winning_sha": rec.current_sha, "note": payload.resolution_note},
    )
    db.commit()
    db.refresh(rec)
    return map_change_id(rec)


@router.get("/{record_id}/audit")
def get_change_id_audit(record_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    _fetch_change_or_404(db, record_id)
    records = list(
        db.execute(
            select(AuditLog)
            .where(AuditLog.resource_type == "change_id_record", AuditLog.resource_id == record_id)
            .order_by(desc(AuditLog.sequence))
        ).scalars().all()
    )
    return {
        "record_id": record_id,
        "count": len(records),
        "trail": [
            {"seq": x.sequence, "event": x.action, "actor": x.actor_label, "data": dict(x.payload_json or {}), "digest": x.entry_hash}
            for x in records
        ],
    }
