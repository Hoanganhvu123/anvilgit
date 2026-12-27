"""Git tags API router: CRUD, SemVer analysis, next-version advisor, release promotion, and changelog drafts."""

from __future__ import annotations

import hashlib
import re
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import asc, desc, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.db.models import (
    AgentTrail,
    AuditLog,
    Branch,
    CommitRecord,
    GitTag,
    Repository,
    compute_audit_log_hash,
)
from anvilgit_base.db.session import get_db
from anvilgit_base.git_core.object_store import RefUpdateError, validate_ref_name

router = APIRouter(prefix="/git-tags", tags=["git-tags"])

TAG_TYPES = ("annotated", "lightweight")
BUMP_LEVELS = ("patch", "minor", "major", "prerelease")
CHANGELOG_SECTIONS = ("breaking", "feat", "fix", "perf", "refactor", "docs", "test", "chore", "other")
_SEMVER_RE = re.compile(r"^(?P<prefix>v)?(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)(?:-(?P<pre>[0-9A-Za-z.-]+))?(?:\+(?P<build>[0-9A-Za-z.-]+))?$")
_HEX_RE = re.compile(r"^[0-9a-f]{40}$|^[0-9a-f]{64}$")
TAG_ORDER_COLS = {
    "created_at": GitTag.created_at,
    "name": GitTag.name,
    "tag_type": GitTag.tag_type,
    "is_release": GitTag.is_release,
}


class TagCreatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    name: str | None = None
    target_sha: str | None = None
    tag_type: str = "annotated"
    tagger_name: str = "Release Bot"
    message: str = ""
    is_release: bool = False

    @model_validator(mode="after")
    def _check_tag_create(self) -> TagCreatePayload:
        if "tag_type" in self.model_fields_set and self.tag_type not in TAG_TYPES:
            raise ValueError(f"tag_type must be one of {TAG_TYPES}")
        if "name" in self.model_fields_set and self.name is not None:
            try:
                validate_ref_name(f"refs/tags/{self.name.strip()}")
            except RefUpdateError as exc:
                raise ValueError(str(exc)) from exc
        if "target_sha" in self.model_fields_set and self.target_sha is not None:
            if not _HEX_RE.match(self.target_sha.strip().lower()):
                raise ValueError("target_sha must be a 40-char or 64-char hex digest")
        return self


class TagUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    target_sha: str | None = None
    tag_type: str | None = None
    tagger_name: str | None = None
    message: str | None = None
    is_release: bool | None = None

    @model_validator(mode="after")
    def _check_tag_update(self) -> TagUpdatePayload:
        if "tag_type" in self.model_fields_set and self.tag_type is not None and self.tag_type not in TAG_TYPES:
            raise ValueError(f"tag_type must be one of {TAG_TYPES}")
        if "target_sha" in self.model_fields_set and self.target_sha is not None:
            if not _HEX_RE.match(self.target_sha.strip().lower()):
                raise ValueError("Invalid target_sha format")
        return self


class SemverParseRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    tags: list[str] = Field(default_factory=list, max_length=200)


class BulkTagCreatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    tags: list[TagCreatePayload] = Field(default_factory=list, max_length=50)
    dry_run: bool = False


class PromoteTagPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    tagger_name: str | None = None
    message: str | None = None
    upgrade_to_annotated: bool = True


class DemoteTagPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    reason: str = ""


def _parse_semver(tag_name: str) -> dict[str, Any] | None:
    match = _SEMVER_RE.match(tag_name.strip())
    if not match:
        return None
    major = int(match.group("major"))
    minor = int(match.group("minor"))
    patch = int(match.group("patch"))
    pre = match.group("pre")
    build = match.group("build")
    prefix = match.group("prefix") or ""
    return {
        "raw": tag_name.strip(),
        "prefix": prefix,
        "major": major,
        "minor": minor,
        "patch": patch,
        "prerelease": pre,
        "build": build,
        "is_prerelease": pre is not None,
        "sort_key": (major, minor, patch, 0 if pre is not None else 1, pre or ""),
        "next_patch": f"{prefix}{major}.{minor}.{patch + 1}",
        "next_minor": f"{prefix}{major}.{minor + 1}.0",
        "next_major": f"{prefix}{major + 1}.0.0",
        "next_rc": f"{prefix}{major}.{minor}.{patch + 1}-rc.1",
    }


def _tag_payload(tag: GitTag) -> dict[str, Any]:
    sv = _parse_semver(tag.name)
    return {
        "id": tag.id,
        "repo_id": tag.repo_id,
        "name": tag.name,
        "target_sha": tag.target_sha,
        "short_sha": tag.target_sha[:10],
        "tag_type": tag.tag_type,
        "tagger_name": tag.tagger_name,
        "message": tag.message,
        "is_release": tag.is_release,
        "is_semver": sv is not None,
        "semver": (
            {"major": sv["major"], "minor": sv["minor"], "patch": sv["patch"], "prerelease": sv["prerelease"], "is_prerelease": sv["is_prerelease"]}
            if sv
            else None
        ),
        "created_at": tag.created_at.isoformat() if tag.created_at else None,
    }


def _resolve_target_repo(db: Session, repo_id: str | None) -> Repository:
    if repo_id:
        found = db.execute(select(Repository).where(or_(Repository.id == repo_id, Repository.slug == repo_id))).scalars().first()
        if found is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
        return found
    active = db.execute(select(Repository).where(Repository.is_archived.is_(False)).order_by(Repository.created_at.asc()).limit(1)).scalars().first()
    if active is not None:
        return active
    any_repo = db.execute(select(Repository).limit(1)).scalars().first()
    if any_repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No repository available for tag")
    return any_repo


def _log_tag_audit(db: Session, repo: Repository, tag_action: str, tag_id: str, info: dict[str, Any]) -> str:
    last_entry = db.execute(select(AuditLog).where(AuditLog.org_id == repo.org_id).order_by(AuditLog.sequence.desc()).limit(1)).scalars().first()
    seq_no = (last_entry.sequence + 1) if last_entry is not None else 1
    prev_h = last_entry.entry_hash if last_entry is not None else ("0" * 64)
    enriched = {**info, "repo_slug": repo.slug}
    new_h = compute_audit_log_hash(prev_h, seq_no, "api:git_tags", tag_action, "git_tag", tag_id, enriched)
    db.add(AuditLog(org_id=repo.org_id, sequence=seq_no, actor_label="api:git_tags", action=tag_action, resource_type="git_tag", resource_id=tag_id, payload_json=enriched, prev_hash=prev_h, entry_hash=new_h, ip_address="127.0.0.1"))
    return new_h


def _section_for_commit(subject: str, body: str) -> str:
    if "BREAKING CHANGE" in body.upper() or re.match(r"^[a-z]+(\([^)]+\))?!:", subject.strip()):
        return "breaking"
    head = subject.strip().lower()
    for sec in ("feat", "fix", "perf", "refactor", "docs", "test", "chore"):
        if head.startswith(f"{sec}:") or head.startswith(f"{sec}("):
            return sec
    return "other"


def _build_changelog(db: Session, repo_id: str, from_tag: GitTag | None, to_tag: GitTag | None) -> dict[str, Any]:
    commits = list(db.execute(select(CommitRecord).where(CommitRecord.repo_id == repo_id).order_by(CommitRecord.authored_at.asc())).scalars().all())
    by_sha = {c.sha: c for c in commits}
    start_ts = by_sha[from_tag.target_sha].authored_at if (from_tag and from_tag.target_sha in by_sha) else None
    end_ts = by_sha[to_tag.target_sha].authored_at if (to_tag and to_tag.target_sha in by_sha) else None
    selected: list[CommitRecord] = []
    for c in commits:
        if start_ts is not None and c.authored_at <= start_ts:
            continue
        if end_ts is not None and c.authored_at > end_ts:
            continue
        selected.append(c)
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    authors: set[str] = set()
    total_add = 0
    total_del = 0
    for c in selected:
        sec = _section_for_commit(c.subject, c.body)
        grouped[sec].append({"sha": c.sha[:10], "subject": c.subject, "author": c.author_name})
        authors.add(c.author_name)
        total_add += c.additions
        total_del += c.deletions
    title_from = from_tag.name if from_tag else "initial"
    title_to = to_tag.name if to_tag else "HEAD"
    md_lines = [f"## Changelog: {title_from} -> {title_to}", ""]
    for sec in CHANGELOG_SECTIONS:
        items = grouped.get(sec)
        if not items:
            continue
        md_lines.append(f"### {sec.capitalize()} ({len(items)})")
        for entry in items:
            md_lines.append(f"- `{entry['sha']}` {entry['subject']} ({entry['author']})")
        md_lines.append("")
    return {
        "repo_id": repo_id,
        "from_tag": title_from,
        "to_tag": title_to,
        "commit_count": len(selected),
        "contributors": sorted(authors),
        "additions": total_add,
        "deletions": total_del,
        "sections": dict(grouped),
        "markdown": "\n".join(md_lines).strip(),
    }


def _export_tag_rows(db: Session, repo_id: str | None) -> list[dict[str, Any]]:
    stmt = select(GitTag).order_by(GitTag.created_at.desc())
    if repo_id:
        stmt = stmt.where(GitTag.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return [
        {
            "id": t.id,
            "repo_id": t.repo_id,
            "name": t.name,
            "target_sha": t.target_sha,
            "tag_type": t.tag_type,
            "tagger_name": t.tagger_name,
            "is_release": t.is_release,
            "is_semver": _parse_semver(t.name) is not None,
            "message": t.message,
            "created_at": t.created_at.isoformat() if t.created_at else "",
        }
        for t in rows
    ]


@router.get("/enums")
def get_git_tag_enums() -> dict[str, Any]:
    return {"tag_types": list(TAG_TYPES), "bump_levels": list(BUMP_LEVELS), "changelog_sections": list(CHANGELOG_SECTIONS)}


@router.get("/stats")
def get_git_tag_stats(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(GitTag)
    if repo_id:
        stmt = stmt.where(GitTag.repo_id == repo_id)
    tags = list(db.execute(stmt).scalars().all())
    annotated = sum(1 for t in tags if t.tag_type == "annotated")
    releases = sum(1 for t in tags if t.is_release)
    semver_parsed = [_parse_semver(t.name) for t in tags]
    semver_valid = [s for s in semver_parsed if s is not None]
    prereleases = sum(1 for s in semver_valid if s["is_prerelease"])
    taggers: dict[str, int] = defaultdict(int)
    per_repo: dict[str, int] = defaultdict(int)
    for t in tags:
        taggers[t.tagger_name or "unknown"] += 1
        per_repo[t.repo_id] += 1
    total = len(tags)
    return {
        "total_tags": total,
        "annotated_count": annotated,
        "lightweight_count": total - annotated,
        "release_count": releases,
        "semver_count": len(semver_valid),
        "semver_compliance_ratio": round(len(semver_valid) / total, 4) if total else 0.0,
        "prerelease_count": prereleases,
        "by_tagger": dict(sorted(taggers.items(), key=lambda kv: -kv[1])),
        "by_repo": dict(per_repo),
    }


@router.get("/semver-sorted")
def list_semver_sorted_tags(
    repo_id: str | None = Query(default=None),
    descending: bool = Query(default=True),
    include_non_semver: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(GitTag)
    if repo_id:
        stmt = stmt.where(GitTag.repo_id == repo_id)
    tags = list(db.execute(stmt).scalars().all())
    semver_pairs: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    non_semver: list[dict[str, Any]] = []
    for t in tags:
        parsed = _parse_semver(t.name)
        item = _tag_payload(t)
        if parsed is None:
            non_semver.append(item)
        else:
            semver_pairs.append((parsed["sort_key"], item))
    semver_pairs.sort(key=lambda pair: pair[0], reverse=descending)
    result: dict[str, Any] = {"semver_count": len(semver_pairs), "tags": [p[1] for p in semver_pairs]}
    if include_non_semver:
        result["non_semver_tags"] = non_semver
    return result


@router.get("/next-version")
def recommend_next_version(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = _resolve_target_repo(db, repo_id)
    tags = list(db.execute(select(GitTag).where(GitTag.repo_id == repo.id)).scalars().all())
    parsed_tags = [(sv, t) for t in tags if (sv := _parse_semver(t.name)) is not None]
    parsed_tags.sort(key=lambda pair: pair[0]["sort_key"], reverse=True)
    if not parsed_tags:
        return {"repo_id": repo.id, "latest_tag": None, "recommended_bump": "minor", "recommended_version": "v0.1.0", "candidates": {"patch": "v0.0.1", "minor": "v0.1.0", "major": "v1.0.0", "rc": "v0.1.0-rc.1"}, "rationale": "No SemVer tags exist yet"}
    latest_sv, latest_tag = parsed_tags[0]
    commits = list(db.execute(select(CommitRecord).where(CommitRecord.repo_id == repo.id).order_by(CommitRecord.authored_at.desc()).limit(50)).scalars().all())
    sections = {_section_for_commit(c.subject, c.body) for c in commits}
    if "breaking" in sections:
        bump = "major"
        recommended = latest_sv["next_major"]
        rationale = "Detected breaking change commit marker"
    elif "feat" in sections:
        bump = "minor"
        recommended = latest_sv["next_minor"]
        rationale = "Detected feat commit(s) since last check"
    else:
        bump = "patch"
        recommended = latest_sv["next_patch"]
        rationale = "Only fix/maintenance commits detected"
    return {
        "repo_id": repo.id,
        "latest_tag": latest_tag.name,
        "recommended_bump": bump,
        "recommended_version": recommended,
        "candidates": {"patch": latest_sv["next_patch"], "minor": latest_sv["next_minor"], "major": latest_sv["next_major"], "rc": latest_sv["next_rc"]},
        "rationale": rationale,
    }


@router.get("/changelog")
def generate_tag_changelog(
    repo_id: str | None = Query(default=None),
    from_tag: str | None = Query(default=None),
    to_tag: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = _resolve_target_repo(db, repo_id)
    src = db.execute(select(GitTag).where(GitTag.repo_id == repo.id, GitTag.name == from_tag)).scalars().first() if from_tag else None
    dst = db.execute(select(GitTag).where(GitTag.repo_id == repo.id, GitTag.name == to_tag)).scalars().first() if to_tag else None
    if from_tag and src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"from_tag '{from_tag}' not found")
    if to_tag and dst is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"to_tag '{to_tag}' not found")
    return _build_changelog(db, repo.id, src, dst)


@router.get("/export")
@router.get("/export/csv")
def export_git_tags_csv(
    repo_id: str | None = Query(default=None),
    releases_only: bool = Query(default=False),
    semver_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    rows = _export_tag_rows(db, repo_id)
    if releases_only:
        rows = [r for r in rows if r["is_release"]]
    if semver_only:
        rows = [r for r in rows if r["is_semver"]]
    cols = ("id", "repo_id", "name", "target_sha", "tag_type", "tagger_name", "is_release", "is_semver", "message", "created_at")
    stem = f"anvilgit_tags_{repo_id[:8]}" if repo_id else "anvilgit_tags"
    fname = sanitize_export_filename(f"{stem}.csv", default_ext=".csv")
    return Response(content=rows_to_csv_bytes(rows, fieldnames=cols), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"', "X-Tag-Export-Count": str(len(rows))})


@router.get("/export/json", response_model=None)
def export_git_tags_json(
    repo_id: str | None = Query(default=None),
    releases_only: bool = Query(default=False),
    as_jsonl: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Any:
    rows = _export_tag_rows(db, repo_id)
    if releases_only:
        rows = [r for r in rows if r["is_release"]]
    if as_jsonl:
        fname = sanitize_export_filename("anvilgit_tags.jsonl", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes(rows), media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    return {"count": len(rows), "releases_only": releases_only, "items": rows}


@router.post("/parse-semver")
def parse_semver_batch(payload: SemverParseRequest) -> dict[str, Any]:
    parsed = []
    invalid = []
    for raw in payload.tags:
        sv = _parse_semver(raw)
        if sv is None:
            invalid.append(raw)
        else:
            parsed.append({k: v for k, v in sv.items() if k != "sort_key"})
    return {"valid_count": len(parsed), "invalid_count": len(invalid), "parsed": parsed, "invalid": invalid}


@router.post("/bulk-create", status_code=status.HTTP_201_CREATED)
def bulk_create_tags(payload: BulkTagCreatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    base_repo = _resolve_target_repo(db, payload.repo_id)
    created: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for idx, item in enumerate(payload.tags):
        repo = _resolve_target_repo(db, item.repo_id) if item.repo_id else base_repo
        name = (item.name or f"v0.1.{idx + 1}-{uuid.uuid4().hex[:4]}").strip()
        dup = db.execute(select(GitTag.id).where(GitTag.repo_id == repo.id, GitTag.name == name)).scalars().first()
        if dup is not None:
            errors.append({"index": idx, "name": name, "error": "duplicate_tag"})
            continue
        sha = item.target_sha or hashlib.sha1(f"{repo.slug}:{name}".encode("utf-8"), usedforsecurity=False).hexdigest()
        if payload.dry_run:
            created.append({"index": idx, "name": name, "target_sha": sha})
            continue
        tag = GitTag(repo_id=repo.id, name=name, target_sha=sha, tag_type=item.tag_type, tagger_name=item.tagger_name, message=item.message, is_release=item.is_release)
        db.add(tag)
        db.flush()
        created.append(_tag_payload(tag))
    if not payload.dry_run and created:
        db.commit()
    return {"dry_run": payload.dry_run, "created_count": len(created), "created": created, "errors": errors}


@router.get("")
def list_git_tags(
    repo_id: str | None = Query(default=None),
    tag_type: str | None = Query(default=None),
    is_release: bool | None = Query(default=None),
    tagger_name: str | None = Query(default=None),
    search: str | None = Query(default=None),
    semver_only: bool = Query(default=False),
    sort_by: str = Query(default="created_at"),
    sort_dir: str = Query(default="desc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(GitTag)
    if repo_id:
        stmt = stmt.where(GitTag.repo_id == repo_id)
    if tag_type:
        stmt = stmt.where(GitTag.tag_type == tag_type)
    if is_release is not None:
        stmt = stmt.where(GitTag.is_release.is_(is_release))
    if tagger_name:
        stmt = stmt.where(GitTag.tagger_name.ilike(f"%{tagger_name.strip()}%"))
    if search:
        pat = f"%{search.strip()}%"
        stmt = stmt.where(or_(GitTag.name.ilike(pat), GitTag.message.ilike(pat)))
    col = TAG_ORDER_COLS.get(sort_by, GitTag.created_at)
    stmt = stmt.order_by(asc(col) if sort_dir.lower() == "asc" else desc(col))
    if semver_only:
        rows = [t for t in db.execute(stmt).scalars().all() if _parse_semver(t.name) is not None]
        sliced = rows[offset : offset + limit]
        return {"items": [_tag_payload(r) for r in sliced], "total": len(rows), "limit": limit, "offset": offset, "has_more": offset + len(sliced) < len(rows)}
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(serializer=_tag_payload)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_git_tag(payload: TagCreatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = _resolve_target_repo(db, payload.repo_id)
    tag_name = (payload.name or f"v0.0.{uuid.uuid4().hex[:6]}").strip()
    try:
        validate_ref_name(f"refs/tags/{tag_name}")
    except RefUpdateError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if payload.target_sha:
        sha = payload.target_sha.strip().lower()
    else:
        tip = db.execute(select(CommitRecord.sha).where(CommitRecord.repo_id == repo.id).order_by(CommitRecord.authored_at.desc()).limit(1)).scalars().first()
        br = db.execute(select(Branch.head_sha).where(Branch.repo_id == repo.id, Branch.is_default.is_(True))).scalars().first()
        sha = tip or br or hashlib.sha1(f"{repo.slug}:{tag_name}".encode("utf-8"), usedforsecurity=False).hexdigest()
    tag = GitTag(
        repo_id=repo.id,
        name=tag_name,
        target_sha=sha,
        tag_type=payload.tag_type,
        tagger_name=payload.tagger_name,
        message=payload.message or f"Tag {tag_name}",
        is_release=payload.is_release,
    )
    db.add(tag)
    try:
        db.flush()
        _log_tag_audit(db, repo, "git_tag.created", tag.id, {"name": tag_name, "target_sha": sha, "is_release": tag.is_release})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Tag '{tag_name}' already exists in repo") from exc
    db.refresh(tag)
    return _tag_payload(tag)


@router.get("/{tag_id}")
def get_git_tag(tag_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    tag = db.get(GitTag, tag_id)
    if tag is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Git tag '{tag_id}' not found")
    data = _tag_payload(tag)
    commit = db.execute(select(CommitRecord).where(CommitRecord.repo_id == tag.repo_id, CommitRecord.sha == tag.target_sha)).scalars().first()
    data["target_commit"] = {"id": commit.id, "subject": commit.subject, "author_name": commit.author_name, "authored_at": commit.authored_at.isoformat()} if commit else None
    branches = [b.name for b in db.execute(select(Branch).where(Branch.repo_id == tag.repo_id, Branch.head_sha == tag.target_sha)).scalars().all()]
    data["branches_at_target"] = branches
    return data


@router.patch("/{tag_id}")
def update_git_tag(tag_id: str, payload: TagUpdatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    tag = db.get(GitTag, tag_id)
    if tag is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Git tag '{tag_id}' not found")
    for field_key in ("target_sha", "tag_type", "tagger_name", "message", "is_release"):
        if field_key in payload.model_fields_set:
            val = getattr(payload, field_key)
            if val is not None:
                setattr(tag, field_key, val)
    db.commit()
    db.refresh(tag)
    return _tag_payload(tag)


@router.delete("/{tag_id}")
def delete_git_tag(tag_id: str, force: bool = Query(default=False), db: Session = Depends(get_db)) -> dict[str, Any]:
    tag = db.get(GitTag, tag_id)
    if tag is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Git tag '{tag_id}' not found")
    if tag.is_release and not force:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot delete release tag without force=true")
    repo = db.get(Repository, tag.repo_id)
    if repo is not None:
        _log_tag_audit(db, repo, "git_tag.deleted", tag.id, {"name": tag.name, "was_release": tag.is_release, "forced": force})
    db.delete(tag)
    db.commit()
    return {"deleted": True, "id": tag_id, "name": tag.name}


@router.post("/{tag_id}/promote")
def promote_tag_to_release(tag_id: str, payload: PromoteTagPayload | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    tag = db.get(GitTag, tag_id)
    if tag is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Git tag '{tag_id}' not found")
    body = payload or PromoteTagPayload()
    tag.is_release = True
    if body.upgrade_to_annotated:
        tag.tag_type = "annotated"
    if body.tagger_name:
        tag.tagger_name = body.tagger_name
    if body.message:
        tag.message = body.message
    repo = db.get(Repository, tag.repo_id)
    if repo is not None:
        _log_tag_audit(db, repo, "git_tag.promoted", tag.id, {"name": tag.name, "tag_type": tag.tag_type})
    db.commit()
    out = _tag_payload(tag)
    out["promoted_at"] = datetime.now(timezone.utc).isoformat()
    return out


@router.post("/{tag_id}/demote")
def demote_release_tag(tag_id: str, payload: DemoteTagPayload | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    tag = db.get(GitTag, tag_id)
    if tag is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Git tag '{tag_id}' not found")
    body = payload or DemoteTagPayload()
    tag.is_release = False
    repo = db.get(Repository, tag.repo_id)
    if repo is not None:
        _log_tag_audit(db, repo, "git_tag.demoted", tag.id, {"name": tag.name, "reason": body.reason})
    db.commit()
    out = _tag_payload(tag)
    out["demote_reason"] = body.reason
    return out


@router.get("/{tag_id}/target-commit")
def lookup_tag_target_commit(tag_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    tag = db.get(GitTag, tag_id)
    if tag is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Git tag '{tag_id}' not found")
    commit = db.execute(select(CommitRecord).where(CommitRecord.repo_id == tag.repo_id, CommitRecord.sha == tag.target_sha)).scalars().first()
    siblings = [t.name for t in db.execute(select(GitTag).where(GitTag.repo_id == tag.repo_id, GitTag.target_sha == tag.target_sha, GitTag.id != tag.id)).scalars().all()]
    trails = [tr.trail_code for tr in db.execute(select(AgentTrail).where(AgentTrail.repo_id == tag.repo_id, AgentTrail.head_sha == tag.target_sha)).scalars().all()]
    return {
        "tag_id": tag.id,
        "tag_name": tag.name,
        "target_sha": tag.target_sha,
        "commit_found": commit is not None,
        "commit": (
            {"id": commit.id, "subject": commit.subject, "body": commit.body, "author_name": commit.author_name, "author_email": commit.author_email, "parents": list(commit.parent_shas_json or []), "is_signed": commit.is_signed}
            if commit
            else None
        ),
        "co_located_tags": siblings,
        "linked_trails": trails,
    }


@router.get("/{tag_id}/changelog-from-previous")
def changelog_from_previous_semver(tag_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    tag = db.get(GitTag, tag_id)
    if tag is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Git tag '{tag_id}' not found")
    cur_sv = _parse_semver(tag.name)
    all_tags = list(db.execute(select(GitTag).where(GitTag.repo_id == tag.repo_id, GitTag.id != tag.id)).scalars().all())
    prev_tag: GitTag | None = None
    if cur_sv is not None:
        older = [(sv["sort_key"], t) for t in all_tags if (sv := _parse_semver(t.name)) is not None and sv["sort_key"] < cur_sv["sort_key"]]
        if older:
            older.sort(key=lambda pair: pair[0], reverse=True)
            prev_tag = older[0][1]
    elif all_tags:
        all_tags.sort(key=lambda t: t.created_at, reverse=True)
        prev_tag = all_tags[0]
    return _build_changelog(db, tag.repo_id, prev_tag, tag)
