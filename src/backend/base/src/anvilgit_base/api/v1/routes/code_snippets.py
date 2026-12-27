"""API v1 router for GitLab-style Code Snippets with secret scanning, forking, and safe raw download."""

from __future__ import annotations

import secrets
from collections import Counter
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.git_mappers import ensure_org_or_404, ensure_repo_or_404
from anvilgit_base.api.v1.mappers.gitlab_mappers import (
    ensure_snippet_or_404,
    generate_gitlab_entity_code,
    map_code_snippet,
    project_gitlab_csv_rows,
    verify_optional_fk_row,
)
from anvilgit_base.api.v1.schemas.gitlab_parity import CodeSnippetCreate, CodeSnippetUpdate
from anvilgit_base.db.models import CodeSnippet, User
from anvilgit_base.db.models_gitlab import compute_snippet_metrics
from anvilgit_base.db.session import get_db
from anvilgit_base.git_core.hook_guard import scan_content_secrets

router = APIRouter(prefix="/code-snippets", tags=["code-snippets"])

SNIPPET_EXPORT_COLUMNS: tuple[str, ...] = (
    "id",
    "org_id",
    "repo_id",
    "snippet_code",
    "title",
    "file_name",
    "language",
    "visibility",
    "line_count",
    "byte_size",
    "fork_count",
    "view_count",
    "secret_flagged",
    "is_archived",
)

EXTENSION_LANG_MAP: dict[str, str] = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".js": "javascript",
    ".rs": "rust",
    ".go": "go",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".sh": "shell",
    ".sql": "sql",
    ".md": "markdown",
    ".json": "json",
    ".toml": "toml",
}


def _detect_language(file_name: str, explicit: str) -> str:
    if explicit and explicit.strip():
        return explicit.strip().lower()[:40]
    lower = (file_name or "").lower()
    for ext, lang in EXTENSION_LANG_MAP.items():
        if lower.endswith(ext):
            return lang
    return "text"


def _scan_snippet_files(primary_name: str, primary_content: str, extra_files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for item in scan_content_secrets(primary_content or "", file_path=primary_name or "snippet.py"):
        hits.append(asdict(item))
    for entry in extra_files or []:
        if not isinstance(entry, dict):
            continue
        f_name = str(entry.get("file_name") or entry.get("path") or "extra.txt")
        f_body = str(entry.get("content") or "")
        for item in scan_content_secrets(f_body, file_path=f_name):
            hits.append(asdict(item))
    return hits


def _normalize_file_list(primary_name: str, primary_content: str, raw_files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for entry in raw_files[:16]:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("file_name") or entry.get("path") or "part.txt").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        body = str(entry.get("content") or "")
        metrics = compute_snippet_metrics(body)
        normalized.append({"file_name": name, "content": body, "line_count": metrics["line_count"], "byte_size": metrics["byte_size"]})
    if not normalized:
        metrics = compute_snippet_metrics(primary_content)
        normalized.append(
            {
                "file_name": primary_name,
                "content": primary_content,
                "line_count": metrics["line_count"],
                "byte_size": metrics["byte_size"],
            }
        )
    return normalized


@router.get("")
def list_code_snippets(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    language: str | None = Query(default=None),
    visibility: str | None = Query(default=None),
    secret_flagged: bool | None = Query(default=None),
    is_archived: bool | None = Query(default=None),
    include_content: bool = Query(default=True),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List code snippets filtered by language, visibility, secret-scan flag, or keyword."""
    stmt = select(CodeSnippet).order_by(desc(CodeSnippet.updated_at))
    if org_id:
        stmt = stmt.where(CodeSnippet.org_id == org_id)
    if repo_id:
        stmt = stmt.where(CodeSnippet.repo_id == repo_id)
    if language:
        stmt = stmt.where(CodeSnippet.language == language.strip().lower())
    if visibility:
        stmt = stmt.where(CodeSnippet.visibility == visibility)
    if secret_flagged is not None:
        stmt = stmt.where(CodeSnippet.secret_flagged.is_(secret_flagged))
    if is_archived is not None:
        stmt = stmt.where(CodeSnippet.is_archived.is_(is_archived))
    if search:
        pat = f"%{search.strip()}%"
        stmt = stmt.where(
            CodeSnippet.title.ilike(pat)
            | CodeSnippet.snippet_code.ilike(pat)
            | CodeSnippet.file_name.ilike(pat)
        )
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "items": [map_code_snippet(row, include_content=include_content) for row in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_code_snippet(
    payload: CodeSnippetCreate = Body(default_factory=CodeSnippetCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a multi-file snippet with automatic metric computation and secret scanning."""
    org = ensure_org_or_404(db, payload.org_id)
    repo_id = ensure_repo_or_404(db, payload.repo_id).id if payload.repo_id is not None else None
    author_id = verify_optional_fk_row(db, User, payload.author_id, "User")
    code = (payload.snippet_code or generate_gitlab_entity_code("SNP", seed=secrets.token_hex(4))).strip().upper()
    metrics = compute_snippet_metrics(payload.content)
    files_list = _normalize_file_list(payload.file_name, payload.content, payload.files_json)
    secret_hits = _scan_snippet_files(payload.file_name, payload.content, payload.files_json)
    lang = _detect_language(payload.file_name, payload.language)

    row = CodeSnippet(
        org_id=org.id,
        repo_id=repo_id,
        author_id=author_id,
        snippet_code=code,
        title=payload.title.strip() or "Untitled Snippet",
        description=payload.description,
        file_name=payload.file_name,
        language=lang,
        content=payload.content,
        content_sha256=metrics["content_sha256"],
        visibility=payload.visibility,
        files_json=files_list,
        labels_json=list(payload.labels_json or []),
        line_count=metrics["line_count"],
        byte_size=metrics["byte_size"],
        fork_count=0,
        view_count=0,
        secret_flagged=bool(secret_hits),
        is_archived=payload.is_archived,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"CodeSnippet '{code}' already exists in org '{org.id}'",
        ) from exc
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="code_snippet.created",
        resource_type="code_snippet",
        resource_id=row.id,
        payload={"snippet_code": row.snippet_code, "visibility": row.visibility, "secret_flagged": row.secret_flagged},
    )
    db.commit()
    db.refresh(row)
    return map_code_snippet(row)


@router.get("/stats")
def get_snippet_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize snippet library size, language distribution, forks, and secret-flag counts."""
    stmt = select(CodeSnippet)
    if org_id:
        stmt = stmt.where(CodeSnippet.org_id == org_id)
    if repo_id:
        stmt = stmt.where(CodeSnippet.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return {
        "total_snippets": len(rows),
        "secret_flagged_count": sum(1 for r in rows if r.secret_flagged),
        "archived_count": sum(1 for r in rows if r.is_archived),
        "total_lines": sum(r.line_count for r in rows),
        "total_bytes": sum(r.byte_size for r in rows),
        "total_forks": sum(r.fork_count for r in rows),
        "total_views": sum(r.view_count for r in rows),
        "by_visibility": dict(Counter(r.visibility for r in rows)),
        "by_language": dict(Counter(r.language for r in rows)),
    }


@router.get("/export", response_model=None)
def export_code_snippets(
    fmt: str = Query(default="csv", alias="format"),
    org_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export snippet catalog metadata as OWASP-neutralized CSV, JSONL, or JSON."""
    stmt = select(CodeSnippet).order_by(desc(CodeSnippet.updated_at)).limit(limit)
    if org_id:
        stmt = stmt.where(CodeSnippet.org_id == org_id)
    rows = list(db.execute(stmt).scalars().all())
    projected = project_gitlab_csv_rows(rows, lambda r: map_code_snippet(r, include_content=False), SNIPPET_EXPORT_COLUMNS)
    fmt_low = fmt.strip().lower()
    if fmt_low == "csv":
        fname = sanitize_export_filename("code_snippets.csv", default_ext=".csv")
        return Response(
            content=rows_to_csv_bytes(projected, fieldnames=SNIPPET_EXPORT_COLUMNS),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    if fmt_low in {"jsonl", "ndjson"}:
        fname = sanitize_export_filename("code_snippets.jsonl", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(projected),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"count": len(projected), "items": projected}


@router.get("/languages")
def list_snippet_languages(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return active snippet languages ranked by snippet count."""
    rows = list(db.execute(select(CodeSnippet.language)).scalars().all())
    counts = Counter(rows)
    return {
        "supported_extensions": dict(sorted(EXTENSION_LANG_MAP.items())),
        "active_counts": dict(counts.most_common()),
    }


@router.get("/flagged")
def list_secret_flagged_snippets(
    org_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return snippets currently flagged by the secret-detection scanner."""
    stmt = select(CodeSnippet).where(CodeSnippet.secret_flagged.is_(True))
    if org_id:
        stmt = stmt.where(CodeSnippet.org_id == org_id)
    rows = list(db.execute(stmt.order_by(desc(CodeSnippet.updated_at)).limit(limit)).scalars().all())
    return {"count": len(rows), "items": [map_code_snippet(r, include_content=False) for r in rows]}


@router.post("/bulk-scan")
def bulk_rescan_snippets(
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Scan a batch of stored snippets and synchronize their secret_flagged bit."""
    stmt = select(CodeSnippet).limit(limit)
    if repo_id:
        stmt = stmt.where(CodeSnippet.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    changed = 0
    flagged = 0
    for row in rows:
        hits = _scan_snippet_files(row.file_name, row.content, list(row.files_json or []))
        new_flag = bool(hits)
        if row.secret_flagged != new_flag:
            row.secret_flagged = new_flag
            changed += 1
        if new_flag:
            flagged += 1
    db.commit()
    return {"scanned": len(rows), "flagged": flagged, "updated": changed}


@router.get("/search")
def search_snippet_content(
    q: str = Query(default=""),
    language: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Search snippet titles, filenames, and source contents with match-line previews."""
    stmt = select(CodeSnippet).where(CodeSnippet.is_archived.is_(False))
    if language:
        stmt = stmt.where(CodeSnippet.language == language.strip().lower())
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            CodeSnippet.title.ilike(pat) | CodeSnippet.file_name.ilike(pat) | CodeSnippet.content.ilike(pat)
        )
    rows = list(db.execute(stmt.limit(limit)).scalars().all())
    needle = q.strip().lower()
    matches: list[dict[str, Any]] = []
    for row in rows:
        hit_line = ""
        if needle:
            hit_line = next((ln.strip()[:160] for ln in row.content.splitlines() if needle in ln.lower()), "")
        item = map_code_snippet(row, include_content=False)
        item["match_preview"] = hit_line
        matches.append(item)
    return {"query": q, "count": len(matches), "items": matches}


@router.get("/public")
def list_public_snippets(limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List non-archived public code snippets safe for external discovery."""
    rows = list(db.execute(select(CodeSnippet).where(CodeSnippet.visibility == "public", CodeSnippet.is_archived.is_(False)).limit(limit)).scalars().all())
    return {"count": len(rows), "items": [map_code_snippet(r, include_content=False) for r in rows]}


@router.get("/internal")
def list_internal_snippets(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List organization-internal code snippets."""
    stmt = select(CodeSnippet).where(CodeSnippet.visibility == "internal", CodeSnippet.is_archived.is_(False))
    if org_id:
        stmt = stmt.where(CodeSnippet.org_id == org_id)
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "items": [map_code_snippet(r, include_content=False) for r in rows]}


@router.get("/popular")
def list_popular_snippets(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Rank active snippets by combined view and fork engagement."""
    rows = list(db.execute(select(CodeSnippet).where(CodeSnippet.is_archived.is_(False)).order_by(desc(CodeSnippet.view_count), desc(CodeSnippet.fork_count)).limit(limit)).scalars().all())
    return {"count": len(rows), "items": [map_code_snippet(r, include_content=False) for r in rows]}


@router.get("/archived")
def list_archived_snippets(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List archived code snippets preserved for compliance retention."""
    stmt = select(CodeSnippet).where(CodeSnippet.is_archived.is_(True))
    if org_id:
        stmt = stmt.where(CodeSnippet.org_id == org_id)
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "items": [map_code_snippet(r, include_content=False) for r in rows]}


@router.get("/labels")
def list_snippet_label_counts(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Aggregate label tags assigned across snippets."""
    stmt = select(CodeSnippet.labels_json)
    if org_id:
        stmt = stmt.where(CodeSnippet.org_id == org_id)
    counts: Counter[str] = Counter()
    for lbls in db.execute(stmt).scalars().all():
        for lbl in lbls or []:
            counts[str(lbl)] += 1
    return {"labels": dict(counts.most_common(40))}


@router.get("/large")
def list_large_snippets(min_lines: int = Query(default=20, ge=1), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Identify snippets exceeding a configurable line-count threshold."""
    rows = list(db.execute(select(CodeSnippet).where(CodeSnippet.line_count >= min_lines).order_by(desc(CodeSnippet.line_count))).scalars().all())
    return {"min_lines": min_lines, "count": len(rows), "items": [map_code_snippet(r, include_content=False) for r in rows]}


@router.post("/detect-language")
def detect_snippet_language_endpoint(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Infer programming language from snippet filename extension."""
    fname = str(payload.get("file_name") or "script.py")
    return {"file_name": fname, "language": _detect_language(fname, str(payload.get("language") or ""))}


@router.post("/validate-content")
def validate_snippet_content_secrets(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Run dry-run secret detection on unsaved snippet text."""
    hits = _scan_snippet_files(str(payload.get("file_name") or "snippet.py"), str(payload.get("content") or ""), list(payload.get("files_json") or []))
    return {"safe": not hits, "hit_count": len(hits), "hits": hits}


@router.get("/{snippet_id}")
def get_code_snippet(
    snippet_id: str,
    increment_views: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Fetch a single code snippet and optionally increment view_count."""
    row = ensure_snippet_or_404(db, snippet_id)
    if increment_views:
        row.view_count += 1
        db.commit()
        db.refresh(row)
    return map_code_snippet(row)


@router.patch("/{snippet_id}")
def update_code_snippet(
    snippet_id: str,
    payload: CodeSnippetUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update snippet content, visibility, or files and re-run automatic secret scanning."""
    row = ensure_snippet_or_404(db, snippet_id)
    fields = payload.model_fields_set
    if "title" in fields and payload.title is not None and payload.title.strip():
        row.title = payload.title.strip()
    if "description" in fields and payload.description is not None:
        row.description = payload.description
    if "file_name" in fields and payload.file_name is not None:
        row.file_name = payload.file_name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if "language" in fields and payload.language is not None:
        row.language = _detect_language(row.file_name, payload.language)
    if "visibility" in fields and payload.visibility is not None:
        row.visibility = payload.visibility
    if "labels_json" in fields and payload.labels_json is not None:
        row.labels_json = list(payload.labels_json)
    if "is_archived" in fields and payload.is_archived is not None:
        row.is_archived = payload.is_archived
    if "content" in fields and payload.content is not None:
        row.content = payload.content
        metrics = compute_snippet_metrics(payload.content)
        row.line_count = metrics["line_count"]
        row.byte_size = metrics["byte_size"]
        row.content_sha256 = metrics["content_sha256"]
    if "files_json" in fields and payload.files_json is not None:
        row.files_json = _normalize_file_list(row.file_name, row.content, payload.files_json)
    hits = _scan_snippet_files(row.file_name, row.content, list(row.files_json or []))
    row.secret_flagged = bool(hits)
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="code_snippet.updated",
        resource_type="code_snippet",
        resource_id=row.id,
        payload={"secret_flagged": row.secret_flagged, "line_count": row.line_count},
    )
    db.commit()
    db.refresh(row)
    return map_code_snippet(row)


@router.delete("/{snippet_id}")
def delete_code_snippet(snippet_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a code snippet permanently and write an audit log entry."""
    row = ensure_snippet_or_404(db, snippet_id)
    org_id = row.org_id
    code = row.snippet_code
    db.delete(row)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="code_snippet.deleted",
        resource_type="code_snippet",
        resource_id=snippet_id,
        payload={"snippet_code": code},
    )
    db.commit()
    return {"deleted": True, "id": snippet_id, "snippet_code": code}


@router.get("/{snippet_id}/raw")
def download_snippet_raw(snippet_id: str, db: Session = Depends(get_db)) -> Response:
    """Download raw snippet content with safe ASCII Content-Disposition filename and nosniff."""
    row = ensure_snippet_or_404(db, snippet_id)
    safe_name = sanitize_export_filename(row.file_name, default_ext=".txt")
    return Response(
        content=row.content.encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"', "X-Content-Type-Options": "nosniff"},
    )


@router.post("/{snippet_id}/fork", status_code=status.HTTP_201_CREATED)
def fork_code_snippet(
    snippet_id: str,
    target_repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Fork a snippet inside the same org, incrementing the source snippet's fork_count."""
    src = ensure_snippet_or_404(db, snippet_id)
    repo_id = ensure_repo_or_404(db, target_repo_id).id if target_repo_id else src.repo_id
    fork_code = generate_gitlab_entity_code("SNP", seed=f"{src.id}:{secrets.token_hex(3)}")
    fork = CodeSnippet(
        org_id=src.org_id,
        repo_id=repo_id,
        author_id=src.author_id,
        snippet_code=fork_code,
        title=f"{src.title} (fork)"[:220],
        description=src.description,
        file_name=src.file_name,
        language=src.language,
        content=src.content,
        content_sha256=src.content_sha256,
        visibility=src.visibility,
        files_json=list(src.files_json or []),
        labels_json=list(src.labels_json or []),
        line_count=src.line_count,
        byte_size=src.byte_size,
        fork_count=0,
        view_count=0,
        secret_flagged=src.secret_flagged,
        is_archived=False,
    )
    src.fork_count += 1
    db.add(fork)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=src.org_id,
        action="code_snippet.forked",
        resource_type="code_snippet",
        resource_id=fork.id,
        payload={"source_id": src.id, "fork_code": fork_code},
    )
    db.commit()
    db.refresh(fork)
    return map_code_snippet(fork)


@router.post("/{snippet_id}/secret-scan")
def rescan_snippet_secrets(snippet_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Run live secret scanner across all files in a snippet and update secret_flagged."""
    row = ensure_snippet_or_404(db, snippet_id)
    hits = _scan_snippet_files(row.file_name, row.content, list(row.files_json or []))
    row.secret_flagged = bool(hits)
    db.commit()
    return {"snippet_id": row.id, "secret_flagged": row.secret_flagged, "hit_count": len(hits), "hits": hits}


@router.post("/{snippet_id}/archive")
def toggle_snippet_archive(
    snippet_id: str,
    archived: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Archive or unarchive a code snippet."""
    row = ensure_snippet_or_404(db, snippet_id)
    row.is_archived = archived
    db.commit()
    db.refresh(row)
    return map_code_snippet(row, include_content=False)


@router.post("/{snippet_id}/files")
def append_snippet_file(
    snippet_id: str,
    file_entry: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Append or replace a file entry inside a multi-file snippet and rescan secrets."""
    row = ensure_snippet_or_404(db, snippet_id)
    raw_name = str(file_entry.get("file_name") or f"extra_{secrets.token_hex(2)}.txt")
    safe_name = raw_name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].strip() or "extra.txt"
    body = str(file_entry.get("content") or "")
    metrics = compute_snippet_metrics(body)
    files = [f for f in (row.files_json or []) if isinstance(f, dict) and f.get("file_name") != safe_name]
    files.append({"file_name": safe_name, "content": body, "line_count": metrics["line_count"], "byte_size": metrics["byte_size"]})
    row.files_json = files[:16]
    hits = _scan_snippet_files(row.file_name, row.content, row.files_json)
    row.secret_flagged = bool(hits)
    db.commit()
    db.refresh(row)
    return {"snippet": map_code_snippet(row, include_content=False), "secret_hit_count": len(hits)}


@router.get("/{snippet_id}/bundle")
def get_snippet_bundle(snippet_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return full multi-file snippet bundle with aggregate line, byte, and token estimates."""
    row = ensure_snippet_or_404(db, snippet_id)
    files = list(row.files_json or [])
    total_bytes = sum(int(f.get("byte_size", 0)) for f in files if isinstance(f, dict)) or row.byte_size
    total_lines = sum(int(f.get("line_count", 0)) for f in files if isinstance(f, dict)) or row.line_count
    return {
        "snippet_id": row.id,
        "snippet_code": row.snippet_code,
        "language": row.language,
        "file_count": max(1, len(files)),
        "total_lines": total_lines,
        "total_bytes": total_bytes,
        "estimated_tokens": max(1, total_bytes // 4),
        "secret_flagged": bool(row.secret_flagged),
        "files": files,
    }


@router.get("/{snippet_id}/files")
def list_snippet_files(snippet_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """List individual file descriptors within a multi-file snippet."""
    row = ensure_snippet_or_404(db, snippet_id)
    return {"snippet_id": row.id, "file_count": len(row.files_json or []), "files": list(row.files_json or [])}


@router.get("/{snippet_id}/checksum")
def get_snippet_checksum(snippet_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return canonical SHA-256 digest and byte size for integrity checks."""
    row = ensure_snippet_or_404(db, snippet_id)
    return {"snippet_id": row.id, "content_sha256": row.content_sha256, "byte_size": row.byte_size, "line_count": row.line_count}


@router.post("/{snippet_id}/visibility")
def update_snippet_visibility(snippet_id: str, visibility: str = Query(default="internal"), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Change snippet visibility tier across private, internal, and public."""
    if visibility not in {"private", "internal", "public"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid visibility '{visibility}'")
    row = ensure_snippet_or_404(db, snippet_id)
    row.visibility = visibility
    db.commit()
    db.refresh(row)
    return map_code_snippet(row, include_content=False)


@router.post("/{snippet_id}/view")
def record_snippet_view(snippet_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Increment snippet view counter and return updated engagement totals."""
    row = ensure_snippet_or_404(db, snippet_id)
    row.view_count += 1
    db.commit()
    return {"snippet_id": row.id, "view_count": row.view_count, "fork_count": row.fork_count}
