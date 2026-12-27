"""Authentication, registration, JWT introspection, JTI revocation, and password policy endpoints."""

from __future__ import annotations

import math
import re
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.config import get_settings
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
from anvilgit_base.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    is_jti_revoked,
    revoke_jti,
    utc_now,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SELF_REG_ALLOWED_ROLES = frozenset({"viewer", "developer", "reviewer"})
PRIVILEGED_ROLES = frozenset({"admin", "maintainer", "owner", "superuser"})


class RegisterPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    email: str | None = None
    username: str | None = None
    full_name: str | None = None
    password: str | None = None
    role: str | None = None
    is_superuser: bool = False
    is_agent_account: bool = False
    org_id: str | None = None
    org_slug: str | None = None

    @model_validator(mode="after")
    def validate_registration_fields(self) -> RegisterPayload:
        if "email" in self.model_fields_set and self.email is not None:
            cleaned = self.email.strip().lower()
            if not EMAIL_REGEX.match(cleaned):
                raise ValueError("Invalid email format")
            self.email = cleaned
        if "username" in self.model_fields_set and self.username is not None:
            if len(self.username.strip()) < 2:
                raise ValueError("Username must be at least 2 characters")
        if "password" in self.model_fields_set and self.password is not None:
            if len(self.password) < 6:
                raise ValueError("Password must be at least 6 characters")
        return self


class LoginPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    email: str | None = None
    username: str | None = None
    identifier: str | None = None
    password: str = ""
    expires_minutes: int | None = Field(default=None, ge=5, le=1440)


class TokenIntrospectPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    token: str | None = None


class LogoutPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    token: str | None = None
    reason: str = "user_signout"


class RefreshPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    revoke_previous: bool = True
    expires_minutes: int | None = Field(default=None, ge=5, le=1440)


class PasswordChangePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    current_password: str = ""
    new_password: str = ""


class PasswordPolicyPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    candidate: str = ""
    username: str = ""
    email: str = ""


class AvailabilityPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    email: str | None = None
    username: str | None = None


class DecodeClaimsPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    token: str = ""


def _safe_auth_profile(user: User, *, active_keys: int = 0, grants: int = 0) -> dict[str, Any]:
    return {
        "id": user.id,
        "org_id": user.org_id,
        "username": user.username,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "is_agent_account": user.is_agent_account,
        "is_active": user.is_active,
        "is_superuser": user.is_superuser,
        "active_api_keys": active_keys,
        "role_assignment_count": grants,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def _record_auth_event(
    db: Session,
    org_id: str,
    actor_id: str | None,
    actor_label: str,
    action: str,
    subject_id: str,
    details: dict[str, Any],
    ip_addr: str = "127.0.0.1",
) -> AuditLog:
    prev = (
        db.execute(select(AuditLog).where(AuditLog.org_id == org_id).order_by(AuditLog.sequence.desc()))
        .scalars()
        .first()
    )
    seq = (prev.sequence + 1) if prev is not None else 1
    prev_digest = prev.entry_hash if prev is not None else ("0" * 64)
    digest = compute_audit_log_hash(prev_digest, seq, actor_label, action, "auth", subject_id, details)
    entry = AuditLog(
        org_id=org_id,
        sequence=seq,
        actor_id=actor_id,
        actor_label=actor_label,
        action=action,
        resource_type="auth",
        resource_id=subject_id,
        payload_json=details,
        prev_hash=prev_digest,
        entry_hash=digest,
        ip_address=ip_addr,
    )
    db.add(entry)
    return entry


def _extract_bearer_token(request: Request) -> str | None:
    raw = request.headers.get("authorization")
    if not raw:
        return None
    segments = raw.strip().split(" ", 1)
    if len(segments) == 2 and segments[0].lower() == "bearer" and segments[1].strip():
        return segments[1].strip()
    return None


def _resolve_target_org(db: Session, org_id: str | None, org_slug: str | None) -> Organization:
    if org_id is not None:
        org = db.get(Organization, org_id)
        if org is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
        return org
    if org_slug is not None:
        org = db.execute(select(Organization).where(Organization.slug == org_slug.strip().lower())).scalars().first()
        if org is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization slug not found: {org_slug}")
        return org
    fallback = db.execute(select(Organization).order_by(Organization.created_at.asc())).scalars().first()
    if fallback is None:
        fallback = Organization(
            slug=f"org-{uuid.uuid4().hex[:8]}",
            name="Default Workspace",
            description="Auto-initialized organization for self-registration",
            plan_tier="starter",
            max_stack_depth=5,
            default_branch="main",
        )
        db.add(fallback)
        db.flush()
    return fallback


def _score_password_strength(candidate: str, username: str = "", email: str = "") -> dict[str, Any]:
    length = len(candidate)
    pool = 0
    has_lower = any(ch.islower() for ch in candidate)
    has_upper = any(ch.isupper() for ch in candidate)
    has_digit = any(ch.isdigit() for ch in candidate)
    has_symbol = any(not ch.isalnum() for ch in candidate)
    if has_lower:
        pool += 26
    if has_upper:
        pool += 26
    if has_digit:
        pool += 10
    if has_symbol:
        pool += 32
    entropy = round(length * math.log2(pool), 2) if pool > 0 and length > 0 else 0.0
    warnings: list[str] = []
    if length < 10:
        warnings.append("Minimum recommended length is 10 characters")
    if not (has_lower and has_upper):
        warnings.append("Mix uppercase and lowercase characters")
    if not has_digit:
        warnings.append("Include at least one numeric digit")
    if not has_symbol:
        warnings.append("Include at least one punctuation or symbol character")
    lowered = candidate.lower()
    if username and len(username) >= 3 and username.lower() in lowered:
        warnings.append("Password must not contain username")
    email_local = email.split("@", 1)[0].lower() if "@" in email else ""
    if email_local and len(email_local) >= 3 and email_local in lowered:
        warnings.append("Password must not contain email prefix")
    if lowered in {"password", "password123", "admin123", "12345678", "qwerty123"}:
        warnings.append("Common breached password detected")
        entropy = min(entropy, 12.0)
    grade = "strong" if entropy >= 60 and not warnings else ("acceptable" if entropy >= 42 and length >= 8 else "weak")
    return {
        "length": length,
        "entropy_bits": entropy,
        "classes": {"lower": has_lower, "upper": has_upper, "digit": has_digit, "symbol": has_symbol},
        "warnings": warnings,
        "grade": grade,
        "passes_policy": length >= 8 and len(warnings) <= 1 and grade != "weak",
    }


def _require_authenticated_user(request: Request, db: Session) -> User:
    auth_uid = getattr(request.state, "auth_user_id", None)
    if not auth_uid:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    user = db.get(User, str(auth_uid))
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authenticated user not found or disabled")
    return user


def _execute_registration(payload: RegisterPayload, request: Request, db: Session) -> dict[str, Any]:
    requested_role = (payload.role or "developer").strip().lower()
    if requested_role in PRIVILEGED_ROLES or payload.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Self-registration of privileged or admin roles is forbidden",
        )
    if requested_role not in SELF_REG_ALLOWED_ROLES:
        allowed_txt = ", ".join(sorted(SELF_REG_ALLOWED_ROLES))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported self-registration role '{requested_role}'. Allowed: {allowed_txt}",
        )
    org = _resolve_target_org(db, payload.org_id, payload.org_slug)
    suffix = uuid.uuid4().hex[:8]
    email = (payload.email or f"dev-{suffix}@anvilgit.local").strip().lower()
    username = (payload.username or f"dev_{suffix}").strip().lower()
    full_name = (payload.full_name or f"Developer {suffix}").strip()
    raw_password = payload.password or f"Ag!{secrets.token_urlsafe(12)}"
    existing_email = db.execute(select(User).where(func.lower(User.email) == email)).scalars().first()
    if existing_email is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Email already registered: {email}")
    existing_username = db.execute(select(User).where(func.lower(User.username) == username)).scalars().first()
    if existing_username is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Username already taken: {username}")
    user = User(
        org_id=org.id,
        username=username,
        email=email,
        full_name=full_name,
        password_hash=hash_password(raw_password),
        role=requested_role,
        is_agent_account=payload.is_agent_account,
        is_active=True,
        is_superuser=False,
        last_login_at=utc_now(),
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="User registration conflict") from exc
    token, claims = create_access_token(user.id, org_id=org.id, role=user.role, email=user.email)
    client_ip = request.client.host if request.client else "127.0.0.1"
    _record_auth_event(
        db,
        org.id,
        user.id,
        user.username,
        "auth.register",
        user.id,
        {"email": user.email, "role": user.role, "is_agent_account": user.is_agent_account, "jti": claims["jti"]},
        ip_addr=client_ip,
    )
    db.commit()
    db.refresh(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "jti": claims["jti"],
        "expires_at": datetime.fromtimestamp(claims["exp"], tz=timezone.utc).isoformat(),
        "user": _safe_auth_profile(user),
    }


@router.get("/enums", summary="List auth role and policy enumerations")
def get_auth_enums() -> dict[str, Any]:
    return {
        "all_roles": list(DOMAIN_STATUS_ENUMS["role_name"]),
        "self_registration_roles": sorted(SELF_REG_ALLOWED_ROLES),
        "privileged_blocked_roles": sorted(PRIVILEGED_ROLES),
        "auth_methods": ["bearer", "api_key"],
    }


@router.get("/policy", summary="Inspect active authentication and token configuration")
def get_auth_policy() -> dict[str, Any]:
    settings = get_settings()
    return {
        "algorithm": settings.jwt_algorithm,
        "issuer": settings.jwt_issuer,
        "audience": settings.jwt_audience,
        "token_ttl_minutes": settings.jwt_expire_minutes,
        "api_key_prefix": settings.api_key_prefix,
        "pbkdf2_iterations": settings.pbkdf2_iterations,
        "self_registration_blocks_admin": True,
        "jti_revocation_enabled": True,
    }


@router.get("/stats", summary="Aggregate authentication and account metrics")
def get_auth_stats(db: Session = Depends(get_db)) -> dict[str, Any]:
    total_users = int(db.execute(select(func.count()).select_from(User)).scalar_one() or 0)
    active_users = int(
        db.execute(select(func.count()).select_from(User).where(User.is_active.is_(True))).scalar_one() or 0
    )
    agent_users = int(
        db.execute(select(func.count()).select_from(User).where(User.is_agent_account.is_(True))).scalar_one() or 0
    )
    superusers = int(
        db.execute(select(func.count()).select_from(User).where(User.is_superuser.is_(True))).scalar_one() or 0
    )
    active_keys = int(
        db.execute(
            select(func.count()).select_from(ApiKey).where(ApiKey.is_active.is_(True), ApiKey.revoked_at.is_(None))
        ).scalar_one()
        or 0
    )
    auth_events = int(
        db.execute(select(func.count()).select_from(AuditLog).where(AuditLog.resource_type == "auth")).scalar_one() or 0
    )
    role_rows = db.execute(select(User.role, func.count()).group_by(User.role)).all()
    return {
        "total_users": total_users,
        "active_users": active_users,
        "inactive_users": total_users - active_users,
        "agent_accounts": agent_users,
        "superusers": superusers,
        "active_api_keys": active_keys,
        "recorded_auth_events": auth_events,
        "users_by_role": {str(role): int(cnt) for role, cnt in role_rows},
    }


@router.get("/me", summary="Return authenticated caller profile and authorization context")
def get_current_identity(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = _require_authenticated_user(request, db)
    active_keys = int(
        db.execute(
            select(func.count())
            .select_from(ApiKey)
            .where(ApiKey.user_id == user.id, ApiKey.is_active.is_(True), ApiKey.revoked_at.is_(None))
        ).scalar_one()
        or 0
    )
    grant_rows = (
        db.execute(select(RoleAssignment).where(RoleAssignment.user_id == user.id)).scalars().all()
    )
    profile = _safe_auth_profile(user, active_keys=active_keys, grants=len(grant_rows))
    profile["auth_method"] = getattr(request.state, "auth_method", "bearer")
    profile["scopes"] = sorted({perm for g in grant_rows for perm in (g.permissions_json or [])})
    return profile


@router.get("/me/permissions", summary="Inspect effective role assignments and permission scopes for caller")
def get_my_permissions(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = _require_authenticated_user(request, db)
    rows = db.execute(select(RoleAssignment).where(RoleAssignment.user_id == user.id)).scalars().all()
    assignments = [
        {
            "id": row.id,
            "scope_type": row.scope_type,
            "scope_id": row.scope_id,
            "role_name": row.role_name,
            "permissions": list(row.permissions_json or []),
        }
        for row in rows
    ]
    return {
        "user_id": user.id,
        "primary_role": user.role,
        "is_superuser": user.is_superuser,
        "assignment_count": len(assignments),
        "assignments": assignments,
    }


@router.get("/sessions/active", summary="Return active token summary for caller")
def get_active_token_summary(request: Request) -> dict[str, Any]:
    token = _extract_bearer_token(request)
    if not token:
        auth_uid = getattr(request.state, "auth_user_id", None)
        if not auth_uid:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
        return {"auth_method": getattr(request.state, "auth_method", "api_key"), "user_id": auth_uid, "has_jwt": False}
    claims = decode_access_token(token, check_revocation=True)
    now_ts = utc_now().timestamp()
    exp_ts = float(claims.get("exp", 0))
    return {
        "auth_method": "bearer",
        "has_jwt": True,
        "user_id": claims.get("sub"),
        "jti": claims.get("jti"),
        "revoked": is_jti_revoked(str(claims.get("jti", ""))),
        "remaining_seconds": max(0, int(exp_ts - now_ts)),
        "expires_at": datetime.fromtimestamp(exp_ts, tz=timezone.utc).isoformat() if exp_ts else None,
    }


@router.get("/recent-events", summary="List recent authentication audit events")
def list_recent_auth_events(
    limit: int = Query(default=25, ge=1, le=200),
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(AuditLog).where(AuditLog.resource_type == "auth").order_by(AuditLog.created_at.desc())
    if org_id:
        stmt = stmt.where(AuditLog.org_id == org_id)
    rows = db.execute(stmt.limit(limit)).scalars().all()
    items = [
        {
            "id": r.id,
            "org_id": r.org_id,
            "sequence": r.sequence,
            "actor_label": r.actor_label,
            "action": r.action,
            "resource_id": r.resource_id,
            "ip_address": r.ip_address,
            "entry_hash": r.entry_hash,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
    return {"count": len(items), "items": items}


@router.post("/register", status_code=status.HTTP_201_CREATED, summary="Register a new non-privileged account")
def register_account(payload: RegisterPayload, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    return _execute_registration(payload, request, db)


@router.post("", status_code=status.HTTP_201_CREATED, summary="Default auth POST creating a non-privileged account")
def create_auth_account(
    request: Request,
    payload: RegisterPayload | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return _execute_registration(payload or RegisterPayload(), request, db)


@router.post("/login", summary="Authenticate by email or username and issue HS256 JWT")
def login_account(payload: LoginPayload, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    needle = (payload.identifier or payload.email or payload.username or "").strip().lower()
    if not needle or not payload.password:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Credentials are required")
    user = (
        db.execute(
            select(User).where((func.lower(User.email) == needle) | (func.lower(User.username) == needle))
        )
        .scalars()
        .first()
    )
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")
    user.last_login_at = utc_now()
    token, claims = create_access_token(
        user.id,
        org_id=user.org_id,
        role=user.role,
        email=user.email,
        expires_minutes=payload.expires_minutes,
    )
    client_ip = request.client.host if request.client else "127.0.0.1"
    _record_auth_event(
        db,
        user.org_id,
        user.id,
        user.username,
        "auth.login",
        user.id,
        {"jti": claims["jti"], "role": user.role},
        ip_addr=client_ip,
    )
    db.commit()
    return {
        "access_token": token,
        "token_type": "bearer",
        "jti": claims["jti"],
        "expires_at": datetime.fromtimestamp(claims["exp"], tz=timezone.utc).isoformat(),
        "user": _safe_auth_profile(user),
    }


@router.post("/logout", summary="Revoke current or supplied JWT JTI")
def logout_account(
    request: Request,
    payload: LogoutPayload | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    body = payload or LogoutPayload()
    token = body.token or _extract_bearer_token(request)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Bearer token required to revoke session")
    try:
        claims = decode_access_token(token, check_revocation=False)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid token: {exc}") from exc
    jti = str(claims.get("jti", ""))
    exp_ts = float(claims.get("exp", utc_now().timestamp() + 3600))
    already_revoked = is_jti_revoked(jti)
    revoke_jti(jti, exp_ts)
    org_id = claims.get("org_id")
    sub = str(claims.get("sub", ""))
    if org_id and db.get(Organization, str(org_id)) is not None:
        client_ip = request.client.host if request.client else "127.0.0.1"
        _record_auth_event(
            db,
            str(org_id),
            sub if db.get(User, sub) else None,
            str(claims.get("email") or sub),
            "auth.logout",
            sub,
            {"jti": jti, "reason": body.reason, "already_revoked": already_revoked},
            ip_addr=client_ip,
        )
        db.commit()
    return {"revoked": True, "jti": jti, "already_revoked": already_revoked, "reason": body.reason}


@router.post("/introspect", summary="Introspect a JWT token for validity, expiry, and revocation")
def introspect_token(request: Request, payload: TokenIntrospectPayload | None = None) -> dict[str, Any]:
    body = payload or TokenIntrospectPayload()
    token = body.token or _extract_bearer_token(request)
    if not token:
        return {"active": False, "reason": "missing_token", "revoked": False}
    try:
        claims = decode_access_token(token, check_revocation=False)
    except Exception as exc:
        return {"active": False, "reason": f"invalid_token:{type(exc).__name__}", "revoked": False}
    jti = str(claims.get("jti", ""))
    revoked = is_jti_revoked(jti)
    exp_ts = float(claims.get("exp", 0))
    now_ts = utc_now().timestamp()
    remaining = max(0, int(exp_ts - now_ts))
    active = (not revoked) and remaining > 0
    return {
        "active": active,
        "revoked": revoked,
        "reason": "revoked" if revoked else ("expired" if remaining <= 0 else "ok"),
        "sub": claims.get("sub"),
        "org_id": claims.get("org_id"),
        "role": claims.get("role"),
        "email": claims.get("email"),
        "jti": jti,
        "remaining_seconds": remaining,
        "exp": int(exp_ts),
        "iat": int(claims.get("iat", 0)),
    }


@router.get("/introspect", summary="Introspect Authorization Bearer header via GET")
def introspect_header_token(request: Request) -> dict[str, Any]:
    return introspect_token(request, TokenIntrospectPayload(token=None))


@router.post("/refresh", summary="Mint a fresh JWT for the authenticated caller and optionally revoke old JTI")
def refresh_access_token(
    request: Request,
    payload: RefreshPayload | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    body = payload or RefreshPayload()
    user = _require_authenticated_user(request, db)
    old_token = _extract_bearer_token(request)
    revoked_old_jti: str | None = None
    if body.revoke_previous and old_token:
        try:
            old_claims = decode_access_token(old_token, check_revocation=False)
            revoked_old_jti = str(old_claims.get("jti", ""))
            revoke_jti(revoked_old_jti, float(old_claims.get("exp", utc_now().timestamp() + 3600)))
        except Exception:
            revoked_old_jti = None
    new_token, claims = create_access_token(
        user.id,
        org_id=user.org_id,
        role=user.role,
        email=user.email,
        expires_minutes=body.expires_minutes,
    )
    _record_auth_event(
        db,
        user.org_id,
        user.id,
        user.username,
        "auth.refresh",
        user.id,
        {"new_jti": claims["jti"], "revoked_old_jti": revoked_old_jti},
    )
    db.commit()
    return {
        "access_token": new_token,
        "token_type": "bearer",
        "jti": claims["jti"],
        "revoked_previous_jti": revoked_old_jti,
        "expires_at": datetime.fromtimestamp(claims["exp"], tz=timezone.utc).isoformat(),
    }


@router.post("/change-password", summary="Rotate authenticated user's password after current verification")
def change_password(payload: PasswordChangePayload, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = _require_authenticated_user(request, db)
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password mismatch")
    strength = _score_password_strength(payload.new_password, user.username, user.email)
    if not strength["passes_policy"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": "New password violates password policy", "warnings": strength["warnings"]},
        )
    user.password_hash = hash_password(payload.new_password)
    _record_auth_event(
        db,
        user.org_id,
        user.id,
        user.username,
        "auth.password_changed",
        user.id,
        {"entropy_bits": strength["entropy_bits"], "grade": strength["grade"]},
    )
    db.commit()
    return {"updated": True, "user_id": user.id, "strength": strength}


@router.post("/password-policy/check", summary="Evaluate candidate password entropy and policy compliance")
def check_password_policy(payload: PasswordPolicyPayload) -> dict[str, Any]:
    return _score_password_strength(payload.candidate, payload.username, payload.email)


@router.post("/availability", summary="Check email and username uniqueness prior to signup")
def check_signup_availability(payload: AvailabilityPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    email_available = True
    username_available = True
    if payload.email:
        email_clean = payload.email.strip().lower()
        found_email = db.execute(select(User.id).where(func.lower(User.email) == email_clean)).scalars().first()
        email_available = found_email is None
    if payload.username:
        user_clean = payload.username.strip().lower()
        found_user = db.execute(select(User.id).where(func.lower(User.username) == user_clean)).scalars().first()
        username_available = found_user is None
    return {
        "email": payload.email,
        "email_available": email_available,
        "username": payload.username,
        "username_available": username_available,
        "ready": email_available and username_available,
    }


@router.post("/token/decode-claims", summary="Decode verified JWT claims without failing on revocation")
def decode_verified_claims(payload: DecodeClaimsPayload) -> dict[str, Any]:
    if not payload.token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Token string is required")
    try:
        claims = decode_access_token(payload.token, check_revocation=False)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Signature verification failed: {exc}") from exc
    return {"claims": claims, "revoked": is_jti_revoked(str(claims.get("jti", "")))}
