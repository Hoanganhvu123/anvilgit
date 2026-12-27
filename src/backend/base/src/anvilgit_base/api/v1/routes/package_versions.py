"""FastAPI router for package versions covering SemVer sorting, latest promotion, yank guards, diffs, and integrity checks."""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.registry_mirror_engine import (
    build_npm_packument,
    build_oci_manifest_stub,
    build_pypi_simple_index,
    compute_sri_sha256,
    matches_semver_constraint,
    parse_semver,
    select_best_version,
    verify_artifact_integrity,
)
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.v1.mappers import (
    ensure_package_or_404,
    map_package_version,
    record_chain_audit_entry,
    sort_package_versions_desc,
)
from anvilgit_base.api.v1.schemas import (
    PackageVersionCreate,
    PackageVersionUpdate,
    parse_semver_key,
)
from anvilgit_base.db.models import PackageRecord, PackageVersion
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/package-versions", tags=["package-versions"])

_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_VERSION_CSV_COLUMNS = (
    "id",
    "package_id",
    "version",
    "stability",
    "digest_sha256",
    "size_bytes",
    "commit_sha",
    "is_yanked",
    "published_at",
)


class VersionDiffRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    left_version_id: str
    right_version_id: str


class PruneYankedRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    package_id: str | None = None
    min_age_days: int = Field(default=0, ge=0, le=3650)
    execute: bool = False


class VersionResolveRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    package_id: str
    constraint: str = Field(default="*", max_length=64)
    allow_prerelease: bool = False
    allow_yanked: bool = False


class BulkYankRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    version_ids: list[str] = Field(default_factory=list)
    yank: bool = True
    force: bool = False


class YankActionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    auto_demote: bool = False
    reason: str = Field(default="policy_yank", max_length=240)


class PromoteLatestRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    allow_prerelease: bool = False


class VersionIntegrityRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    content_base64: str | None = None
    content_text: str | None = None


def _version_stability(raw_version: str) -> str:
    try:
        return parse_semver(raw_version).stability
    except ValueError:
        return "prerelease" if "-" in (raw_version or "") else "non_semver"


def _is_prerelease(raw_version: str) -> bool:
    try:
        return parse_semver(raw_version).is_prerelease
    except ValueError:
        return "-" in (raw_version or "")


def _compute_next_patch_version(existing: list[PackageVersion]) -> str:
    used = {v.version for v in existing}
    if not existing:
        return "0.1.0"
    ordered = sort_package_versions_desc(existing)
    major, minor, patch, _ = parse_semver_key(ordered[0].version)
    candidate_patch = patch + 1
    while f"{major}.{minor}.{candidate_patch}" in used:
        candidate_patch += 1
    return f"{major}.{minor}.{candidate_patch}"


def _fetch_version_or_404(db: Session, version_id: str) -> PackageVersion:
    row = db.execute(select(PackageVersion).where(PackageVersion.id == version_id)).scalars().first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"PackageVersion '{version_id}' does not exist",
        )
    return row


def _version_csv_rows(rows: list[PackageVersion]) -> list[dict[str, Any]]:
    exported: list[dict[str, Any]] = []
    for ver in rows:
        exported.append(
            {
                "id": ver.id,
                "package_id": ver.package_id,
                "version": ver.version,
                "stability": _version_stability(ver.version),
                "digest_sha256": ver.digest_sha256,
                "size_bytes": ver.size_bytes,
                "commit_sha": ver.commit_sha,
                "is_yanked": ver.is_yanked,
                "published_at": ver.published_at.isoformat() if ver.published_at else "",
            }
        )
    return exported


def _diff_two_versions(left: PackageVersion, right: PackageVersion) -> dict[str, Any]:
    lmeta = dict(left.metadata_json or {})
    rmeta = dict(right.metadata_json or {})
    all_keys = sorted(set(lmeta.keys()) | set(rmeta.keys()))
    added_keys = [k for k in all_keys if k not in lmeta]
    removed_keys = [k for k in all_keys if k not in rmeta]
    changed_keys = {
        k: {"left": lmeta[k], "right": rmeta[k]}
        for k in all_keys
        if k in lmeta and k in rmeta and lmeta[k] != rmeta[k]
    }
    return {
        "left": {"id": left.id, "version": left.version, "stability": _version_stability(left.version)},
        "right": {"id": right.id, "version": right.version, "stability": _version_stability(right.version)},
        "size_delta_bytes": right.size_bytes - left.size_bytes,
        "digest_changed": (left.digest_sha256 or "").lower() != (right.digest_sha256 or "").lower(),
        "commit_changed": left.commit_sha != right.commit_sha,
        "yank_changed": left.is_yanked != right.is_yanked,
        "metadata_diff": {"added": added_keys, "removed": removed_keys, "changed": changed_keys},
    }


def _find_fallback_latest(db: Session, package_id: str, exclude_id: str) -> PackageVersion | None:
    siblings = list(
        db.execute(
            select(PackageVersion).where(
                PackageVersion.package_id == package_id,
                PackageVersion.id != exclude_id,
                PackageVersion.is_yanked.is_(False),
            )
        )
        .scalars()
        .all()
    )
    if not siblings:
        return None
    return sort_package_versions_desc(siblings)[0]


@router.get("")
@router.get("/")
def list_package_versions(
    package_id: str | None = Query(default=None),
    is_yanked: bool | None = Query(default=None),
    prerelease_only: bool = Query(default=False),
    stable_only: bool = Query(default=False),
    constraint: str | None = Query(default=None),
    min_size_bytes: int | None = Query(default=None, ge=0),
    q: str | None = Query(default=None),
    sort: str = Query(default="semver_desc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List package versions with SemVer sorting, prerelease, yank, and constraint filtering."""
    stmt = select(PackageVersion)
    if package_id:
        stmt = stmt.where(PackageVersion.package_id == package_id)
    if is_yanked is not None:
        stmt = stmt.where(PackageVersion.is_yanked == is_yanked)
    if min_size_bytes is not None:
        stmt = stmt.where(PackageVersion.size_bytes >= min_size_bytes)
    if q:
        stmt = stmt.where(PackageVersion.version.ilike(f"%{q.strip()}%"))
    rows = list(db.execute(stmt.order_by(desc(PackageVersion.published_at))).scalars().all())
    if prerelease_only:
        rows = [r for r in rows if _is_prerelease(r.version)]
    if stable_only:
        rows = [r for r in rows if not _is_prerelease(r.version)]
    if constraint:
        rows = [r for r in rows if matches_semver_constraint(r.version, constraint)]
    if sort == "semver_desc":
        rows = sort_package_versions_desc(rows)
    elif sort == "semver_asc":
        rows = list(reversed(sort_package_versions_desc(rows)))
    sliced = rows[offset : offset + limit]
    return {
        "items": [map_package_version(v) for v in sliced],
        "total": len(rows),
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(sliced)) < len(rows),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
@router.post("/", status_code=status.HTTP_201_CREATED)
def publish_package_version(
    payload: PackageVersionCreate = Body(default_factory=PackageVersionCreate),
    auto_promote: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Publish a new SemVer package version, verify digest hex, and optionally promote latest."""
    pkg = ensure_package_or_404(db, payload.package_id)
    existing = list(
        db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all()
    )
    ver_str = (payload.version or "").strip() or _compute_next_patch_version(existing)
    digest = payload.digest_sha256.strip().lower()
    if not digest:
        digest = hashlib.sha256(f"{pkg.id}:{ver_str}:{payload.size_bytes}".encode("utf-8")).hexdigest()
    elif not _HEX64_RE.match(digest):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="digest_sha256 must be 64 hexadecimal characters",
        )
    row = PackageVersion(
        package_id=pkg.id,
        version=ver_str,
        digest_sha256=digest,
        size_bytes=payload.size_bytes,
        commit_sha=payload.commit_sha,
        is_yanked=payload.is_yanked,
        metadata_json=dict(payload.metadata_json or {}),
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Version '{ver_str}' already exists for package '{pkg.id}'",
        ) from exc
    promoted = False
    if auto_promote and not row.is_yanked and not _is_prerelease(row.version):
        if parse_semver_key(row.version) >= parse_semver_key(pkg.latest_version):
            pkg.latest_version = row.version
            promoted = True
    record_chain_audit_entry(
        db,
        org_id=pkg.org_id,
        action="package_version.publish",
        resource_type="package_version",
        resource_id=row.id,
        payload={"package_id": pkg.id, "version": row.version, "promoted_latest": promoted},
    )
    db.commit()
    db.refresh(row)
    result = map_package_version(row)
    result["stability"] = _version_stability(row.version)
    result["promoted_latest"] = promoted
    return result


@router.get("/stats")
def get_package_version_stats(
    package_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute stability distribution, yank ratio, storage footprint, and digest integrity totals."""
    stmt = select(PackageVersion)
    if package_id:
        stmt = stmt.where(PackageVersion.package_id == package_id)
    rows = list(db.execute(stmt).scalars().all())
    channels: Counter[str] = Counter(_version_stability(r.version) for r in rows)
    yanked = sum(1 for r in rows if r.is_yanked)
    bad_digest = sum(1 for r in rows if not _HEX64_RE.match((r.digest_sha256 or "").lower()))
    digests = Counter(r.digest_sha256.lower() for r in rows if r.digest_sha256)
    dup_digests = sum(1 for _, c in digests.items() if c > 1)
    return {
        "total_versions": len(rows),
        "yanked_count": yanked,
        "yanked_pct": round((yanked / len(rows)) * 100.0, 2) if rows else 0.0,
        "stability_channels": dict(channels),
        "total_size_bytes": sum(r.size_bytes for r in rows),
        "invalid_or_missing_digests": bad_digest,
        "duplicate_digest_groups": dup_digests,
    }


@router.get("/export", response_model=None)
def export_package_versions(
    fmt: str = Query(default="json", pattern="^(json|jsonl|csv)$"),
    package_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export package versions as JSON, JSONL, or OWASP-safe CSV."""
    stmt = select(PackageVersion)
    if package_id:
        stmt = stmt.where(PackageVersion.package_id == package_id)
    rows = sort_package_versions_desc(list(db.execute(stmt).scalars().all()))
    if fmt == "csv":
        fname = sanitize_export_filename("package_versions_export", default_ext=".csv")
        return Response(
            content=rows_to_csv_bytes(_version_csv_rows(rows), fieldnames=_VERSION_CSV_COLUMNS),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    if fmt == "jsonl":
        fname = sanitize_export_filename("package_versions_export", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(_version_csv_rows(rows)),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"count": len(rows), "items": [map_package_version(v) for v in rows]}


@router.get("/export.csv", response_model=None)
def download_package_versions_csv(
    exclude_yanked: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    """Download package versions strictly as formula-neutralized CSV."""
    stmt = select(PackageVersion)
    if exclude_yanked:
        stmt = stmt.where(PackageVersion.is_yanked.is_(False))
    rows = sort_package_versions_desc(list(db.execute(stmt).scalars().all()))
    fname = sanitize_export_filename("anvilgit_package_versions", default_ext=".csv")
    return Response(
        content=rows_to_csv_bytes(_version_csv_rows(rows), fieldnames=_VERSION_CSV_COLUMNS),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/prereleases")
def list_prerelease_versions(
    channel: str | None = Query(default=None),
    package_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Filter alpha, beta, release_candidate, and generic prerelease package versions."""
    stmt = select(PackageVersion)
    if package_id:
        stmt = stmt.where(PackageVersion.package_id == package_id)
    rows = sort_package_versions_desc(list(db.execute(stmt).scalars().all()))
    items: list[dict[str, Any]] = []
    for row in rows:
        if not _is_prerelease(row.version):
            continue
        stab = _version_stability(row.version)
        if channel and stab != channel.strip().lower():
            continue
        entry = map_package_version(row)
        entry["stability"] = stab
        items.append(entry)
    return {"count": len(items), "channel_filter": channel, "items": items}


@router.post("/diff")
def diff_package_versions_post(
    payload: VersionDiffRequest = Body(...),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compare size, SHA-256 digest, commit SHA, yank flag, and metadata between two versions."""
    left = _fetch_version_or_404(db, payload.left_version_id)
    right = _fetch_version_or_404(db, payload.right_version_id)
    return _diff_two_versions(left, right)


@router.post("/prune-yanked")
def prune_yanked_versions(
    payload: PruneYankedRequest = Body(default_factory=PruneYankedRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Dry-run or execute deletion of yanked versions while guarding current latest_version."""
    stmt = select(PackageVersion).where(PackageVersion.is_yanked.is_(True))
    if payload.package_id:
        ensure_package_or_404(db, payload.package_id)
        stmt = stmt.where(PackageVersion.package_id == payload.package_id)
    yanked_rows = list(db.execute(stmt).scalars().all())
    cutoff = datetime.now(timezone.utc) - timedelta(days=payload.min_age_days)
    pkg_cache: dict[str, PackageRecord] = {}
    eligible: list[PackageVersion] = []
    guarded_latest: list[str] = []
    for ver in yanked_rows:
        pub = ver.published_at if ver.published_at.tzinfo else ver.published_at.replace(tzinfo=timezone.utc)
        if pub > cutoff:
            continue
        if ver.package_id not in pkg_cache:
            pkg = db.execute(select(PackageRecord).where(PackageRecord.id == ver.package_id)).scalars().first()
            if pkg is not None:
                pkg_cache[ver.package_id] = pkg
        parent = pkg_cache.get(ver.package_id)
        if parent is not None and parent.latest_version == ver.version:
            guarded_latest.append(ver.id)
            continue
        eligible.append(ver)
    reclaimed = sum(v.size_bytes for v in eligible)
    if payload.execute and eligible:
        for ver in eligible:
            db.delete(ver)
        db.commit()
    return {
        "dry_run": not payload.execute,
        "min_age_days": payload.min_age_days,
        "eligible_count": len(eligible),
        "reclaimed_bytes": reclaimed,
        "guarded_latest_ids": guarded_latest,
        "eligible_ids": [v.id for v in eligible],
    }


@router.post("/resolve")
def resolve_version_constraint(
    payload: VersionResolveRequest = Body(...),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Select the highest SemVer version for a package matching constraint and yank policy."""
    pkg = ensure_package_or_404(db, payload.package_id)
    versions = list(
        db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all()
    )
    selected = select_best_version(
        versions,
        constraint=payload.constraint,
        allow_yanked=payload.allow_yanked,
        allow_prerelease=payload.allow_prerelease,
    )
    return {
        "package_id": pkg.id,
        "constraint": payload.constraint,
        "matched": selected is not None,
        "selected": selected,
    }


@router.post("/bulk-yank")
def bulk_yank_or_unyank(
    payload: BulkYankRequest = Body(default_factory=BulkYankRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Bulk yank or unyank versions while preventing accidental yank of latest_version."""
    if not payload.version_ids:
        return {"updated_ids": [], "guarded_latest_ids": []}
    rows = list(db.execute(select(PackageVersion).where(PackageVersion.id.in_(payload.version_ids))).scalars().all())
    updated: list[str] = []
    guarded: list[str] = []
    for ver in rows:
        pkg = db.execute(select(PackageRecord).where(PackageRecord.id == ver.package_id)).scalars().first()
        if payload.yank and pkg is not None and pkg.latest_version == ver.version and not payload.force:
            guarded.append(ver.id)
            continue
        ver.is_yanked = payload.yank
        updated.append(ver.id)
    db.commit()
    return {"yank": payload.yank, "updated_ids": updated, "guarded_latest_ids": guarded}


@router.get("/package/{package_id}/sorted")
def get_sorted_versions_for_package(package_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """List a package's versions sorted descending by SemVer with stability and latest flags."""
    pkg = ensure_package_or_404(db, package_id)
    versions = list(
        db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all()
    )
    ordered = sort_package_versions_desc(versions)
    items = []
    for ver in ordered:
        mapped = map_package_version(ver)
        mapped["stability"] = _version_stability(ver.version)
        mapped["is_latest"] = ver.version == pkg.latest_version
        items.append(mapped)
    return {"package_id": pkg.id, "latest_version": pkg.latest_version, "items": items}


@router.post("/package/{package_id}/promote-latest")
def promote_highest_package_version(
    package_id: str,
    payload: PromoteLatestRequest = Body(default_factory=PromoteLatestRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Promote the highest eligible non-yanked SemVer version to PackageRecord.latest_version."""
    pkg = ensure_package_or_404(db, package_id)
    versions = list(
        db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all()
    )
    best = select_best_version(
        versions,
        constraint="*",
        allow_yanked=False,
        allow_prerelease=payload.allow_prerelease,
    )
    if best is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No non-yanked version available to promote as latest",
        )
    previous = pkg.latest_version
    pkg.latest_version = best["version"]
    record_chain_audit_entry(
        db,
        org_id=pkg.org_id,
        action="package_version.promote_latest",
        resource_type="package_record",
        resource_id=pkg.id,
        payload={"previous": previous, "promoted": pkg.latest_version},
    )
    db.commit()
    return {"package_id": pkg.id, "previous_latest": previous, "latest_version": pkg.latest_version}


@router.get("/integrity-audit")
def audit_all_version_integrity(
    package_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Audit stored package version digests for valid 64-char SHA-256 hex and W3C SRI hashes."""
    stmt = select(PackageVersion)
    if package_id:
        stmt = stmt.where(PackageVersion.package_id == package_id)
    rows = list(db.execute(stmt).scalars().all())
    invalid: list[dict[str, str]] = []
    valid_count = 0
    for row in rows:
        clean = (row.digest_sha256 or "").strip().lower()
        if _HEX64_RE.match(clean):
            valid_count += 1
        else:
            invalid.append({"id": row.id, "package_id": row.package_id, "version": row.version})
    return {
        "total_checked": len(rows),
        "valid_sha256_count": valid_count,
        "invalid_sha256_count": len(invalid),
        "invalid_versions": invalid,
    }


@router.get("/enums")
def get_package_version_enums() -> dict[str, Any]:
    """Return SemVer stability channels, constraint operators, and yank policy details."""
    return {
        "stability_channels": ["stable", "alpha", "beta", "release_candidate", "prerelease"],
        "constraint_operators": ["*", "^", "~", ">=", ">", "<=", "<", "==", "!="],
        "latest_yank_policy": "guard_409_unless_auto_demote",
    }


@router.get("/{version_id}")
def get_package_version_detail(version_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Retrieve version detail with stability channel, SRI hash, and latest marker."""
    ver = _fetch_version_or_404(db, version_id)
    pkg = db.execute(select(PackageRecord).where(PackageRecord.id == ver.package_id)).scalars().first()
    data = map_package_version(ver)
    data["stability"] = _version_stability(ver.version)
    data["is_latest"] = bool(pkg is not None and pkg.latest_version == ver.version)
    clean_hex = (ver.digest_sha256 or "").strip().lower()
    data["sri_sha256"] = compute_sri_sha256(clean_hex) if _HEX64_RE.match(clean_hex) else None
    data["package_name"] = pkg.name if pkg is not None else None
    data["ecosystem"] = pkg.ecosystem if pkg is not None else None
    return data


@router.patch("/{version_id}")
def update_package_version(
    version_id: str,
    payload: PackageVersionUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update version metadata_json or yank flag (blocking latest_version yank without /yank)."""
    ver = _fetch_version_or_404(db, version_id)
    fields = payload.model_fields_set
    if "is_yanked" in fields and payload.is_yanked is True and not ver.is_yanked:
        pkg = db.execute(select(PackageRecord).where(PackageRecord.id == ver.package_id)).scalars().first()
        if pkg is not None and pkg.latest_version == ver.version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot yank current latest_version via PATCH; use /yank with auto_demote=true",
            )
        ver.is_yanked = True
    elif "is_yanked" in fields and payload.is_yanked is False:
        ver.is_yanked = False
    if "metadata_json" in fields and payload.metadata_json is not None:
        ver.metadata_json = dict(payload.metadata_json)
    db.commit()
    db.refresh(ver)
    return map_package_version(ver)


@router.delete("/{version_id}")
def delete_package_version(
    version_id: str,
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Delete a package version, guarding the package's latest_version unless force=True."""
    ver = _fetch_version_or_404(db, version_id)
    pkg = db.execute(select(PackageRecord).where(PackageRecord.id == ver.package_id)).scalars().first()
    new_latest: str | None = None
    if pkg is not None and pkg.latest_version == ver.version:
        if not force:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot delete current latest_version without force=true",
            )
        fallback = _find_fallback_latest(db, pkg.id, ver.id)
        pkg.latest_version = fallback.version if fallback is not None else "0.0.0"
        new_latest = pkg.latest_version
    ver_label = ver.version
    db.delete(ver)
    if pkg is not None:
        record_chain_audit_entry(
            db,
            org_id=pkg.org_id,
            action="package_version.delete",
            resource_type="package_version",
            resource_id=version_id,
            payload={"version": ver_label, "force": force, "new_latest": new_latest},
        )
    db.commit()
    return {"deleted": True, "id": version_id, "version": ver_label, "new_latest_version": new_latest}


@router.post("/{version_id}/yank")
def yank_package_version(
    version_id: str,
    payload: YankActionRequest = Body(default_factory=YankActionRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Yank a version, rejecting latest_version unless auto_demote selects a safe replacement."""
    ver = _fetch_version_or_404(db, version_id)
    pkg = db.execute(select(PackageRecord).where(PackageRecord.id == ver.package_id)).scalars().first()
    demoted_to: str | None = None
    if pkg is not None and pkg.latest_version == ver.version:
        if not payload.auto_demote:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Version '{ver.version}' is currently latest; pass auto_demote=true to yank safely",
            )
        fallback = _find_fallback_latest(db, pkg.id, ver.id)
        if fallback is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot yank the sole remaining non-yanked latest version",
            )
        pkg.latest_version = fallback.version
        demoted_to = fallback.version
    ver.is_yanked = True
    if pkg is not None:
        record_chain_audit_entry(
            db,
            org_id=pkg.org_id,
            action="package_version.yank",
            resource_type="package_version",
            resource_id=ver.id,
            payload={"version": ver.version, "reason": payload.reason, "demoted_to": demoted_to},
        )
    db.commit()
    db.refresh(ver)
    return {"version": map_package_version(ver), "demoted_latest_to": demoted_to, "reason": payload.reason}


@router.post("/{version_id}/unyank")
def unyank_package_version(version_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Restore a yanked version and indicate whether it beats current latest_version."""
    ver = _fetch_version_or_404(db, version_id)
    ver.is_yanked = False
    pkg = db.execute(select(PackageRecord).where(PackageRecord.id == ver.package_id)).scalars().first()
    eligible_latest = bool(
        pkg is not None
        and not _is_prerelease(ver.version)
        and parse_semver_key(ver.version) > parse_semver_key(pkg.latest_version)
    )
    db.commit()
    db.refresh(ver)
    return {"version": map_package_version(ver), "eligible_for_latest_promotion": eligible_latest}


@router.post("/{version_id}/promote")
def promote_specific_version(version_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Promote a specific non-yanked version to parent PackageRecord.latest_version."""
    ver = _fetch_version_or_404(db, version_id)
    if ver.is_yanked:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot promote a yanked package version to latest",
        )
    pkg = ensure_package_or_404(db, ver.package_id)
    prev = pkg.latest_version
    pkg.latest_version = ver.version
    record_chain_audit_entry(
        db,
        org_id=pkg.org_id,
        action="package_version.promote",
        resource_type="package_version",
        resource_id=ver.id,
        payload={"previous": prev, "new_latest": ver.version},
    )
    db.commit()
    return {"package_id": pkg.id, "previous_latest": prev, "latest_version": ver.version}


@router.post("/{version_id}/verify-integrity")
def verify_single_version_integrity(
    version_id: str,
    payload: VersionIntegrityRequest = Body(default_factory=VersionIntegrityRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Verify SHA-256 checksum integrity for a published version payload or stored digest."""
    ver = _fetch_version_or_404(db, version_id)
    expected = (ver.digest_sha256 or "").strip().lower()
    if payload.content_base64 is not None:
        try:
            blob = base64.b64decode(payload.content_base64.encode("ascii"), validate=True)
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid base64 body") from exc
        return {"version_id": ver.id, **verify_artifact_integrity(blob, expected)}
    if payload.content_text is not None:
        return {"version_id": ver.id, **verify_artifact_integrity(payload.content_text.encode("utf-8"), expected)}
    valid = bool(_HEX64_RE.match(expected))
    return {
        "version_id": ver.id,
        "valid": valid,
        "digest_sha256": expected,
        "sri_sha256": compute_sri_sha256(expected) if valid else None,
    }


@router.get("/{version_id}/diff/{other_version_id}")
def diff_package_versions_get(version_id: str, other_version_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compare metadata, size, digest, and commit SHA between two package versions via GET."""
    left = _fetch_version_or_404(db, version_id)
    right = _fetch_version_or_404(db, other_version_id)
    return _diff_two_versions(left, right)


@router.get("/{version_id}/manifest")
def get_version_ecosystem_manifest(version_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Render ecosystem-specific metadata descriptor (PyPI/npm/OCI) for a single version."""
    ver = _fetch_version_or_404(db, version_id)
    pkg = ensure_package_or_404(db, ver.package_id)
    if pkg.ecosystem == "oci":
        return build_oci_manifest_stub(pkg, ver)
    if pkg.ecosystem == "npm":
        return build_npm_packument(pkg, [ver])
    if pkg.ecosystem == "pypi":
        return build_pypi_simple_index(pkg, [ver])
    clean_hex = (ver.digest_sha256 or "").strip().lower()
    return {
        "ecosystem": pkg.ecosystem,
        "package": pkg.name,
        "version": ver.version,
        "digest_sha256": clean_hex,
        "sri_sha256": compute_sri_sha256(clean_hex) if _HEX64_RE.match(clean_hex) else None,
        "size_bytes": ver.size_bytes,
        "commit_sha": ver.commit_sha,
        "is_yanked": ver.is_yanked,
        "metadata_json": dict(ver.metadata_json or {}),
    }
