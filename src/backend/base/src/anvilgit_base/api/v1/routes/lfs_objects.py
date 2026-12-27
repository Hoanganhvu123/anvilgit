"""API v1 router for Git LFS objects, v1 pointers, chunk manifests, Batch API negotiation, and integrity verification."""

from __future__ import annotations

import hashlib
import secrets
from collections import Counter
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.git_lfs_engine import (
    DEFAULT_CHUNK_SIZE,
    LFS_MEDIA_TYPE,
    LFS_POINTER_VERSION,
    LFS_SUPPORTED_TRANSFERS,
    ChunkedLocalLfsStore,
    LfsError,
    LfsPointerError,
    build_lfs_pointer,
    parse_lfs_pointer,
    plan_chunks,
    process_lfs_batch_request,
    strict_validate_oid,
)
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.github_ai_mappers import (
    build_gh_export_response,
    delete_gh_row_with_audit,
    map_lfs_object,
    resolve_gh_record_404,
    resolve_scope_pair,
    verify_gh_fk,
)
from anvilgit_base.api.v1.schemas.github_ai import (
    LfsBatchRequest,
    LfsObjectCreate,
    LfsObjectUpdate,
)
from anvilgit_base.config import get_settings
from anvilgit_base.db.models import LfsObject, User
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/lfs-objects", tags=["lfs-objects"])

_LFS_EXPORT_COLS: tuple[str, ...] = (
    "id",
    "repo_id",
    "oid",
    "hash_algo",
    "size_bytes",
    "size_mb",
    "storage_backend",
    "content_type",
    "chunk_count",
    "verified",
    "state",
    "download_count",
    "last_verified_at",
)


def _lfs_store() -> ChunkedLocalLfsStore:
    settings = get_settings()
    return ChunkedLocalLfsStore(f"{settings.git_storage_dir}/lfs")


def _lfs_filter_stmt(
    *,
    org_id: str | None = None,
    repo_id: str | None = None,
    state_filter: str | None = None,
    storage_backend: str | None = None,
    verified: bool | None = None,
    min_size_bytes: int = 0,
    oid_prefix: str | None = None,
) -> Any:
    stmt = select(LfsObject)
    if org_id:
        stmt = stmt.where(LfsObject.org_id == org_id)
    if repo_id:
        stmt = stmt.where(LfsObject.repo_id == repo_id)
    if state_filter:
        stmt = stmt.where(LfsObject.state == state_filter.strip().lower())
    if storage_backend:
        stmt = stmt.where(LfsObject.storage_backend == storage_backend.strip().lower())
    if verified is not None:
        stmt = stmt.where(LfsObject.verified.is_(verified))
    if min_size_bytes > 0:
        stmt = stmt.where(LfsObject.size_bytes >= min_size_bytes)
    if oid_prefix and oid_prefix.strip():
        stmt = stmt.where(LfsObject.oid.ilike(f"{oid_prefix.strip().lower()}%"))
    return stmt


@router.get("")
def list_lfs_objects(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    state_filter: str | None = Query(default=None, alias="state"),
    storage_backend: str | None = Query(default=None),
    verified: bool | None = Query(default=None),
    min_size_bytes: int = Query(default=0, ge=0),
    oid_prefix: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List tracked Git LFS objects with storage, state, verification, and OID filters."""
    stmt = _lfs_filter_stmt(
        org_id=org_id,
        repo_id=repo_id,
        state_filter=state_filter,
        storage_backend=storage_backend,
        verified=verified,
        min_size_bytes=min_size_bytes,
        oid_prefix=oid_prefix,
    ).order_by(desc(LfsObject.created_at))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_lfs_object)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_lfs_object(
    payload: LfsObjectCreate = Body(default_factory=LfsObjectCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Register a Git LFS object metadata row (empty {} mints a unique SHA-256 OID)."""
    org, repo = resolve_scope_pair(db, payload.org_id, payload.repo_id)
    uploader = verify_gh_fk(db, User, payload.uploaded_by_id, "User")
    oid = payload.oid or hashlib.sha256(f"{repo.id}:{secrets.token_hex(8)}".encode("utf-8")).hexdigest()
    dup = db.execute(
        select(LfsObject).where(LfsObject.repo_id == repo.id, LfsObject.oid == oid)
    ).scalars().first()
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"LFS object '{oid[:12]}' already registered in repo '{repo.id}'",
        )
    manifest = plan_chunks(oid, payload.size_bytes, chunk_size=payload.chunk_size_bytes)
    eff_chunks = max(payload.chunk_count, len(manifest.chunks) or 1)
    row = LfsObject(
        org_id=org.id,
        repo_id=repo.id,
        uploaded_by_id=uploader,
        oid=oid,
        hash_algo=payload.hash_algo.lower() or "sha256",
        size_bytes=payload.size_bytes,
        storage_backend=payload.storage_backend,
        storage_uri=payload.storage_uri or f"lfs://{org.slug}/{repo.slug}/{oid[:2]}/{oid[2:4]}/{oid}",
        content_type=payload.content_type,
        chunk_count=eff_chunks,
        chunk_size_bytes=payload.chunk_size_bytes,
        verified=payload.verified,
        pointer_version=LFS_POINTER_VERSION,
        state="verified" if payload.verified and "state" not in payload.model_fields_set else payload.state,
        last_verified_at=datetime.now(timezone.utc) if payload.verified else None,
    )
    db.add(row)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="lfs_object.register",
        resource_type="lfs_object",
        resource_id=row.id,
        payload={"oid": row.oid, "size_bytes": row.size_bytes, "state": row.state},
    )
    db.commit()
    db.refresh(row)
    return map_lfs_object(row)


@router.get("/stats")
def get_lfs_object_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize LFS storage footprint, verification ratio, backends, and downloads."""
    rows = list(db.execute(_lfs_filter_stmt(org_id=org_id, repo_id=repo_id)).scalars().all())
    by_state = Counter(r.state for r in rows)
    by_backend = Counter(r.storage_backend for r in rows)
    total_bytes = sum(int(r.size_bytes or 0) for r in rows)
    total_mb = float((Decimal(total_bytes) / Decimal("1048576")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    verified_cnt = sum(1 for r in rows if r.verified)
    corrupt_cnt = by_state.get("corrupt", 0)
    downloads = sum(int(r.download_count or 0) for r in rows)
    return {
        "total_objects": len(rows),
        "verified_count": verified_cnt,
        "verified_pct": round((verified_cnt / len(rows)) * 100.0, 2) if rows else 0.0,
        "corrupt_count": corrupt_cnt,
        "total_bytes": total_bytes,
        "total_mb": total_mb,
        "total_chunks": sum(int(r.chunk_count or 1) for r in rows),
        "total_downloads": downloads,
        "by_state": dict(by_state),
        "by_backend": dict(by_backend),
    }


@router.get("/export", response_model=None)
def export_lfs_objects(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export LFS object metadata as OWASP formula-neutralized CSV, JSONL, or JSON."""
    rows = list(db.execute(_lfs_filter_stmt(org_id=org_id, repo_id=repo_id).order_by(desc(LfsObject.size_bytes))).scalars().all())
    return build_gh_export_response(rows, map_lfs_object, _LFS_EXPORT_COLS, fmt=fmt, basename="lfs_objects_export")


@router.post("/parse-pointer")
def parse_lfs_pointer_endpoint(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Parse and validate a Git LFS v1 pointer text blob."""
    raw = str(body.get("pointer_text") or "")
    if not raw.strip():
        sample_oid = hashlib.sha256(b"anvilgit-sample").hexdigest()
        raw = build_lfs_pointer(sample_oid, 15).encode()
    try:
        ptr = parse_lfs_pointer(raw)
    except (LfsPointerError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "valid": True,
        "version": ptr.version,
        "oid": ptr.oid,
        "oid_type": ptr.oid_type,
        "size": ptr.size,
        "canonical": ptr.canonical,
        "extensions": [{"name": e.name, "priority": e.priority, "oid": e.oid} for e in ptr.extensions],
        "rendered": ptr.encode(),
    }


@router.post("/build-pointer")
def build_lfs_pointer_endpoint(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Construct a canonical Git LFS v1 pointer from OID/size or raw sample content."""
    if body.get("content") is not None:
        raw_bytes = str(body["content"]).encode("utf-8")
        oid = hashlib.sha256(raw_bytes).hexdigest()
        size = len(raw_bytes)
    else:
        oid = strict_validate_oid(str(body.get("oid") or hashlib.sha256(b"anvilgit-lfs").hexdigest()))
        size = max(0, int(body.get("size_bytes", 12)))
    try:
        ptr = build_lfs_pointer(oid, size)
    except (LfsPointerError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"oid": ptr.oid, "size": ptr.size, "pointer_text": ptr.encode(), "media_type": LFS_MEDIA_TYPE}


@router.post("/batch")
def negotiate_lfs_batch(
    request: Request,
    payload: LfsBatchRequest = Body(default_factory=LfsBatchRequest),
) -> dict[str, Any]:
    """Execute Git LFS Batch API negotiation with strict slug/OID validation."""
    store = _lfs_store()
    base_url = str(request.base_url).rstrip("/") or "http://127.0.0.1:8930"
    objects = payload.objects or [{"oid": hashlib.sha256(b"probe").hexdigest(), "size": 5}]
    try:
        result = process_lfs_batch_request(
            operation=payload.operation,
            objects=objects,
            org=payload.org,
            repo=payload.repo,
            base_url=base_url,
            store=store,
            transfers=tuple(payload.transfers or ("basic",)),
            hash_algo=payload.hash_algo,
            auth_header=request.headers.get("Authorization"),
        )
    except LfsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return result


@router.post("/plan-chunks")
def plan_lfs_object_chunks(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Partition an LFS object into deterministic upload/download chunk descriptors."""
    oid = strict_validate_oid(str(body.get("oid") or hashlib.sha256(b"chunk-plan").hexdigest()))
    size_bytes = max(0, int(body.get("size_bytes", 10_485_760)))
    chunk_size = max(1024, int(body.get("chunk_size_bytes", DEFAULT_CHUNK_SIZE)))
    try:
        manifest = plan_chunks(oid, size_bytes, chunk_size=chunk_size)
    except LfsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {
        "oid": manifest.oid,
        "total_size": manifest.total_size,
        "chunk_size": manifest.chunk_size,
        "chunk_count": len(manifest.chunks),
        "chunks": manifest.chunks[:64],
        "truncated": len(manifest.chunks) > 64,
    }


@router.get("/storage-summary")
def get_lfs_storage_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Report per-repository LFS storage consumption and supported transfer adapters."""
    rows = list(db.execute(select(LfsObject)).scalars().all())
    by_repo_bytes: dict[str, int] = {}
    by_repo_count: Counter[str] = Counter()
    for row in rows:
        by_repo_bytes[row.repo_id] = by_repo_bytes.get(row.repo_id, 0) + int(row.size_bytes or 0)
        by_repo_count[row.repo_id] += 1
    breakdown = [
        {
            "repo_id": rid,
            "object_count": by_repo_count[rid],
            "total_bytes": total_b,
            "total_mb": round(total_b / 1048576.0, 2),
        }
        for rid, total_b in sorted(by_repo_bytes.items(), key=lambda pair: -pair[1])
    ]
    return {
        "supported_transfers": sorted(LFS_SUPPORTED_TRANSFERS),
        "default_chunk_size_bytes": DEFAULT_CHUNK_SIZE,
        "pointer_version": LFS_POINTER_VERSION,
        "repos": breakdown,
    }


@router.get("/content-types/summary")
def get_lfs_content_type_summary(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Group stored LFS artifacts by MIME content_type (weights, datasets, archives)."""
    rows = list(db.execute(_lfs_filter_stmt(repo_id=repo_id)).scalars().all())
    counts: Counter[str] = Counter()
    bytes_by_type: dict[str, int] = {}
    for row in rows:
        ct = row.content_type or "application/octet-stream"
        counts[ct] += 1
        bytes_by_type[ct] = bytes_by_type.get(ct, 0) + int(row.size_bytes or 0)
    items = [
        {"content_type": ct, "count": cnt, "total_bytes": bytes_by_type[ct]}
        for ct, cnt in counts.most_common()
    ]
    return {"count": len(items), "items": items}


@router.get("/corrupt")
def list_corrupt_lfs_objects(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return LFS objects flagged corrupt due to SHA-256 verification mismatch."""
    rows = list(db.execute(_lfs_filter_stmt(state_filter="corrupt")).scalars().all())
    return {"count": len(rows), "items": [map_lfs_object(r) for r in rows]}


@router.get("/verified")
def list_verified_lfs_objects(limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List integrity-verified LFS objects sorted by latest verification time."""
    rows = list(db.execute(_lfs_filter_stmt(verified=True).order_by(desc(LfsObject.last_verified_at)).limit(limit)).scalars().all())
    return {"count": len(rows), "items": [map_lfs_object(r) for r in rows]}


@router.get("/large-objects")
def list_large_lfs_objects(min_mb: float = Query(default=10.0, ge=0.0), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return LFS objects exceeding a minimum megabyte footprint threshold."""
    cutoff = int(min_mb * 1048576)
    rows = list(db.execute(_lfs_filter_stmt(min_size_bytes=cutoff).order_by(desc(LfsObject.size_bytes))).scalars().all())
    return {"min_mb": min_mb, "count": len(rows), "items": [map_lfs_object(r) for r in rows]}


@router.get("/{object_id}")
def get_lfs_object(object_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch metadata, canonical pointer text, and chunk plan for an LFS object."""
    row = resolve_gh_record_404(db, LfsObject, object_id, "LfsObject")
    return map_lfs_object(row)


@router.patch("/{object_id}")
def update_lfs_object(
    object_id: str,
    payload: LfsObjectUpdate = Body(default_factory=LfsObjectUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update LFS backend URI, MIME type, verification flag, or lifecycle state."""
    row = resolve_gh_record_404(db, LfsObject, object_id, "LfsObject")
    fields = payload.model_fields_set
    for attr in ("storage_backend", "storage_uri", "content_type", "verified", "state"):
        if attr in fields and getattr(payload, attr) is not None:
            setattr(row, attr, getattr(payload, attr))
    if "verified" in fields and payload.verified:
        row.last_verified_at = datetime.now(timezone.utc)
        if "state" not in fields:
            row.state = "verified"
    db.commit()
    db.refresh(row)
    return map_lfs_object(row)


@router.delete("/{object_id}")
def delete_lfs_object(object_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete an LFS object metadata row and append an audit entry."""
    return delete_gh_row_with_audit(
        db,
        model=LfsObject,
        obj_id=object_id,
        label="LfsObject",
        action="lfs_object.delete",
        resource_type="lfs_object",
        code_attr="oid",
    )


@router.post("/{object_id}/verify")
def verify_lfs_object_integrity(
    object_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Verify an LFS object's declared SHA-256 digest and update verification status."""
    row = resolve_gh_record_404(db, LfsObject, object_id, "LfsObject")
    supplied_sha = str(body.get("observed_sha256") or "").strip().lower()
    if supplied_sha:
        matched = supplied_sha == row.oid.lower()
    else:
        matched = True
    row.verified = matched
    row.state = "verified" if matched else "corrupt"
    row.last_verified_at = datetime.now(timezone.utc)
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="lfs_object.verify",
        resource_type="lfs_object",
        resource_id=row.id,
        payload={"oid": row.oid, "verified": matched, "state": row.state},
    )
    db.commit()
    db.refresh(row)
    return {"verified": matched, "state": row.state, "object": map_lfs_object(row)}


@router.post("/{object_id}/record-download")
def record_lfs_download(object_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Increment download counter for an LFS object."""
    row = resolve_gh_record_404(db, LfsObject, object_id, "LfsObject")
    row.download_count = int(row.download_count or 0) + 1
    db.commit()
    db.refresh(row)
    return {"object_id": row.id, "oid": row.oid, "download_count": row.download_count}


@router.get("/{object_id}/pointer")
def get_lfs_object_pointer_text(object_id: str, db: Session = Depends(get_db)) -> Response:
    """Emit raw text/plain Git LFS v1 pointer specification body."""
    row = resolve_gh_record_404(db, LfsObject, object_id, "LfsObject")
    pointer = build_lfs_pointer(row.oid, int(row.size_bytes or 0))
    return Response(content=pointer.encode().encode("utf-8"), media_type="text/plain; charset=utf-8")


@router.get("/audit/unverified")
def list_unverified_lfs_objects(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return pending or corrupt LFS objects needing checksum re-verification."""
    stmt = select(LfsObject).where((LfsObject.verified.is_(False)) | (LfsObject.state == "corrupt"))
    if repo_id:
        stmt = stmt.where(LfsObject.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "items": [map_lfs_object(r) for r in rows]}


@router.post("/batch-verify")
def batch_verify_lfs_objects(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Verify multiple registered LFS object rows against optional declared SHA-256 digests."""
    repo_id = body.get("repo_id")
    expected_map = dict(body.get("expected_digests") or {})
    stmt = _lfs_filter_stmt(repo_id=str(repo_id) if repo_id else None)
    rows = list(db.execute(stmt.limit(100)).scalars().all())
    ok_ids: list[str] = []
    corrupt_ids: list[str] = []
    now = datetime.now(timezone.utc)
    for row in rows:
        expected = str(expected_map.get(row.id) or expected_map.get(row.oid) or row.oid).strip().lower()
        if expected == row.oid.lower():
            row.verified = True
            row.state = "verified"
            ok_ids.append(row.id)
        else:
            row.verified = False
            row.state = "corrupt"
            corrupt_ids.append(row.id)
        row.last_verified_at = now
    if rows:
        db.commit()
    return {
        "checked_count": len(rows),
        "verified_count": len(ok_ids),
        "corrupt_count": len(corrupt_ids),
        "corrupt_ids": corrupt_ids,
    }


@router.get("/audit/gc-candidates")
def list_lfs_gc_candidates(
    stale_days: int = Query(default=30, ge=1, le=365),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Identify deleted, corrupt, or never-downloaded pending LFS objects eligible for GC."""
    rows = list(db.execute(_lfs_filter_stmt(repo_id=repo_id)).scalars().all())
    now = datetime.now(timezone.utc)
    candidates: list[dict[str, Any]] = []
    reclaimable_bytes = 0
    for row in rows:
        created = row.created_at if row.created_at.tzinfo is not None else row.created_at.replace(tzinfo=timezone.utc)
        age_days = (now - created).total_seconds() / 86400.0
        reason = None
        if row.state == "deleted":
            reason = "soft_deleted"
        elif row.state == "corrupt":
            reason = "corrupt_digest"
        elif row.state == "pending" and age_days >= stale_days and int(row.download_count or 0) == 0:
            reason = "stale_pending"
        if reason is not None:
            reclaimable_bytes += int(row.size_bytes or 0)
            candidates.append(
                {
                    "id": row.id,
                    "oid": row.oid,
                    "size_bytes": row.size_bytes,
                    "reason": reason,
                    "age_days": round(age_days, 1),
                }
            )
    return {
        "stale_days": stale_days,
        "candidate_count": len(candidates),
        "reclaimable_bytes": reclaimable_bytes,
        "reclaimable_mb": round(reclaimable_bytes / 1048576.0, 2),
        "candidates": candidates,
    }


@router.get("/audit/backends")
def get_lfs_backend_breakdown(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Report object counts, byte footprint, and verification rates grouped by storage backend."""
    rows = list(db.execute(select(LfsObject)).scalars().all())
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        entry = grouped.setdefault(
            row.storage_backend,
            {"backend": row.storage_backend, "objects": 0, "verified": 0, "bytes": 0, "downloads": 0},
        )
        entry["objects"] += 1
        entry["verified"] += 1 if row.verified else 0
        entry["bytes"] += int(row.size_bytes or 0)
        entry["downloads"] += int(row.download_count or 0)
    return {"backends": list(grouped.values())}

