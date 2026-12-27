"""FastAPI router for CI build artifacts with SHA-256 verification, URI traversal guards, dedupe reports, and retention sweeps."""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import secrets
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import unquote, urlsplit

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.registry_mirror_engine import (
    compute_sri_sha256,
    verify_artifact_integrity,
)
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import (
    ensure_pipeline_run_or_404,
    map_artifact_record,
    record_chain_audit_entry,
)
from anvilgit_base.api.v1.schemas import ArtifactRecordCreate, ArtifactRecordUpdate
from anvilgit_base.db.models import ArtifactRecord, PipelineRun, Repository
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/artifacts", tags=["artifacts"])

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_ALLOWED_URI_SCHEMES = frozenset({"s3", "gs", "az", "oci", "file", "artifact", "https"})
_ARTIFACT_TYPES = (
    "build_bundle",
    "test_report",
    "coverage_xml",
    "sbom_spdx",
    "container_layer",
    "release_archive",
    "trace_log",
)
_RETENTION_DEFAULTS_DAYS: dict[str, int] = {
    "build_bundle": 30,
    "test_report": 14,
    "coverage_xml": 30,
    "sbom_spdx": 365,
    "container_layer": 90,
    "release_archive": 365,
    "trace_log": 7,
}
_ARTIFACT_CSV_COLUMNS = (
    "id",
    "pipeline_run_id",
    "name",
    "artifact_type",
    "digest_sha256",
    "size_bytes",
    "storage_uri",
    "expires_at",
    "is_expired",
    "created_at",
)


class ArtifactVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    content_base64: str | None = None
    content_text: str | None = None
    expected_digest_sha256: str | None = Field(default=None, max_length=64)


class ArtifactUriCheckRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    storage_uri: str = ""
    strict: bool = True


class ArtifactExpirySweepRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    pipeline_run_id: str | None = None
    artifact_type: str | None = None
    execute: bool = False
    grace_hours: int = Field(default=0, ge=0, le=720)


class BulkExtendRetentionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    artifact_ids: list[str] = Field(default_factory=list)
    artifact_type: str | None = None
    pipeline_run_id: str | None = None
    days: int = Field(default=30, ge=1, le=3650)


class SingleRetentionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    days: int | None = Field(default=None, ge=1, le=3650)
    expires_at: datetime | None = None


class DigestBatchVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    artifact_ids: list[str] = Field(default_factory=list)


class DedupePlanRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    keep_strategy: str = Field(default="oldest", pattern="^(oldest|newest)$")
    min_size_bytes: int = Field(default=0, ge=0)


class RetagArtifactTypeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    artifact_type: str = Field(min_length=1, max_length=32)
    apply_default_retention: bool = False


def _validate_safe_storage_uri(raw_uri: str, *, strict: bool = True) -> dict[str, Any]:
    uri = (raw_uri or "").strip()
    issues: list[str] = []
    if not uri:
        return {"uri": uri, "valid": True, "scheme": "", "issues": []}
    if any(ch in uri for ch in ("\x00", "\r", "\n")):
        issues.append("control_character_detected")
    decoded = unquote(unquote(uri))
    if "\\" in decoded:
        issues.append("backslash_path_separator")
    parts = [segment for segment in decoded.replace("\\", "/").split("/") if segment]
    if ".." in parts or "/../" in decoded or decoded.startswith("../") or decoded.endswith("/.."):
        issues.append("parent_directory_traversal")
    parsed = urlsplit(uri)
    scheme = parsed.scheme.lower()
    if scheme and scheme not in _ALLOWED_URI_SCHEMES:
        issues.append(f"disallowed_scheme:{scheme}")
    if parsed.username or parsed.password:
        issues.append("embedded_credentials")
    valid = not issues
    if not valid and strict:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "unsafe_storage_uri", "issues": issues, "uri": uri},
        )
    return {"uri": uri, "valid": valid, "scheme": scheme or "relative", "issues": issues}


def _is_expired(row: ArtifactRecord, ref_now: datetime) -> bool:
    if row.expires_at is None:
        return False
    exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    return exp <= ref_now


def _ttl_seconds(row: ArtifactRecord, ref_now: datetime) -> float | None:
    if row.expires_at is None:
        return None
    exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    return round((exp - ref_now).total_seconds(), 1)


def _org_for_pipeline_run(db: Session, run_id: str) -> str | None:
    stmt = (
        select(Repository.org_id)
        .join(PipelineRun, PipelineRun.repo_id == Repository.id)
        .where(PipelineRun.id == run_id)
    )
    return db.execute(stmt).scalars().first()


def _require_artifact(db: Session, artifact_id: str) -> ArtifactRecord:
    row = db.execute(select(ArtifactRecord).where(ArtifactRecord.id == artifact_id)).scalars().first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"ArtifactRecord '{artifact_id}' not found",
        )
    return row


def _build_artifact_csv_entries(items: list[ArtifactRecord]) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    out: list[dict[str, Any]] = []
    for art in items:
        out.append(
            {
                "id": art.id,
                "pipeline_run_id": art.pipeline_run_id,
                "name": art.name,
                "artifact_type": art.artifact_type,
                "digest_sha256": art.digest_sha256,
                "size_bytes": art.size_bytes,
                "storage_uri": art.storage_uri,
                "expires_at": art.expires_at.isoformat() if art.expires_at else "",
                "is_expired": _is_expired(art, now),
                "created_at": art.created_at.isoformat() if art.created_at else "",
            }
        )
    return out


def _safe_sri(digest: str) -> str | None:
    clean = (digest or "").strip().lower()
    if not _SHA256_RE.match(clean):
        return None
    return compute_sri_sha256(clean)


@router.get("")
@router.get("/")
def list_artifacts(
    pipeline_run_id: str | None = Query(default=None),
    artifact_type: str | None = Query(default=None),
    expired_only: bool = Query(default=False),
    min_size_bytes: int | None = Query(default=None, ge=0),
    max_size_bytes: int | None = Query(default=None, ge=0),
    digest: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List CI artifacts filtered by run, type, size range, SHA-256 digest, or expiry."""
    stmt = select(ArtifactRecord)
    if pipeline_run_id:
        stmt = stmt.where(ArtifactRecord.pipeline_run_id == pipeline_run_id)
    if artifact_type:
        stmt = stmt.where(ArtifactRecord.artifact_type == artifact_type.strip().lower())
    if min_size_bytes is not None:
        stmt = stmt.where(ArtifactRecord.size_bytes >= min_size_bytes)
    if max_size_bytes is not None:
        stmt = stmt.where(ArtifactRecord.size_bytes <= max_size_bytes)
    if digest:
        stmt = stmt.where(ArtifactRecord.digest_sha256 == digest.strip().lower())
    if q:
        stmt = stmt.where(ArtifactRecord.name.ilike(f"%{q.strip()}%"))
    stmt = stmt.order_by(desc(ArtifactRecord.created_at))
    if not expired_only:
        return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_artifact_record)
    now = datetime.now(timezone.utc)
    all_rows = [r for r in db.execute(stmt).scalars().all() if _is_expired(r, now)]
    sliced = all_rows[offset : offset + limit]
    return {
        "items": [map_artifact_record(r) for r in sliced],
        "total": len(all_rows),
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(sliced)) < len(all_rows),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
@router.post("/", status_code=status.HTTP_201_CREATED)
def create_artifact(
    payload: ArtifactRecordCreate = Body(default_factory=ArtifactRecordCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Register a build artifact after validating parent run FK, storage URI safety, and SHA-256 format."""
    run = ensure_pipeline_run_or_404(db, payload.pipeline_run_id)
    art_name = (payload.name or "").strip() or f"bundle-{secrets.token_hex(3)}.tar.gz"
    if ".." in art_name or "/" in art_name or "\\" in art_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Artifact name must be a flat filename without path traversal segments",
        )
    uri = payload.storage_uri.strip() if payload.storage_uri else f"artifact://{run.run_code}/{art_name}"
    _validate_safe_storage_uri(uri, strict=True)
    digest = payload.digest_sha256.strip().lower()
    if not digest:
        digest = hashlib.sha256(f"{run.id}:{art_name}:{payload.size_bytes}".encode("utf-8")).hexdigest()
    elif not _SHA256_RE.match(digest):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="digest_sha256 must be 64 hexadecimal characters",
        )
    retention_days = _RETENTION_DEFAULTS_DAYS.get(payload.artifact_type, 30)
    expires_at = (
        payload.expires_at
        if "expires_at" in payload.model_fields_set
        else (datetime.now(timezone.utc) + timedelta(days=retention_days))
    )
    record = ArtifactRecord(
        pipeline_run_id=run.id,
        name=art_name,
        artifact_type=payload.artifact_type,
        digest_sha256=digest,
        size_bytes=payload.size_bytes,
        storage_uri=uri,
        expires_at=expires_at,
    )
    db.add(record)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=_org_for_pipeline_run(db, run.id),
        action="artifact.create",
        resource_type="artifact_record",
        resource_id=record.id,
        payload={"name": art_name, "type": record.artifact_type, "size_bytes": record.size_bytes},
    )
    db.commit()
    db.refresh(record)
    mapped = map_artifact_record(record)
    mapped["sri_sha256"] = _safe_sri(record.digest_sha256)
    return mapped


@router.get("/stats")
def get_artifact_stats(
    pipeline_run_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute total storage usage, expiration counts, missing digests, and largest bundles."""
    stmt = select(ArtifactRecord)
    if pipeline_run_id:
        stmt = stmt.where(ArtifactRecord.pipeline_run_id == pipeline_run_id)
    rows = list(db.execute(stmt).scalars().all())
    now = datetime.now(timezone.utc)
    total_bytes = sum(r.size_bytes for r in rows)
    expired_rows = [r for r in rows if _is_expired(r, now)]
    missing_digest = sum(1 for r in rows if not _SHA256_RE.match((r.digest_sha256 or "").lower()))
    largest = sorted(rows, key=lambda r: -r.size_bytes)[:5]
    return {
        "total_artifacts": len(rows),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024.0 * 1024.0), 3),
        "expired_count": len(expired_rows),
        "expired_bytes": sum(r.size_bytes for r in expired_rows),
        "permanent_count": sum(1 for r in rows if r.expires_at is None),
        "missing_or_invalid_digest_count": missing_digest,
        "largest_artifacts": [
            {"id": a.id, "name": a.name, "artifact_type": a.artifact_type, "size_bytes": a.size_bytes}
            for a in largest
        ],
    }


@router.get("/breakdown")
def get_artifact_size_breakdown(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Aggregate artifact bundle counts, total bytes, shares, and expired bytes by type."""
    rows = list(db.execute(select(ArtifactRecord)).scalars().all())
    now = datetime.now(timezone.utc)
    buckets: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"count": 0, "total_bytes": 0, "expired_count": 0, "expired_bytes": 0}
    )
    grand_total = 0
    for r in rows:
        b = buckets[r.artifact_type]
        b["count"] += 1
        b["total_bytes"] += r.size_bytes
        grand_total += r.size_bytes
        if _is_expired(r, now):
            b["expired_count"] += 1
            b["expired_bytes"] += r.size_bytes
    breakdown = []
    for art_type, stats_obj in sorted(buckets.items(), key=lambda pair: -pair[1]["total_bytes"]):
        cnt = stats_obj["count"]
        tot = stats_obj["total_bytes"]
        breakdown.append(
            {
                "artifact_type": art_type,
                "count": cnt,
                "total_bytes": tot,
                "avg_bytes": round(tot / cnt, 1) if cnt else 0.0,
                "share_pct": round((tot / grand_total) * 100.0, 2) if grand_total else 0.0,
                "expired_count": stats_obj["expired_count"],
                "expired_bytes": stats_obj["expired_bytes"],
                "default_retention_days": _RETENTION_DEFAULTS_DAYS.get(art_type, 30),
            }
        )
    return {"grand_total_bytes": grand_total, "types": breakdown}


@router.get("/duplicates")
def get_duplicate_digest_report(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Detect duplicate SHA-256 digests and estimate reclaimable artifact storage."""
    rows = list(db.execute(select(ArtifactRecord)).scalars().all())
    by_digest: dict[str, list[ArtifactRecord]] = defaultdict(list)
    for row in rows:
        clean = (row.digest_sha256 or "").strip().lower()
        if clean:
            by_digest[clean].append(row)
    clusters: list[dict[str, Any]] = []
    reclaimable = 0
    for digest, group in by_digest.items():
        if len(group) < 2:
            continue
        ordered = sorted(group, key=lambda a: a.created_at or datetime.min.replace(tzinfo=timezone.utc))
        waste = sum(a.size_bytes for a in ordered[1:])
        reclaimable += waste
        clusters.append(
            {
                "digest_sha256": digest,
                "copy_count": len(ordered),
                "reclaimable_bytes": waste,
                "canonical_id": ordered[0].id,
                "duplicates": [{"id": a.id, "name": a.name, "pipeline_run_id": a.pipeline_run_id, "size_bytes": a.size_bytes} for a in ordered[1:]],
            }
        )
    clusters.sort(key=lambda c: -c["reclaimable_bytes"])
    return {
        "duplicate_cluster_count": len(clusters),
        "total_reclaimable_bytes": reclaimable,
        "clusters": clusters,
    }


@router.get("/export", response_model=None)
def export_artifacts(
    fmt: str = Query(default="json", pattern="^(json|jsonl|csv)$"),
    pipeline_run_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export artifact inventory as JSON, JSONL, or OWASP-safe CSV."""
    stmt = select(ArtifactRecord).order_by(desc(ArtifactRecord.created_at))
    if pipeline_run_id:
        stmt = stmt.where(ArtifactRecord.pipeline_run_id == pipeline_run_id)
    rows = list(db.execute(stmt).scalars().all())
    if fmt == "csv":
        fname = sanitize_export_filename("artifacts_export", default_ext=".csv")
        return Response(
            content=rows_to_csv_bytes(_build_artifact_csv_entries(rows), fieldnames=_ARTIFACT_CSV_COLUMNS),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    if fmt == "jsonl":
        fname = sanitize_export_filename("artifacts_export", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(_build_artifact_csv_entries(rows)),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"count": len(rows), "items": [map_artifact_record(r) for r in rows]}


@router.get("/export.csv", response_model=None)
def download_artifacts_csv(
    artifact_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    """Download artifact records as formula-neutralized CSV."""
    stmt = select(ArtifactRecord).order_by(desc(ArtifactRecord.created_at))
    if artifact_type:
        stmt = stmt.where(ArtifactRecord.artifact_type == artifact_type.strip().lower())
    rows = list(db.execute(stmt).scalars().all())
    fname = sanitize_export_filename("anvilgit_artifacts", default_ext=".csv")
    return Response(
        content=rows_to_csv_bytes(_build_artifact_csv_entries(rows), fieldnames=_ARTIFACT_CSV_COLUMNS),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.post("/sweep-expired")
def sweep_expired_artifacts(
    payload: ArtifactExpirySweepRequest = Body(default_factory=ArtifactExpirySweepRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Dry-run or execute retention cleanup over expired artifact records."""
    stmt = select(ArtifactRecord).where(ArtifactRecord.expires_at.is_not(None))
    if payload.pipeline_run_id:
        ensure_pipeline_run_or_404(db, payload.pipeline_run_id)
        stmt = stmt.where(ArtifactRecord.pipeline_run_id == payload.pipeline_run_id)
    if payload.artifact_type:
        stmt = stmt.where(ArtifactRecord.artifact_type == payload.artifact_type.strip().lower())
    cutoff = datetime.now(timezone.utc) - timedelta(hours=payload.grace_hours)
    candidates = [r for r in db.execute(stmt).scalars().all() if _is_expired(r, cutoff)]
    reclaimed = sum(r.size_bytes for r in candidates)
    summary = [{"id": r.id, "name": r.name, "size_bytes": r.size_bytes, "artifact_type": r.artifact_type} for r in candidates]
    if payload.execute and candidates:
        org_seen: set[str] = set()
        for row in candidates:
            org_id = _org_for_pipeline_run(db, row.pipeline_run_id)
            if org_id:
                org_seen.add(org_id)
            db.delete(row)
        for org_id in org_seen:
            record_chain_audit_entry(
                db,
                org_id=org_id,
                action="artifact.sweep_expired",
                resource_type="artifact_record",
                resource_id=org_id,
                payload={"deleted_count": len(candidates), "reclaimed_bytes": reclaimed},
            )
        db.commit()
    return {
        "dry_run": not payload.execute,
        "grace_hours": payload.grace_hours,
        "candidate_count": len(candidates),
        "reclaimed_bytes": reclaimed,
        "artifacts": summary,
    }


@router.post("/bulk-extend-retention")
def bulk_extend_artifact_retention(
    payload: BulkExtendRetentionRequest = Body(default_factory=BulkExtendRetentionRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Extend expiration timestamps across selected artifacts or filtered cohorts."""
    stmt = select(ArtifactRecord)
    if payload.artifact_ids:
        stmt = stmt.where(ArtifactRecord.id.in_(payload.artifact_ids))
    else:
        if payload.artifact_type:
            stmt = stmt.where(ArtifactRecord.artifact_type == payload.artifact_type.strip().lower())
        if payload.pipeline_run_id:
            ensure_pipeline_run_or_404(db, payload.pipeline_run_id)
            stmt = stmt.where(ArtifactRecord.pipeline_run_id == payload.pipeline_run_id)
    rows = list(db.execute(stmt).scalars().all())
    now = datetime.now(timezone.utc)
    updated: list[dict[str, str]] = []
    for art in rows:
        base = art.expires_at if art.expires_at is not None else now
        aware_base = base if base.tzinfo else base.replace(tzinfo=timezone.utc)
        anchor = aware_base if aware_base > now else now
        art.expires_at = anchor + timedelta(days=payload.days)
        updated.append({"id": art.id, "expires_at": art.expires_at.isoformat()})
    db.commit()
    return {"days_added": payload.days, "updated_count": len(updated), "updated": updated}


@router.post("/verify-uri")
def verify_storage_uri_safety(payload: ArtifactUriCheckRequest = Body(default_factory=ArtifactUriCheckRequest)) -> dict[str, Any]:
    """Validate storage URI against traversal sequences, null bytes, credentials, and unsafe schemes."""
    return _validate_safe_storage_uri(payload.storage_uri, strict=payload.strict)


@router.post("/verify-digest-batch")
def verify_artifact_digest_batch(
    payload: DigestBatchVerifyRequest = Body(default_factory=DigestBatchVerifyRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Batch-check SHA-256 hex formatting and generate W3C SRI hashes for artifacts."""
    stmt = select(ArtifactRecord)
    if payload.artifact_ids:
        stmt = stmt.where(ArtifactRecord.id.in_(payload.artifact_ids))
    rows = list(db.execute(stmt).scalars().all())
    results = []
    invalid_count = 0
    for art in rows:
        sri = _safe_sri(art.digest_sha256)
        ok = sri is not None
        if not ok:
            invalid_count += 1
        results.append({"id": art.id, "name": art.name, "valid_hex_sha256": ok, "sri_sha256": sri})
    return {"checked": len(rows), "invalid_count": invalid_count, "results": results}


@router.get("/retention-forecast")
def get_retention_expiry_forecast(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Bucket artifact volume by time remaining until expiration."""
    rows = list(db.execute(select(ArtifactRecord)).scalars().all())
    now = datetime.now(timezone.utc)
    buckets: dict[str, dict[str, int]] = {
        "expired": {"count": 0, "bytes": 0},
        "within_24h": {"count": 0, "bytes": 0},
        "within_7d": {"count": 0, "bytes": 0},
        "within_30d": {"count": 0, "bytes": 0},
        "within_90d": {"count": 0, "bytes": 0},
        "later": {"count": 0, "bytes": 0},
        "permanent": {"count": 0, "bytes": 0},
    }
    for r in rows:
        ttl = _ttl_seconds(r, now)
        if ttl is None:
            key = "permanent"
        elif ttl <= 0:
            key = "expired"
        elif ttl <= 86400:
            key = "within_24h"
        elif ttl <= 7 * 86400:
            key = "within_7d"
        elif ttl <= 30 * 86400:
            key = "within_30d"
        elif ttl <= 90 * 86400:
            key = "within_90d"
        else:
            key = "later"
        buckets[key]["count"] += 1
        buckets[key]["bytes"] += r.size_bytes
    return {"evaluated_count": len(rows), "buckets": buckets}


@router.post("/dedupe-plan")
def build_artifact_dedupe_plan(
    payload: DedupePlanRequest = Body(default_factory=DedupePlanRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Generate a dry-run deduplication plan keeping oldest or newest copy per SHA-256."""
    rows = list(
        db.execute(select(ArtifactRecord).where(ArtifactRecord.size_bytes >= payload.min_size_bytes)).scalars().all()
    )
    groups: dict[str, list[ArtifactRecord]] = defaultdict(list)
    for row in rows:
        if row.digest_sha256:
            groups[row.digest_sha256.lower()].append(row)
    actions: list[dict[str, Any]] = []
    reclaimable = 0
    for digest, members in groups.items():
        if len(members) < 2:
            continue
        ordered = sorted(
            members,
            key=lambda m: m.created_at or datetime.min.replace(tzinfo=timezone.utc),
            reverse=(payload.keep_strategy == "newest"),
        )
        keeper = ordered[0]
        prune = ordered[1:]
        reclaimable += sum(p.size_bytes for p in prune)
        actions.append(
            {
                "digest_sha256": digest,
                "keep_id": keeper.id,
                "prune_ids": [p.id for p in prune],
                "saved_bytes": sum(p.size_bytes for p in prune),
            }
        )
    return {
        "keep_strategy": payload.keep_strategy,
        "plan_count": len(actions),
        "total_saved_bytes": reclaimable,
        "actions": actions,
    }


@router.get("/enums")
def get_artifact_enums() -> dict[str, Any]:
    """Return supported artifact types, URI schemes, and default retention policies."""
    return {
        "artifact_types": list(_ARTIFACT_TYPES),
        "allowed_uri_schemes": sorted(_ALLOWED_URI_SCHEMES),
        "retention_defaults_days": _RETENTION_DEFAULTS_DAYS,
    }


@router.get("/{artifact_id}")
def get_artifact_detail(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch artifact detail with SRI integrity hash, URI safety check, and remaining TTL."""
    art = _require_artifact(db, artifact_id)
    now = datetime.now(timezone.utc)
    data = map_artifact_record(art)
    data["sri_sha256"] = _safe_sri(art.digest_sha256)
    data["ttl_seconds"] = _ttl_seconds(art, now)
    data["uri_check"] = _validate_safe_storage_uri(art.storage_uri, strict=False)
    return data


@router.patch("/{artifact_id}")
def update_artifact(
    artifact_id: str,
    payload: ArtifactRecordUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update artifact classification, retention expiry, or traversal-checked storage URI."""
    art = _require_artifact(db, artifact_id)
    fields = payload.model_fields_set
    if "storage_uri" in fields and payload.storage_uri is not None:
        _validate_safe_storage_uri(payload.storage_uri, strict=True)
        art.storage_uri = payload.storage_uri.strip()
    if "artifact_type" in fields and payload.artifact_type is not None:
        art.artifact_type = payload.artifact_type.strip().lower()
    if "expires_at" in fields:
        art.expires_at = payload.expires_at
    db.commit()
    db.refresh(art)
    return map_artifact_record(art)


@router.delete("/{artifact_id}")
def delete_artifact(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete an artifact record and append a chain-hashed audit entry."""
    art = _require_artifact(db, artifact_id)
    org_id = _org_for_pipeline_run(db, art.pipeline_run_id)
    name = art.name
    size = art.size_bytes
    db.delete(art)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="artifact.delete",
        resource_type="artifact_record",
        resource_id=artifact_id,
        payload={"name": name, "size_bytes": size},
    )
    db.commit()
    return {"deleted": True, "id": artifact_id, "name": name, "reclaimed_bytes": size}


@router.post("/{artifact_id}/verify")
def verify_artifact_digest(
    artifact_id: str,
    payload: ArtifactVerifyRequest = Body(default_factory=ArtifactVerifyRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Verify artifact SHA-256 integrity against raw content or expected digest."""
    art = _require_artifact(db, artifact_id)
    expected = (payload.expected_digest_sha256 or art.digest_sha256 or "").strip().lower()
    if payload.content_base64 is not None:
        try:
            raw = base64.b64decode(payload.content_base64.encode("ascii"), validate=True)
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid base64 payload") from exc
        result = verify_artifact_integrity(raw, expected)
        return {"artifact_id": art.id, "mode": "content_base64", **result}
    if payload.content_text is not None:
        raw = payload.content_text.encode("utf-8")
        result = verify_artifact_integrity(raw, expected)
        return {"artifact_id": art.id, "mode": "content_text", **result}
    stored = (art.digest_sha256 or "").strip().lower()
    valid_hex = bool(_SHA256_RE.match(stored))
    matched = valid_hex and stored == expected
    return {
        "artifact_id": art.id,
        "mode": "digest_compare",
        "valid": matched,
        "stored_sha256": stored,
        "expected_sha256": expected,
        "sri_sha256": _safe_sri(stored),
    }


@router.post("/{artifact_id}/extend-retention")
def extend_single_artifact_retention(
    artifact_id: str,
    payload: SingleRetentionRequest = Body(default_factory=SingleRetentionRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Extend a single artifact's expiry timestamp by days or assign an explicit timestamp."""
    art = _require_artifact(db, artifact_id)
    if payload.expires_at is not None:
        art.expires_at = payload.expires_at
    else:
        add_days = payload.days or 30
        now = datetime.now(timezone.utc)
        base = art.expires_at if art.expires_at is not None else now
        aware = base if base.tzinfo else base.replace(tzinfo=timezone.utc)
        art.expires_at = (aware if aware > now else now) + timedelta(days=add_days)
    db.commit()
    db.refresh(art)
    return map_artifact_record(art)


@router.post("/{artifact_id}/pin")
def pin_artifact_forever(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Clear expiration on an artifact so retention sweeps permanently exempt it."""
    art = _require_artifact(db, artifact_id)
    art.expires_at = None
    db.commit()
    db.refresh(art)
    return {"pinned": True, "artifact": map_artifact_record(art)}


@router.get("/{artifact_id}/download-manifest")
def get_artifact_download_manifest(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Produce a safe download descriptor containing validated URI, SRI header, and TTL."""
    art = _require_artifact(db, artifact_id)
    uri_check = _validate_safe_storage_uri(art.storage_uri, strict=False)
    now = datetime.now(timezone.utc)
    return {
        "artifact_id": art.id,
        "name": art.name,
        "storage_uri": art.storage_uri,
        "uri_safe": uri_check["valid"],
        "digest_sha256": art.digest_sha256,
        "integrity_header": _safe_sri(art.digest_sha256),
        "size_bytes": art.size_bytes,
        "expired": _is_expired(art, now),
        "ttl_seconds": _ttl_seconds(art, now),
    }


@router.post("/{artifact_id}/retag-type")
def retag_artifact_type(
    artifact_id: str,
    payload: RetagArtifactTypeRequest = Body(...),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Change artifact_type and optionally apply that type's default retention policy."""
    art = _require_artifact(db, artifact_id)
    clean_type = payload.artifact_type.strip().lower()
    art.artifact_type = clean_type
    applied_days: int | None = None
    if payload.apply_default_retention:
        applied_days = _RETENTION_DEFAULTS_DAYS.get(clean_type, 30)
        art.expires_at = datetime.now(timezone.utc) + timedelta(days=applied_days)
    db.commit()
    db.refresh(art)
    return {"artifact": map_artifact_record(art), "applied_retention_days": applied_days}


@router.get("/{artifact_id}/clones")
def list_artifact_digest_clones(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """List other stored artifacts sharing the exact same SHA-256 digest."""
    art = _require_artifact(db, artifact_id)
    if not art.digest_sha256:
        return {"artifact_id": art.id, "digest_sha256": "", "clone_count": 0, "clones": []}
    clones = list(
        db.execute(
            select(ArtifactRecord)
            .where(ArtifactRecord.digest_sha256 == art.digest_sha256, ArtifactRecord.id != art.id)
            .order_by(asc(ArtifactRecord.created_at))
        )
        .scalars()
        .all()
    )
    return {
        "artifact_id": art.id,
        "digest_sha256": art.digest_sha256,
        "clone_count": len(clones),
        "clones": [map_artifact_record(c) for c in clones],
    }
