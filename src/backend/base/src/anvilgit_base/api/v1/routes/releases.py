"""API v1 router for SemVer Releases, Conventional Commit changelogs, SHA256SUMS manifests, and downloads."""

from __future__ import annotations

import hashlib
import secrets
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.pr_community_engine import (
    PrWorkflowError,
    build_release_notes_markdown,
    build_sha256sums_manifest,
    classify_commits_for_release,
)
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.github_ai_mappers import (
    build_gh_export_response,
    delete_gh_row_with_audit,
    make_gh_code,
    map_release,
    resolve_gh_record_404,
    resolve_scope_pair,
    validate_release_fk_bundle,
)
from anvilgit_base.api.v1.schemas.github_ai import ReleaseCreate, ReleaseNotesRequest, ReleaseUpdate
from anvilgit_base.db.models import ReleaseRecord
from anvilgit_base.db.models_github_ai import compare_semver_tags, parse_semver_tag
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/releases", tags=["releases"])

_RELEASE_EXPORT_COLS: tuple[str, ...] = (
    "id",
    "repo_id",
    "release_code",
    "tag_name",
    "semver",
    "name",
    "status",
    "is_draft",
    "is_prerelease",
    "is_latest",
    "asset_count",
    "download_count",
    "checksum_manifest_sha256",
    "published_at",
)


def _release_filter_stmt(
    *,
    org_id: str | None = None,
    repo_id: str | None = None,
    status_filter: str | None = None,
    is_draft: bool | None = None,
    is_prerelease: bool | None = None,
    is_latest: bool | None = None,
    search: str | None = None,
) -> Any:
    stmt = select(ReleaseRecord)
    if org_id:
        stmt = stmt.where(ReleaseRecord.org_id == org_id)
    if repo_id:
        stmt = stmt.where(ReleaseRecord.repo_id == repo_id)
    if status_filter:
        stmt = stmt.where(ReleaseRecord.status == status_filter.strip().lower())
    if is_draft is not None:
        stmt = stmt.where(ReleaseRecord.is_draft.is_(is_draft))
    if is_prerelease is not None:
        stmt = stmt.where(ReleaseRecord.is_prerelease.is_(is_prerelease))
    if is_latest is not None:
        stmt = stmt.where(ReleaseRecord.is_latest.is_(is_latest))
    if search and search.strip():
        pat = f"%{search.strip()}%"
        stmt = stmt.where(
            ReleaseRecord.tag_name.ilike(pat) | ReleaseRecord.name.ilike(pat) | ReleaseRecord.release_code.ilike(pat)
        )
    return stmt


def _generate_unique_semver_tag(db: Session, repo_id: str) -> str:
    seed_patch = int(secrets.token_hex(2), 16) % 900 + 100
    for bump in range(12):
        candidate = f"v3.0.{seed_patch + bump}"
        exists = db.execute(
            select(ReleaseRecord.id).where(ReleaseRecord.repo_id == repo_id, ReleaseRecord.tag_name == candidate)
        ).scalars().first()
        if exists is None:
            return candidate
    return f"v3.0.{seed_patch}-{secrets.token_hex(2)}"


def _compute_manifest_digest_safe(assets: list[dict[str, Any]]) -> tuple[str, str]:
    if not assets:
        return "", ""
    try:
        return build_sha256sums_manifest(assets)
    except PrWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


def _promote_latest_flag(db: Session, target: ReleaseRecord) -> int:
    siblings = list(
        db.execute(
            select(ReleaseRecord).where(
                ReleaseRecord.repo_id == target.repo_id,
                ReleaseRecord.id != target.id,
                ReleaseRecord.is_latest.is_(True),
            )
        ).scalars().all()
    )
    for sib in siblings:
        sib.is_latest = False
    target.is_latest = True
    return len(siblings)


@router.get("")
def list_releases(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    is_draft: bool | None = Query(default=None),
    is_prerelease: bool | None = Query(default=None),
    is_latest: bool | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List repository releases ordered by SemVer components and publication timestamp."""
    stmt = _release_filter_stmt(
        org_id=org_id,
        repo_id=repo_id,
        status_filter=status_filter,
        is_draft=is_draft,
        is_prerelease=is_prerelease,
        is_latest=is_latest,
        search=search,
    ).order_by(
        desc(ReleaseRecord.semver_major),
        desc(ReleaseRecord.semver_minor),
        desc(ReleaseRecord.semver_patch),
        desc(ReleaseRecord.created_at),
    )
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_release)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_release(
    payload: ReleaseCreate = Body(default_factory=ReleaseCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a SemVer release (empty {} assigns a unique v3.0.x draft tag)."""
    org, repo = resolve_scope_pair(db, payload.org_id, payload.repo_id)
    fks = validate_release_fk_bundle(db, tag_id=payload.tag_id, author_id=payload.author_id)
    code = (payload.release_code or make_gh_code("REL")).strip().upper()
    tag = (payload.tag_name or _generate_unique_semver_tag(db, repo.id)).strip()
    dup = db.execute(
        select(ReleaseRecord).where(ReleaseRecord.repo_id == repo.id, ReleaseRecord.tag_name == tag)
    ).scalars().first()
    if dup is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Release tag '{tag}' already exists in repo '{repo.id}'")
    try:
        parsed = parse_semver_tag(tag)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    _, manifest_sha = _compute_manifest_digest_safe(payload.assets_json)
    is_pre = bool(payload.is_prerelease or parsed["prerelease"])
    eff_status = payload.status
    if "status" not in payload.model_fields_set:
        eff_status = "draft" if payload.is_draft else ("prerelease" if is_pre else "published")
    row = ReleaseRecord(
        org_id=org.id,
        repo_id=repo.id,
        tag_id=fks["tag_id"],
        author_id=fks["author_id"],
        release_code=code,
        tag_name=tag,
        target_commitish=payload.target_commitish,
        name=payload.name.strip() or f"Release {tag}",
        body_markdown=payload.body_markdown,
        semver_major=parsed["major"],
        semver_minor=parsed["minor"],
        semver_patch=parsed["patch"],
        semver_prerelease=parsed["prerelease"],
        status=eff_status,
        is_draft=eff_status == "draft",
        is_prerelease=is_pre or eff_status == "prerelease",
        is_latest=False,
        assets_json=list(payload.assets_json or []),
        checksum_manifest_sha256=manifest_sha,
        sbom_uri=payload.sbom_uri,
        published_at=datetime.now(timezone.utc) if eff_status in ("published", "prerelease") else None,
    )
    db.add(row)
    db.flush()
    if payload.is_latest and eff_status == "published":
        _promote_latest_flag(db, row)
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="release.create",
        resource_type="release",
        resource_id=row.id,
        payload={"release_code": row.release_code, "tag_name": row.tag_name, "status": row.status},
    )
    db.commit()
    db.refresh(row)
    return map_release(row)


@router.get("/stats")
def get_release_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aggregate release counts, asset adoption, SBOM attestation, and total downloads."""
    rows = list(db.execute(_release_filter_stmt(org_id=org_id, repo_id=repo_id)).scalars().all())
    by_status = Counter(r.status for r in rows)
    total_assets = sum(len(r.assets_json or []) for r in rows)
    total_downloads = sum(int(r.download_count or 0) for r in rows)
    sbom_covered = sum(1 for r in rows if (r.sbom_uri or "").strip())
    checksum_covered = sum(1 for r in rows if (r.checksum_manifest_sha256 or "").strip())
    return {
        "total_releases": len(rows),
        "published_count": by_status.get("published", 0),
        "prerelease_count": sum(1 for r in rows if r.is_prerelease),
        "draft_count": sum(1 for r in rows if r.is_draft),
        "yanked_count": by_status.get("yanked", 0),
        "total_assets": total_assets,
        "total_downloads": total_downloads,
        "sbom_coverage_pct": round((sbom_covered / len(rows)) * 100.0, 2) if rows else 0.0,
        "checksum_coverage_pct": round((checksum_covered / len(rows)) * 100.0, 2) if rows else 0.0,
        "by_status": dict(by_status),
    }


@router.get("/export", response_model=None)
def export_releases(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export repository releases as OWASP-neutralized CSV, JSONL, or JSON."""
    rows = list(db.execute(_release_filter_stmt(org_id=org_id, repo_id=repo_id).order_by(desc(ReleaseRecord.created_at))).scalars().all())
    return build_gh_export_response(rows, map_release, _RELEASE_EXPORT_COLS, fmt=fmt, basename="releases_export")


@router.get("/latest")
def get_latest_release(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return the latest published non-prerelease release for a repository."""
    stmt = (
        select(ReleaseRecord)
        .where(ReleaseRecord.status == "published", ReleaseRecord.is_prerelease.is_(False))
        .order_by(desc(ReleaseRecord.is_latest), desc(ReleaseRecord.semver_major), desc(ReleaseRecord.semver_minor), desc(ReleaseRecord.semver_patch))
    )
    if repo_id:
        stmt = stmt.where(ReleaseRecord.repo_id == repo_id)
    row = db.execute(stmt).scalars().first()
    if row is None:
        return {"found": False, "release": None}
    return {"found": True, "release": map_release(row)}


@router.post("/generate-notes")
def generate_release_notes_preview(
    payload: ReleaseNotesRequest = Body(default_factory=ReleaseNotesRequest),
) -> dict[str, Any]:
    """Classify Conventional Commits and render deterministic Markdown release notes."""
    try:
        classified = classify_commits_for_release(payload.commit_subjects, current_tag=payload.tag_name)
        markdown = build_release_notes_markdown(
            tag_name=payload.tag_name,
            commit_subjects=payload.commit_subjects,
            assets=payload.assets,
            sbom_uri=payload.sbom_uri,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {**classified, "markdown": markdown}


@router.post("/compare-tags")
def compare_two_release_tags(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Compare two SemVer tags using strict SemVer 2.0 precedence rules."""
    left = str(body.get("left") or "v2.0.0").strip()
    right = str(body.get("right") or "v3.0.0").strip()
    try:
        cmp_val = compare_semver_tags(left, right)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    relation = "equal" if cmp_val == 0 else ("greater" if cmp_val > 0 else "less")
    return {"left": left, "right": right, "result": cmp_val, "relation": relation}


@router.get("/{release_id}")
def get_release(release_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a single release record by UUID."""
    row = resolve_gh_record_404(db, ReleaseRecord, release_id, "Release")
    return map_release(row)


@router.patch("/{release_id}")
def update_release(
    release_id: str,
    payload: ReleaseUpdate = Body(default_factory=ReleaseUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update release title, notes, SBOM URI, assets, or status."""
    row = resolve_gh_record_404(db, ReleaseRecord, release_id, "Release")
    fields = payload.model_fields_set
    if "name" in fields and payload.name is not None:
        row.name = payload.name.strip() or row.name
    for attr in ("body_markdown", "sbom_uri", "is_draft", "is_prerelease", "status"):
        if attr in fields and getattr(payload, attr) is not None:
            setattr(row, attr, getattr(payload, attr))
    if "assets_json" in fields and payload.assets_json is not None:
        _, manifest_sha = _compute_manifest_digest_safe(payload.assets_json)
        row.assets_json = list(payload.assets_json)
        row.checksum_manifest_sha256 = manifest_sha
    if "is_latest" in fields and payload.is_latest:
        _promote_latest_flag(db, row)
    db.commit()
    db.refresh(row)
    return map_release(row)


@router.delete("/{release_id}")
def delete_release(release_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a release record and write an append-only audit entry."""
    return delete_gh_row_with_audit(
        db,
        model=ReleaseRecord,
        obj_id=release_id,
        label="Release",
        action="release.delete",
        resource_type="release",
        code_attr="tag_name",
    )


@router.post("/{release_id}/publish")
def publish_release(
    release_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Publish a draft release and promote is_latest when not a prerelease."""
    row = resolve_gh_record_404(db, ReleaseRecord, release_id, "Release")
    if row.status == "yanked":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Yanked releases cannot be republished")
    row.is_draft = False
    is_pre = bool(body.get("is_prerelease", row.is_prerelease or bool(row.semver_prerelease)))
    row.is_prerelease = is_pre
    row.status = "prerelease" if is_pre else "published"
    row.published_at = datetime.now(timezone.utc)
    demoted = 0
    if not is_pre:
        demoted = _promote_latest_flag(db, row)
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="release.publish",
        resource_type="release",
        resource_id=row.id,
        payload={"tag_name": row.tag_name, "status": row.status, "demoted_previous_latest": demoted},
    )
    db.commit()
    db.refresh(row)
    return {"published": True, "demoted_previous_latest": demoted, "release": map_release(row)}


@router.post("/{release_id}/yank")
def yank_release(
    release_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Yank a published release to warn downstream consumers."""
    row = resolve_gh_record_404(db, ReleaseRecord, release_id, "Release")
    reason = str(body.get("reason") or "Security or regression advisory").strip()[:280]
    row.status = "yanked"
    row.is_latest = False
    row.body_markdown = f"> YANKED: {reason}\n\n{row.body_markdown}" if "YANKED:" not in row.body_markdown else row.body_markdown
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="release.yank",
        resource_type="release",
        resource_id=row.id,
        payload={"tag_name": row.tag_name, "reason": reason},
    )
    db.commit()
    db.refresh(row)
    return {"yanked": True, "reason": reason, "release": map_release(row)}


@router.post("/{release_id}/assets")
def attach_release_asset(
    release_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Attach a binary asset descriptor and recompute the SHA256SUMS manifest digest."""
    row = resolve_gh_record_404(db, ReleaseRecord, release_id, "Release")
    name = str(body.get("name") or f"anvilgit-{row.tag_name}.tar.gz").strip()
    size_bytes = max(0, int(body.get("size_bytes", 1024)))
    digest = str(body.get("sha256") or hashlib.sha256(name.encode("utf-8")).hexdigest()).strip().lower()
    assets = list(row.assets_json or [])
    assets.append({"name": name, "size_bytes": size_bytes, "sha256": digest, "content_type": str(body.get("content_type") or "application/gzip")})
    manifest, overall = _compute_manifest_digest_safe(assets)
    row.assets_json = assets
    row.checksum_manifest_sha256 = overall
    db.commit()
    db.refresh(row)
    return {"asset_count": len(assets), "manifest_sha256": overall, "checksums": manifest, "release": map_release(row)}


@router.get("/{release_id}/checksums")
def get_release_checksums(release_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Emit canonical SHA256SUMS manifest text for a release's attached assets."""
    row = resolve_gh_record_404(db, ReleaseRecord, release_id, "Release")
    manifest, overall = _compute_manifest_digest_safe(list(row.assets_json or []))
    return {"release_id": row.id, "tag_name": row.tag_name, "manifest_sha256": overall, "sha256sums": manifest}


@router.post("/{release_id}/record-download")
def record_release_download(release_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Increment download telemetry counter for a release."""
    row = resolve_gh_record_404(db, ReleaseRecord, release_id, "Release")
    row.download_count = int(row.download_count or 0) + 1
    db.commit()
    db.refresh(row)
    return {"release_id": row.id, "tag_name": row.tag_name, "download_count": row.download_count}


@router.get("/feed/timeline")
def list_release_timeline(
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Emit chronologically ordered release stream for changelog feeds."""
    stmt = select(ReleaseRecord).where(ReleaseRecord.is_draft.is_(False))
    if repo_id:
        stmt = stmt.where(ReleaseRecord.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(ReleaseRecord.published_at), desc(ReleaseRecord.created_at)).limit(limit)).scalars().all())
    feed = [
        {
            "release_code": r.release_code,
            "tag_name": r.tag_name,
            "name": r.name,
            "status": r.status,
            "is_latest": r.is_latest,
            "asset_count": len(r.assets_json or []),
            "published_at": r.published_at.isoformat() if r.published_at else None,
        }
        for r in rows
    ]
    return {"count": len(feed), "items": feed}


@router.get("/audit/missing-sbom")
def list_releases_missing_sbom(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Flag published releases lacking an SBOM attestation URI."""
    rows = list(
        db.execute(
            select(ReleaseRecord).where(ReleaseRecord.status == "published")
        ).scalars().all()
    )
    missing = [map_release(r) for r in rows if not (r.sbom_uri or "").strip()]
    return {"total_published": len(rows), "missing_sbom_count": len(missing), "items": missing}


@router.post("/{release_id}/verify-manifest")
def verify_release_asset_manifest(
    release_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Recompute SHA256SUMS manifest digest and compare against stored attestation."""
    row = resolve_gh_record_404(db, ReleaseRecord, release_id, "Release")
    assets = list(row.assets_json or [])
    if not assets:
        return {"release_id": row.id, "valid": True, "asset_count": 0, "reason": "no_assets"}
    manifest, computed = _compute_manifest_digest_safe(assets)
    expected = str(body.get("expected_sha256") or row.checksum_manifest_sha256 or "").strip().lower()
    matched = (computed == expected) if expected else True
    return {
        "release_id": row.id,
        "tag_name": row.tag_name,
        "valid": matched,
        "expected_sha256": expected,
        "computed_sha256": computed,
        "asset_count": len(assets),
        "manifest_excerpt": manifest[:600],
    }


@router.post("/{release_id}/promote")
def promote_prerelease_to_stable(release_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Promote a prerelease to stable published release and update is_latest flag."""
    row = resolve_gh_record_404(db, ReleaseRecord, release_id, "Release")
    if row.status not in ("prerelease", "draft"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot promote release from status '{row.status}'",
        )
    row.is_draft = False
    row.is_prerelease = False
    row.status = "published"
    row.published_at = datetime.now(timezone.utc)
    demoted = _promote_latest_flag(db, row)
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="release.promote",
        resource_type="release",
        resource_id=row.id,
        payload={"tag_name": row.tag_name, "demoted_count": demoted},
    )
    db.commit()
    db.refresh(row)
    return {"promoted": True, "demoted_previous_latest": demoted, "release": map_release(row)}


@router.get("/audit/semver-gaps")
def detect_release_semver_ordering(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Audit repository releases sorted by SemVer 2.0 precedence and flag pre-release dominance."""
    rows = list(db.execute(_release_filter_stmt(repo_id=repo_id)).scalars().all())
    by_major: Counter[int] = Counter(int(r.semver_major or 0) for r in rows)
    ordered = sorted(
        rows,
        key=lambda r: (int(r.semver_major or 0), int(r.semver_minor or 0), int(r.semver_patch or 0), 0 if r.semver_prerelease else 1),
        reverse=True,
    )
    return {
        "total_releases": len(rows),
        "by_major_version": dict(sorted(by_major.items(), reverse=True)),
        "highest_tag": ordered[0].tag_name if ordered else None,
        "latest_flagged": next((r.tag_name for r in ordered if r.is_latest), None),
        "ordered_tags": [r.tag_name for r in ordered[:25]],
    }

