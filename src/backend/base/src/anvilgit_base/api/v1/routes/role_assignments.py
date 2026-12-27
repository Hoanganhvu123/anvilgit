"""Scoped RBAC role assignments, inheritance matrix, and effective permission evaluation."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.db.models import (
    DOMAIN_STATUS_ENUMS,
    AuditLog,
    Organization,
    RoleAssignment,
    User,
    compute_audit_log_hash,
)
from anvilgit_base.db.session import get_db
from anvilgit_base.security import utc_now

router = APIRouter(prefix="/role-assignments", tags=["role-assignments"])

VALID_SCOPES: tuple[str, ...] = ("org", "repo", "branch", "stack", "trail", "registry")
ROLE_CAPABILITIES: dict[str, tuple[str, ...]] = {
    "viewer": ("repo:read", "trail:read", "ci:read", "packages:read"),
    "developer": ("repo:read", "repo:write", "branch:push", "worktree:create", "trail:create", "trail:read", "ci:trigger", "packages:read"),
    "reviewer": ("repo:read", "trail:read", "trail:comment", "trail:approve", "waiver:review", "ci:read", "packages:read"),
    "maintainer": ("repo:read", "repo:write", "repo:protect", "trail:approve", "waiver:approve", "merge_queue:override", "ci:manage", "packages:publish", "audit:read"),
    "admin": ("org:admin", "user:manage", "role:grant", "repo:admin", "merge_queue:override", "waiver:approve", "mirror:manage", "webhook:manage", "audit:read", "mcp:admin"),
}
ALLOWED_ROLES = frozenset(DOMAIN_STATUS_ENUMS["role_name"])


class RoleGrantPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    org_id: str | None = None
    user_id: str | None = None
    scope_type: str = "org"
    scope_id: str | None = None
    role_name: str = "developer"
    permissions: list[str] = Field(default_factory=list)
    granted_by: str | None = None
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


class RolePatchPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    role_name: str | None = None
    permissions: list[str] | None = None
    expires_at: datetime | None = None


class PermissionCheckRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str = ""
    permission: str = "repo:read"
    scope_type: str = "repo"
    scope_id: str = "*"


class BulkGrantRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    grants: list[RoleGrantPayload] = Field(default_factory=list)
    skip_duplicates: bool = True


class BulkRevokeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    assignment_ids: list[str] = Field(default_factory=list)
    dry_run: bool = False


class SweepExpiredRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    org_id: str | None = None
    apply: bool = False


def _format_assignment(row: RoleAssignment) -> dict[str, Any]:
    now = utc_now()
    exp = row.expires_at
    if exp is not None and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    is_exp = bool(exp is not None and exp <= now)
    base_caps = list(ROLE_CAPABILITIES.get(row.role_name, ()))
    effective_caps = sorted(set(base_caps) | set(row.permissions_json or []))
    return {
        "id": row.id,
        "org_id": row.org_id,
        "user_id": row.user_id,
        "scope_type": row.scope_type,
        "scope_id": row.scope_id,
        "role_name": row.role_name,
        "explicit_permissions": list(row.permissions_json or []),
        "effective_permissions": effective_caps,
        "granted_by": row.granted_by,
        "is_expired": is_exp,
        "expires_at": exp.isoformat() if exp else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _resolve_grant_principals(db: Session, org_id: str | None, user_id: str | None, granted_by: str | None) -> tuple[Organization, User]:
    if granted_by is not None and db.get(User, granted_by) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Grantor user not found: {granted_by}")
    if user_id is not None:
        usr = db.get(User, user_id)
        if usr is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Target user not found: {user_id}")
        org = db.get(Organization, org_id) if org_id is not None else db.get(Organization, usr.org_id)
        if org is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
        return org, usr
    if org_id is not None:
        org = db.get(Organization, org_id)
        if org is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
        usr = db.execute(select(User).where(User.org_id == org.id)).scalars().first()
        if usr is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No users found in org: {org_id}")
        return org, usr
    usr = db.execute(select(User).order_by(User.created_at.asc())).scalars().first()
    if usr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No users available for role assignment")
    org = db.get(Organization, usr.org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization record missing")
    return org, usr


def _audit_rbac_change(db: Session, org_id: str, action: str, grant_id: str, details: dict[str, Any]) -> None:
    head = (
        db.execute(select(AuditLog).where(AuditLog.org_id == org_id).order_by(AuditLog.sequence.desc()))
        .scalars()
        .first()
    )
    seq = (head.sequence + 1) if head else 1
    parent = head.entry_hash if head else "0" * 64
    meta = {"policy_engine": "anvilgit-rbac-v1", **details}
    is_privileged = str(details.get("role") or details.get("role_name") or "") in {"admin", "maintainer"}
    if is_privileged:
        meta["elevated"] = True
    digest = compute_audit_log_hash(parent, seq, "rbac-api", action, "role_assignment", grant_id, meta)
    db.add(
        AuditLog(
            org_id=org_id,
            sequence=seq,
            actor_label="rbac-api",
            action=action,
            resource_type="role_assignment",
            resource_id=grant_id,
            payload_json=meta,
            prev_hash=parent,
            entry_hash=digest,
        )
    )


def _evaluate_access(db: Session, user_id: str, permission: str, scope_type: str, scope_id: str) -> dict[str, Any]:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found: {user_id}")
    if user.is_superuser:
        return {"allowed": True, "reason": "superuser_bypass", "matched_grant_id": None, "user_id": user.id, "permission": permission}
    now = utc_now()
    rows = db.execute(select(RoleAssignment).where(RoleAssignment.user_id == user.id)).scalars().all()
    for row in rows:
        exp = row.expires_at.replace(tzinfo=timezone.utc) if (row.expires_at and row.expires_at.tzinfo is None) else row.expires_at
        if exp is not None and exp <= now:
            continue
        scope_matches = (
            (row.scope_type == "org" and row.scope_id in ("*", user.org_id))
            or (row.scope_type == scope_type and row.scope_id in ("*", scope_id))
        )
        if not scope_matches:
            continue
        caps = set(ROLE_CAPABILITIES.get(row.role_name, ())) | set(row.permissions_json or [])
        if "*" in caps or permission in caps or "org:admin" in caps:
            return {"allowed": True, "reason": f"grant:{row.role_name}@{row.scope_type}:{row.scope_id}", "matched_grant_id": row.id, "user_id": user.id, "permission": permission}
    primary_caps = set(ROLE_CAPABILITIES.get(user.role, ()))
    if permission in primary_caps:
        return {"allowed": True, "reason": f"primary_role:{user.role}", "matched_grant_id": None, "user_id": user.id, "permission": permission}
    return {"allowed": False, "reason": "no_matching_grant", "matched_grant_id": None, "user_id": user.id, "permission": permission}


@router.get("/enums", summary="List valid RBAC role names and scope types")
def get_rbac_enums() -> dict[str, Any]:
    return {"roles": list(DOMAIN_STATUS_ENUMS["role_name"]), "scope_types": list(VALID_SCOPES)}


@router.get("/matrix", summary="Inspect canonical role-to-capability RBAC matrix")
def get_capability_matrix() -> dict[str, Any]:
    return {"matrix": {role: list(caps) for role, caps in ROLE_CAPABILITIES.items()}, "scope_precedence": ["org", "repo", "branch", "stack", "trail", "registry"]}


@router.get("/stats", summary="Aggregate grant distribution by role and scope type")
def get_rbac_stats(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    fltr = [RoleAssignment.org_id == org_id] if org_id else []
    total = int(db.execute(select(func.count()).select_from(RoleAssignment).where(*fltr)).scalar_one() or 0)
    by_role = db.execute(select(RoleAssignment.role_name, func.count()).where(*fltr).group_by(RoleAssignment.role_name)).all()
    by_scope = db.execute(select(RoleAssignment.scope_type, func.count()).where(*fltr).group_by(RoleAssignment.scope_type)).all()
    now = utc_now()
    all_rows = db.execute(select(RoleAssignment).where(*fltr)).scalars().all()
    expired_n = sum(
        1
        for r in all_rows
        if r.expires_at is not None and (r.expires_at.replace(tzinfo=timezone.utc) if r.expires_at.tzinfo is None else r.expires_at) <= now
    )
    return {
        "total_assignments": total,
        "expired_assignments": expired_n,
        "active_assignments": total - expired_n,
        "by_role": {str(k): int(v) for k, v in by_role},
        "by_scope_type": {str(k): int(v) for k, v in by_scope},
    }


@router.get("/excess-privileges", summary="Highlight non-expired admin or wildcard grants for least-privilege review")
def audit_excess_privileges(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(RoleAssignment).where(RoleAssignment.role_name.in_(["admin", "maintainer"]))
    if org_id:
        stmt = stmt.where(RoleAssignment.org_id == org_id)
    flagged = [_format_assignment(r) for r in db.execute(stmt).scalars().all()]
    permanent_admins = [f for f in flagged if f["role_name"] == "admin" and f["expires_at"] is None]
    return {"flagged_count": len(flagged), "permanent_admin_count": len(permanent_admins), "items": flagged}


@router.get("/expiring", summary="List time-bound role assignments expiring soon")
def list_expiring_grants(within_days: int = Query(default=30, ge=1, le=365), db: Session = Depends(get_db)) -> dict[str, Any]:
    horizon = utc_now() + timedelta(days=within_days)
    rows = db.execute(select(RoleAssignment).where(RoleAssignment.expires_at.is_not(None))).scalars().all()
    matches = []
    for row in rows:
        exp = row.expires_at.replace(tzinfo=timezone.utc) if (row.expires_at and row.expires_at.tzinfo is None) else row.expires_at
        if exp is not None and exp <= horizon:
            matches.append(_format_assignment(row))
    return {"within_days": within_days, "count": len(matches), "items": matches}


@router.get("/effective/{user_id}", summary="Compute union of effective permissions for a user")
def get_effective_permissions(user_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found: {user_id}")
    grants = db.execute(select(RoleAssignment).where(RoleAssignment.user_id == user.id)).scalars().all()
    now = utc_now()
    cap_union = set(ROLE_CAPABILITIES.get(user.role, ()))
    active_grants: list[dict[str, Any]] = []
    for g in grants:
        exp = g.expires_at.replace(tzinfo=timezone.utc) if (g.expires_at and g.expires_at.tzinfo is None) else g.expires_at
        if exp is not None and exp <= now:
            continue
        cap_union |= set(ROLE_CAPABILITIES.get(g.role_name, ()))
        cap_union |= set(g.permissions_json or [])
        active_grants.append(_format_assignment(g))
    return {"user_id": user.id, "primary_role": user.role, "is_superuser": user.is_superuser, "effective_permissions": sorted(cap_union), "active_grants": active_grants}


@router.get("/export/csv", summary="Export role assignments as OWASP-neutralized CSV")
def export_rbac_csv(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> Response:
    stmt = select(RoleAssignment).order_by(RoleAssignment.created_at.desc())
    if org_id:
        stmt = stmt.where(RoleAssignment.org_id == org_id)
    rows = [
        {
            "id": r.id,
            "org_id": r.org_id,
            "user_id": r.user_id,
            "scope_type": r.scope_type,
            "scope_id": r.scope_id,
            "role_name": r.role_name,
            "permissions": ",".join(r.permissions_json or []),
            "expires_at": r.expires_at.isoformat() if r.expires_at else "",
        }
        for r in db.execute(stmt).scalars().all()
    ]
    fname = sanitize_export_filename("anvilgit_role_assignments.csv")
    return Response(content=rows_to_csv_bytes(rows), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/export/json", summary="Export role assignments as JSONL")
def export_rbac_jsonl(
    org_id: str | None = Query(default=None),
    role_name: str | None = Query(default=None),
    include_expired: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(RoleAssignment).order_by(RoleAssignment.created_at.desc())
    if org_id:
        stmt = stmt.where(RoleAssignment.org_id == org_id)
    if role_name:
        stmt = stmt.where(RoleAssignment.role_name == role_name.strip().lower())
    formatted = [_format_assignment(r) for r in db.execute(stmt).scalars().all()]
    if not include_expired:
        formatted = [f for f in formatted if not f["is_expired"]]
    data = rows_to_jsonl_bytes(formatted)
    fname = sanitize_export_filename("anvilgit_role_assignments.jsonl", default_ext=".jsonl")
    return Response(
        content=data,
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "X-RBAC-Export-Count": str(len(formatted)),
        },
    )


@router.get("/scope-summary/{scope_type}/{scope_id}", summary="List all principals assigned to a specific scope target")
def get_scope_principals(scope_type: str, scope_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    clean_scope = scope_type.strip().lower()
    if clean_scope not in VALID_SCOPES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid scope_type: {clean_scope}")
    rows = list(
        db.execute(
            select(RoleAssignment).where(
                RoleAssignment.scope_type == clean_scope,
                RoleAssignment.scope_id == scope_id.strip(),
            )
        )
        .scalars()
        .all()
    )
    grouped: dict[str, list[str]] = {}
    for row in rows:
        grouped.setdefault(row.role_name, []).append(row.user_id)
    return {
        "scope_type": clean_scope,
        "scope_id": scope_id.strip(),
        "assignment_count": len(rows),
        "users_by_role": grouped,
        "items": [_format_assignment(r) for r in rows],
    }


@router.get("/conflict-report", summary="Detect overlapping or redundant role grants for the same user and scope")
def detect_role_conflicts(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(RoleAssignment)
    if org_id:
        stmt = stmt.where(RoleAssignment.org_id == org_id)
    rows = list(db.execute(stmt).scalars().all())
    by_user_scope: dict[tuple[str, str, str], list[RoleAssignment]] = {}
    for row in rows:
        key = (row.user_id, row.scope_type, row.scope_id)
        by_user_scope.setdefault(key, []).append(row)
    overlaps: list[dict[str, Any]] = []
    for (uid, s_type, s_id), group in by_user_scope.items():
        if len(group) > 1:
            overlaps.append(
                {
                    "user_id": uid,
                    "scope_type": s_type,
                    "scope_id": s_id,
                    "roles": sorted(g.role_name for g in group),
                    "assignment_ids": [g.id for g in group],
                }
            )
    return {"checked_assignments": len(rows), "overlap_count": len(overlaps), "overlaps": overlaps}


@router.get("", summary="List scoped role assignments with pagination")
def list_role_assignments(
    org_id: str | None = Query(default=None),
    user_id: str | None = Query(default=None),
    role_name: str | None = Query(default=None),
    scope_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(RoleAssignment).order_by(RoleAssignment.created_at.desc())
    if org_id:
        stmt = stmt.where(RoleAssignment.org_id == org_id)
    if user_id:
        stmt = stmt.where(RoleAssignment.user_id == user_id)
    if role_name:
        stmt = stmt.where(RoleAssignment.role_name == role_name.strip().lower())
    if scope_type:
        stmt = stmt.where(RoleAssignment.scope_type == scope_type.strip().lower())
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(_format_assignment)


@router.post("", status_code=status.HTTP_201_CREATED, summary="Grant a scoped RBAC role assignment")
def create_role_assignment(payload: RoleGrantPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    org, user = _resolve_grant_principals(db, payload.org_id, payload.user_id, payload.granted_by)
    role = payload.role_name.strip().lower()
    if role not in ALLOWED_ROLES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid role_name: {role}")
    scope_t = payload.scope_type.strip().lower()
    if scope_t not in VALID_SCOPES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid scope_type: {scope_t}")
    scope_id = (payload.scope_id or f"scope-{uuid.uuid4().hex[:8]}").strip()
    dup = (
        db.execute(
            select(RoleAssignment).where(
                RoleAssignment.user_id == user.id,
                RoleAssignment.scope_type == scope_t,
                RoleAssignment.scope_id == scope_id,
                RoleAssignment.role_name == role,
            )
        )
        .scalars()
        .first()
    )
    if dup is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Identical role assignment already exists")
    exp = utc_now() + timedelta(days=payload.expires_in_days) if payload.expires_in_days else None
    perms = sorted({p.strip() for p in payload.permissions if p.strip()}) or list(ROLE_CAPABILITIES[role])
    grant = RoleAssignment(
        org_id=org.id,
        user_id=user.id,
        scope_type=scope_t,
        scope_id=scope_id,
        role_name=role,
        permissions_json=perms,
        granted_by=payload.granted_by,
        expires_at=exp,
    )
    db.add(grant)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Duplicate role assignment constraint") from exc
    _audit_rbac_change(db, org.id, "role.granted", grant.id, {"user_id": user.id, "role": role, "scope": f"{scope_t}:{scope_id}"})
    db.commit()
    db.refresh(grant)
    return _format_assignment(grant)


@router.post("/check", summary="Dry-run RBAC permission evaluation for a user and scope")
def check_user_permission(payload: PermissionCheckRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    if not payload.user_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="user_id is required")
    return _evaluate_access(db, payload.user_id, payload.permission.strip(), payload.scope_type.strip().lower(), payload.scope_id.strip())


@router.post("/bulk-grant", status_code=status.HTTP_201_CREATED, summary="Batch create multiple RBAC role assignments")
def bulk_grant_roles(payload: BulkGrantRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    created: list[dict[str, Any]] = []
    skipped: list[str] = []
    for item in payload.grants[:100]:
        org, usr = _resolve_grant_principals(db, item.org_id, item.user_id, item.granted_by)
        role = item.role_name.strip().lower() if item.role_name.strip().lower() in ALLOWED_ROLES else "developer"
        scope_t = item.scope_type.strip().lower() if item.scope_type.strip().lower() in VALID_SCOPES else "org"
        scope_id = (item.scope_id or f"bulk-{uuid.uuid4().hex[:8]}").strip()
        exists = db.execute(
            select(RoleAssignment.id).where(
                RoleAssignment.user_id == usr.id,
                RoleAssignment.scope_type == scope_t,
                RoleAssignment.scope_id == scope_id,
                RoleAssignment.role_name == role,
            )
        ).scalars().first()
        if exists is not None:
            if payload.skip_duplicates:
                skipped.append(f"{usr.id}:{scope_t}:{scope_id}:{role}")
                continue
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Duplicate grant for {usr.id}")
        row = RoleAssignment(
            org_id=org.id,
            user_id=usr.id,
            scope_type=scope_t,
            scope_id=scope_id,
            role_name=role,
            permissions_json=list(item.permissions or ROLE_CAPABILITIES[role]),
            granted_by=item.granted_by,
        )
        db.add(row)
        db.flush()
        created.append(_format_assignment(row))
    db.commit()
    return {"created_count": len(created), "skipped_count": len(skipped), "created": created, "skipped": skipped}


@router.post("/bulk-revoke", summary="Bulk revoke role assignments with dry-run support")
def bulk_revoke_roles(payload: BulkRevokeRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    removed: list[str] = []
    missing: list[str] = []
    for aid in payload.assignment_ids:
        row = db.get(RoleAssignment, aid)
        if row is None:
            missing.append(aid)
            continue
        if not payload.dry_run:
            _audit_rbac_change(db, row.org_id, "role.bulk_revoked", row.id, {"user_id": row.user_id, "role": row.role_name})
            db.delete(row)
        removed.append(aid)
    if not payload.dry_run:
        db.commit()
    return {"dry_run": payload.dry_run, "removed_ids": removed, "missing_ids": missing}


@router.post("/sweep-expired", summary="Preview or delete expired role assignments")
def sweep_expired_grants(payload: SweepExpiredRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    now = utc_now()
    stmt = select(RoleAssignment).where(RoleAssignment.expires_at.is_not(None))
    if payload.org_id:
        stmt = stmt.where(RoleAssignment.org_id == payload.org_id)
    expired_rows = []
    for row in db.execute(stmt).scalars().all():
        exp = row.expires_at.replace(tzinfo=timezone.utc) if (row.expires_at and row.expires_at.tzinfo is None) else row.expires_at
        if exp is not None and exp <= now:
            expired_rows.append(row)
    ids = [r.id for r in expired_rows]
    if payload.apply:
        for row in expired_rows:
            db.delete(row)
        db.commit()
    return {"applied": payload.apply, "expired_count": len(ids), "expired_ids": ids}


@router.get("/{assignment_id}", summary="Retrieve single role assignment")
def get_role_assignment(assignment_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(RoleAssignment, assignment_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"RoleAssignment not found: {assignment_id}")
    return _format_assignment(row)


@router.patch("/{assignment_id}", summary="Modify permissions, role name, or expiry on a role assignment")
def patch_role_assignment(assignment_id: str, payload: RolePatchPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(RoleAssignment, assignment_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"RoleAssignment not found: {assignment_id}")
    if payload.role_name is not None:
        clean = payload.role_name.strip().lower()
        if clean not in ALLOWED_ROLES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid role_name: {clean}")
        row.role_name = clean
    if payload.permissions is not None:
        row.permissions_json = sorted({p.strip() for p in payload.permissions if p.strip()})
    if payload.expires_at is not None:
        row.expires_at = payload.expires_at
    _audit_rbac_change(db, row.org_id, "role.updated", row.id, {"role_name": row.role_name})
    db.commit()
    db.refresh(row)
    return _format_assignment(row)


@router.delete("/{assignment_id}", summary="Revoke a single role assignment")
def delete_role_assignment(assignment_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(RoleAssignment, assignment_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"RoleAssignment not found: {assignment_id}")
    org_id = row.org_id
    role_name = row.role_name
    db.delete(row)
    _audit_rbac_change(db, org_id, "role.revoked", assignment_id, {"role_name": role_name})
    db.commit()
    return {"deleted": True, "id": assignment_id, "role_name": role_name}
