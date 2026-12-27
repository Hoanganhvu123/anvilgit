"""Organization workspace management, plan quota governance, and utilization telemetry."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.db.models import (
    AgentSession,
    AgentTrail,
    AuditLog,
    CiRunner,
    DiffStack,
    Organization,
    PackageRecord,
    Repository,
    User,
    WebhookEndpoint,
    compute_audit_log_hash,
)
from anvilgit_base.db.session import get_db
from anvilgit_base.security import validate_slug

router = APIRouter(prefix="/organizations", tags=["organizations"])

PLAN_QUOTAS: dict[str, dict[str, int]] = {
    "starter": {"max_repos": 10, "max_users": 15, "max_runners": 2, "max_stack_depth": 3, "storage_gb": 25},
    "growth": {"max_repos": 50, "max_users": 75, "max_runners": 8, "max_stack_depth": 5, "storage_gb": 200},
    "enterprise": {"max_repos": 500, "max_users": 1000, "max_runners": 64, "max_stack_depth": 5, "storage_gb": 2500},
    "sovereign": {"max_repos": 5000, "max_users": 10000, "max_runners": 256, "max_stack_depth": 5, "storage_gb": 25000},
}


class OrgCreatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    slug: str | None = None
    name: str | None = None
    description: str = ""
    plan_tier: str = "enterprise"
    max_stack_depth: int = Field(default=5, ge=1, le=5)
    default_branch: str = "main"
    is_active: bool = True

    @model_validator(mode="after")
    def verify_org_create(self) -> OrgCreatePayload:
        if "plan_tier" in self.model_fields_set:
            tier = self.plan_tier.strip().lower()
            if tier not in PLAN_QUOTAS:
                raise ValueError(f"Unsupported plan_tier '{tier}'")
            self.plan_tier = tier
        if "default_branch" in self.model_fields_set and not self.default_branch.strip():
            raise ValueError("default_branch must not be blank")
        return self


class OrgPatchPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    description: str | None = None
    plan_tier: str | None = None
    max_stack_depth: int | None = Field(default=None, ge=1, le=5)
    default_branch: str | None = None
    is_active: bool | None = None


class OrgQuotaSimPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    target_plan_tier: str = "growth"
    projected_repos: int = Field(default=0, ge=0)
    projected_users: int = Field(default=0, ge=0)
    projected_runners: int = Field(default=0, ge=0)


class OrgBulkPlanPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    org_ids: list[str] = Field(default_factory=list)
    plan_tier: str = "enterprise"
    dry_run: bool = False


class OrgBulkCreatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    items: list[OrgCreatePayload] = Field(default_factory=list)


class OrgClonePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    slug: str | None = None
    name: str | None = None


class OrgStatusPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_active: bool = True
    reason: str = "administrative_update"


def _serialize_org(org: Organization) -> dict[str, Any]:
    quotas = PLAN_QUOTAS.get(org.plan_tier, PLAN_QUOTAS["starter"])
    return {
        "id": org.id,
        "slug": org.slug,
        "name": org.name,
        "description": org.description,
        "plan_tier": org.plan_tier,
        "max_stack_depth": org.max_stack_depth,
        "default_branch": org.default_branch,
        "is_active": org.is_active,
        "quotas": quotas,
        "created_at": org.created_at.isoformat() if org.created_at else None,
        "updated_at": org.updated_at.isoformat() if org.updated_at else None,
    }


def _append_org_audit(db: Session, org_id: str, action: str, meta: dict[str, Any]) -> None:
    tail = (
        db.execute(select(AuditLog).where(AuditLog.org_id == org_id).order_by(AuditLog.sequence.desc()))
        .scalars()
        .first()
    )
    enriched = {"domain": "organization", "org_ref": org_id, "quota_tiers": len(PLAN_QUOTAS), **meta}
    next_seq = (tail.sequence + 1) if tail else 1
    parent_hash = tail.entry_hash if tail else "0" * 64
    new_hash = compute_audit_log_hash(parent_hash, next_seq, "org-api", action, "organization", org_id, enriched)
    db.add(
        AuditLog(
            org_id=org_id,
            sequence=next_seq,
            actor_label="org-api",
            action=action,
            resource_type="organization",
            resource_id=org_id,
            payload_json=enriched,
            prev_hash=parent_hash,
            entry_hash=new_hash,
        )
    )
    db.flush()


def _compute_org_utilization(db: Session, org: Organization) -> dict[str, Any]:
    repo_ids = list(db.execute(select(Repository.id).where(Repository.org_id == org.id)).scalars().all())
    users_n = int(db.execute(select(func.count()).select_from(User).where(User.org_id == org.id)).scalar_one() or 0)
    runners_n = int(
        db.execute(select(func.count()).select_from(CiRunner).where(CiRunner.org_id == org.id)).scalar_one() or 0
    )
    pkgs_n = int(
        db.execute(select(func.count()).select_from(PackageRecord).where(PackageRecord.org_id == org.id)).scalar_one()
        or 0
    )
    hooks_n = int(
        db.execute(
            select(func.count()).select_from(WebhookEndpoint).where(WebhookEndpoint.org_id == org.id)
        ).scalar_one()
        or 0
    )
    sessions_n = int(
        db.execute(select(func.count()).select_from(AgentSession).where(AgentSession.org_id == org.id)).scalar_one()
        or 0
    )
    trails_n = 0
    stacks_n = 0
    storage_kb = 0
    if repo_ids:
        trails_n = int(
            db.execute(select(func.count()).select_from(AgentTrail).where(AgentTrail.repo_id.in_(repo_ids))).scalar_one()
            or 0
        )
        stacks_n = int(
            db.execute(select(func.count()).select_from(DiffStack).where(DiffStack.repo_id.in_(repo_ids))).scalar_one()
            or 0
        )
        storage_kb = int(
            db.execute(select(func.coalesce(func.sum(Repository.size_kb), 0)).where(Repository.org_id == org.id)).scalar_one()
            or 0
        )
    quota = PLAN_QUOTAS.get(org.plan_tier, PLAN_QUOTAS["starter"])
    repo_pct = round((len(repo_ids) / max(1, quota["max_repos"])) * 100, 2)
    user_pct = round((users_n / max(1, quota["max_users"])) * 100, 2)
    runner_pct = round((runners_n / max(1, quota["max_runners"])) * 100, 2)
    return {
        "org_id": org.id,
        "slug": org.slug,
        "plan_tier": org.plan_tier,
        "usage": {
            "repositories": len(repo_ids),
            "users": users_n,
            "ci_runners": runners_n,
            "packages": pkgs_n,
            "webhooks": hooks_n,
            "agent_sessions": sessions_n,
            "agent_trails": trails_n,
            "diff_stacks": stacks_n,
            "storage_kb": storage_kb,
        },
        "quota": quota,
        "utilization_pct": {"repositories": repo_pct, "users": user_pct, "ci_runners": runner_pct},
        "pressure_level": "critical" if max(repo_pct, user_pct, runner_pct) >= 90 else ("warn" if max(repo_pct, user_pct, runner_pct) >= 70 else "healthy"),
    }


@router.get("/enums", summary="List supported organization plan tiers and limits")
def list_org_enums() -> dict[str, Any]:
    return {"plan_tiers": sorted(PLAN_QUOTAS.keys()), "quotas": PLAN_QUOTAS, "max_stack_depth_limit": 5}


@router.get("/stats", summary="Aggregate statistics across all organizations")
def get_org_stats(db: Session = Depends(get_db)) -> dict[str, Any]:
    total = int(db.execute(select(func.count()).select_from(Organization)).scalar_one() or 0)
    active = int(
        db.execute(select(func.count()).select_from(Organization).where(Organization.is_active.is_(True))).scalar_one()
        or 0
    )
    tier_rows = db.execute(select(Organization.plan_tier, func.count()).group_by(Organization.plan_tier)).all()
    repo_total = int(db.execute(select(func.count()).select_from(Repository)).scalar_one() or 0)
    user_total = int(db.execute(select(func.count()).select_from(User)).scalar_one() or 0)
    return {
        "total_organizations": total,
        "active_organizations": active,
        "suspended_organizations": total - active,
        "total_repositories": repo_total,
        "total_users": user_total,
        "by_plan_tier": {str(k): int(v) for k, v in tier_rows},
    }


@router.get("/summary", summary="Compact summary snapshot for organization dashboard")
def get_org_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    orgs = db.execute(select(Organization).order_by(Organization.created_at.desc()).limit(20)).scalars().all()
    rows = [_compute_org_utilization(db, o) for o in orgs]
    pressured = sum(1 for r in rows if r["pressure_level"] != "healthy")
    return {"sampled_count": len(rows), "pressured_count": pressured, "items": rows}


@router.get("/check-slug/{slug}", summary="Verify whether an organization slug is valid and available")
def check_slug_availability(slug: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    safe = validate_slug(slug.strip().lower(), label="organization slug")
    existing = db.execute(select(Organization.id).where(Organization.slug == safe)).scalars().first()
    return {"slug": safe, "valid": True, "available": existing is None}


@router.get("/by-slug/{slug}", summary="Fetch organization by URL slug")
def get_org_by_slug(slug: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    safe = validate_slug(slug.strip().lower(), label="organization slug")
    org = db.execute(select(Organization).where(Organization.slug == safe)).scalars().first()
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization slug not found: {safe}")
    return _serialize_org(org)


@router.get("/export/csv", summary="Export organizations catalog as OWASP-neutralized CSV")
def export_orgs_csv(
    plan_tier: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(Organization).order_by(Organization.created_at.asc())
    if plan_tier:
        stmt = stmt.where(Organization.plan_tier == plan_tier.lower())
    if is_active is not None:
        stmt = stmt.where(Organization.is_active.is_(is_active))
    rows = [_serialize_org(o) for o in db.execute(stmt).scalars().all()]
    flat = [
        {
            "id": r["id"],
            "slug": r["slug"],
            "name": r["name"],
            "description": r["description"],
            "plan_tier": r["plan_tier"],
            "max_stack_depth": r["max_stack_depth"],
            "default_branch": r["default_branch"],
            "is_active": r["is_active"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]
    data = rows_to_csv_bytes(flat)
    fname = sanitize_export_filename("anvilgit_organizations.csv")
    return Response(content=data, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/export/json", summary="Export organizations catalog as JSONL stream")
def export_orgs_jsonl(db: Session = Depends(get_db)) -> Response:
    rows = [_serialize_org(o) for o in db.execute(select(Organization).order_by(Organization.created_at.asc())).scalars().all()]
    data = rows_to_jsonl_bytes(rows)
    fname = sanitize_export_filename("anvilgit_organizations.jsonl", default_ext=".jsonl")
    return Response(content=data, media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("", summary="List organizations with filtering and pagination")
def list_organizations(
    q: str | None = Query(default=None),
    plan_tier: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Organization).order_by(Organization.created_at.desc())
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where((Organization.slug.ilike(pattern)) | (Organization.name.ilike(pattern)))
    if plan_tier:
        stmt = stmt.where(Organization.plan_tier == plan_tier.strip().lower())
    if is_active is not None:
        stmt = stmt.where(Organization.is_active.is_(is_active))
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return page.to_dict(_serialize_org)


@router.post("", status_code=status.HTTP_201_CREATED, summary="Create a new organization workspace")
def create_organization(payload: OrgCreatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    suffix = uuid.uuid4().hex[:8]
    raw_slug = (payload.slug or f"workspace-{suffix}").strip().lower()
    safe_slug = validate_slug(raw_slug, label="organization slug")
    existing = db.execute(select(Organization).where(Organization.slug == safe_slug)).scalars().first()
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Organization slug already exists: {safe_slug}")
    tier = payload.plan_tier.strip().lower()
    if tier not in PLAN_QUOTAS:
        tier = "enterprise"
    quota_cap = PLAN_QUOTAS[tier]["max_stack_depth"]
    effective_depth = min(payload.max_stack_depth, quota_cap)
    org = Organization(
        slug=safe_slug,
        name=(payload.name or f"Workspace {suffix}").strip(),
        description=payload.description,
        plan_tier=tier,
        max_stack_depth=effective_depth,
        default_branch=payload.default_branch.strip() or "main",
        is_active=payload.is_active,
    )
    db.add(org)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Organization uniqueness conflict") from exc
    _append_org_audit(db, org.id, "organization.created", {"slug": org.slug, "plan_tier": org.plan_tier})
    db.commit()
    db.refresh(org)
    return _serialize_org(org)


@router.post("/bulk-create", status_code=status.HTTP_201_CREATED, summary="Batch create organizations with conflict skipping")
def bulk_create_organizations(payload: OrgBulkCreatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    created: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for idx, item in enumerate(payload.items[:100]):
        slug = (item.slug or f"batch-org-{uuid.uuid4().hex[:8]}").strip().lower()
        safe = validate_slug(slug, label="organization slug")
        if db.execute(select(Organization.id).where(Organization.slug == safe)).scalars().first() is not None:
            skipped.append({"index": str(idx), "slug": safe, "reason": "duplicate_slug"})
            continue
        org = Organization(
            slug=safe,
            name=(item.name or safe.replace("-", " ").title()).strip(),
            description=item.description,
            plan_tier=item.plan_tier if item.plan_tier in PLAN_QUOTAS else "enterprise",
            max_stack_depth=min(item.max_stack_depth, PLAN_QUOTAS.get(item.plan_tier, PLAN_QUOTAS["enterprise"])["max_stack_depth"]),
            default_branch=item.default_branch or "main",
            is_active=item.is_active,
        )
        db.add(org)
        db.flush()
        created.append(_serialize_org(org))
    db.commit()
    return {"created_count": len(created), "skipped_count": len(skipped), "created": created, "skipped": skipped}


@router.post("/bulk-plan", summary="Bulk update or dry-run plan tier changes across organizations")
def bulk_update_org_plan(payload: OrgBulkPlanPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    tier = payload.plan_tier.strip().lower()
    if tier not in PLAN_QUOTAS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid plan_tier: {tier}")
    updated: list[str] = []
    missing: list[str] = []
    clamped_depth = PLAN_QUOTAS[tier]["max_stack_depth"]
    for oid in payload.org_ids:
        org = db.get(Organization, oid)
        if org is None:
            missing.append(oid)
            continue
        if not payload.dry_run:
            org.plan_tier = tier
            org.max_stack_depth = min(org.max_stack_depth, clamped_depth)
            _append_org_audit(db, org.id, "organization.plan_changed", {"new_plan_tier": tier, "depth_cap": clamped_depth})
        updated.append(oid)
    if not payload.dry_run:
        db.commit()
    return {"dry_run": payload.dry_run, "target_tier": tier, "matched_ids": updated, "missing_ids": missing}


@router.post("/validate", summary="Validate candidate organization payload without persisting")
def validate_org_payload(payload: OrgCreatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    issues: list[str] = []
    tier = payload.plan_tier.strip().lower()
    if tier not in PLAN_QUOTAS:
        issues.append(f"Unknown plan_tier: {tier}")
    if payload.slug:
        cleaned = payload.slug.strip().lower()
        try:
            validate_slug(cleaned, label="organization slug")
        except HTTPException as exc:
            issues.append(str(exc.detail))
        if db.execute(select(Organization.id).where(Organization.slug == cleaned)).scalars().first() is not None:
            issues.append(f"Slug '{cleaned}' is already taken")
    cap = PLAN_QUOTAS.get(tier, PLAN_QUOTAS["starter"])["max_stack_depth"]
    if payload.max_stack_depth > cap:
        issues.append(f"max_stack_depth {payload.max_stack_depth} exceeds {tier} tier cap {cap}")
    return {"valid": len(issues) == 0, "issues": issues, "recommended_stack_depth": min(payload.max_stack_depth, cap)}


@router.get("/{org_id}", summary="Retrieve single organization details")
def get_organization(org_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
    return _serialize_org(org)


@router.get("/{org_id}/quotas", summary="Inspect resource usage against plan tier quotas")
def get_organization_quotas(org_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
    return _compute_org_utilization(db, org)


@router.post("/{org_id}/simulate-quota", summary="Simulate plan change impact against current and projected usage")
def simulate_org_quota(org_id: str, payload: OrgQuotaSimPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
    tier = payload.target_plan_tier.strip().lower()
    if tier not in PLAN_QUOTAS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown target_plan_tier: {tier}")
    current = _compute_org_utilization(db, org)
    target = PLAN_QUOTAS[tier]
    eff_repos = current["usage"]["repositories"] + payload.projected_repos
    eff_users = current["usage"]["users"] + payload.projected_users
    eff_runners = current["usage"]["ci_runners"] + payload.projected_runners
    blockers: list[str] = []
    if eff_repos > target["max_repos"]:
        blockers.append(f"repositories {eff_repos} > {target['max_repos']}")
    if eff_users > target["max_users"]:
        blockers.append(f"users {eff_users} > {target['max_users']}")
    if eff_runners > target["max_runners"]:
        blockers.append(f"ci_runners {eff_runners} > {target['max_runners']}")
    return {
        "org_id": org.id,
        "from_tier": org.plan_tier,
        "target_tier": tier,
        "compatible": len(blockers) == 0,
        "blockers": blockers,
        "projected_usage": {"repositories": eff_repos, "users": eff_users, "ci_runners": eff_runners},
        "target_quota": target,
    }


@router.patch("/{org_id}", summary="Update organization metadata, plan tier, or stack depth cap")
def update_organization(org_id: str, payload: OrgPatchPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
    changes: dict[str, Any] = {}
    if payload.name is not None:
        org.name = payload.name.strip() or org.name
        changes["name"] = org.name
    if payload.description is not None:
        org.description = payload.description
        changes["description"] = "updated"
    if payload.plan_tier is not None:
        tier = payload.plan_tier.strip().lower()
        if tier not in PLAN_QUOTAS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid plan_tier: {tier}")
        org.plan_tier = tier
        org.max_stack_depth = min(org.max_stack_depth, PLAN_QUOTAS[tier]["max_stack_depth"])
        changes["plan_tier"] = tier
    if payload.max_stack_depth is not None:
        cap = PLAN_QUOTAS.get(org.plan_tier, PLAN_QUOTAS["starter"])["max_stack_depth"]
        if payload.max_stack_depth > cap:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Stack depth exceeds {org.plan_tier} cap ({cap})")
        org.max_stack_depth = payload.max_stack_depth
        changes["max_stack_depth"] = org.max_stack_depth
    if payload.default_branch is not None:
        org.default_branch = payload.default_branch.strip() or "main"
        changes["default_branch"] = org.default_branch
    if payload.is_active is not None:
        org.is_active = payload.is_active
        changes["is_active"] = org.is_active
    _append_org_audit(db, org.id, "organization.updated", changes)
    db.commit()
    db.refresh(org)
    return _serialize_org(org)


@router.post("/{org_id}/status", summary="Suspend or reactivate an organization workspace")
def set_organization_status(org_id: str, payload: OrgStatusPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
    prev_state = org.is_active
    org.is_active = payload.is_active
    _append_org_audit(
        db,
        org.id,
        "organization.status_toggled",
        {"previous_active": prev_state, "new_active": payload.is_active, "reason": payload.reason},
    )
    db.commit()
    db.refresh(org)
    return {"org_id": org.id, "previous_active": prev_state, "is_active": org.is_active, "reason": payload.reason}


@router.post("/{org_id}/clone", status_code=status.HTTP_201_CREATED, summary="Clone organization settings into a new workspace")
def clone_organization(org_id: str, payload: OrgClonePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    src = db.get(Organization, org_id)
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
    suffix = uuid.uuid4().hex[:6]
    new_slug = validate_slug((payload.slug or f"{src.slug[:48]}-copy-{suffix}").lower(), label="organization slug")
    if db.execute(select(Organization.id).where(Organization.slug == new_slug)).scalars().first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Slug already exists: {new_slug}")
    copy_org = Organization(
        slug=new_slug,
        name=(payload.name or f"{src.name} (Copy)").strip(),
        description=src.description,
        plan_tier=src.plan_tier,
        max_stack_depth=src.max_stack_depth,
        default_branch=src.default_branch,
        is_active=True,
    )
    db.add(copy_org)
    db.flush()
    _append_org_audit(db, copy_org.id, "organization.cloned", {"source_org_id": src.id, "source_slug": src.slug})
    db.commit()
    db.refresh(copy_org)
    return _serialize_org(copy_org)


@router.delete("/{org_id}", summary="Delete an organization workspace")
def delete_organization(org_id: str, force: bool = Query(default=False), db: Session = Depends(get_db)) -> dict[str, Any]:
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
    repo_count = int(
        db.execute(select(func.count()).select_from(Repository).where(Repository.org_id == org.id)).scalar_one() or 0
    )
    if repo_count > 0 and not force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Organization still owns {repo_count} repositories; pass force=true to cascade delete",
        )
    slug = org.slug
    db.delete(org)
    db.commit()
    return {"deleted": True, "id": org_id, "slug": slug, "removed_repositories": repo_count}
