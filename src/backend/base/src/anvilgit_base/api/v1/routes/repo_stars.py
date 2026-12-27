"""API v1 router for repository stars, toggle idempotency, time-decayed velocity, and Explore trending."""

from __future__ import annotations

import secrets
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.pr_community_engine import (
    build_repo_trending_snapshots,
    compute_trending_score,
    rank_trending_repositories,
)
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.github_ai_mappers import (
    build_gh_export_response,
    delete_gh_row_with_audit,
    map_repo_star,
    resolve_gh_record_404,
    resolve_scope_pair,
    verify_gh_fk,
)
from anvilgit_base.api.v1.schemas.github_ai import RepoStarCreate, RepoStarUpdate
from anvilgit_base.db.models import Repository, RepoStar, User
from anvilgit_base.db.models_github_ai import compute_trending_velocity
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/repo-stars", tags=["repo-stars"])

_STAR_EXPORT_COLS: tuple[str, ...] = (
    "id",
    "org_id",
    "repo_id",
    "actor_login",
    "source_surface",
    "list_bucket",
    "is_active",
    "starred_at",
)


def _star_stmt(
    *,
    org_id: str | None = None,
    repo_id: str | None = None,
    actor_login: str | None = None,
    source_surface: str | None = None,
    list_bucket: str | None = None,
    is_active: bool | None = None,
) -> Any:
    stmt = select(RepoStar)
    if org_id:
        stmt = stmt.where(RepoStar.org_id == org_id)
    if repo_id:
        stmt = stmt.where(RepoStar.repo_id == repo_id)
    if actor_login:
        stmt = stmt.where(RepoStar.actor_login == actor_login.strip())
    if source_surface:
        stmt = stmt.where(RepoStar.source_surface == source_surface.strip().lower())
    if list_bucket:
        stmt = stmt.where(RepoStar.list_bucket == list_bucket.strip())
    if is_active is not None:
        stmt = stmt.where(RepoStar.is_active.is_(is_active))
    return stmt


def _build_star_timeline(stars: list[RepoStar], *, days: int = 30) -> list[dict[str, Any]]:
    anchor = datetime.now(timezone.utc)
    buckets: dict[str, int] = {}
    for offset in range(days - 1, -1, -1):
        day = (anchor - timedelta(days=offset)).strftime("%Y-%m-%d")
        buckets[day] = 0
    for star in stars:
        if not star.is_active or star.starred_at is None:
            continue
        ts = star.starred_at if star.starred_at.tzinfo is not None else star.starred_at.replace(tzinfo=timezone.utc)
        key = ts.strftime("%Y-%m-%d")
        if key in buckets:
            buckets[key] += 1
    cumulative = 0
    points: list[dict[str, Any]] = []
    for day in sorted(buckets.keys()):
        cumulative += buckets[day]
        points.append({"date": day, "new_stars": buckets[day], "cumulative": cumulative})
    return points


@router.get("")
def list_repo_stars(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    actor_login: str | None = Query(default=None),
    source_surface: str | None = Query(default=None),
    list_bucket: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List repository star events filtered by repo, actor, surface, or active status."""
    stmt = _star_stmt(
        org_id=org_id,
        repo_id=repo_id,
        actor_login=actor_login,
        source_surface=source_surface,
        list_bucket=list_bucket,
        is_active=is_active,
    ).order_by(desc(RepoStar.starred_at))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_repo_star)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_repo_star(
    payload: RepoStarCreate = Body(default_factory=RepoStarCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a repository star record (empty {} generates a unique actor login)."""
    org, repo = resolve_scope_pair(db, payload.org_id, payload.repo_id)
    user_id = verify_gh_fk(db, User, payload.user_id, "User")
    actor = (payload.actor_login or f"stargazer-{secrets.token_hex(4)}").strip()
    existing = db.execute(
        select(RepoStar).where(RepoStar.repo_id == repo.id, RepoStar.actor_login == actor)
    ).scalars().first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Actor '{actor}' already starred repository '{repo.id}'",
        )
    now = datetime.now(timezone.utc)
    row = RepoStar(
        org_id=org.id,
        repo_id=repo.id,
        user_id=user_id,
        actor_login=actor,
        source_surface=payload.source_surface.strip().lower() or "repo_header",
        list_bucket=payload.list_bucket.strip(),
        is_active=payload.is_active,
        starred_at=now,
    )
    db.add(row)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="repo_star.create",
        resource_type="repo_star",
        resource_id=row.id,
        payload={"repo_id": repo.id, "actor_login": actor, "surface": row.source_surface},
    )
    db.commit()
    db.refresh(row)
    return map_repo_star(row)


@router.get("/stats")
def get_repo_star_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize star counts, active ratio, source surfaces, buckets, and velocity."""
    rows = list(db.execute(_star_stmt(org_id=org_id, repo_id=repo_id)).scalars().all())
    active_rows = [r for r in rows if r.is_active]
    by_surface = Counter(r.source_surface for r in active_rows)
    by_bucket = Counter(r.list_bucket or "unbucketed" for r in active_rows)
    by_repo = Counter(r.repo_id for r in active_rows)
    velocity = compute_trending_velocity([r.starred_at for r in active_rows if r.starred_at is not None])
    now = datetime.now(timezone.utc)
    last_24h = 0
    last_7d = 0
    for r in active_rows:
        if r.starred_at is None:
            continue
        ts = r.starred_at if r.starred_at.tzinfo is not None else r.starred_at.replace(tzinfo=timezone.utc)
        age_h = (now - ts).total_seconds() / 3600.0
        if 0 <= age_h <= 24:
            last_24h += 1
        if 0 <= age_h <= 168:
            last_7d += 1
    return {
        "total_records": len(rows),
        "active_stars": len(active_rows),
        "inactive_stars": len(rows) - len(active_rows),
        "active_ratio": round(len(active_rows) / len(rows), 4) if rows else 0.0,
        "stars_last_24h": last_24h,
        "stars_last_7d": last_7d,
        "velocity_7d_half_life": velocity,
        "unique_actors": len({r.actor_login for r in active_rows}),
        "unique_repos": len(by_repo),
        "by_surface": dict(by_surface),
        "by_bucket": dict(by_bucket),
    }


@router.get("/export", response_model=None)
def export_repo_stars(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export star records as OWASP formula-neutralized CSV, JSONL, or JSON."""
    rows = list(db.execute(_star_stmt(org_id=org_id, repo_id=repo_id).order_by(desc(RepoStar.starred_at))).scalars().all())
    return build_gh_export_response(rows, map_repo_star, _STAR_EXPORT_COLS, fmt=fmt, basename="repo_stars_export")


@router.get("/trending")
def get_trending_repositories_by_stars(
    language: str | None = Query(default=None),
    limit: int = Query(default=15, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Rank repositories using time-decayed star velocity, forks, PRs, and AI readiness."""
    snapshots = build_repo_trending_snapshots(db)
    ranked = rank_trending_repositories(snapshots, language=language, limit=limit)
    return {"language": language, "count": len(ranked), "items": ranked}


@router.post("/toggle")
def toggle_repo_star(
    payload: RepoStarCreate = Body(default_factory=RepoStarCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Idempotently star or unstar a repository for an actor login."""
    org, repo = resolve_scope_pair(db, payload.org_id, payload.repo_id)
    actor = (payload.actor_login or "explore-user").strip()
    existing = db.execute(
        select(RepoStar).where(RepoStar.repo_id == repo.id, RepoStar.actor_login == actor)
    ).scalars().first()
    now = datetime.now(timezone.utc)
    if existing is None:
        user_id = verify_gh_fk(db, User, payload.user_id, "User")
        existing = RepoStar(
            org_id=org.id,
            repo_id=repo.id,
            user_id=user_id,
            actor_login=actor,
            source_surface=payload.source_surface.strip().lower() or "explore",
            list_bucket=payload.list_bucket.strip(),
            is_active=True,
            starred_at=now,
        )
        db.add(existing)
        action = "starred"
    else:
        existing.is_active = not bool(existing.is_active)
        if existing.is_active:
            existing.starred_at = now
        if payload.list_bucket:
            existing.list_bucket = payload.list_bucket.strip()
        action = "starred" if existing.is_active else "unstarred"
    db.flush()
    active_count = len(
        db.execute(select(RepoStar.id).where(RepoStar.repo_id == repo.id, RepoStar.is_active.is_(True))).scalars().all()
    )
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action=f"repo_star.{action}",
        resource_type="repo_star",
        resource_id=existing.id,
        payload={"repo_id": repo.id, "actor_login": actor, "active_stars": active_count},
    )
    db.commit()
    db.refresh(existing)
    return {"action": action, "repo_active_stars": active_count, "star": map_repo_star(existing)}


@router.get("/buckets")
def list_star_list_buckets(
    actor_login: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Group starred repositories by user-curated star list bucket names."""
    stmt = select(RepoStar).where(RepoStar.is_active.is_(True))
    if actor_login:
        stmt = stmt.where(RepoStar.actor_login == actor_login.strip())
    buckets: dict[str, int] = Counter()
    for row in db.execute(stmt).scalars().all():
        buckets[row.list_bucket or "favorites"] += 1
    items = [{"bucket": name, "count": cnt} for name, cnt in buckets.most_common()]
    return {"bucket_count": len(items), "buckets": items}


@router.get("/repo/{repo_id}/velocity")
def get_repo_star_velocity(
    repo_id: str,
    days: int = Query(default=14, ge=1, le=90),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute trending velocity breakdown and daily growth series for one repository."""
    repo = resolve_gh_record_404(db, Repository, repo_id, "Repository")
    stars = list(db.execute(select(RepoStar).where(RepoStar.repo_id == repo.id)).scalars().all())
    active_ts = [s.starred_at for s in stars if s.is_active and s.starred_at is not None]
    score_bundle = compute_trending_score(star_timestamps=active_ts)
    return {
        "repo_id": repo.id,
        "slug": repo.slug,
        "days": days,
        **score_bundle,
        "timeline": _build_star_timeline(stars, days=days),
    }


@router.get("/recent")
def list_recent_repo_stars(limit: int = Query(default=25, ge=1, le=100), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Stream the most recent active star events across public repositories."""
    rows = list(db.execute(_star_stmt(is_active=True).order_by(desc(RepoStar.starred_at)).limit(limit)).scalars().all())
    return {"count": len(rows), "items": [map_repo_star(r) for r in rows]}


@router.get("/inactive")
def list_inactive_repo_stars(limit: int = Query(default=50, ge=1, le=100), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Inspect historical unstar events retained for churn analysis."""
    rows = list(db.execute(_star_stmt(is_active=False).limit(limit)).scalars().all())
    return {"count": len(rows), "items": [map_repo_star(r) for r in rows]}


@router.get("/repo-coverage")
def get_star_repo_coverage(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Measure share of repositories receiving at least one active star."""
    total_repos = len(db.execute(select(Repository.id)).scalars().all())
    starred_repos = len(set(db.execute(select(RepoStar.repo_id).where(RepoStar.is_active.is_(True))).scalars().all()))
    pct = round((starred_repos / total_repos) * 100.0, 2) if total_repos else 0.0
    return {"total_repos": total_repos, "starred_repos": starred_repos, "coverage_pct": pct}


@router.get("/{star_id}")
def get_repo_star(star_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Retrieve a single RepoStar record by UUID."""
    row = resolve_gh_record_404(db, RepoStar, star_id, "RepoStar")
    return map_repo_star(row)


@router.patch("/{star_id}")
def update_repo_star(
    star_id: str,
    payload: RepoStarUpdate = Body(default_factory=RepoStarUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update star source surface, list bucket, or active state."""
    row = resolve_gh_record_404(db, RepoStar, star_id, "RepoStar")
    fields = payload.model_fields_set
    if "source_surface" in fields and payload.source_surface is not None:
        row.source_surface = payload.source_surface.strip().lower()
    if "list_bucket" in fields and payload.list_bucket is not None:
        row.list_bucket = payload.list_bucket.strip()
    if "is_active" in fields and payload.is_active is not None:
        row.is_active = payload.is_active
        if row.is_active:
            row.starred_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return map_repo_star(row)


@router.delete("/{star_id}")
def delete_repo_star(star_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a repository star event and record an audit log entry."""
    return delete_gh_row_with_audit(
        db,
        model=RepoStar,
        obj_id=star_id,
        label="RepoStar",
        action="repo_star.delete",
        resource_type="repo_star",
        code_attr="actor_login",
    )


@router.post("/{star_id}/activate")
def activate_repo_star(star_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Re-activate a previously unstarred entry."""
    row = resolve_gh_record_404(db, RepoStar, star_id, "RepoStar")
    row.is_active = True
    row.starred_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return {"activated": True, "star": map_repo_star(row)}


@router.post("/{star_id}/deactivate")
def deactivate_repo_star(star_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Soft-deactivate a star entry while retaining historical telemetry."""
    row = resolve_gh_record_404(db, RepoStar, star_id, "RepoStar")
    row.is_active = False
    db.commit()
    db.refresh(row)
    return {"deactivated": True, "star": map_repo_star(row)}


@router.get("/actor/{actor_login}/repos")
def list_actor_starred_repos(actor_login: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """List repositories actively starred by a given actor login."""
    clean_actor = actor_login.strip()
    stars = list(
        db.execute(
            select(RepoStar).where(RepoStar.actor_login == clean_actor, RepoStar.is_active.is_(True))
        ).scalars().all()
    )
    repo_ids = [s.repo_id for s in stars]
    repos_by_id: dict[str, Repository] = {}
    if repo_ids:
        for repo in db.execute(select(Repository).where(Repository.id.in_(repo_ids))).scalars().all():
            repos_by_id[repo.id] = repo
    enriched = [
        {
            "star_id": s.id,
            "repo_id": s.repo_id,
            "repo_slug": repos_by_id[s.repo_id].slug if s.repo_id in repos_by_id else None,
            "repo_name": repos_by_id[s.repo_id].name if s.repo_id in repos_by_id else None,
            "list_bucket": s.list_bucket,
            "starred_at": s.starred_at.isoformat() if s.starred_at else None,
        }
        for s in stars
    ]
    return {"actor_login": clean_actor, "count": len(enriched), "items": enriched}


@router.get("/top-repos/summary")
def get_top_starred_repos_summary(
    limit: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return leaderboard of repositories ranked strictly by active star count."""
    rows = list(db.execute(select(RepoStar).where(RepoStar.is_active.is_(True))).scalars().all())
    counts = Counter(r.repo_id for r in rows)
    top_pairs = counts.most_common(limit)
    ids = [rid for rid, _ in top_pairs]
    meta: dict[str, dict[str, str]] = {}
    if ids:
        for repo in db.execute(select(Repository).where(Repository.id.in_(ids))).scalars().all():
            meta[repo.id] = {"slug": repo.slug, "name": repo.name, "language": repo.language}
    items = [
        {
            "rank": idx,
            "repo_id": rid,
            "star_count": cnt,
            "slug": meta.get(rid, {}).get("slug", rid),
            "name": meta.get(rid, {}).get("name", rid),
            "language": meta.get(rid, {}).get("language", ""),
        }
        for idx, (rid, cnt) in enumerate(top_pairs, start=1)
    ]
    return {"count": len(items), "items": items}


@router.get("/surfaces/catalog")
def get_star_surface_catalog() -> dict[str, Any]:
    """Return supported UI/API attribution surfaces for repository stars."""
    surfaces = [
        {"id": "repo_header", "description": "Primary Star button in repository banner"},
        {"id": "explore", "description": "Explore & Trending AI Hub card action"},
        {"id": "search_card", "description": "Semantic code search repository quick-star"},
        {"id": "sdk", "description": "Programmatic Python SDK or MCP tool star"},
        {"id": "release_page", "description": "Star trigger from published release notes"},
    ]
    return {"count": len(surfaces), "surfaces": surfaces}


@router.post("/bulk-deactivate")
def bulk_deactivate_stars(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Batch-deactivate active stars for maintenance or anti-spam cleanup."""
    raw_ids = body.get("star_ids") or []
    dry_run = bool(body.get("dry_run", False))
    deactivated: list[str] = []
    missing: list[str] = []
    for sid in dict.fromkeys(str(x).strip() for x in raw_ids if str(x).strip()):
        row = db.execute(select(RepoStar).where(RepoStar.id == sid)).scalars().first()
        if row is None:
            missing.append(sid)
            continue
        if not dry_run and row.is_active:
            row.is_active = False
        deactivated.append(sid)
    if not dry_run and deactivated:
        db.commit()
    return {"dry_run": dry_run, "deactivated_ids": deactivated, "missing_ids": missing}


@router.get("/health/anti-gaming")
def star_anti_gaming_report(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Detect sudden star bursts (>80% inside 1h window) across tracked repositories."""
    stmt = select(RepoStar).where(RepoStar.is_active.is_(True))
    if repo_id:
        stmt = stmt.where(RepoStar.repo_id == repo_id)
    grouped: dict[str, list[datetime]] = {}
    for s in db.execute(stmt).scalars().all():
        if s.starred_at is not None:
            grouped.setdefault(s.repo_id, []).append(s.starred_at)
    flagged: list[dict[str, Any]] = []
    for rid, ts_list in grouped.items():
        if len(ts_list) < 5:
            continue
        bundle = compute_trending_score(star_timestamps=ts_list)
        if bundle["burst_dampened"]:
            flagged.append({"repo_id": rid, "stars": len(ts_list), "velocity": bundle["star_velocity_7d"]})
    return {"evaluated_repos": len(grouped), "flagged_count": len(flagged), "flagged": flagged}


@router.get("/repo/{repo_id}/summary")
def get_repo_star_compact_summary(repo_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return compact star count and top attribution surface for a repository header badge."""
    repo = resolve_gh_record_404(db, Repository, repo_id, "Repository")
    rows = list(db.execute(select(RepoStar).where(RepoStar.repo_id == repo.id, RepoStar.is_active.is_(True))).scalars().all())
    surfaces = Counter(r.source_surface for r in rows)
    top_surface = surfaces.most_common(1)[0][0] if surfaces else None
    return {
        "repo_id": repo.id,
        "slug": repo.slug,
        "active_stars": len(rows),
        "top_surface": top_surface,
        "bucket_count": len({r.list_bucket for r in rows if r.list_bucket}),
    }


@router.get("/growth/weekly")
def get_weekly_star_growth_rollup(
    weeks: int = Query(default=8, ge=1, le=52),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute ISO week-over-week star acquisition velocity across repositories."""
    rows = list(db.execute(_star_stmt(repo_id=repo_id, is_active=True)).scalars().all())
    now = datetime.now(timezone.utc)
    buckets: dict[str, int] = {}
    for w_idx in range(weeks - 1, -1, -1):
        anchor = now - timedelta(weeks=w_idx)
        iso = anchor.isocalendar()
        buckets[f"{iso.year}-W{iso.week:02d}"] = 0
    for star in rows:
        if star.starred_at is None:
            continue
        ts = star.starred_at if star.starred_at.tzinfo is not None else star.starred_at.replace(tzinfo=timezone.utc)
        iso = ts.isocalendar()
        key = f"{iso.year}-W{iso.week:02d}"
        if key in buckets:
            buckets[key] += 1
    series = [{"week": wk, "stars": cnt} for wk, cnt in sorted(buckets.items())]
    return {"weeks": weeks, "total_in_window": sum(buckets.values()), "series": series}

