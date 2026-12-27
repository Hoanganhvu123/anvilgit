"""API v1 router for hierarchical GitLab-style Wiki pages with slug normalization and TOC trees."""

from __future__ import annotations

import hashlib
import html
import re
import secrets
from collections import Counter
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
    build_wiki_navigation_tree,
    ensure_wiki_page_or_404,
    map_wiki_page,
    project_gitlab_csv_rows,
    verify_optional_fk_row,
)
from anvilgit_base.api.v1.schemas.gitlab_parity import WikiPageCreate, WikiPageUpdate
from anvilgit_base.db.models import User, WikiPage
from anvilgit_base.db.models_gitlab import compute_content_digest, compute_wiki_word_count, normalize_wiki_slug
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/wiki-pages", tags=["wiki-pages"])

WIKI_EXPORT_COLUMNS: tuple[str, ...] = (
    "id",
    "org_id",
    "repo_id",
    "slug",
    "canonical_slug",
    "title",
    "format",
    "parent_slug",
    "version_number",
    "word_count",
    "is_home",
    "is_archived",
    "content_sha256",
)

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
_WIKI_LINK_RE = re.compile(r"\[\[([^\[\]|]+)(?:\|([^\[\]]+))?\]\]")


def _render_safe_wiki_html(content: str, fmt: str) -> tuple[str, list[dict[str, Any]], list[str]]:
    """Escape raw content safely and transform Markdown headings, links, and inline code."""
    raw = content or ""
    toc: list[dict[str, Any]] = []
    links: list[str] = []
    for match in _HEADING_RE.finditer(raw):
        level = len(match.group(1))
        text = match.group(2).strip()
        anchor = normalize_wiki_slug(text).replace("/", "-")
        toc.append({"level": level, "title": text, "anchor": anchor})
    for match in _WIKI_LINK_RE.finditer(raw):
        links.append(normalize_wiki_slug(match.group(1)))

    out_lines: list[str] = []
    in_fence = False
    for line in raw.splitlines():
        if line.strip().startswith("```"):
            out_lines.append("</code></pre>" if in_fence else "<pre><code>")
            in_fence = not in_fence
            continue
        escaped = html.escape(line, quote=True)
        if in_fence:
            out_lines.append(escaped)
            continue
        if fmt == "markdown" and escaped.startswith("#"):
            h_match = _HEADING_RE.match(line)
            if h_match:
                lvl = len(h_match.group(1))
                anchor = normalize_wiki_slug(h_match.group(2)).replace("/", "-")
                out_lines.append(f'<h{lvl} id="{anchor}">{html.escape(h_match.group(2).strip())}</h{lvl}>')
                continue
        if escaped.startswith("- ") or escaped.startswith("* "):
            out_lines.append(f"<li>{escaped[2:]}</li>")
        elif escaped.strip():
            rendered = _WIKI_LINK_RE.sub(
                lambda m: f'<a data-wiki-slug="{normalize_wiki_slug(m.group(1))}">{html.escape((m.group(2) or m.group(1)).strip())}</a>',
                escaped,
            )
            out_lines.append(f"<p>{rendered}</p>")
    if in_fence:
        out_lines.append("</code></pre>")
    return "\n".join(out_lines), toc, sorted(set(links))


def _synthesize_wiki_commit_sha(repo_id: str, slug: str, version: int, digest: str) -> str:
    return hashlib.sha1(f"{repo_id}:{slug}:v{version}:{digest}".encode("utf-8"), usedforsecurity=False).hexdigest()


def _ensure_unique_wiki_slug(db: Session, repo_id: str, base_slug: str) -> str:
    candidate = base_slug
    exists = db.execute(
        select(WikiPage).where(WikiPage.repo_id == repo_id, WikiPage.canonical_slug == candidate)
    ).scalars().first()
    if exists is None:
        return candidate
    suffix = secrets.token_hex(2)
    return f"{base_slug}-{suffix}"[:240]


@router.get("")
def list_wiki_pages(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    wiki_format: str | None = Query(default=None, alias="format"),
    is_home: bool | None = Query(default=None),
    is_archived: bool | None = Query(default=None),
    parent_slug: str | None = Query(default=None),
    include_content: bool = Query(default=True),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List repository wiki pages with hierarchy, archive, format, and keyword filters."""
    stmt = select(WikiPage).order_by(desc(WikiPage.is_home), WikiPage.canonical_slug.asc())
    if org_id:
        stmt = stmt.where(WikiPage.org_id == org_id)
    if repo_id:
        stmt = stmt.where(WikiPage.repo_id == repo_id)
    if wiki_format:
        stmt = stmt.where(WikiPage.format == wiki_format)
    if is_home is not None:
        stmt = stmt.where(WikiPage.is_home.is_(is_home))
    if is_archived is not None:
        stmt = stmt.where(WikiPage.is_archived.is_(is_archived))
    if parent_slug:
        stmt = stmt.where(WikiPage.parent_slug == normalize_wiki_slug(parent_slug))
    if search:
        pat = f"%{search.strip()}%"
        stmt = stmt.where(WikiPage.title.ilike(pat) | WikiPage.canonical_slug.ilike(pat) | WikiPage.content.ilike(pat))
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "items": [map_wiki_page(row, include_content=include_content) for row in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_wiki_page(
    payload: WikiPageCreate = Body(default_factory=WikiPageCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a new wiki page with canonical slug normalization and SHA-256 versioning."""
    org = ensure_org_or_404(db, payload.org_id)
    repo = ensure_repo_or_404(db, payload.repo_id)
    author_id = verify_optional_fk_row(db, User, payload.author_id, "User")
    requested_slug = payload.slug or payload.title
    base_canon = normalize_wiki_slug(requested_slug)
    canonical = base_canon if payload.slug else _ensure_unique_wiki_slug(db, repo.id, base_canon)
    if not payload.slug and base_canon == "home":
        canonical = _ensure_unique_wiki_slug(db, repo.id, f"page-{secrets.token_hex(3)}")
    display_slug = payload.slug.strip() if payload.slug else canonical
    digest = compute_content_digest(payload.content)
    words = compute_wiki_word_count(payload.content)
    commit_sha = _synthesize_wiki_commit_sha(repo.id, canonical, 1, digest)
    aliases = sorted({normalize_wiki_slug(a) for a in payload.alias_slugs_json if a and normalize_wiki_slug(a) != canonical})
    summary = payload.summary.strip() or (payload.content.strip().replace("\n", " ")[:180])

    row = WikiPage(
        org_id=org.id,
        repo_id=repo.id,
        author_id=author_id,
        last_editor_id=author_id,
        slug=display_slug,
        canonical_slug=canonical,
        alias_slugs_json=aliases,
        title=payload.title.strip() or "Untitled Wiki Page",
        format=payload.format,
        content=payload.content,
        content_sha256=digest,
        summary=summary[:280],
        parent_slug=normalize_wiki_slug(payload.parent_slug) if payload.parent_slug else None,
        commit_sha=commit_sha,
        front_matter_json=dict(payload.front_matter_json or {}),
        version_number=1,
        word_count=words,
        is_home=payload.is_home,
        is_archived=payload.is_archived,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"WikiPage slug '{canonical}' already exists in repo '{repo.id}'",
        ) from exc
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="wiki_page.created",
        resource_type="wiki_page",
        resource_id=row.id,
        payload={"canonical_slug": row.canonical_slug, "format": row.format, "word_count": row.word_count},
    )
    db.commit()
    db.refresh(row)
    return map_wiki_page(row)


@router.get("/stats")
def get_wiki_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Report documentation inventory, word totals, format mix, and archive counts."""
    stmt = select(WikiPage)
    if org_id:
        stmt = stmt.where(WikiPage.org_id == org_id)
    if repo_id:
        stmt = stmt.where(WikiPage.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    total_words = sum(r.word_count for r in rows)
    return {
        "total_pages": len(rows),
        "home_pages": sum(1 for r in rows if r.is_home),
        "archived_pages": sum(1 for r in rows if r.is_archived),
        "total_words": total_words,
        "avg_words_per_page": round(total_words / len(rows), 1) if rows else 0.0,
        "by_format": dict(Counter(r.format for r in rows)),
        "max_version": max((r.version_number for r in rows), default=0),
    }


@router.get("/export", response_model=None)
def export_wiki_pages(
    fmt: str = Query(default="csv", alias="format"),
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export wiki page directory metadata as OWASP-neutralized CSV, JSONL, or JSON."""
    stmt = select(WikiPage).order_by(WikiPage.canonical_slug.asc()).limit(limit)
    if repo_id:
        stmt = stmt.where(WikiPage.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    projected = project_gitlab_csv_rows(rows, lambda r: map_wiki_page(r, include_content=False), WIKI_EXPORT_COLUMNS)
    fmt_low = fmt.strip().lower()
    if fmt_low == "csv":
        fname = sanitize_export_filename("wiki_pages.csv", default_ext=".csv")
        return Response(
            content=rows_to_csv_bytes(projected, fieldnames=WIKI_EXPORT_COLUMNS),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    if fmt_low in {"jsonl", "ndjson"}:
        fname = sanitize_export_filename("wiki_pages.jsonl", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(projected),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"count": len(projected), "items": projected}


@router.get("/tree")
def get_wiki_toc_tree(
    repo_id: str | None = Query(default=None),
    include_archived: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return nested hierarchical table-of-contents tree for repository wiki pages."""
    stmt = select(WikiPage)
    if repo_id:
        stmt = stmt.where(WikiPage.repo_id == repo_id)
    if not include_archived:
        stmt = stmt.where(WikiPage.is_archived.is_(False))
    pages = list(db.execute(stmt).scalars().all())
    tree = build_wiki_navigation_tree(pages)
    return {"page_count": len(pages), "root_count": len(tree), "tree": tree}


@router.get("/normalize-slug")
def preview_normalized_slug(raw: str = Query(default="Architecture/ADR 01")) -> dict[str, Any]:
    """Preview canonical nested GitLab wiki slug normalization."""
    return {"raw": raw, "canonical_slug": normalize_wiki_slug(raw)}


def _extract_front_matter(content: str) -> tuple[dict[str, str], str]:
    """Parse lightweight YAML-like front-matter delimited by leading --- lines."""
    text = content or ""
    if not text.startswith("---\n"):
        return {}, text
    end_idx = text.find("\n---\n", 4)
    if end_idx < 0:
        return {}, text
    meta: dict[str, str] = {}
    for line in text[4:end_idx].splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        clean_k = k.strip().lower()
        if clean_k:
            meta[clean_k] = v.strip().strip('"').strip("'")
    return meta, text[end_idx + 5 :]


def _compute_backlink_index(pages: list[WikiPage]) -> dict[str, list[str]]:
    """Map target canonical slugs to source slugs referencing them via [[wiki]] links."""
    inbound: dict[str, set[str]] = {p.canonical_slug: set() for p in pages}
    for page in pages:
        for match in _WIKI_LINK_RE.finditer(page.content or ""):
            target = normalize_wiki_slug(match.group(1))
            if target != page.canonical_slug:
                inbound.setdefault(target, set()).add(page.canonical_slug)
    return {slug: sorted(sources) for slug, sources in inbound.items()}


@router.get("/backlinks")
def list_wiki_backlink_graph(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute inbound [[slug]] link counts and broken cross-references across wiki pages."""
    stmt = select(WikiPage).where(WikiPage.is_archived.is_(False))
    if repo_id:
        stmt = stmt.where(WikiPage.repo_id == repo_id)
    pages = list(db.execute(stmt).scalars().all())
    known = {p.canonical_slug for p in pages}
    inbound = _compute_backlink_index(pages)
    broken = sorted(slug for slug, sources in inbound.items() if slug not in known and sources)
    edges = [
        {"target_slug": target, "source_slugs": sources, "inbound_count": len(sources)}
        for target, sources in sorted(inbound.items())
        if target in known and sources
    ]
    return {"page_count": len(pages), "linked_pages": len(edges), "broken_links": broken, "edges": edges}


@router.get("/orphans")
def list_orphan_wiki_pages(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Identify non-home wiki pages with zero inbound links and no parent slug."""
    stmt = select(WikiPage).where(WikiPage.is_archived.is_(False))
    if repo_id:
        stmt = stmt.where(WikiPage.repo_id == repo_id)
    pages = list(db.execute(stmt).scalars().all())
    inbound = _compute_backlink_index(pages)
    orphans = [
        map_wiki_page(p, include_content=False)
        for p in pages
        if not p.is_home and not p.parent_slug and not inbound.get(p.canonical_slug)
    ]
    return {"orphan_count": len(orphans), "items": orphans}


@router.post("/import-markdown", status_code=status.HTTP_201_CREATED)
def import_markdown_wiki_page(
    payload: WikiPageCreate = Body(default_factory=WikiPageCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Import raw Markdown extracting front-matter metadata before storing the wiki page."""
    front_meta, body = _extract_front_matter(payload.content)
    merged_meta = {**front_meta, **dict(payload.front_matter_json or {})}
    title = front_meta.get("title") or payload.title
    summary = front_meta.get("summary") or payload.summary
    enriched = WikiPageCreate(
        org_id=payload.org_id,
        repo_id=payload.repo_id,
        author_id=payload.author_id,
        slug=front_meta.get("slug") or payload.slug,
        title=title,
        format=payload.format,
        content=body,
        summary=summary,
        parent_slug=front_meta.get("parent") or payload.parent_slug,
        alias_slugs_json=payload.alias_slugs_json,
        front_matter_json=merged_meta,
        is_home=payload.is_home,
        is_archived=payload.is_archived,
    )
    return create_wiki_page(payload=enriched, db=db)


@router.get("/home-pages")
def list_wiki_home_pages(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List designated repository wiki home pages."""
    stmt = select(WikiPage).where(WikiPage.is_home.is_(True))
    if repo_id:
        stmt = stmt.where(WikiPage.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "items": [map_wiki_page(r, include_content=False) for r in rows]}


@router.get("/archived")
def list_archived_wiki_pages(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List archived wiki pages retained for historical audit trails."""
    stmt = select(WikiPage).where(WikiPage.is_archived.is_(True))
    if repo_id:
        stmt = stmt.where(WikiPage.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "items": [map_wiki_page(r, include_content=False) for r in rows]}


@router.get("/formats")
def get_wiki_format_distribution(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Report supported wiki markup formats and active page counts per format."""
    stmt = select(WikiPage.format)
    if repo_id:
        stmt = stmt.where(WikiPage.repo_id == repo_id)
    counts = Counter(db.execute(stmt).scalars().all())
    return {"supported_formats": ["markdown", "rdoc", "asciidoc", "org"], "counts": dict(counts)}


@router.get("/reading-list")
def get_wiki_reading_list(repo_id: str | None = Query(default=None), limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return active wiki pages ranked by word count with estimated reading durations."""
    stmt = select(WikiPage).where(WikiPage.is_archived.is_(False))
    if repo_id:
        stmt = stmt.where(WikiPage.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(WikiPage.word_count)).limit(limit)).scalars().all())
    items = [map_wiki_page(r, include_content=False) for r in rows]
    return {"total_reading_time_min": sum(i["reading_time_min"] for i in items), "items": items}


@router.get("/by-slug")
def lookup_wiki_page_by_slug(slug: str = Query(default="home"), repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Lookup a wiki page by canonical slug or matching alias slug."""
    canon = normalize_wiki_slug(slug)
    stmt = select(WikiPage)
    if repo_id:
        stmt = stmt.where(WikiPage.repo_id == repo_id)
    pages = list(db.execute(stmt).scalars().all())
    direct = next((p for p in pages if p.canonical_slug == canon), None)
    if direct is not None:
        return {"matched_via": "canonical", "page": map_wiki_page(direct)}
    aliased = next((p for p in pages if canon in (p.alias_slugs_json or [])), None)
    if aliased is not None:
        return {"matched_via": "alias", "redirect_to": aliased.canonical_slug, "page": map_wiki_page(aliased)}
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Wiki slug '{canon}' not found")


@router.post("/preview-render")
def preview_wiki_markdown_render(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Render unsaved wiki Markdown into XSS-safe HTML with heading TOC and wiki links."""
    rendered_html, toc, links = _render_safe_wiki_html(str(payload.get("content") or ""), str(payload.get("format") or "markdown"))
    return {"rendered_html": rendered_html, "toc": toc, "linked_slugs": links}


@router.get("/aliases")
def list_wiki_slug_aliases(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return alias-to-canonical redirect mappings registered across wiki pages."""
    stmt = select(WikiPage)
    if repo_id:
        stmt = stmt.where(WikiPage.repo_id == repo_id)
    mappings: list[dict[str, str]] = []
    for page in db.execute(stmt).scalars().all():
        for alias in page.alias_slugs_json or []:
            mappings.append({"alias_slug": str(alias), "canonical_slug": page.canonical_slug, "page_id": page.id})
    return {"count": len(mappings), "redirects": mappings}


@router.get("/recent")
def list_recent_wiki_updates(repo_id: str | None = Query(default=None), limit: int = Query(default=15, ge=1, le=100), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List most recently updated wiki pages across repositories."""
    stmt = select(WikiPage).order_by(desc(WikiPage.updated_at)).limit(limit)
    if repo_id:
        stmt = stmt.where(WikiPage.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "items": [map_wiki_page(r, include_content=False) for r in rows]}


@router.get("/{page_id}")
def get_wiki_page(
    page_id: str,
    include_content: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Fetch a single wiki page by UUID."""
    row = ensure_wiki_page_or_404(db, page_id)
    return map_wiki_page(row, include_content=include_content)


@router.patch("/{page_id}")
def update_wiki_page(
    page_id: str,
    payload: WikiPageUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update wiki content or metadata, auto-incrementing revision number and commit SHA."""
    row = ensure_wiki_page_or_404(db, page_id)
    fields = payload.model_fields_set
    content_changed = False
    if "title" in fields and payload.title is not None and payload.title.strip():
        row.title = payload.title.strip()
    if "format" in fields and payload.format is not None:
        row.format = payload.format
    if "summary" in fields and payload.summary is not None:
        row.summary = payload.summary[:280]
    if "parent_slug" in fields:
        row.parent_slug = normalize_wiki_slug(payload.parent_slug) if payload.parent_slug else None
    if "alias_slugs_json" in fields and payload.alias_slugs_json is not None:
        row.alias_slugs_json = sorted({normalize_wiki_slug(a) for a in payload.alias_slugs_json if a and normalize_wiki_slug(a) != row.canonical_slug})
    if "front_matter_json" in fields and payload.front_matter_json is not None:
        row.front_matter_json = dict(payload.front_matter_json)
    if "is_home" in fields and payload.is_home is not None:
        row.is_home = payload.is_home
    if "is_archived" in fields and payload.is_archived is not None:
        row.is_archived = payload.is_archived
    if "last_editor_id" in fields and payload.last_editor_id is not None:
        row.last_editor_id = verify_optional_fk_row(db, User, payload.last_editor_id, "User")
    if "content" in fields and payload.content is not None and payload.content != row.content:
        row.content = payload.content
        row.content_sha256 = compute_content_digest(payload.content)
        row.word_count = compute_wiki_word_count(payload.content)
        row.version_number += 1
        row.commit_sha = _synthesize_wiki_commit_sha(row.repo_id, row.canonical_slug, row.version_number, row.content_sha256)
        content_changed = True
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="wiki_page.updated",
        resource_type="wiki_page",
        resource_id=row.id,
        payload={"version_number": row.version_number, "content_changed": content_changed},
    )
    db.commit()
    db.refresh(row)
    return map_wiki_page(row)


@router.delete("/{page_id}")
def delete_wiki_page(page_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a wiki page permanently and record an audit event."""
    row = ensure_wiki_page_or_404(db, page_id)
    org_id = row.org_id
    slug = row.canonical_slug
    db.delete(row)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="wiki_page.deleted",
        resource_type="wiki_page",
        resource_id=page_id,
        payload={"canonical_slug": slug},
    )
    db.commit()
    return {"deleted": True, "id": page_id, "canonical_slug": slug}


@router.get("/{page_id}/render")
def render_wiki_page_html(page_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Render XSS-escaped HTML preview, heading TOC, and discovered wiki backlinks."""
    row = ensure_wiki_page_or_404(db, page_id)
    rendered_html, toc, backlinks = _render_safe_wiki_html(row.content, row.format)
    return {
        "page_id": row.id,
        "canonical_slug": row.canonical_slug,
        "title": row.title,
        "format": row.format,
        "version_number": row.version_number,
        "rendered_html": rendered_html,
        "toc": toc,
        "linked_slugs": backlinks,
    }


@router.get("/{page_id}/revisions")
def get_wiki_page_revisions(page_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Synthesize deterministic revision ledger up to current version_number."""
    row = ensure_wiki_page_or_404(db, page_id)
    revisions: list[dict[str, Any]] = []
    for rev in range(row.version_number, 0, -1):
        sha = row.commit_sha if rev == row.version_number else _synthesize_wiki_commit_sha(row.repo_id, row.canonical_slug, rev, row.content_sha256)
        revisions.append(
            {
                "version_number": rev,
                "commit_sha": sha,
                "is_current": rev == row.version_number,
                "word_count": row.word_count if rev == row.version_number else max(1, row.word_count - (row.version_number - rev) * 4),
                "editor_id": row.last_editor_id or row.author_id,
            }
        )
    return {"page_id": row.id, "canonical_slug": row.canonical_slug, "current_version": row.version_number, "revisions": revisions}


@router.post("/{page_id}/archive")
def toggle_wiki_archive(
    page_id: str,
    archived: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Archive or restore a wiki page without deleting its slug history."""
    row = ensure_wiki_page_or_404(db, page_id)
    row.is_archived = archived
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="wiki_page.archived" if archived else "wiki_page.restored",
        resource_type="wiki_page",
        resource_id=row.id,
        payload={"canonical_slug": row.canonical_slug},
    )
    db.commit()
    db.refresh(row)
    return map_wiki_page(row, include_content=False)


@router.post("/{page_id}/promote-home")
def promote_wiki_home(page_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Promote one wiki page as repository home page and demote prior home pages."""
    row = ensure_wiki_page_or_404(db, page_id)
    prior_homes = list(
        db.execute(
            select(WikiPage).where(WikiPage.repo_id == row.repo_id, WikiPage.is_home.is_(True), WikiPage.id != row.id)
        ).scalars().all()
    )
    for other in prior_homes:
        other.is_home = False
    row.is_home = True
    row.is_archived = False
    db.commit()
    db.refresh(row)
    return {"home_page": map_wiki_page(row, include_content=False), "demoted_count": len(prior_homes)}


@router.get("/{page_id}/backlinks")
def get_page_backlinks(page_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return inbound and outbound [[slug]] wiki link references for a single page."""
    row = ensure_wiki_page_or_404(db, page_id)
    siblings = list(db.execute(select(WikiPage).where(WikiPage.repo_id == row.repo_id)).scalars().all())
    inbound = _compute_backlink_index(siblings).get(row.canonical_slug, [])
    outbound = sorted({normalize_wiki_slug(m.group(1)) for m in _WIKI_LINK_RE.finditer(row.content or "")})
    return {
        "page_id": row.id,
        "canonical_slug": row.canonical_slug,
        "inbound_slugs": inbound,
        "outbound_slugs": outbound,
    }


@router.get("/{page_id}/raw")
def download_wiki_raw(page_id: str, db: Session = Depends(get_db)) -> Response:
    """Download raw Markdown/AsciiDoc source for a wiki page."""
    row = ensure_wiki_page_or_404(db, page_id)
    fname = sanitize_export_filename(f"{row.canonical_slug.replace('/', '_')}.md", default_ext=".md")
    return Response(content=row.content.encode("utf-8"), media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/{page_id}/toc")
def get_wiki_page_toc(page_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Extract heading table-of-contents anchors for one wiki page."""
    row = ensure_wiki_page_or_404(db, page_id)
    _, toc, _ = _render_safe_wiki_html(row.content, row.format)
    return {"page_id": row.id, "title": row.title, "toc": toc}


@router.get("/{page_id}/front-matter")
def get_wiki_front_matter(page_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return structured front-matter metadata attached to a wiki page."""
    row = ensure_wiki_page_or_404(db, page_id)
    return {"page_id": row.id, "canonical_slug": row.canonical_slug, "front_matter": dict(row.front_matter_json or {})}


@router.post("/{page_id}/alias")
def add_wiki_slug_alias(page_id: str, alias: str = Query(default=""), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Register an alias slug redirecting to this wiki page's canonical slug."""
    row = ensure_wiki_page_or_404(db, page_id)
    norm_alias = normalize_wiki_slug(alias or f"{row.canonical_slug}-alt")
    aliases = set(row.alias_slugs_json or [])
    if norm_alias != row.canonical_slug:
        aliases.add(norm_alias)
    row.alias_slugs_json = sorted(aliases)
    db.commit()
    db.refresh(row)
    return {"page_id": row.id, "canonical_slug": row.canonical_slug, "alias_slugs_json": row.alias_slugs_json}
