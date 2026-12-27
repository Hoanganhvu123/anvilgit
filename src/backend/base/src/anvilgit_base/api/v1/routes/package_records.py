"""FastAPI router for multi-ecosystem package registry (PyPI, npm, OCI, Cargo, generic) with index views and coordinate checks."""

from __future__ import annotations

import secrets
from collections import Counter, defaultdict
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import asc, desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.registry_mirror_engine import (
    SUPPORTED_ECOSYSTEMS,
    build_npm_packument,
    build_oci_manifest_stub,
    build_pypi_simple_index,
    build_registry_coordinate,
    matches_semver_constraint,
    normalize_package_name,
    parse_semver,
    select_best_version,
    summarize_registry_health,
)
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import (
    ensure_org_or_404,
    ensure_repo_or_404,
    map_package_record,
    map_package_version,
    record_chain_audit_entry,
    sort_package_versions_desc,
)
from anvilgit_base.api.v1.schemas import Ecosystem, PackageRecordCreate, PackageRecordUpdate
from anvilgit_base.db.models import PackageRecord, PackageVersion
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/packages", tags=["packages"])

_ECOSYSTEM_META: dict[str, dict[str, str]] = {
    "pypi": {"title": "Python Package Index (PEP 503/691)", "registry_url": "https://registry.anvilgit.local/pypi/simple"},
    "npm": {"title": "npm Scoped Registry", "registry_url": "https://registry.anvilgit.local/npm/"},
    "oci": {"title": "OCI v1.1 Container Registry", "registry_url": "oci://registry.anvilgit.local/"},
    "cargo": {"title": "Cargo Sparse Crate Registry", "registry_url": "sparse+https://registry.anvilgit.local/cargo/"},
    "generic": {"title": "Generic Binary Artifacts", "registry_url": "https://registry.anvilgit.local/generic/"},
}
_PACKAGE_CSV_COLUMNS = (
    "id",
    "org_id",
    "repo_id",
    "ecosystem",
    "name",
    "coordinate",
    "latest_version",
    "download_count",
    "is_public",
    "created_at",
)


class CoordinateCheckRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    coordinate: str | None = None
    ecosystem: str = Field(default="pypi", max_length=24)
    name: str = Field(default="", max_length=160)
    version: str | None = Field(default=None, max_length=64)
    constraint: str | None = Field(default=None, max_length=64)


class BulkVisibilityRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    package_ids: list[str] = Field(default_factory=list)
    is_public: bool = False


class DependencySpec(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ecosystem: str = Field(default="pypi", max_length=24)
    name: str = Field(min_length=1, max_length=160)
    constraint: str = Field(default="*", max_length=64)
    allow_prerelease: bool = False


class DependencyResolveRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    dependencies: list[DependencySpec] = Field(default_factory=list)
    org_id: str | None = None


class PackageVisibilityAction(BaseModel):
    model_config = ConfigDict(extra="ignore")
    is_public: bool | None = None


class DownloadIncrementRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    amount: int = Field(default=1, ge=1, le=1000)
    version: str | None = None


def _get_package_or_404(db: Session, package_id: str) -> PackageRecord:
    pkg = db.execute(select(PackageRecord).where(PackageRecord.id == package_id)).scalars().first()
    if pkg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"PackageRecord '{package_id}' not found")
    return pkg


def _package_csv_projection(items: list[PackageRecord]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for pkg in items:
        rows.append(
            {
                "id": pkg.id,
                "org_id": pkg.org_id,
                "repo_id": pkg.repo_id or "",
                "ecosystem": pkg.ecosystem,
                "name": pkg.name,
                "coordinate": f"{pkg.ecosystem}:{pkg.name}@{pkg.latest_version}",
                "latest_version": pkg.latest_version,
                "download_count": pkg.download_count,
                "is_public": pkg.is_public,
                "created_at": pkg.created_at.isoformat() if pkg.created_at else "",
            }
        )
    return rows


def _parse_coordinate_text(raw: str) -> tuple[str, str, str | None]:
    text = raw.strip()
    eco = "generic"
    rest = text
    if ":" in text and not text.startswith("@"):
        head, tail = text.split(":", 1)
        if head.lower() in SUPPORTED_ECOSYSTEMS:
            eco = head.lower()
            rest = tail
    version: str | None = None
    if "@" in rest and not (rest.startswith("@") and rest.count("@") == 1):
        name_part, ver_part = rest.rsplit("@", 1)
        rest = name_part
        version = ver_part or None
    return eco, rest.strip(), version


@router.get("")
@router.get("/")
def list_packages(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    ecosystem: str | None = Query(default=None),
    is_public: bool | None = Query(default=None),
    min_downloads: int | None = Query(default=None, ge=0),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List packages with ecosystem, org, repo, visibility, download floor, and name filters."""
    stmt = select(PackageRecord)
    if org_id:
        stmt = stmt.where(PackageRecord.org_id == org_id)
    if repo_id:
        stmt = stmt.where(PackageRecord.repo_id == repo_id)
    if ecosystem:
        stmt = stmt.where(PackageRecord.ecosystem == ecosystem.strip().lower())
    if is_public is not None:
        stmt = stmt.where(PackageRecord.is_public == is_public)
    if min_downloads is not None:
        stmt = stmt.where(PackageRecord.download_count >= min_downloads)
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(PackageRecord.name.ilike(needle) | PackageRecord.description.ilike(needle))
    stmt = stmt.order_by(desc(PackageRecord.download_count), asc(PackageRecord.name))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_package_record)


@router.post("", status_code=status.HTTP_201_CREATED)
@router.post("/", status_code=status.HTTP_201_CREATED)
def create_package(
    payload: PackageRecordCreate = Body(default_factory=PackageRecordCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Publish a new package coordinate after checking org/repo FKs and ecosystem naming rules."""
    org = ensure_org_or_404(db, payload.org_id)
    repo = ensure_repo_or_404(db, payload.repo_id) if payload.repo_id else None
    eco = payload.ecosystem.value
    raw_name = (payload.name or "").strip() or f"anvil-pkg-{secrets.token_hex(3)}"
    norm_name, valid, reason = normalize_package_name(eco, raw_name)
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "invalid_package_name", "ecosystem": eco, "reason": reason},
        )
    pkg = PackageRecord(
        org_id=org.id,
        repo_id=repo.id if repo is not None else None,
        ecosystem=eco,
        name=norm_name,
        description=payload.description,
        latest_version=payload.latest_version,
        download_count=payload.download_count,
        is_public=payload.is_public,
    )
    db.add(pkg)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Package '{eco}:{norm_name}' already exists in org '{org.id}'",
        ) from exc
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="package.create",
        resource_type="package_record",
        resource_id=pkg.id,
        payload={"ecosystem": eco, "name": norm_name, "is_public": pkg.is_public},
    )
    db.commit()
    db.refresh(pkg)
    out = map_package_record(pkg)
    out["install_info"] = build_registry_coordinate(pkg)
    return out


@router.get("/stats")
def get_package_registry_stats(
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return registry health summary, visibility breakdown, and ecosystem totals."""
    pkg_stmt = select(PackageRecord)
    if org_id:
        pkg_stmt = pkg_stmt.where(PackageRecord.org_id == org_id)
    packages = list(db.execute(pkg_stmt).scalars().all())
    pkg_ids = [p.id for p in packages]
    versions = (
        list(db.execute(select(PackageVersion).where(PackageVersion.package_id.in_(pkg_ids))).scalars().all())
        if pkg_ids
        else []
    )
    health = summarize_registry_health(packages, versions)
    public_cnt = sum(1 for p in packages if p.is_public)
    return {
        **health,
        "public_count": public_cnt,
        "private_count": len(packages) - public_cnt,
        "supported_ecosystems": sorted(SUPPORTED_ECOSYSTEMS),
    }


@router.get("/export", response_model=None)
def export_packages(
    fmt: str = Query(default="json", pattern="^(json|jsonl|csv)$"),
    ecosystem: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export package catalog as JSON, JSONL, or OWASP-safe CSV."""
    stmt = select(PackageRecord).order_by(asc(PackageRecord.ecosystem), asc(PackageRecord.name))
    if ecosystem:
        stmt = stmt.where(PackageRecord.ecosystem == ecosystem.strip().lower())
    rows = list(db.execute(stmt).scalars().all())
    if fmt == "csv":
        fname = sanitize_export_filename("packages_export", default_ext=".csv")
        return Response(
            content=rows_to_csv_bytes(_package_csv_projection(rows), fieldnames=_PACKAGE_CSV_COLUMNS),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    if fmt == "jsonl":
        fname = sanitize_export_filename("packages_export", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(_package_csv_projection(rows)),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"count": len(rows), "items": [map_package_record(r) for r in rows]}


@router.get("/export.csv", response_model=None)
def download_packages_csv(
    public_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    """Download package registry rows as formula-neutralized CSV."""
    stmt = select(PackageRecord).order_by(asc(PackageRecord.ecosystem), asc(PackageRecord.name))
    if public_only:
        stmt = stmt.where(PackageRecord.is_public.is_(True))
    rows = list(db.execute(stmt).scalars().all())
    fname = sanitize_export_filename("anvilgit_packages", default_ext=".csv")
    return Response(
        content=rows_to_csv_bytes(_package_csv_projection(rows), fieldnames=_PACKAGE_CSV_COLUMNS),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/ecosystems/{ecosystem}")
def get_ecosystem_index(
    ecosystem: str,
    org_id: str | None = Query(default=None),
    public_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return ecosystem-specific index summary for PyPI, npm, OCI, Cargo, or generic."""
    eco = ecosystem.strip().lower()
    if eco not in SUPPORTED_ECOSYSTEMS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unsupported ecosystem '{ecosystem}'; expected one of {sorted(SUPPORTED_ECOSYSTEMS)}",
        )
    stmt = select(PackageRecord).where(PackageRecord.ecosystem == eco)
    if org_id:
        stmt = stmt.where(PackageRecord.org_id == org_id)
    if public_only:
        stmt = stmt.where(PackageRecord.is_public.is_(True))
    pkgs = list(db.execute(stmt.order_by(desc(PackageRecord.download_count), asc(PackageRecord.name))).scalars().all())
    meta = _ECOSYSTEM_META[eco]
    return {
        "ecosystem": eco,
        "title": meta["title"],
        "registry_url": meta["registry_url"],
        "package_count": len(pkgs),
        "public_count": sum(1 for p in pkgs if p.is_public),
        "total_downloads": sum(p.download_count for p in pkgs),
        "packages": [build_registry_coordinate(p) for p in pkgs],
    }


@router.get("/ecosystems/{ecosystem}/simple")
def get_ecosystem_simple_catalog(ecosystem: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Render minimal PEP 691 / catalog project list for an ecosystem."""
    eco = ecosystem.strip().lower()
    if eco not in SUPPORTED_ECOSYSTEMS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown ecosystem '{ecosystem}'")
    pkgs = list(
        db.execute(select(PackageRecord).where(PackageRecord.ecosystem == eco).order_by(asc(PackageRecord.name)))
        .scalars()
        .all()
    )
    return {
        "meta": {"api-version": "1.1", "ecosystem": eco},
        "projects": [{"name": normalize_package_name(eco, p.name)[0], "latest": p.latest_version} for p in pkgs],
    }


@router.post("/validate-coordinate")
def validate_dependency_coordinate(
    payload: CoordinateCheckRequest = Body(default_factory=CoordinateCheckRequest),
) -> dict[str, Any]:
    """Validate package coordinate syntax, ecosystem rules, SemVer, and optional constraint."""
    if payload.coordinate:
        eco, name, ver = _parse_coordinate_text(payload.coordinate)
    else:
        eco, name, ver = payload.ecosystem.strip().lower(), payload.name.strip(), payload.version
    norm_name, name_valid, reason = normalize_package_name(eco, name)
    semver_valid = True
    semver_error = ""
    if ver:
        try:
            parse_semver(ver)
        except ValueError as exc:
            semver_valid = False
            semver_error = str(exc)
    constraint_ok: bool | None = None
    if ver and payload.constraint:
        constraint_ok = matches_semver_constraint(ver, payload.constraint)
    return {
        "ecosystem": eco,
        "input_name": name,
        "normalized_name": norm_name,
        "name_valid": name_valid,
        "name_reason": reason,
        "version": ver,
        "semver_valid": semver_valid,
        "semver_error": semver_error,
        "constraint_matched": constraint_ok,
        "valid": name_valid and semver_valid and (constraint_ok is not False),
    }


@router.get("/version-matrix")
def get_package_version_matrix(
    ecosystem: str | None = Query(default=None),
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Build cross-package matrix of stable, prerelease, and yanked versions plus storage."""
    stmt = select(PackageRecord)
    if ecosystem:
        stmt = stmt.where(PackageRecord.ecosystem == ecosystem.strip().lower())
    if org_id:
        stmt = stmt.where(PackageRecord.org_id == org_id)
    pkgs = list(db.execute(stmt.order_by(asc(PackageRecord.ecosystem), asc(PackageRecord.name))).scalars().all())
    pkg_ids = [p.id for p in pkgs]
    versions = (
        list(db.execute(select(PackageVersion).where(PackageVersion.package_id.in_(pkg_ids))).scalars().all())
        if pkg_ids
        else []
    )
    grouped: dict[str, list[PackageVersion]] = defaultdict(list)
    for ver in versions:
        grouped[ver.package_id].append(ver)
    matrix: list[dict[str, Any]] = []
    for pkg in pkgs:
        vlist = sort_package_versions_desc(grouped[pkg.id])
        yanked = sum(1 for v in vlist if v.is_yanked)
        prereleases = sum(1 for v in vlist if "-" in v.version)
        matrix.append(
            {
                "package_id": pkg.id,
                "ecosystem": pkg.ecosystem,
                "name": pkg.name,
                "latest_version": pkg.latest_version,
                "total_versions": len(vlist),
                "stable_versions": len(vlist) - prereleases,
                "prerelease_versions": prereleases,
                "yanked_versions": yanked,
                "storage_bytes": sum(v.size_bytes for v in vlist),
                "download_count": pkg.download_count,
                "is_public": pkg.is_public,
            }
        )
    return {"package_count": len(matrix), "matrix": matrix}


@router.post("/bulk-visibility")
def bulk_toggle_package_visibility(
    payload: BulkVisibilityRequest = Body(default_factory=BulkVisibilityRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Batch update package public/private visibility flags with audit chain entries."""
    if not payload.package_ids:
        return {"updated_ids": [], "is_public": payload.is_public}
    pkgs = list(db.execute(select(PackageRecord).where(PackageRecord.id.in_(payload.package_ids))).scalars().all())
    updated: list[str] = []
    orgs: Counter[str] = Counter()
    for pkg in pkgs:
        pkg.is_public = payload.is_public
        updated.append(pkg.id)
        orgs[pkg.org_id] += 1
    for org_id, count in orgs.items():
        record_chain_audit_entry(
            db,
            org_id=org_id,
            action="package.bulk_visibility",
            resource_type="package_record",
            resource_id=org_id,
            payload={"is_public": payload.is_public, "count": count},
        )
    db.commit()
    return {"updated_count": len(updated), "updated_ids": updated, "is_public": payload.is_public}


@router.post("/resolve-dependencies")
def resolve_dependency_lock(
    payload: DependencyResolveRequest = Body(default_factory=DependencyResolveRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Resolve dependency specifications against stored packages and SemVer constraints."""
    resolved: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    for dep in payload.dependencies:
        eco = dep.ecosystem.strip().lower()
        norm_name, valid, reason = normalize_package_name(eco, dep.name)
        if not valid:
            unresolved.append({"ecosystem": eco, "name": dep.name, "reason": reason})
            continue
        stmt = select(PackageRecord).where(PackageRecord.ecosystem == eco, PackageRecord.name == norm_name)
        if payload.org_id:
            stmt = stmt.where(PackageRecord.org_id == payload.org_id)
        pkg = db.execute(stmt).scalars().first()
        if pkg is None:
            unresolved.append({"ecosystem": eco, "name": norm_name, "reason": "package_not_found"})
            continue
        versions = list(
            db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all()
        )
        best = select_best_version(
            versions,
            constraint=dep.constraint,
            allow_yanked=False,
            allow_prerelease=dep.allow_prerelease,
        )
        if best is None:
            unresolved.append({"ecosystem": eco, "name": norm_name, "constraint": dep.constraint, "reason": "no_matching_version"})
            continue
        resolved.append({"ecosystem": eco, "name": norm_name, "constraint": dep.constraint, "selected": best})
    return {"resolved": resolved, "unresolved": unresolved, "all_satisfied": not unresolved}


@router.get("/top-downloads")
def get_top_downloaded_packages(
    ecosystem: str | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Rank packages by download count and compute share of ecosystem download volume."""
    stmt = select(PackageRecord)
    if ecosystem:
        stmt = stmt.where(PackageRecord.ecosystem == ecosystem.strip().lower())
    all_pkgs = list(db.execute(stmt.order_by(desc(PackageRecord.download_count))).scalars().all())
    total_dl = sum(p.download_count for p in all_pkgs)
    top = all_pkgs[:limit]
    return {
        "total_downloads": total_dl,
        "leaderboard": [
            {
                "rank": idx,
                "id": p.id,
                "ecosystem": p.ecosystem,
                "name": p.name,
                "latest_version": p.latest_version,
                "download_count": p.download_count,
                "share_pct": round((p.download_count / total_dl) * 100.0, 2) if total_dl else 0.0,
            }
            for idx, p in enumerate(top, start=1)
        ],
    }


@router.get("/enums")
def get_package_enums() -> dict[str, Any]:
    """Return supported package ecosystems, registry URLs, and naming conventions."""
    return {
        "ecosystems": [item.value for item in Ecosystem],
        "registry_endpoints": _ECOSYSTEM_META,
    }


@router.get("/{package_id}")
def get_package_detail(package_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a single package record enriched with install coordinate and version stats."""
    pkg = _get_package_or_404(db, package_id)
    versions = list(
        db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all()
    )
    out = map_package_record(pkg)
    out["version_count"] = len(versions)
    out["yanked_count"] = sum(1 for v in versions if v.is_yanked)
    out["install_info"] = build_registry_coordinate(pkg)
    return out


@router.patch("/{package_id}")
def update_package(
    package_id: str,
    payload: PackageRecordUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update package description, latest_version (validated SemVer), or visibility."""
    pkg = _get_package_or_404(db, package_id)
    fields = payload.model_fields_set
    if "description" in fields and payload.description is not None:
        pkg.description = payload.description
    if "latest_version" in fields and payload.latest_version is not None:
        try:
            parse_semver(payload.latest_version)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        pkg.latest_version = payload.latest_version.strip()
    if "is_public" in fields and payload.is_public is not None:
        pkg.is_public = payload.is_public
    db.commit()
    db.refresh(pkg)
    return map_package_record(pkg)


@router.delete("/{package_id}")
def delete_package(package_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a package record and cascade its stored versions."""
    pkg = _get_package_or_404(db, package_id)
    org_id = pkg.org_id
    coord = f"{pkg.ecosystem}:{pkg.name}"
    db.delete(pkg)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="package.delete",
        resource_type="package_record",
        resource_id=package_id,
        payload={"coordinate": coord},
    )
    db.commit()
    return {"deleted": True, "id": package_id, "coordinate": coord}


@router.post("/{package_id}/visibility")
def toggle_package_visibility(
    package_id: str,
    payload: PackageVisibilityAction = Body(default_factory=PackageVisibilityAction),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Toggle or explicitly set a package's public visibility flag."""
    pkg = _get_package_or_404(db, package_id)
    pkg.is_public = (not pkg.is_public) if payload.is_public is None else payload.is_public
    record_chain_audit_entry(
        db,
        org_id=pkg.org_id,
        action="package.visibility",
        resource_type="package_record",
        resource_id=pkg.id,
        payload={"is_public": pkg.is_public},
    )
    db.commit()
    db.refresh(pkg)
    return map_package_record(pkg)


@router.post("/{package_id}/download")
def increment_package_download(
    package_id: str,
    payload: DownloadIncrementRequest = Body(default_factory=DownloadIncrementRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Increment package download counter and optionally guard yanked version downloads."""
    pkg = _get_package_or_404(db, package_id)
    if payload.version:
        ver = (
            db.execute(
                select(PackageVersion).where(
                    PackageVersion.package_id == pkg.id,
                    PackageVersion.version == payload.version.strip(),
                )
            )
            .scalars()
            .first()
        )
        if ver is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Version '{payload.version}' not found")
        if ver.is_yanked:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Version '{payload.version}' is yanked")
    pkg.download_count += payload.amount
    db.commit()
    db.refresh(pkg)
    return {
        "package_id": pkg.id,
        "incremented_by": payload.amount,
        "download_count": pkg.download_count,
    }


@router.get("/{package_id}/pypi-simple")
def get_package_pypi_simple_index(package_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Serve PEP 503/691 JSON simple-index metadata stub for a package."""
    pkg = _get_package_or_404(db, package_id)
    versions = list(
        db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all()
    )
    return build_pypi_simple_index(pkg, versions)


@router.get("/{package_id}/npm-metadata")
def get_package_npm_packument(package_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Serve npm packument metadata stub with dist-tags and SRI integrity strings."""
    pkg = _get_package_or_404(db, package_id)
    versions = list(
        db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all()
    )
    return build_npm_packument(pkg, versions)


@router.get("/{package_id}/oci-manifest")
def get_package_oci_manifest(
    package_id: str,
    version: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Serve OCI v1.1 manifest descriptor stub for a target or latest package version."""
    pkg = _get_package_or_404(db, package_id)
    target_ver = version.strip() if version else pkg.latest_version
    ver_row = (
        db.execute(
            select(PackageVersion).where(PackageVersion.package_id == pkg.id, PackageVersion.version == target_ver)
        )
        .scalars()
        .first()
    )
    if ver_row is None:
        if version:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Version '{version}' not found")
        ver_row = PackageVersion(package_id=pkg.id, version=pkg.latest_version, size_bytes=0)
    return build_oci_manifest_stub(pkg, ver_row)


@router.get("/{package_id}/versions")
def list_package_versions_for_package(package_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return all published versions for a package sorted descending by SemVer."""
    pkg = _get_package_or_404(db, package_id)
    versions = list(
        db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all()
    )
    sorted_vers = sort_package_versions_desc(versions)
    return {
        "package_id": pkg.id,
        "latest_version": pkg.latest_version,
        "count": len(sorted_vers),
        "versions": [map_package_version(v) for v in sorted_vers],
    }


@router.get("/{package_id}/install-info")
def get_package_install_info(
    package_id: str,
    version: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Render ecosystem install command and provenance coordinates for a package."""
    pkg = _get_package_or_404(db, package_id)
    return build_registry_coordinate(pkg, version=version)


@router.post("/{package_id}/sync-latest")
def sync_package_latest_version(
    package_id: str,
    allow_prerelease: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Recompute latest_version from the highest non-yanked stored SemVer."""
    pkg = _get_package_or_404(db, package_id)
    versions = list(
        db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all()
    )
    best = select_best_version(versions, constraint="*", allow_yanked=False, allow_prerelease=allow_prerelease)
    if best is None:
        return {"package_id": pkg.id, "changed": False, "latest_version": pkg.latest_version, "reason": "no_eligible_version"}
    previous = pkg.latest_version
    pkg.latest_version = best["version"]
    db.commit()
    return {
        "package_id": pkg.id,
        "changed": previous != pkg.latest_version,
        "previous_version": previous,
        "latest_version": pkg.latest_version,
    }
