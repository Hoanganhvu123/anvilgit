"""API v2 Unified Cross-Domain Search with relevance scoring, facets, suggestions, and saved presets."""

from __future__ import annotations

from collections import Counter
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from anvilgit_base.api.v2.schemas import SavedSearchPreset, UnifiedSearchRequest
from anvilgit_base.api.v2.trails_hub import _fetch_repo_or_404
from anvilgit_base.db.models import (
    AgentSession,
    AgentTrail,
    CommitRecord,
    DiffStack,
    McpToolInvocation,
    Organization,
    PackageRecord,
    PipelineRun,
    RepoMirror,
    Repository,
    SecretScanFinding,
    TamperFinding,
    WebhookEndpoint,
)
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/search", tags=["v2-search"])

ALL_SCOPES: tuple[str, ...] = (
    "repositories",
    "commits",
    "trails",
    "stacks",
    "sessions",
    "tamper_findings",
    "pipelines",
    "packages",
    "mirrors",
    "secret_findings",
    "webhooks",
    "mcp_invocations",
)

_SAVED_PRESETS: dict[str, dict[str, Any]] = {
    "blocked_trails": {"name": "blocked_trails", "query": "blocked", "scopes": ["trails", "tamper_findings"], "description": "Blocked agent trails and assertion-tamper hits"},
    "critical_secrets": {"name": "critical_secrets", "query": "critical", "scopes": ["secret_findings"], "description": "High/critical secret scan exposures"},
    "failed_pipelines": {"name": "failed_pipelines", "query": "failed", "scopes": ["pipelines"], "description": "Failed CI DAG runs awaiting triage"},
    "pypi_packages": {"name": "pypi_packages", "query": "pypi", "scopes": ["packages"], "description": "Internal Python package registry entries"},
    "active_stacks": {"name": "active_stacks", "query": "active", "scopes": ["stacks"], "description": "Active stacked diffs under MAX_STACK_DEPTH=5"},
}


def _score_match(query: str, *fields: str) -> float:
    needle = query.strip().lower()
    if not needle:
        return 1.0
    score = 0.0
    tokens = [t for t in needle.split() if t]
    for idx, raw in enumerate(fields):
        text = (raw or "").lower()
        if not text:
            continue
        weight = 3.0 if idx == 0 else (2.0 if idx == 1 else 1.0)
        if text == needle:
            score += 12.0 * weight
        elif text.startswith(needle):
            score += 6.0 * weight
        elif needle in text:
            score += 3.5 * weight
        for tok in tokens:
            if tok in text:
                score += 1.0 * weight
    return round(score, 2)


def _search_repositories(db: Session, q: str, org_id: str | None, repo_id: str | None, cap: int) -> list[dict[str, Any]]:
    stmt = select(Repository)
    if org_id:
        stmt = stmt.where(Repository.org_id == org_id)
    if repo_id:
        stmt = stmt.where(Repository.id == repo_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Repository.slug.ilike(like), Repository.name.ilike(like), Repository.description.ilike(like), Repository.language.ilike(like)))
    rows = list(db.execute(stmt.limit(cap)).scalars().all())
    return [
        {
            "scope": "repositories",
            "id": r.id,
            "title": r.name,
            "subtitle": f"{r.slug} ({r.language}, {r.visibility})",
            "status": "archived" if r.is_archived else "active",
            "score": _score_match(q, r.slug, r.name, r.description, r.language),
            "meta": {"repo_id": r.id, "default_branch": r.default_branch, "object_format": r.object_format},
        }
        for r in rows
    ]


def _search_commits(db: Session, q: str, repo_id: str | None, cap: int) -> list[dict[str, Any]]:
    stmt = select(CommitRecord)
    if repo_id:
        stmt = stmt.where(CommitRecord.repo_id == repo_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(CommitRecord.sha.ilike(like), CommitRecord.subject.ilike(like), CommitRecord.author_name.ilike(like), CommitRecord.change_id.ilike(like)))
    rows = list(db.execute(stmt.limit(cap)).scalars().all())
    return [
        {
            "scope": "commits",
            "id": c.id,
            "title": c.subject,
            "subtitle": f"{c.sha[:10]} by {c.author_name}",
            "status": "signed" if c.is_signed else "unsigned",
            "score": _score_match(q, c.sha, c.subject, c.author_name, c.change_id or ""),
            "meta": {"repo_id": c.repo_id, "sha": c.sha, "change_id": c.change_id},
        }
        for c in rows
    ]


def _search_trails(db: Session, q: str, repo_id: str | None, cap: int) -> list[dict[str, Any]]:
    stmt = select(AgentTrail)
    if repo_id:
        stmt = stmt.where(AgentTrail.repo_id == repo_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(AgentTrail.trail_code.ilike(like), AgentTrail.title.ilike(like), AgentTrail.status.ilike(like), AgentTrail.source_branch.ilike(like), AgentTrail.gate_decision.ilike(like)))
    rows = list(db.execute(stmt.limit(cap)).scalars().all())
    return [
        {
            "scope": "trails",
            "id": t.id,
            "title": f"{t.trail_code}: {t.title}",
            "subtitle": f"{t.source_branch} -> {t.target_branch} (eval={t.eval_score})",
            "status": t.status,
            "score": _score_match(q, t.trail_code, t.title, t.status, t.gate_decision),
            "meta": {"repo_id": t.repo_id, "gate_decision": t.gate_decision, "tamper_count": t.tamper_count},
        }
        for t in rows
    ]


def _search_stacks(db: Session, q: str, repo_id: str | None, cap: int) -> list[dict[str, Any]]:
    stmt = select(DiffStack)
    if repo_id:
        stmt = stmt.where(DiffStack.repo_id == repo_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(DiffStack.stack_code.ilike(like), DiffStack.title.ilike(like), DiffStack.status.ilike(like)))
    rows = list(db.execute(stmt.limit(cap)).scalars().all())
    return [
        {
            "scope": "stacks",
            "id": s.id,
            "title": f"{s.stack_code}: {s.title}",
            "subtitle": f"depth={s.depth}/{s.max_depth} base={s.base_branch}",
            "status": s.status,
            "score": _score_match(q, s.stack_code, s.title, s.status),
            "meta": {"repo_id": s.repo_id, "depth": s.depth, "max_depth": s.max_depth},
        }
        for s in rows
    ]


def _search_sessions(db: Session, q: str, org_id: str | None, repo_id: str | None, cap: int) -> list[dict[str, Any]]:
    stmt = select(AgentSession)
    if org_id:
        stmt = stmt.where(AgentSession.org_id == org_id)
    if repo_id:
        stmt = stmt.where(AgentSession.repo_id == repo_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(AgentSession.agent_name.ilike(like), AgentSession.model_name.ilike(like), AgentSession.prompt_summary.ilike(like), AgentSession.agent_kind.ilike(like)))
    rows = list(db.execute(stmt.limit(cap)).scalars().all())
    return [
        {
            "scope": "sessions",
            "id": s.id,
            "title": s.agent_name,
            "subtitle": f"{s.agent_kind} / {s.model_name} ({s.token_count} toks)",
            "status": s.status,
            "score": _score_match(q, s.agent_name, s.model_name, s.prompt_summary),
            "meta": {"repo_id": s.repo_id, "cost_usd": s.cost_usd},
        }
        for s in rows
    ]


def _search_tampers(db: Session, q: str, repo_id: str | None, cap: int) -> list[dict[str, Any]]:
    stmt = select(TamperFinding)
    if repo_id:
        trail_ids = [t.id for t in db.execute(select(AgentTrail).where(AgentTrail.repo_id == repo_id)).scalars().all()]
        if not trail_ids:
            return []
        stmt = stmt.where(TamperFinding.trail_id.in_(trail_ids))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(TamperFinding.rule_id.ilike(like), TamperFinding.file_path.ilike(like), TamperFinding.severity.ilike(like), TamperFinding.snippet.ilike(like)))
    rows = list(db.execute(stmt.limit(cap)).scalars().all())
    return [
        {
            "scope": "tamper_findings",
            "id": f.id,
            "title": f"{f.rule_id} ({f.severity})",
            "subtitle": f"{f.file_path}:{f.lineno}",
            "status": f.status,
            "score": _score_match(q, f.rule_id, f.file_path, f.severity, f.snippet),
            "meta": {"trail_id": f.trail_id, "severity": f.severity},
        }
        for f in rows
    ]


def _search_pipelines(db: Session, q: str, repo_id: str | None, cap: int) -> list[dict[str, Any]]:
    stmt = select(PipelineRun)
    if repo_id:
        stmt = stmt.where(PipelineRun.repo_id == repo_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(PipelineRun.run_code.ilike(like), PipelineRun.branch_name.ilike(like), PipelineRun.status.ilike(like), PipelineRun.trigger_mode.ilike(like)))
    rows = list(db.execute(stmt.limit(cap)).scalars().all())
    return [
        {
            "scope": "pipelines",
            "id": p.id,
            "title": f"{p.run_code} ({p.trigger_mode})",
            "subtitle": f"branch={p.branch_name} dur={p.duration_seconds}s",
            "status": p.status,
            "score": _score_match(q, p.run_code, p.branch_name, p.status, p.trigger_mode),
            "meta": {"repo_id": p.repo_id, "commit_sha": p.commit_sha},
        }
        for p in rows
    ]


def _search_packages(db: Session, q: str, org_id: str | None, cap: int) -> list[dict[str, Any]]:
    stmt = select(PackageRecord)
    if org_id:
        stmt = stmt.where(PackageRecord.org_id == org_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(PackageRecord.name.ilike(like), PackageRecord.ecosystem.ilike(like), PackageRecord.description.ilike(like)))
    rows = list(db.execute(stmt.limit(cap)).scalars().all())
    return [
        {
            "scope": "packages",
            "id": p.id,
            "title": f"{p.ecosystem}:{p.name}",
            "subtitle": f"v{p.latest_version} ({p.download_count} downloads)",
            "status": "public" if p.is_public else "private",
            "score": _score_match(q, p.name, p.ecosystem, p.description),
            "meta": {"ecosystem": p.ecosystem, "latest_version": p.latest_version},
        }
        for p in rows
    ]


def _search_mirrors(db: Session, q: str, repo_id: str | None, cap: int) -> list[dict[str, Any]]:
    stmt = select(RepoMirror)
    if repo_id:
        stmt = stmt.where(RepoMirror.repo_id == repo_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(RepoMirror.provider.ilike(like), RepoMirror.remote_url.ilike(like), RepoMirror.status.ilike(like)))
    rows = list(db.execute(stmt.limit(cap)).scalars().all())
    return [
        {
            "scope": "mirrors",
            "id": m.id,
            "title": f"{m.provider} ({m.direction})",
            "subtitle": m.remote_url,
            "status": m.status,
            "score": _score_match(q, m.provider, m.remote_url, m.status),
            "meta": {"repo_id": m.repo_id, "direction": m.direction},
        }
        for m in rows
    ]


def _search_secrets(db: Session, q: str, repo_id: str | None, cap: int) -> list[dict[str, Any]]:
    stmt = select(SecretScanFinding)
    if repo_id:
        stmt = stmt.where(SecretScanFinding.repo_id == repo_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(SecretScanFinding.rule_id.ilike(like), SecretScanFinding.file_path.ilike(like), SecretScanFinding.severity.ilike(like)))
    rows = list(db.execute(stmt.limit(cap)).scalars().all())
    return [
        {
            "scope": "secret_findings",
            "id": s.id,
            "title": f"{s.rule_id} ({s.severity})",
            "subtitle": f"{s.file_path}:{s.lineno} [{s.preview}]",
            "status": s.status,
            "score": _score_match(q, s.rule_id, s.severity, s.file_path),
            "meta": {"repo_id": s.repo_id, "entropy_bits": s.entropy_bits},
        }
        for s in rows
    ]


def _search_webhooks(db: Session, q: str, org_id: str | None, repo_id: str | None, cap: int) -> list[dict[str, Any]]:
    stmt = select(WebhookEndpoint)
    if org_id:
        stmt = stmt.where(WebhookEndpoint.org_id == org_id)
    if repo_id:
        stmt = stmt.where(WebhookEndpoint.repo_id == repo_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(WebhookEndpoint.name.ilike(like), WebhookEndpoint.target_url.ilike(like)))
    rows = list(db.execute(stmt.limit(cap)).scalars().all())
    return [
        {
            "scope": "webhooks",
            "id": w.id,
            "title": w.name,
            "subtitle": w.target_url,
            "status": "active" if w.is_active else "paused",
            "score": _score_match(q, w.name, w.target_url),
            "meta": {"failure_count": w.failure_count},
        }
        for w in rows
    ]


def _search_mcp(db: Session, q: str, org_id: str | None, cap: int) -> list[dict[str, Any]]:
    stmt = select(McpToolInvocation)
    if org_id:
        stmt = stmt.where(McpToolInvocation.org_id == org_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(McpToolInvocation.tool_name.ilike(like), McpToolInvocation.status.ilike(like)))
    rows = list(db.execute(stmt.limit(cap)).scalars().all())
    return [
        {
            "scope": "mcp_invocations",
            "id": m.id,
            "title": m.tool_name,
            "subtitle": f"status={m.status} ({m.duration_ms}ms)",
            "status": m.status,
            "score": _score_match(q, m.tool_name, m.status),
            "meta": {"duration_ms": m.duration_ms},
        }
        for m in rows
    ]


def _run_unified_search(db: Session, req: UnifiedSearchRequest) -> dict[str, Any]:
    if req.org_id and db.get(Organization, req.org_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization '{req.org_id}' not found")
    if req.repo_id:
        _fetch_repo_or_404(db, req.repo_id)

    wanted = [s.strip().lower() for s in req.scopes if s.strip().lower() in ALL_SCOPES] or list(ALL_SCOPES)
    per_scope_cap = max(10, min(50, req.limit))
    hits: list[dict[str, Any]] = []
    q = req.query.strip()

    dispatch = {
        "repositories": lambda: _search_repositories(db, q, req.org_id, req.repo_id, per_scope_cap),
        "commits": lambda: _search_commits(db, q, req.repo_id, per_scope_cap),
        "trails": lambda: _search_trails(db, q, req.repo_id, per_scope_cap),
        "stacks": lambda: _search_stacks(db, q, req.repo_id, per_scope_cap),
        "sessions": lambda: _search_sessions(db, q, req.org_id, req.repo_id, per_scope_cap),
        "tamper_findings": lambda: _search_tampers(db, q, req.repo_id, per_scope_cap),
        "pipelines": lambda: _search_pipelines(db, q, req.repo_id, per_scope_cap),
        "packages": lambda: _search_packages(db, q, req.org_id, per_scope_cap),
        "mirrors": lambda: _search_mirrors(db, q, req.repo_id, per_scope_cap),
        "secret_findings": lambda: _search_secrets(db, q, req.repo_id, per_scope_cap),
        "webhooks": lambda: _search_webhooks(db, q, req.org_id, req.repo_id, per_scope_cap),
        "mcp_invocations": lambda: _search_mcp(db, q, req.org_id, per_scope_cap),
    }
    for scope in wanted:
        hits.extend(dispatch[scope]())

    hits.sort(key=lambda item: (item["score"], item["title"]), reverse=True)
    total = len(hits)
    page = hits[req.offset : req.offset + req.limit]
    response: dict[str, Any] = {
        "query": q,
        "scopes": wanted,
        "total": total,
        "limit": req.limit,
        "offset": req.offset,
        "has_more": (req.offset + len(page)) < total,
        "items": page,
    }
    if req.include_facets:
        response["facets"] = {
            "by_scope": dict(Counter(h["scope"] for h in hits)),
            "by_status": dict(Counter(h["status"] for h in hits)),
        }
    return response


@router.get("")
def unified_search_get(
    q: str = Query(default=""),
    scope: list[str] = Query(default=[]),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Execute cross-domain weighted search via GET query parameters."""
    req = UnifiedSearchRequest(query=q, org_id=org_id, repo_id=repo_id, scopes=scope, limit=limit, offset=offset)
    return _run_unified_search(db, req)


@router.post("/query")
def unified_search_post(payload: UnifiedSearchRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Execute structured cross-domain weighted search with facets."""
    return _run_unified_search(db, payload)


@router.get("/scopes")
def list_search_scopes() -> dict[str, Any]:
    """Return searchable domain entities supported by API v2 search."""
    return {"count": len(ALL_SCOPES), "scopes": list(ALL_SCOPES)}


@router.get("/suggest")
def search_suggestions(
    q: str = Query(default=""),
    limit: int = Query(default=10, ge=1, le=30),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return fast autocomplete suggestions across repos, trail codes, packages, and commits."""
    needle = q.strip().lower()
    suggestions: list[dict[str, str]] = []
    for repo in db.execute(select(Repository).limit(20)).scalars().all():
        if not needle or needle in repo.slug.lower() or needle in repo.name.lower():
            suggestions.append({"kind": "repository", "value": repo.slug, "label": repo.name})
    for trail in db.execute(select(AgentTrail).limit(25)).scalars().all():
        if not needle or needle in trail.trail_code.lower() or needle in trail.title.lower():
            suggestions.append({"kind": "trail", "value": trail.trail_code, "label": trail.title})
    for pkg in db.execute(select(PackageRecord).limit(20)).scalars().all():
        if not needle or needle in pkg.name.lower():
            suggestions.append({"kind": "package", "value": pkg.name, "label": f"{pkg.ecosystem}:{pkg.name}"})
    return {"query": q, "count": min(len(suggestions), limit), "suggestions": suggestions[:limit]}


@router.get("/presets")
def list_search_presets() -> dict[str, Any]:
    """List built-in and saved operator search presets."""
    return {"count": len(_SAVED_PRESETS), "presets": list(_SAVED_PRESETS.values())}


@router.post("/presets", status_code=status.HTTP_201_CREATED)
def register_search_preset(payload: SavedSearchPreset) -> dict[str, Any]:
    """Register or update an operator search preset in memory."""
    key = payload.name.strip().lower().replace(" ", "_")[:48] or "custom_preset"
    entry = {
        "name": key,
        "query": payload.query,
        "scopes": [s for s in payload.scopes if s in ALL_SCOPES] or ["trails"],
        "repo_id": payload.repo_id,
    }
    _SAVED_PRESETS[key] = entry
    return entry


@router.get("/facets")
def get_global_search_facets(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return global entity counts per searchable scope for filter badges."""
    req = UnifiedSearchRequest(query="", org_id=org_id, repo_id=repo_id, scopes=list(ALL_SCOPES), limit=50, include_facets=True)
    res = _run_unified_search(db, req)
    return {
        "org_id": org_id,
        "repo_id": repo_id,
        "total_indexed_sample": res["total"],
        "facets": res.get("facets", {"by_scope": {}, "by_status": {}}),
    }


@router.get("/presets/{preset_name}")
def get_search_preset(preset_name: str) -> dict[str, Any]:
    """Fetch a single saved search preset definition by name."""
    key = preset_name.strip().lower()
    preset = _SAVED_PRESETS.get(key)
    if preset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Search preset '{preset_name}' not found")
    return preset


@router.delete("/presets/{preset_name}")
def delete_search_preset(preset_name: str) -> dict[str, Any]:
    """Remove a custom search preset while preserving built-in presets."""
    key = preset_name.strip().lower()
    if key not in _SAVED_PRESETS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Search preset '{preset_name}' not found")
    if key in ("blocked_trails", "critical_secrets", "failed_pipelines", "pypi_packages", "active_stacks"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Built-in preset '{key}' cannot be deleted")
    removed = _SAVED_PRESETS.pop(key)
    return {"deleted": True, "preset": removed}


@router.get("/quick/{scope}")
def quick_scope_search(
    scope: str,
    q: str = Query(default=""),
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Search within one validated domain scope (repositories, trails, commits, etc.)."""
    norm = scope.strip().lower()
    if norm not in ALL_SCOPES:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown search scope '{scope}'")
    req = UnifiedSearchRequest(query=q, repo_id=repo_id, scopes=[norm], limit=limit, include_facets=True)
    return _run_unified_search(db, req)


@router.post("/presets/{preset_name}/run")
def run_saved_preset(
    preset_name: str,
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Execute a saved search preset against live database records."""
    key = preset_name.strip().lower()
    preset = _SAVED_PRESETS.get(key)
    if preset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Search preset '{preset_name}' not found")
    req = UnifiedSearchRequest(
        query=preset["query"],
        scopes=list(preset["scopes"]),
        repo_id=repo_id or preset.get("repo_id"),
        limit=25,
        include_facets=True,
    )
    return _run_unified_search(db, req)
