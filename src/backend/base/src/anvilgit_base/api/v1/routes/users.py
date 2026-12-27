"""User account management, agent-account directory, role promotion, and secret-free projection."""

from __future__ import annotations

import secrets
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
    DOMAIN_STATUS_ENUMS,
    ApiKey,
    AuditLog,
    Organization,
    RoleAssignment,
    User,
    compute_audit_log_hash,
)
from anvilgit_base.db.session import get_db
from anvilgit_base.security import hash_password

router = APIRouter(prefix="/users", tags=["users"])

VALID_ROLES = frozenset(DOMAIN_STATUS_ENUMS["role_name"])
ROLE_RANK: dict[str, int] = {"viewer": 1, "developer": 2, "reviewer": 3, "maintainer": 4, "admin": 5}


class UserCreateInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    org_id: str | None = None
    username: str | None = None
    email: str | None = None
    full_name: str | None = None
    password: str | None = None
    role: str = "developer"
    is_agent_account: bool = False
    is_active: bool = True

    @model_validator(mode="after")
    def verify_user_fields(self) -> UserCreateInput:
        if "email" in self.model_fields_set and self.email is not None:
            norm = self.email.strip().lower()
            if "@" not in norm or "." not in norm.split("@")[-1]:
                raise ValueError("Invalid email syntax")
            self.email = norm
        if "role" in self.model_fields_set:
            r = self.role.strip().lower()
            if r not in VALID_ROLES:
                raise ValueError(f"Unsupported role '{r}'")
            self.role = r
        return self


class UserPatchInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    full_name: str | None = None
    username: str | None = None
    email: str | None = None
    role: str | None = None
    is_agent_account: bool | None = None
    is_active: bool | None = None


class UserRoleChangeInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    target_role: str = "reviewer"
    justification: str = "role_review"


class UserStatusToggleInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_active: bool = True
    reason: str = "account_lifecycle"


class UserBulkStatusInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_ids: list[str] = Field(default_factory=list)
    is_active: bool = False
    dry_run: bool = False


class UserBulkCreateInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    entries: list[UserCreateInput] = Field(default_factory=list)


class UserPasswordResetInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    new_password: str | None = None
    revoke_api_keys: bool = True


def _project_user(u: User) -> dict[str, Any]:
    """Serialize User strictly omitting password_hash."""
    return {
        "id": u.id,
        "org_id": u.org_id,
        "username": u.username,
        "email": u.email,
        "full_name": u.full_name,
        "role": u.role,
        "role_rank": ROLE_RANK.get(u.role, 0),
        "is_agent_account": u.is_agent_account,
        "is_active": u.is_active,
        "is_superuser": u.is_superuser,
        "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
        "created_at": u.created_at.isoformat() if u.created_at else None,
        "updated_at": u.updated_at.isoformat() if u.updated_at else None,
    }


def _find_user_org(db: Session, org_id: str | None) -> Organization:
    if org_id is not None:
        org = db.get(Organization, org_id)
        if org is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
        if not org.is_active:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Organization '{org.slug}' is suspended")
        return org
    active_first = (
        db.execute(select(Organization).where(Organization.is_active.is_(True)).order_by(Organization.created_at.asc()))
        .scalars()
        .first()
    )
    if active_first is None:
        active_first = db.execute(select(Organization).order_by(Organization.created_at.asc())).scalars().first()
    if active_first is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No organization found; create one first")
    return active_first


def _write_user_audit(db: Session, org_id: str, action: str, user_id: str, detail_map: dict[str, Any]) -> None:
    tip = (
        db.execute(select(AuditLog).where(AuditLog.org_id == org_id).order_by(AuditLog.sequence.desc()))
        .scalars()
        .first()
    )
    role_val = str(detail_map.get("role") or detail_map.get("to") or "")
    sanitized = {k: v for k, v in detail_map.items() if "password" not in k.lower()}
    if role_val:
        sanitized["role_rank"] = ROLE_RANK.get(role_val, 0)
    seq_no = (tip.sequence + 1) if tip else 1
    prev_h = tip.entry_hash if tip else "0" * 64
    h = compute_audit_log_hash(prev_h, seq_no, "users-api", action, "user", user_id, sanitized)
    db.add(
        AuditLog(
            org_id=org_id,
            sequence=seq_no,
            actor_label="users-api",
            action=action,
            resource_type="user",
            resource_id=user_id,
            payload_json=sanitized,
            prev_hash=prev_h,
            entry_hash=h,
        )
    )


def _ensure_unique_identity(db: Session, *, email: str, username: str, exclude_id: str | None = None) -> None:
    email_q = select(User).where(func.lower(User.email) == email.lower())
    user_q = select(User).where(func.lower(User.username) == username.lower())
    if exclude_id:
        email_q = email_q.where(User.id != exclude_id)
        user_q = user_q.where(User.id != exclude_id)
    if db.execute(email_q).scalars().first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Email already exists: {email}")
    if db.execute(user_q).scalars().first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Username already exists: {username}")


@router.get("/enums", summary="List valid user roles and hierarchy rankings")
def list_user_enums() -> dict[str, Any]:
    return {"roles": list(DOMAIN_STATUS_ENUMS["role_name"]), "role_rank": ROLE_RANK, "secret_fields_suppressed": ["password_hash"]}


@router.get("/stats", summary="Aggregate user directory counts by role and account type")
def get_user_stats(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    filters = [User.org_id == org_id] if org_id else []
    total = int(db.execute(select(func.count()).select_from(User).where(*filters)).scalar_one() or 0)
    humans = int(
        db.execute(select(func.count()).select_from(User).where(*filters, User.is_agent_account.is_(False))).scalar_one()
        or 0
    )
    active = int(db.execute(select(func.count()).select_from(User).where(*filters, User.is_active.is_(True))).scalar_one() or 0)
    by_role = db.execute(select(User.role, func.count()).where(*filters).group_by(User.role)).all()
    never_logged = int(
        db.execute(select(func.count()).select_from(User).where(*filters, User.last_login_at.is_(None))).scalar_one() or 0
    )
    return {
        "total_users": total,
        "human_accounts": humans,
        "agent_accounts": total - humans,
        "active_users": active,
        "disabled_users": total - active,
        "never_logged_in": never_logged,
        "by_role": {str(k): int(v) for k, v in by_role},
    }


@router.get("/agents", summary="List dedicated AI agent service accounts")
def list_agent_accounts(
    org_id: str | None = Query(default=None),
    active_only: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(User).where(User.is_agent_account.is_(True)).order_by(User.username.asc())
    if org_id:
        stmt = stmt.where(User.org_id == org_id)
    if active_only:
        stmt = stmt.where(User.is_active.is_(True))
    rows = db.execute(stmt).scalars().all()
    return {"count": len(rows), "items": [_project_user(u) for u in rows]}


@router.get("/directory", summary="Compact mention/autocomplete directory without secrets")
def get_user_directory(
    org_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(User).where(User.is_active.is_(True)).order_by(User.full_name.asc())
    if org_id:
        stmt = stmt.where(User.org_id == org_id)
    rows = db.execute(stmt.limit(limit)).scalars().all()
    directory = [
        {"id": u.id, "handle": f"@{u.username}", "full_name": u.full_name, "role": u.role, "is_agent": u.is_agent_account}
        for u in rows
    ]
    return {"count": len(directory), "directory": directory}


@router.get("/by-email/{email}", summary="Look up a user by exact email address")
def fetch_user_by_email(email: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    norm = email.strip().lower()
    user = db.execute(select(User).where(func.lower(User.email) == norm)).scalars().first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found for email: {norm}")
    return _project_user(user)


@router.get("/by-username/{username}", summary="Look up a user by username handle")
def fetch_user_by_username(username: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    norm = username.strip().lower()
    user = db.execute(select(User).where(func.lower(User.username) == norm)).scalars().first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found for username: {norm}")
    return _project_user(user)


@router.get("/export/csv", summary="Export user directory as OWASP-safe CSV (no password hashes)")
def export_users_csv(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> Response:
    stmt = select(User).order_by(User.created_at.asc())
    if org_id:
        stmt = stmt.where(User.org_id == org_id)
    records = [
        {
            "id": u.id,
            "org_id": u.org_id,
            "username": u.username,
            "email": u.email,
            "full_name": u.full_name,
            "role": u.role,
            "is_agent_account": u.is_agent_account,
            "is_active": u.is_active,
            "created_at": u.created_at.isoformat() if u.created_at else "",
        }
        for u in db.execute(stmt).scalars().all()
    ]
    fname = sanitize_export_filename("anvilgit_users.csv")
    return Response(content=rows_to_csv_bytes(records), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/export/json", summary="Export user directory as JSONL (no password hashes)")
def export_users_jsonl(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> Response:
    stmt = select(User).order_by(User.created_at.asc())
    if org_id:
        stmt = stmt.where(User.org_id == org_id)
    payload = rows_to_jsonl_bytes([_project_user(u) for u in db.execute(stmt).scalars().all()])
    fname = sanitize_export_filename("anvilgit_users.jsonl", default_ext=".jsonl")
    return Response(content=payload, media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("", summary="List users with search, role, and agent-account filters")
def list_users(
    org_id: str | None = Query(default=None),
    role: str | None = Query(default=None),
    is_agent_account: bool | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(User).order_by(User.created_at.desc())
    if org_id:
        stmt = stmt.where(User.org_id == org_id)
    if role:
        stmt = stmt.where(User.role == role.strip().lower())
    if is_agent_account is not None:
        stmt = stmt.where(User.is_agent_account.is_(is_agent_account))
    if is_active is not None:
        stmt = stmt.where(User.is_active.is_(is_active))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where((User.username.ilike(like)) | (User.email.ilike(like)) | (User.full_name.ilike(like)))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(_project_user)


@router.post("", status_code=status.HTTP_201_CREATED, summary="Create a user account with uniqueness enforcement")
def create_user(payload: UserCreateInput, db: Session = Depends(get_db)) -> dict[str, Any]:
    org = _find_user_org(db, payload.org_id)
    tag = uuid.uuid4().hex[:8]
    email = (payload.email or f"user-{tag}@anvilgit.local").strip().lower()
    username = (payload.username or f"user_{tag}").strip().lower()
    _ensure_unique_identity(db, email=email, username=username)
    role = payload.role.strip().lower() if payload.role in VALID_ROLES else "developer"
    pw_raw = payload.password or f"Ag!{secrets.token_urlsafe(12)}"
    user = User(
        org_id=org.id,
        username=username,
        email=email,
        full_name=(payload.full_name or f"Engineer {tag}").strip(),
        password_hash=hash_password(pw_raw),
        role=role,
        is_agent_account=payload.is_agent_account,
        is_active=payload.is_active,
        is_superuser=False,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Duplicate user identity") from exc
    _write_user_audit(db, org.id, "user.created", user.id, {"email": email, "role": role, "agent": user.is_agent_account})
    db.commit()
    db.refresh(user)
    return _project_user(user)


@router.post("/validate", summary="Validate candidate user payload for email/username conflicts")
def validate_user_candidate(payload: UserCreateInput, db: Session = Depends(get_db)) -> dict[str, Any]:
    issues: list[str] = []
    if payload.org_id and db.get(Organization, payload.org_id) is None:
        issues.append(f"Unknown org_id: {payload.org_id}")
    if payload.email:
        hit = db.execute(select(User.id).where(func.lower(User.email) == payload.email.lower())).scalars().first()
        if hit is not None:
            issues.append(f"Duplicate email: {payload.email}")
    if payload.username:
        hit_u = db.execute(select(User.id).where(func.lower(User.username) == payload.username.lower())).scalars().first()
        if hit_u is not None:
            issues.append(f"Duplicate username: {payload.username}")
    if payload.role not in VALID_ROLES:
        issues.append(f"Invalid role: {payload.role}")
    return {"valid": not issues, "issues": issues}


@router.post("/bulk-create", status_code=status.HTTP_201_CREATED, summary="Batch provision multiple user accounts")
def bulk_create_users(payload: UserBulkCreateInput, db: Session = Depends(get_db)) -> dict[str, Any]:
    provisioned: list[dict[str, Any]] = []
    conflicts: list[dict[str, str]] = []
    for entry in payload.entries[:100]:
        org = _find_user_org(db, entry.org_id)
        tag = uuid.uuid4().hex[:8]
        email = (entry.email or f"bulk-{tag}@anvilgit.local").strip().lower()
        uname = (entry.username or f"bulk_{tag}").strip().lower()
        exists = db.execute(
            select(User.id).where((func.lower(User.email) == email) | (func.lower(User.username) == uname))
        ).scalars().first()
        if exists is not None:
            conflicts.append({"email": email, "username": uname, "reason": "duplicate"})
            continue
        row = User(
            org_id=org.id,
            username=uname,
            email=email,
            full_name=(entry.full_name or uname).strip(),
            password_hash=hash_password(entry.password or secrets.token_urlsafe(14)),
            role=entry.role if entry.role in VALID_ROLES else "developer",
            is_agent_account=entry.is_agent_account,
            is_active=entry.is_active,
        )
        db.add(row)
        db.flush()
        provisioned.append(_project_user(row))
    db.commit()
    return {"created_count": len(provisioned), "conflict_count": len(conflicts), "created": provisioned, "conflicts": conflicts}


@router.post("/bulk-status", summary="Bulk enable or disable users with optional dry-run")
def bulk_toggle_user_status(payload: UserBulkStatusInput, db: Session = Depends(get_db)) -> dict[str, Any]:
    affected: list[str] = []
    missing: list[str] = []
    for uid in payload.user_ids:
        target = db.get(User, uid)
        if target is None:
            missing.append(uid)
            continue
        if not payload.dry_run:
            target.is_active = payload.is_active
            _write_user_audit(db, target.org_id, "user.bulk_status", target.id, {"is_active": payload.is_active})
        affected.append(uid)
    if not payload.dry_run:
        db.commit()
    return {"dry_run": payload.dry_run, "target_active": payload.is_active, "affected_ids": affected, "missing_ids": missing}


@router.get("/{user_id}", summary="Retrieve single user profile without password hash")
def get_user(user_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found: {user_id}")
    return _project_user(user)


@router.get("/{user_id}/activity", summary="Inspect user's API keys, role grants, and recent audit activity")
def get_user_activity(user_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found: {user_id}")
    key_count = int(
        db.execute(select(func.count()).select_from(ApiKey).where(ApiKey.user_id == user.id, ApiKey.is_active.is_(True))).scalar_one()
        or 0
    )
    grants = db.execute(select(RoleAssignment).where(RoleAssignment.user_id == user.id)).scalars().all()
    events = db.execute(
        select(AuditLog).where(AuditLog.actor_id == user.id).order_by(AuditLog.created_at.desc()).limit(15)
    ).scalars().all()
    return {
        "user": _project_user(user),
        "active_api_keys": key_count,
        "role_assignments": [
            {"scope_type": g.scope_type, "scope_id": g.scope_id, "role_name": g.role_name} for g in grants
        ],
        "recent_actions": [
            {"action": e.action, "resource_type": e.resource_type, "resource_id": e.resource_id, "created_at": e.created_at.isoformat() if e.created_at else None}
            for e in events
        ],
    }


@router.patch("/{user_id}", summary="Update user profile attributes enforcing unique email and username")
def patch_user(user_id: str, payload: UserPatchInput, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found: {user_id}")
    new_email = payload.email.strip().lower() if payload.email is not None else user.email
    new_uname = payload.username.strip().lower() if payload.username is not None else user.username
    if new_email != user.email or new_uname != user.username:
        _ensure_unique_identity(db, email=new_email, username=new_uname, exclude_id=user.id)
    user.email = new_email
    user.username = new_uname
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip() or user.full_name
    if payload.role is not None:
        clean_role = payload.role.strip().lower()
        if clean_role not in VALID_ROLES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid role: {clean_role}")
        user.role = clean_role
    if payload.is_agent_account is not None:
        user.is_agent_account = payload.is_agent_account
    if payload.is_active is not None:
        user.is_active = payload.is_active
    _write_user_audit(db, user.org_id, "user.updated", user.id, {"email": user.email, "role": user.role, "active": user.is_active})
    db.commit()
    db.refresh(user)
    return _project_user(user)


@router.post("/{user_id}/status", summary="Toggle account active status")
def toggle_user_status(user_id: str, payload: UserStatusToggleInput, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found: {user_id}")
    was_active = user.is_active
    user.is_active = payload.is_active
    _write_user_audit(db, user.org_id, "user.status_changed", user.id, {"from": was_active, "to": payload.is_active, "reason": payload.reason})
    db.commit()
    return {"user_id": user.id, "previous_active": was_active, "is_active": user.is_active, "reason": payload.reason}


@router.post("/{user_id}/promote-role", summary="Promote or adjust a user's primary role with justification")
def promote_user_role(user_id: str, payload: UserRoleChangeInput, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found: {user_id}")
    target = payload.target_role.strip().lower()
    if target not in VALID_ROLES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unsupported role: {target}")
    prev_role = user.role
    user.role = target
    direction = "upgrade" if ROLE_RANK[target] > ROLE_RANK.get(prev_role, 0) else ("unchanged" if target == prev_role else "downgrade")
    _write_user_audit(db, user.org_id, "user.role_changed", user.id, {"from": prev_role, "to": target, "direction": direction, "justification": payload.justification})
    db.commit()
    return {"user_id": user.id, "previous_role": prev_role, "new_role": target, "direction": direction}


@router.post("/{user_id}/reset-password", summary="Reset user password hash and optionally revoke active API keys")
def reset_user_password(user_id: str, payload: UserPasswordResetInput, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found: {user_id}")
    temp_pw = payload.new_password or f"AgReset!{secrets.token_urlsafe(10)}"
    user.password_hash = hash_password(temp_pw)
    revoked_count = 0
    if payload.revoke_api_keys:
        keys = db.execute(select(ApiKey).where(ApiKey.user_id == user.id, ApiKey.is_active.is_(True))).scalars().all()
        for key in keys:
            key.is_active = False
            revoked_count += 1
    _write_user_audit(db, user.org_id, "user.password_reset", user.id, {"revoked_api_keys": revoked_count})
    db.commit()
    return {"reset": True, "user_id": user.id, "revoked_api_keys": revoked_count}


@router.post("/{user_id}/clone", status_code=status.HTTP_201_CREATED, summary="Clone user template into a new distinct account")
def clone_user_profile(user_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    src = db.get(User, user_id)
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found: {user_id}")
    tok = uuid.uuid4().hex[:6]
    clone = User(
        org_id=src.org_id,
        username=f"{src.username[:48]}_{tok}",
        email=f"clone-{tok}-{src.email}",
        full_name=f"{src.full_name} (Clone)",
        password_hash=hash_password(secrets.token_urlsafe(14)),
        role=src.role if src.role != "admin" else "developer",
        is_agent_account=src.is_agent_account,
        is_active=True,
        is_superuser=False,
    )
    db.add(clone)
    db.flush()
    _write_user_audit(db, src.org_id, "user.cloned", clone.id, {"source_user_id": src.id})
    db.commit()
    db.refresh(clone)
    return _project_user(clone)


@router.delete("/{user_id}", summary="Delete a user account")
def delete_user(user_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found: {user_id}")
    org_id = user.org_id
    uname = user.username
    db.delete(user)
    _write_user_audit(db, org_id, "user.deleted", user_id, {"username": uname})
    db.commit()
    return {"deleted": True, "id": user_id, "username": uname}
