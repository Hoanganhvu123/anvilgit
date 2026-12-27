"""API v1 router for AGENTS.md / SKILL.md / MODEL_CARD.md repository cards, grading rubrics, and consistency audits."""

from __future__ import annotations

from collections import Counter
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.agent_card_leaderboard_engine import (
    RUBRIC_MAX_POINTS,
    audit_card_consistency,
    parse_and_grade_agent_card,
    upsert_agent_repo_card,
)
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.github_ai_mappers import (
    build_gh_export_response,
    delete_gh_row_with_audit,
    make_gh_code,
    map_agent_card,
    resolve_gh_record_404,
    resolve_scope_pair,
    verify_gh_fk,
)
from anvilgit_base.api.v1.schemas.github_ai import AgentCardCreate, AgentCardUpdate
from anvilgit_base.db.models import AgentRepoCard, Repository, User
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/agent-cards", tags=["agent-cards"])

_CARD_EXPORT_COLS: tuple[str, ...] = (
    "id",
    "repo_id",
    "card_code",
    "source_file",
    "model_or_agent_name",
    "primary_task",
    "license_spdx",
    "ai_readiness_score",
    "readiness_grade",
    "has_agents_md",
    "has_skill_md",
    "has_model_card",
    "is_verified",
)

_GRADE_ORDER: dict[str, int] = {"A+": 6, "A": 5, "B": 4, "C": 3, "D": 2, "F": 1}


def _card_filter_stmt(
    *,
    org_id: str | None = None,
    repo_id: str | None = None,
    grade: str | None = None,
    primary_task: str | None = None,
    is_verified: bool | None = None,
    min_score: float = 0.0,
) -> Any:
    stmt = select(AgentRepoCard)
    if org_id:
        stmt = stmt.where(AgentRepoCard.org_id == org_id)
    if repo_id:
        stmt = stmt.where(AgentRepoCard.repo_id == repo_id)
    if grade:
        stmt = stmt.where(AgentRepoCard.readiness_grade == grade.strip().upper())
    if primary_task:
        stmt = stmt.where(AgentRepoCard.primary_task == primary_task.strip().lower())
    if is_verified is not None:
        stmt = stmt.where(AgentRepoCard.is_verified.is_(is_verified))
    if min_score > 0:
        stmt = stmt.where(AgentRepoCard.ai_readiness_score >= min_score)
    return stmt


def _pick_target_repo_without_card(db: Session, org_id: str | None, repo_id: str | None) -> tuple[Any, Any]:
    if repo_id:
        return resolve_scope_pair(db, org_id, repo_id)
    existing_ids = set(db.execute(select(AgentRepoCard.repo_id)).scalars().all())
    candidate = db.execute(select(Repository).order_by(Repository.created_at.asc())).scalars().all()
    free = next((r for r in candidate if r.id not in existing_ids), None)
    if free is not None:
        return resolve_scope_pair(db, org_id or free.org_id, free.id)
    return resolve_scope_pair(db, org_id, None)


@router.get("")
def list_agent_cards(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    grade: str | None = Query(default=None),
    primary_task: str | None = Query(default=None),
    is_verified: bool | None = Query(default=None),
    min_score: float = Query(default=0.0, ge=0.0, le=100.0),
    include_markdown: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List graded repository AI cards ordered by AI-readiness score descending."""
    stmt = _card_filter_stmt(
        org_id=org_id,
        repo_id=repo_id,
        grade=grade,
        primary_task=primary_task,
        is_verified=is_verified,
        min_score=min_score,
    ).order_by(desc(AgentRepoCard.ai_readiness_score))
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "items": [map_agent_card(r, include_markdown=include_markdown) for r in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def upsert_agent_card_endpoint(
    payload: AgentCardCreate = Body(default_factory=AgentCardCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Parse, grade, and upsert an AgentRepoCard for a repository (minimal {} accepted)."""
    org, repo = _pick_target_repo_without_card(db, payload.org_id, payload.repo_id)
    updated_by = verify_gh_fk(db, User, payload.updated_by_id, "User")
    code = (payload.card_code or make_gh_code("CRD")).strip().upper()
    row = upsert_agent_repo_card(
        db,
        org_id=org.id,
        repo_id=repo.id,
        card_code=code,
        agents_md=payload.agents_md,
        skill_md=payload.skill_md,
        model_card_md=payload.model_card_md,
        updated_by_id=updated_by,
    )
    if payload.is_verified is not None:
        row.is_verified = payload.is_verified
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="agent_card.upsert",
        resource_type="agent_card",
        resource_id=row.id,
        payload={"card_code": row.card_code, "score": row.ai_readiness_score, "grade": row.readiness_grade},
    )
    db.commit()
    db.refresh(row)
    return map_agent_card(row)


@router.get("/stats")
def get_agent_card_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize AI-readiness grade distribution, average rubric scores, and doc coverage."""
    rows = list(db.execute(_card_filter_stmt(org_id=org_id, repo_id=repo_id)).scalars().all())
    by_grade = Counter(r.readiness_grade for r in rows)
    by_task = Counter(r.primary_task for r in rows)
    by_license = Counter(r.license_spdx for r in rows)
    avg_score = round(sum(float(r.ai_readiness_score or 0.0) for r in rows) / len(rows), 2) if rows else 0.0
    agents_cnt = sum(1 for r in rows if r.has_agents_md)
    skill_cnt = sum(1 for r in rows if r.has_skill_md)
    model_cnt = sum(1 for r in rows if r.has_model_card)
    verified_cnt = sum(1 for r in rows if r.is_verified)
    missing_freq: Counter[str] = Counter()
    for row in rows:
        for sec in row.missing_sections_json or []:
            missing_freq[str(sec)] += 1
    return {
        "total_cards": len(rows),
        "verified_cards": verified_cnt,
        "avg_readiness_score": avg_score,
        "agents_md_coverage_pct": round((agents_cnt / len(rows)) * 100.0, 2) if rows else 0.0,
        "skill_md_coverage_pct": round((skill_cnt / len(rows)) * 100.0, 2) if rows else 0.0,
        "model_card_coverage_pct": round((model_cnt / len(rows)) * 100.0, 2) if rows else 0.0,
        "by_grade": dict(by_grade),
        "by_task": dict(by_task),
        "by_license": dict(by_license),
        "top_missing_sections": dict(missing_freq.most_common(6)),
    }


@router.get("/export", response_model=None)
def export_agent_cards(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export graded agent card metadata as OWASP formula-neutralized CSV, JSONL, or JSON."""
    rows = list(db.execute(_card_filter_stmt(org_id=org_id, repo_id=repo_id).order_by(desc(AgentRepoCard.ai_readiness_score))).scalars().all())
    return build_gh_export_response(
        rows,
        lambda r: map_agent_card(r, include_markdown=False),
        _CARD_EXPORT_COLS,
        fmt=fmt,
        basename="agent_cards_export",
    )


@router.post("/grade")
def grade_agent_card_preview(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Statelessly parse and grade AGENTS.md / SKILL.md / MODEL_CARD.md content."""
    agents_md = str(body.get("agents_md") or "")
    skill_md = str(body.get("skill_md") or "")
    model_card_md = str(body.get("model_card_md") or "")
    bundle = parse_and_grade_agent_card(
        agents_md=agents_md,
        skill_md=skill_md,
        model_card_md=model_card_md,
    )
    return {**bundle, "rubric_max_points": dict(RUBRIC_MAX_POINTS)}


@router.post("/audit-consistency")
def audit_agent_card_consistency_endpoint(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Audit card markdown bundle for token bloat, missing SPDX license, and impossible eval claims."""
    bundle = parse_and_grade_agent_card(
        agents_md=str(body.get("agents_md") or ""),
        skill_md=str(body.get("skill_md") or ""),
        model_card_md=str(body.get("model_card_md") or ""),
    )
    max_tokens = max(256, min(32000, int(body.get("max_recommended_tokens", 8000))))
    audit = audit_card_consistency(bundle, max_recommended_tokens=max_tokens)
    return {"grade": bundle["readiness_grade"], "score": bundle["ai_readiness_score"], "audit": audit}


@router.get("/grades")
def list_grade_rubric_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Expose grading rubric ceilings alongside live repository grade distribution."""
    rows = list(db.execute(select(AgentRepoCard)).scalars().all())
    counts = Counter(r.readiness_grade for r in rows)
    ordered = [
        {"grade": g, "count": counts.get(g, 0)}
        for g in ("A+", "A", "B", "C", "D", "F")
    ]
    return {"rubric_max_points": dict(RUBRIC_MAX_POINTS), "grades": ordered}


@router.get("/top")
def list_top_ai_ready_repos(
    min_grade: str = Query(default="C"),
    limit: int = Query(default=15, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return top-scoring repositories meeting a minimum AI-readiness grade."""
    threshold = _GRADE_ORDER.get(min_grade.strip().upper(), 3)
    rows = list(db.execute(select(AgentRepoCard).order_by(desc(AgentRepoCard.ai_readiness_score))).scalars().all())
    filtered = [r for r in rows if _GRADE_ORDER.get(r.readiness_grade, 0) >= threshold][:limit]
    repo_ids = [r.repo_id for r in filtered]
    slug_map: dict[str, str] = {}
    if repo_ids:
        for repo in db.execute(select(Repository).where(Repository.id.in_(repo_ids))).scalars().all():
            slug_map[repo.id] = repo.slug
    items = [
        {**map_agent_card(r, include_markdown=False), "repo_slug": slug_map.get(r.repo_id)}
        for r in filtered
    ]
    return {"min_grade": min_grade.upper(), "count": len(items), "items": items}


@router.get("/repo/{repo_id}")
def get_agent_card_by_repo(repo_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Retrieve the graded AgentRepoCard attached to a specific repository."""
    resolve_gh_record_404(db, Repository, repo_id, "Repository")
    card = db.execute(select(AgentRepoCard).where(AgentRepoCard.repo_id == repo_id)).scalars().first()
    if card is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No AgentRepoCard for repository '{repo_id}'")
    return map_agent_card(card)


@router.get("/missing-coverage")
def list_repos_missing_agent_cards(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List hosted repositories that have not yet published an AGENTS.md / SKILL.md card."""
    repos = list(db.execute(select(Repository).order_by(Repository.slug.asc())).scalars().all())
    covered_ids = set(db.execute(select(AgentRepoCard.repo_id)).scalars().all())
    missing = [
        {"repo_id": r.id, "slug": r.slug, "name": r.name, "language": r.language}
        for r in repos
        if r.id not in covered_ids
    ]
    return {"total_repos": len(repos), "covered_count": len(covered_ids), "missing_count": len(missing), "missing": missing}


@router.get("/verified")
def list_verified_agent_cards(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List verified repository AI cards eligible for featured Explore badges."""
    rows = list(db.execute(_card_filter_stmt(is_verified=True).order_by(desc(AgentRepoCard.ai_readiness_score))).scalars().all())
    return {"count": len(rows), "items": [map_agent_card(r, include_markdown=False) for r in rows]}


@router.get("/needs-improvement")
def list_cards_needing_improvement(threshold: float = Query(default=70.0, ge=0.0, le=100.0), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Flag agent cards scoring below an AI-readiness threshold."""
    rows = list(db.execute(select(AgentRepoCard).where(AgentRepoCard.ai_readiness_score < threshold)).scalars().all())
    return {"threshold": threshold, "count": len(rows), "items": [map_agent_card(r, include_markdown=False) for r in rows]}


@router.get("/by-source-file")
def group_cards_by_source_file(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Count agent cards grouped by primary source filename (AGENTS.md/SKILL.md/COMBINED)."""
    counts = Counter(db.execute(select(AgentRepoCard.source_file)).scalars().all())
    return {"counts": dict(counts)}


@router.get("/{card_id}")
def get_agent_card(card_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a single AgentRepoCard record by UUID."""
    row = resolve_gh_record_404(db, AgentRepoCard, card_id, "AgentRepoCard")
    return map_agent_card(row)


@router.patch("/{card_id}")
def update_agent_card(
    card_id: str,
    payload: AgentCardUpdate = Body(default_factory=AgentCardUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update an AgentRepoCard and re-grade when any markdown document changes."""
    row = resolve_gh_record_404(db, AgentRepoCard, card_id, "AgentRepoCard")
    fields = payload.model_fields_set
    if any(k in fields for k in ("agents_md", "skill_md", "model_card_md")):
        updated = upsert_agent_repo_card(
            db,
            org_id=row.org_id,
            repo_id=row.repo_id,
            card_code=row.card_code,
            agents_md=payload.agents_md if payload.agents_md is not None else row.raw_markdown,
            skill_md=payload.skill_md or "",
            model_card_md=payload.model_card_md or "",
        )
        row = updated
    if "license_spdx" in fields and payload.license_spdx is not None:
        row.license_spdx = payload.license_spdx.strip()
    if "primary_task" in fields and payload.primary_task is not None:
        row.primary_task = payload.primary_task.strip()
    if "is_verified" in fields and payload.is_verified is not None:
        row.is_verified = payload.is_verified
    db.commit()
    db.refresh(row)
    return map_agent_card(row)


@router.delete("/{card_id}")
def delete_agent_card(card_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete an AgentRepoCard row and write an append-only audit entry."""
    return delete_gh_row_with_audit(
        db,
        model=AgentRepoCard,
        obj_id=card_id,
        label="AgentRepoCard",
        action="agent_card.delete",
        resource_type="agent_card",
        code_attr="card_code",
    )


@router.post("/{card_id}/regrade")
def regrade_agent_card(card_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Re-run deterministic rubric scoring against a stored AgentRepoCard's markdown."""
    row = resolve_gh_record_404(db, AgentRepoCard, card_id, "AgentRepoCard")
    bundle = parse_and_grade_agent_card(
        agents_md=row.raw_markdown if row.has_agents_md or not (row.has_skill_md or row.has_model_card) else "",
        skill_md=row.raw_markdown if row.source_file == "SKILL.md" else "",
        model_card_md=row.raw_markdown if row.source_file == "MODEL_CARD.md" else "",
    )
    row.ai_readiness_score = bundle["ai_readiness_score"]
    row.readiness_grade = bundle["readiness_grade"]
    row.rubric_breakdown_json = bundle["rubric_breakdown"]
    row.missing_sections_json = bundle["missing_sections"]
    db.commit()
    db.refresh(row)
    return {"regraded": True, "recommendations": bundle["recommendations"], "card": map_agent_card(row, include_markdown=False)}


@router.post("/{card_id}/verify")
def verify_agent_card(
    card_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Mark an AgentRepoCard verified or unverified for featured Explore placement."""
    row = resolve_gh_record_404(db, AgentRepoCard, card_id, "AgentRepoCard")
    row.is_verified = bool(body.get("verified", True))
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="agent_card.verify",
        resource_type="agent_card",
        resource_id=row.id,
        payload={"card_code": row.card_code, "is_verified": row.is_verified},
    )
    db.commit()
    db.refresh(row)
    return {"card_id": row.id, "is_verified": row.is_verified, "readiness_grade": row.readiness_grade}


@router.get("/{card_id}/rubric")
def get_agent_card_rubric_detail(card_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return itemized rubric points, percentages, and missing sections for one card."""
    row = resolve_gh_record_404(db, AgentRepoCard, card_id, "AgentRepoCard")
    breakdown = dict(row.rubric_breakdown_json or {})
    sections = []
    for key, max_pts in RUBRIC_MAX_POINTS.items():
        earned = float(breakdown.get(key, 0.0))
        sections.append(
            {
                "section": key,
                "earned": round(earned, 2),
                "max_points": max_pts,
                "pct": round((earned / max_pts) * 100.0, 1) if max_pts > 0 else 0.0,
            }
        )
    return {
        "card_code": row.card_code,
        "ai_readiness_score": row.ai_readiness_score,
        "readiness_grade": row.readiness_grade,
        "sections": sections,
        "missing_sections": list(row.missing_sections_json or []),
    }


@router.get("/{card_id}/badge")
def get_agent_card_badge_svg(card_id: str, db: Session = Depends(get_db)) -> Response:
    """Emit a crisp inline SVG AI-Readiness badge suitable for repository READMEs."""
    row = resolve_gh_record_404(db, AgentRepoCard, card_id, "AgentRepoCard")
    color = "#10b981" if row.ai_readiness_score >= 85 else ("#f59e0b" if row.ai_readiness_score >= 65 else "#ef4444")
    label = f"{row.readiness_grade} ({row.ai_readiness_score:.0f}/100)"
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="176" height="22">'
        '<rect width="78" height="22" rx="4" fill="#1e293b"/>'
        f'<rect x="76" width="100" height="22" rx="4" fill="{color}"/>'
        '<text x="39" y="15" font-family="sans-serif" font-size="11" fill="#ffffff" text-anchor="middle">AI-Ready</text>'
        f'<text x="126" y="15" font-family="sans-serif" font-size="11" font-weight="bold" fill="#ffffff" text-anchor="middle">{label}</text>'
        '</svg>'
    )
    return Response(content=svg.encode("utf-8"), media_type="image/svg+xml")


@router.get("/facets/tools-frameworks")
def get_agent_card_facets(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Aggregate declared tools, frameworks, and capabilities across all agent cards."""
    rows = list(db.execute(select(AgentRepoCard)).scalars().all())
    tools: Counter[str] = Counter()
    frameworks: Counter[str] = Counter()
    for row in rows:
        for t in row.tools_json or []:
            tools[str(t).lower()] += 1
        for fw in row.frameworks_json or []:
            frameworks[str(fw).lower()] += 1
    return {
        "total_cards": len(rows),
        "tools": dict(tools.most_common(20)),
        "frameworks": dict(frameworks.most_common(20)),
    }


@router.post("/batch-audit")
def batch_audit_all_agent_cards(
    max_recommended_tokens: int = Query(default=8000, ge=256, le=32000),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run consistency, license, command, and safety audits across all stored AgentRepoCards."""
    rows = list(db.execute(select(AgentRepoCard)).scalars().all())
    reports: list[dict[str, Any]] = []
    healthy_count = 0
    for row in rows:
        bundle = {
            "raw_markdown": row.raw_markdown,
            "ai_readiness_score": row.ai_readiness_score,
            "parsed": {
                "license_spdx": row.license_spdx,
                "commands": ["pytest"] if row.ai_readiness_score >= 50 else [],
                "safety_notes": list(row.safety_notes_json or []),
                "eval_claims": list(row.eval_claims_json or []),
            },
        }
        audit = audit_card_consistency(bundle, max_recommended_tokens=max_recommended_tokens)
        if audit["healthy"]:
            healthy_count += 1
        reports.append(
            {
                "card_code": row.card_code,
                "repo_id": row.repo_id,
                "grade": row.readiness_grade,
                "healthy": audit["healthy"],
                "issue_count": audit["issue_count"],
                "estimated_tokens": audit["estimated_tokens"],
            }
        )
    return {
        "total_cards": len(rows),
        "healthy_count": healthy_count,
        "unhealthy_count": len(rows) - healthy_count,
        "reports": reports,
    }


@router.post("/batch-regrade")
def batch_regrade_all_agent_cards(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Re-score every persisted AgentRepoCard against the latest deterministic rubric."""
    rows = list(db.execute(select(AgentRepoCard)).scalars().all())
    changed: list[dict[str, Any]] = []
    for row in rows:
        prev_grade = row.readiness_grade
        prev_score = float(row.ai_readiness_score or 0.0)
        bundle = parse_and_grade_agent_card(
            agents_md=row.raw_markdown if row.has_agents_md or row.source_file == "AGENTS.md" else "",
            skill_md=row.raw_markdown if row.source_file == "SKILL.md" else "",
            model_card_md=row.raw_markdown if row.source_file == "MODEL_CARD.md" else "",
        )
        row.ai_readiness_score = bundle["ai_readiness_score"]
        row.readiness_grade = bundle["readiness_grade"]
        row.rubric_breakdown_json = bundle["rubric_breakdown"]
        row.missing_sections_json = bundle["missing_sections"]
        if prev_grade != row.readiness_grade or abs(prev_score - row.ai_readiness_score) > 0.01:
            changed.append(
                {
                    "card_code": row.card_code,
                    "from_grade": prev_grade,
                    "to_grade": row.readiness_grade,
                    "from_score": prev_score,
                    "to_score": row.ai_readiness_score,
                }
            )
    if rows:
        db.commit()
    return {"regraded_count": len(rows), "changed_count": len(changed), "changes": changed}


@router.get("/licenses/distribution")
def get_agent_card_license_distribution(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Report SPDX license distribution and permissive vs unknown license coverage."""
    rows = list(db.execute(select(AgentRepoCard)).scalars().all())
    counts = Counter((r.license_spdx or "UNSPECIFIED").strip() for r in rows)
    permissive = {"Apache-2.0", "MIT", "BSD-3-Clause", "BSD-2-Clause", "ISC", "MPL-2.0"}
    perm_cnt = sum(cnt for lic, cnt in counts.items() if lic in permissive)
    return {
        "total_cards": len(rows),
        "permissive_count": perm_cnt,
        "permissive_pct": round((perm_cnt / len(rows)) * 100.0, 2) if rows else 0.0,
        "by_license": dict(counts.most_common()),
    }

