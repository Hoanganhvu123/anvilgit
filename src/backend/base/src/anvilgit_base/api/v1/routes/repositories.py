"""Repositories API router wired to pure-Python BareObjectStore and safe storage guards."""

from __future__ import annotations

import hashlib
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.config import get_settings
from anvilgit_base.db.models import (
    AgentTrail,
    AuditLog,
    Branch,
    BranchProtectionRule,
    CommitRecord,
    GitTag,
    Organization,
    Repository,
    Worktree,
    compute_audit_log_hash,
)
from anvilgit_base.db.session import get_db
from anvilgit_base.git_core.object_store import (
    BareObjectStore,
    CorruptObjectError,
    GitObjectError,
    ObjectNotFoundError,
    RefUpdateError,
    RepositoryLayoutError,
    init_bare_repo,
    validate_ref_name,
)
from anvilgit_base.security import validate_slug

router = APIRouter(prefix="/repositories", tags=["repositories"])

VALID_VISIBILITIES = ("private", "internal", "public")
VALID_OBJECT_FORMATS = ("sha1", "sha256")
SUPPORTED_LANGUAGES = ("python", "typescript", "rust", "go", "java", "c", "cpp", "shell", "sql", "other")
SORTABLE_COLUMNS = {
    "created_at": Repository.created_at,
    "updated_at": Repository.updated_at,
    "name": Repository.name,
    "slug": Repository.slug,
    "size_kb": Repository.size_kb,
    "language": Repository.language,
}


class RepositoryCreatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = None
    slug: str | None = None
    name: str | None = None
    description: str = ""
    visibility: str = "private"
    default_branch: str = "main"
    object_format: str = "sha1"
    language: str = "python"
    size_kb: int = Field(default=0, ge=0)
    is_archived: bool = False
    max_stack_depth: int = Field(default=5, ge=1, le=5)
    created_by: str | None = None
    init_on_disk: bool = True
    seed_default_branch: bool = True

    @model_validator(mode="after")
    def _check_create_fields(self) -> RepositoryCreatePayload:
        if "visibility" in self.model_fields_set and self.visibility not in VALID_VISIBILITIES:
            raise ValueError(f"visibility must be one of {VALID_VISIBILITIES}")
        if "object_format" in self.model_fields_set and self.object_format not in VALID_OBJECT_FORMATS:
            raise ValueError(f"object_format must be one of {VALID_OBJECT_FORMATS}")
        if "default_branch" in self.model_fields_set:
            validate_ref_name(f"refs/heads/{self.default_branch}")
        return self


class RepositoryUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = None
    description: str | None = None
    visibility: str | None = None
    default_branch: str | None = None
    language: str | None = None
    size_kb: int | None = Field(default=None, ge=0)
    is_archived: bool | None = None
    max_stack_depth: int | None = Field(default=None, ge=1, le=5)

    @model_validator(mode="after")
    def _check_update_fields(self) -> RepositoryUpdatePayload:
        if "visibility" in self.model_fields_set and self.visibility is not None and self.visibility not in VALID_VISIBILITIES:
            raise ValueError(f"visibility must be one of {VALID_VISIBILITIES}")
        if "default_branch" in self.model_fields_set and self.default_branch is not None:
            validate_ref_name(f"refs/heads/{self.default_branch}")
        if "name" in self.model_fields_set and self.name is not None and not self.name.strip():
            raise ValueError("name cannot be empty")
        return self


class SlugValidationPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = None
    org_slug: str | None = None
    repo_slug: str


class BulkArchivePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_ids: list[str] = Field(default_factory=list, max_length=50)
    is_archived: bool = True
    reason: str = ""
    dry_run: bool = False


class BulkRepoCreatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    items: list[RepositoryCreatePayload] = Field(default_factory=list, max_length=50)
    dry_run: bool = False


class ArchiveTogglePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    is_archived: bool | None = None
    reason: str = ""


class InitBarePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    default_branch: str | None = None
    object_format: str | None = None


def _utc_stamp() -> datetime:
    return datetime.now(timezone.utc)


def _safe_bare_repo_path(org_slug: str, repo_slug: str) -> Path:
    safe_org = validate_slug(org_slug, label="org_slug")
    safe_repo = validate_slug(repo_slug, label="repo_slug")
    base_dir = get_settings().resolved_git_storage_dir()
    candidate = (base_dir / safe_org / f"{safe_repo}.git").resolve()
    if not candidate.is_relative_to(base_dir):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Repository path escapes git storage root")
    return candidate


def _resolve_existing_repo_disk(repo: Repository, org_slug: str) -> Path:
    base_dir = get_settings().resolved_git_storage_dir()
    if repo.disk_path:
        raw = Path(repo.disk_path)
        resolved = raw.resolve() if raw.is_absolute() else (Path.cwd() / raw).resolve()
        if resolved.is_relative_to(base_dir):
            return resolved
    return _safe_bare_repo_path(org_slug, repo.slug)


def _relative_storage_label(abs_path: Path) -> str:
    try:
        return abs_path.relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return abs_path.as_posix()


def _clone_path_for(org_slug: str, repo_slug: str) -> str:
    return f"/git/{org_slug}/{repo_slug}.git"


def _write_repo_audit(db: Session, org_id: str, action: str, repo_id: str, details: dict[str, Any]) -> None:
    latest = db.execute(
        select(AuditLog).where(AuditLog.org_id == org_id).order_by(AuditLog.sequence.desc()).limit(1)
    ).scalars().first()
    seq = (latest.sequence + 1) if latest is not None else 1
    prev_digest = latest.entry_hash if latest is not None else ("0" * 64)
    digest = compute_audit_log_hash(prev_digest, seq, "api:repositories", action, "repository", repo_id, details)
    db.add(
        AuditLog(
            org_id=org_id,
            sequence=seq,
            actor_label="api:repositories",
            action=action,
            resource_type="repository",
            resource_id=repo_id,
            payload_json=details,
            prev_hash=prev_digest,
            entry_hash=digest,
        )
    )


def _fetch_org_or_default(db: Session, org_id: str | None) -> Organization:
    if org_id is not None:
        org = db.get(Organization, org_id)
        if org is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization '{org_id}' not found")
        if not org.is_active:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Organization '{org.slug}' is inactive")
        return org
    org = db.execute(select(Organization).where(Organization.is_active.is_(True)).order_by(Organization.created_at.asc()).limit(1)).scalars().first()
    if org is None:
        org = db.execute(select(Organization).limit(1)).scalars().first()
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No organization exists; create one first")
    return org


def _render_repo(repo: Repository, org_slug: str, counts: dict[str, int] | None = None, disk_exists: bool | None = None) -> dict[str, Any]:
    clone_url = _clone_path_for(org_slug, repo.slug)
    settings = get_settings()
    disk_path_abs = _resolve_existing_repo_disk(repo, org_slug)
    present = (disk_path_abs / "HEAD").is_file() if disk_exists is None else disk_exists
    payload: dict[str, Any] = {
        "id": repo.id,
        "org_id": repo.org_id,
        "org_slug": org_slug,
        "slug": repo.slug,
        "name": repo.name,
        "description": repo.description,
        "visibility": repo.visibility,
        "default_branch": repo.default_branch,
        "object_format": repo.object_format,
        "disk_path": repo.disk_path,
        "language": repo.language,
        "size_kb": repo.size_kb,
        "is_archived": repo.is_archived,
        "max_stack_depth": repo.max_stack_depth,
        "created_by": repo.created_by,
        "clone_url": clone_url,
        "http_clone_url": f"http://{settings.host}:{settings.port}{clone_url}",
        "disk_initialized": present,
        "created_at": repo.created_at.isoformat() if repo.created_at else None,
        "updated_at": repo.updated_at.isoformat() if repo.updated_at else None,
    }
    if counts is not None:
        payload["counts"] = counts
    return payload


def _repo_child_counts(db: Session, repo_id: str) -> dict[str, int]:
    branches = int(db.execute(select(func.count()).select_from(Branch).where(Branch.repo_id == repo_id)).scalar_one() or 0)
    commits = int(db.execute(select(func.count()).select_from(CommitRecord).where(CommitRecord.repo_id == repo_id)).scalar_one() or 0)
    tags = int(db.execute(select(func.count()).select_from(GitTag).where(GitTag.repo_id == repo_id)).scalar_one() or 0)
    worktrees = int(db.execute(select(func.count()).select_from(Worktree).where(Worktree.repo_id == repo_id)).scalar_one() or 0)
    rules = int(db.execute(select(func.count()).select_from(BranchProtectionRule).where(BranchProtectionRule.repo_id == repo_id)).scalar_one() or 0)
    trails = int(db.execute(select(func.count()).select_from(AgentTrail).where(AgentTrail.repo_id == repo_id)).scalar_one() or 0)
    return {
        "branches": branches,
        "commits": commits,
        "tags": tags,
        "worktrees": worktrees,
        "protection_rules": rules,
        "trails": trails,
    }


def _repo_org_map(db: Session, repos: list[Repository]) -> dict[str, str]:
    org_ids = {r.org_id for r in repos}
    if not org_ids:
        return {}
    rows = db.execute(select(Organization.id, Organization.slug).where(Organization.id.in_(org_ids))).all()
    return {row[0]: row[1] for row in rows}


def _open_store_or_404(repo: Repository, org_slug: str) -> tuple[BareObjectStore, Path]:
    bare_path = _resolve_existing_repo_disk(repo, org_slug)
    try:
        store = BareObjectStore(bare_path, object_format=repo.object_format)
    except RepositoryLayoutError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Bare repository not initialized on disk: {exc}") from exc
    return store, bare_path


def _generate_unique_slug(db: Session, org_id: str, seed_text: str | None) -> str:
    if seed_text:
        base = "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in seed_text.lower()).strip("-._")[:48] or "repo"
    else:
        base = f"repo-{uuid.uuid4().hex[:8]}"
    candidate = base
    attempt = 1
    while db.execute(select(Repository.id).where(Repository.org_id == org_id, Repository.slug == candidate)).scalars().first() is not None:
        attempt += 1
        candidate = f"{base[:44]}-{attempt}"
    return validate_slug(candidate, label="slug")


def _export_repo_rows(db: Session, org_id: str | None, include_archived: bool) -> list[dict[str, Any]]:
    stmt = select(Repository).order_by(Repository.created_at.asc())
    if org_id:
        stmt = stmt.where(Repository.org_id == org_id)
    if not include_archived:
        stmt = stmt.where(Repository.is_archived.is_(False))
    repos = list(db.execute(stmt).scalars().all())
    org_map = _repo_org_map(db, repos)
    out: list[dict[str, Any]] = []
    for repo in repos:
        slug = org_map.get(repo.org_id, "unknown")
        out.append(
            {
                "id": repo.id,
                "org_slug": slug,
                "slug": repo.slug,
                "name": repo.name,
                "visibility": repo.visibility,
                "default_branch": repo.default_branch,
                "object_format": repo.object_format,
                "language": repo.language,
                "size_kb": repo.size_kb,
                "is_archived": repo.is_archived,
                "max_stack_depth": repo.max_stack_depth,
                "clone_url": _clone_path_for(slug, repo.slug),
                "disk_path": repo.disk_path,
            }
        )
    return out


@router.get("/enums")
def get_repository_enums() -> dict[str, Any]:
    return {
        "visibilities": list(VALID_VISIBILITIES),
        "object_formats": list(VALID_OBJECT_FORMATS),
        "languages": list(SUPPORTED_LANGUAGES),
        "max_stack_depth_range": {"min": 1, "max": 5},
        "storage_root": str(get_settings().resolved_git_storage_dir()),
    }


@router.get("/stats")
def get_repository_stats(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(Repository)
    if org_id:
        stmt = stmt.where(Repository.org_id == org_id)
    repos = list(db.execute(stmt).scalars().all())
    org_map = _repo_org_map(db, repos)
    by_visibility: dict[str, int] = {}
    by_language: dict[str, int] = {}
    by_format: dict[str, int] = {}
    archived = 0
    disk_ready = 0
    total_size = 0
    for repo in repos:
        by_visibility[repo.visibility] = by_visibility.get(repo.visibility, 0) + 1
        by_language[repo.language] = by_language.get(repo.language, 0) + 1
        by_format[repo.object_format] = by_format.get(repo.object_format, 0) + 1
        total_size += int(repo.size_kb or 0)
        if repo.is_archived:
            archived += 1
        org_slug = org_map.get(repo.org_id, "unknown")
        if (_resolve_existing_repo_disk(repo, org_slug) / "HEAD").is_file():
            disk_ready += 1
    total = len(repos)
    return {
        "total_repositories": total,
        "active_repositories": total - archived,
        "archived_repositories": archived,
        "disk_initialized_count": disk_ready,
        "disk_initialized_ratio": round(disk_ready / total, 4) if total else 0.0,
        "total_size_kb": total_size,
        "average_size_kb": round(total_size / total, 2) if total else 0.0,
        "by_visibility": by_visibility,
        "by_language": by_language,
        "by_object_format": by_format,
    }


@router.get("/summary")
def get_repository_summary(
    org_id: str | None = Query(default=None),
    include_disk: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Repository).order_by(Repository.updated_at.desc())
    if org_id:
        stmt = stmt.where(Repository.org_id == org_id)
    repos = list(db.execute(stmt).scalars().all())
    org_map = _repo_org_map(db, repos)
    entries: list[dict[str, Any]] = []
    for repo in repos:
        org_slug = org_map.get(repo.org_id, "unknown")
        counts = _repo_child_counts(db, repo.id)
        item = _render_repo(repo, org_slug, counts=counts)
        if include_disk and item["disk_initialized"]:
            try:
                stats = BareObjectStore(_resolve_existing_repo_disk(repo, org_slug), object_format=repo.object_format).compute_repo_stats()
                item["disk_stats"] = {
                    "loose_object_count": stats.loose_object_count,
                    "loose_object_bytes": stats.loose_object_bytes,
                    "ref_count": stats.ref_count,
                    "corrupt_count": len(stats.corrupt_objects),
                }
            except GitObjectError as exc:
                item["disk_stats"] = {"error": str(exc)}
        entries.append(item)
    return {"count": len(entries), "repositories": entries}


@router.get("/export")
@router.get("/export/csv")
def export_repositories_csv(
    org_id: str | None = Query(default=None),
    include_archived: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> Response:
    rows = _export_repo_rows(db, org_id, include_archived)
    cols = ("id", "org_slug", "slug", "name", "visibility", "default_branch", "object_format", "language", "size_kb", "is_archived", "max_stack_depth", "clone_url", "disk_path")
    payload = rows_to_csv_bytes(rows, fieldnames=cols)
    fname = sanitize_export_filename("anvilgit_repositories.csv", default_ext=".csv")
    return Response(content=payload, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/export/json", response_model=None)
def export_repositories_json(
    org_id: str | None = Query(default=None),
    include_archived: bool = Query(default=True),
    as_jsonl: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Any:
    rows = _export_repo_rows(db, org_id, include_archived)
    if as_jsonl:
        fname = sanitize_export_filename("anvilgit_repositories.jsonl", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes(rows), media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    return {"count": len(rows), "items": rows}


@router.post("/validate-slug")
def validate_repository_slug(payload: SlugValidationPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    org = _fetch_org_or_default(db, payload.org_id)
    org_slug = validate_slug(payload.org_slug or org.slug, label="org_slug")
    repo_slug = validate_slug(payload.repo_slug, label="repo_slug")
    disk_path = _safe_bare_repo_path(org_slug, repo_slug)
    existing = db.execute(select(Repository.id).where(Repository.org_id == org.id, Repository.slug == repo_slug)).scalars().first()
    return {
        "valid": True,
        "org_slug": org_slug,
        "repo_slug": repo_slug,
        "available_in_db": existing is None,
        "exists_on_disk": disk_path.exists(),
        "clone_url": _clone_path_for(org_slug, repo_slug),
        "storage_preview": _relative_storage_label(disk_path),
    }


@router.post("/bulk-archive")
def bulk_archive_repositories(payload: BulkArchivePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    updated: list[str] = []
    skipped: list[dict[str, str]] = []
    for rid in payload.repo_ids:
        repo = db.get(Repository, rid)
        if repo is None:
            skipped.append({"id": rid, "reason": "not_found"})
            continue
        if repo.is_archived == payload.is_archived:
            skipped.append({"id": rid, "reason": "already_in_target_state"})
            continue
        if not payload.dry_run:
            repo.is_archived = payload.is_archived
            _write_repo_audit(db, repo.org_id, "repository.bulk_archive", repo.id, {"is_archived": payload.is_archived, "reason": payload.reason})
        updated.append(rid)
    if not payload.dry_run and updated:
        db.commit()
    return {"dry_run": payload.dry_run, "updated_ids": updated, "skipped": skipped, "target_archived": payload.is_archived}


@router.post("/bulk-create", status_code=status.HTTP_201_CREATED)
def bulk_create_repositories(payload: BulkRepoCreatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    created: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for idx, item in enumerate(payload.items):
        try:
            org = _fetch_org_or_default(db, item.org_id)
            slug = validate_slug(item.slug, label="slug") if item.slug else _generate_unique_slug(db, org.id, item.name)
            dup = db.execute(select(Repository.id).where(Repository.org_id == org.id, Repository.slug == slug)).scalars().first()
            if dup is not None:
                errors.append({"index": idx, "slug": slug, "error": "duplicate_slug"})
                continue
            if payload.dry_run:
                created.append({"index": idx, "slug": slug, "org_slug": org.slug, "clone_url": _clone_path_for(org.slug, slug)})
                continue
            bare_path = _safe_bare_repo_path(org.slug, slug)
            repo = Repository(
                org_id=org.id,
                slug=slug,
                name=(item.name or slug).strip()[:120],
                description=item.description,
                visibility=item.visibility,
                default_branch=item.default_branch,
                object_format=item.object_format,
                disk_path=_relative_storage_label(bare_path),
                language=item.language,
                size_kb=item.size_kb,
                is_archived=item.is_archived,
                max_stack_depth=item.max_stack_depth,
                created_by=item.created_by,
            )
            db.add(repo)
            db.flush()
            if item.init_on_disk:
                try:
                    init_bare_repo(bare_path, default_branch=repo.default_branch, object_format=repo.object_format)
                except (GitObjectError, OSError):
                    pass
            created.append(_render_repo(repo, org.slug))
        except HTTPException as exc:
            errors.append({"index": idx, "error": str(exc.detail)})
    if not payload.dry_run and created:
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Bulk repository insert conflicted on slug") from exc
    return {"dry_run": payload.dry_run, "created_count": len(created), "created": created, "errors": errors}


@router.get("")
def list_repositories(
    org_id: str | None = Query(default=None),
    visibility: str | None = Query(default=None),
    language: str | None = Query(default=None),
    object_format: str | None = Query(default=None),
    is_archived: bool | None = Query(default=None),
    search: str | None = Query(default=None),
    sort_by: str = Query(default="created_at"),
    sort_dir: str = Query(default="desc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Repository)
    if org_id:
        stmt = stmt.where(Repository.org_id == org_id)
    if visibility:
        stmt = stmt.where(Repository.visibility == visibility)
    if language:
        stmt = stmt.where(Repository.language == language)
    if object_format:
        stmt = stmt.where(Repository.object_format == object_format)
    if is_archived is not None:
        stmt = stmt.where(Repository.is_archived.is_(is_archived))
    if search:
        like_term = f"%{search.strip()}%"
        stmt = stmt.where(or_(Repository.slug.ilike(like_term), Repository.name.ilike(like_term), Repository.description.ilike(like_term)))
    col = SORTABLE_COLUMNS.get(sort_by, Repository.created_at)
    stmt = stmt.order_by(asc(col) if sort_dir.lower() == "asc" else desc(col))
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    org_map = _repo_org_map(db, page.items)
    return page.to_dict(serializer=lambda r: _render_repo(r, org_map.get(r.org_id, "unknown")))


@router.post("", status_code=status.HTTP_201_CREATED)
def create_repository(payload: RepositoryCreatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    org = _fetch_org_or_default(db, payload.org_id)
    slug = validate_slug(payload.slug, label="slug") if payload.slug else _generate_unique_slug(db, org.id, payload.name)
    bare_path = _safe_bare_repo_path(org.slug, slug)
    default_branch = payload.default_branch or org.default_branch or "main"
    validate_ref_name(f"refs/heads/{default_branch}")
    repo = Repository(
        org_id=org.id,
        slug=slug,
        name=(payload.name or slug.replace("-", " ").title()).strip()[:120],
        description=payload.description,
        visibility=payload.visibility,
        default_branch=default_branch,
        object_format=payload.object_format,
        disk_path=_relative_storage_label(bare_path),
        language=payload.language,
        size_kb=payload.size_kb,
        is_archived=payload.is_archived,
        max_stack_depth=payload.max_stack_depth,
        created_by=payload.created_by,
    )
    db.add(repo)
    try:
        db.flush()
        if payload.seed_default_branch:
            zero_head = hashlib.sha1(f"{org.slug}/{slug}:{default_branch}".encode("utf-8"), usedforsecurity=False).hexdigest()
            if repo.object_format == "sha256":
                zero_head = hashlib.sha256(f"{org.slug}/{slug}:{default_branch}".encode("utf-8")).hexdigest()
            db.add(
                Branch(
                    repo_id=repo.id,
                    name=default_branch,
                    head_sha=zero_head,
                    is_default=True,
                    is_protected=False,
                    last_commit_message="Initial repository placeholder ref",
                )
            )
        _write_repo_audit(db, org.id, "repository.created", repo.id, {"slug": slug, "clone_url": _clone_path_for(org.slug, slug)})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Repository slug '{slug}' already exists in org '{org.slug}'") from exc
    disk_ok = False
    disk_warning: str | None = None
    if payload.init_on_disk:
        try:
            init_bare_repo(bare_path, default_branch=default_branch, object_format=repo.object_format)
            disk_ok = True
        except (GitObjectError, OSError) as exc:
            disk_warning = str(exc)
    result = _render_repo(repo, org.slug, counts=_repo_child_counts(db, repo.id), disk_exists=disk_ok)
    if disk_warning:
        result["disk_warning"] = disk_warning
    return result


@router.get("/{repo_id}")
def get_repository(repo_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
    org = db.get(Organization, repo.org_id)
    org_slug = org.slug if org is not None else "unknown"
    return _render_repo(repo, org_slug, counts=_repo_child_counts(db, repo.id))


@router.patch("/{repo_id}")
def update_repository(repo_id: str, payload: RepositoryUpdatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
    changes: dict[str, Any] = {}
    for field_name in payload.model_fields_set:
        new_val = getattr(payload, field_name)
        if new_val is not None and getattr(repo, field_name) != new_val:
            changes[field_name] = {"old": getattr(repo, field_name), "new": new_val}
            setattr(repo, field_name, new_val)
    if "default_branch" in changes:
        branches = list(db.execute(select(Branch).where(Branch.repo_id == repo.id)).scalars().all())
        for br in branches:
            br.is_default = br.name == repo.default_branch
    repo.updated_at = _utc_stamp()
    if changes:
        _write_repo_audit(db, repo.org_id, "repository.updated", repo.id, changes)
    db.commit()
    db.refresh(repo)
    org = db.get(Organization, repo.org_id)
    return _render_repo(repo, org.slug if org else "unknown", counts=_repo_child_counts(db, repo.id))


@router.delete("/{repo_id}")
def delete_repository(
    repo_id: str,
    force: bool = Query(default=False),
    remove_disk: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
    locked_wt = db.execute(
        select(Worktree.id).where(Worktree.repo_id == repo.id, Worktree.is_locked.is_(True))
    ).scalars().first()
    if locked_wt is not None and not force:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Repository has locked worktrees; unlock or pass force=true")
    org = db.get(Organization, repo.org_id)
    org_slug = org.slug if org else "unknown"
    bare_path = _resolve_existing_repo_disk(repo, org_slug)
    removed_disk = False
    if remove_disk and bare_path.is_dir() and bare_path.is_relative_to(get_settings().resolved_git_storage_dir()):
        shutil.rmtree(bare_path, ignore_errors=False)
        removed_disk = True
    _write_repo_audit(db, repo.org_id, "repository.deleted", repo.id, {"slug": repo.slug, "removed_disk": removed_disk})
    db.delete(repo)
    db.commit()
    return {"deleted": True, "id": repo_id, "slug": repo.slug, "removed_disk": removed_disk}


@router.post("/{repo_id}/archive")
def toggle_archive_repository(repo_id: str, payload: ArchiveTogglePayload | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
    body = payload or ArchiveTogglePayload()
    target_state = (not repo.is_archived) if body.is_archived is None else body.is_archived
    repo.is_archived = target_state
    repo.updated_at = _utc_stamp()
    _write_repo_audit(db, repo.org_id, "repository.archive_toggled", repo.id, {"is_archived": target_state, "reason": body.reason})
    db.commit()
    org = db.get(Organization, repo.org_id)
    return _render_repo(repo, org.slug if org else "unknown")


@router.post("/{repo_id}/init-bare")
def initialize_bare_repository(repo_id: str, payload: InitBarePayload | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
    org = db.get(Organization, repo.org_id)
    org_slug = org.slug if org else "unknown"
    body = payload or InitBarePayload()
    branch = body.default_branch or repo.default_branch
    obj_fmt = body.object_format or repo.object_format
    bare_path = _safe_bare_repo_path(org_slug, repo.slug)
    try:
        initialized_root = init_bare_repo(bare_path, default_branch=branch, object_format=obj_fmt)
    except (GitObjectError, OSError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Failed to initialize bare repo: {exc}") from exc
    repo.disk_path = _relative_storage_label(initialized_root)
    repo.default_branch = branch
    repo.object_format = obj_fmt
    repo.updated_at = _utc_stamp()
    _write_repo_audit(db, repo.org_id, "repository.bare_initialized", repo.id, {"disk_path": repo.disk_path, "object_format": obj_fmt})
    db.commit()
    return {
        "repo_id": repo.id,
        "initialized": True,
        "clone_url": _clone_path_for(org_slug, repo.slug),
        "disk_path": repo.disk_path,
        "default_branch": branch,
        "object_format": obj_fmt,
    }


@router.get("/{repo_id}/disk-stats")
def get_repository_disk_stats(repo_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
    org = db.get(Organization, repo.org_id)
    store, _ = _open_store_or_404(repo, org.slug if org else "unknown")
    try:
        stats = store.compute_repo_stats()
    except GitObjectError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc
    return {
        "repo_id": repo.id,
        "object_format": stats.object_format,
        "head_ref": stats.head_ref,
        "head_oid": stats.head_oid,
        "loose_object_count": stats.loose_object_count,
        "loose_object_bytes": stats.loose_object_bytes,
        "packfile_count": stats.packfile_count,
        "ref_count": stats.ref_count,
        "branch_count": stats.branch_count,
        "tag_count": stats.tag_count,
        "corrupt_objects": stats.corrupt_objects,
        "healthy": len(stats.corrupt_objects) == 0,
    }


@router.post("/{repo_id}/verify-objects")
def verify_repository_objects(repo_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
    org = db.get(Organization, repo.org_id)
    store, _ = _open_store_or_404(repo, org.slug if org else "unknown")
    total_checked = sum(1 for _ in store.iter_loose_oids())
    try:
        corrupt = store.verify_all_objects()
    except CorruptObjectError as exc:
        corrupt = [str(exc)]
    return {
        "repo_id": repo.id,
        "verified_count": total_checked - len(corrupt),
        "total_loose_objects": total_checked,
        "corrupt_count": len(corrupt),
        "corrupt_objects": corrupt,
        "integrity_ok": len(corrupt) == 0,
    }


@router.get("/{repo_id}/refs")
def list_repository_refs(
    repo_id: str,
    prefix: str = Query(default="refs/"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
    org = db.get(Organization, repo.org_id)
    org_slug = org.slug if org else "unknown"
    bare_path = _resolve_existing_repo_disk(repo, org_slug)
    if (bare_path / "HEAD").is_file():
        try:
            store = BareObjectStore(bare_path, object_format=repo.object_format)
            refs = store.list_refs(prefix=prefix)
            return {"repo_id": repo.id, "source": "bare_disk", "prefix": prefix, "count": len(refs), "refs": refs}
        except (GitObjectError, RefUpdateError):
            pass
    fallback: dict[str, str] = {}
    for br in db.execute(select(Branch).where(Branch.repo_id == repo.id)).scalars().all():
        key = f"refs/heads/{br.name}"
        if key.startswith(prefix):
            fallback[key] = br.head_sha
    for tg in db.execute(select(GitTag).where(GitTag.repo_id == repo.id)).scalars().all():
        key = f"refs/tags/{tg.name}"
        if key.startswith(prefix):
            fallback[key] = tg.target_sha
    return {"repo_id": repo.id, "source": "database", "prefix": prefix, "count": len(fallback), "refs": dict(sorted(fallback.items()))}


@router.get("/{repo_id}/clone-info")
def get_repository_clone_info(repo_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
    org = db.get(Organization, repo.org_id)
    org_slug = org.slug if org else "unknown"
    clone_rel = _clone_path_for(org_slug, repo.slug)
    settings = get_settings()
    base_url = f"http://{settings.host}:{settings.port}{clone_rel}"
    return {
        "repo_id": repo.id,
        "clone_path": clone_rel,
        "http_url": base_url,
        "upload_pack_refs_url": f"{base_url}/info/refs?service=git-upload-pack",
        "receive_pack_refs_url": f"{base_url}/info/refs?service=git-receive-pack",
        "default_branch": repo.default_branch,
        "object_format": repo.object_format,
        "git_clone_command": f"git clone {base_url}",
    }


@router.get("/{repo_id}/tree")
def inspect_repository_tree(
    repo_id: str,
    ref: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
    org = db.get(Organization, repo.org_id)
    store, _ = _open_store_or_404(repo, org.slug if org else "unknown")
    target_ref = ref or f"refs/heads/{repo.default_branch}"
    try:
        commit_oid = store.resolve_ref(target_ref)
        if not commit_oid:
            return {"repo_id": repo.id, "ref": target_ref, "commit_oid": None, "entries": []}
        commit = store.read_commit(commit_oid)
        walked = store.walk_tree_entries(commit.tree_oid)
        entries = [{"path": p, "mode": e.mode, "oid": e.oid, "is_executable": e.is_executable} for p, e in walked[:500]]
        return {"repo_id": repo.id, "ref": target_ref, "commit_oid": commit_oid, "entry_count": len(walked), "entries": entries}
    except (ObjectNotFoundError, GitObjectError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
