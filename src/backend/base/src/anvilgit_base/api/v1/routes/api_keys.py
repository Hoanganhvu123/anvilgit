"""API key issuance, SHA-256 verification, atomic rotation, revocation, and anti-clone guard."""

from __future__ import annotations

import uuid
from datetime import timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.db.models import ApiKey, AuditLog, Organization, User, compute_audit_log_hash
from anvilgit_base.db.session import get_db
from anvilgit_base.security import generate_api_key, hash_api_key, utc_now, verify_api_key_hash

router = APIRouter(prefix="/api-keys", tags=["api-keys"])

SUPPORTED_KEY_SCOPES: tuple[str, ...] = (
    "repo:read",
    "repo:write",
    "git:pull",
    "git:push",
    "trails:read",
    "trails:evaluate",
    "merge_queue:write",
    "ci:trigger",
    "packages:read",
    "packages:publish",
    "mcp:invoke",
    "audit:read",
)


class ApiKeyCreateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    org_id: str | None = None
    user_id: str | None = None
    name: str | None = None
    scopes: list[str] = Field(default_factory=lambda: ["repo:read", "trails:read"])
    expires_in_days: int | None = Field(default=90, ge=1, le=3650)


class ApiKeyUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    scopes: list[str] | None = None
    is_active: bool | None = None


class ApiKeyRotateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    expires_in_days: int | None = Field(default=90, ge=1, le=3650)
    reason: str = "scheduled_rotation"


class ApiKeyVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    raw_key: str = ""
    required_scope: str | None = None


class ApiKeyBulkRevokeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    key_ids: list[str] = Field(default_factory=list)
    reason: str = "bulk_revocation"
    dry_run: bool = False


class ApiKeyStatusRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_active: bool = False
    reason: str = "status_update"


def _present_key(k: ApiKey, *, raw_secret: str | None = None) -> dict[str, Any]:
    now = utc_now()
    exp = k.expires_at
    if exp is not None and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    expired = bool(exp is not None and exp <= now)
    state = "revoked" if k.revoked_at is not None else ("expired" if expired else ("active" if k.is_active else "disabled"))
    doc: dict[str, Any] = {
        "id": k.id,
        "org_id": k.org_id,
        "user_id": k.user_id,
        "name": k.name,
        "key_prefix": k.key_prefix,
        "scopes": list(k.scopes_json or []),
        "is_active": k.is_active,
        "state": state,
        "is_expired": expired,
        "expires_at": exp.isoformat() if exp else None,
        "revoked_at": k.revoked_at.isoformat() if k.revoked_at else None,
        "last_used_at": k.last_used_at.isoformat() if k.last_used_at else None,
        "created_at": k.created_at.isoformat() if k.created_at else None,
    }
    if raw_secret is not None:
        doc["api_key"] = raw_secret
        doc["notice"] = "Store this secret immediately; it will never be shown again."
    return doc


def _resolve_owner(db: Session, org_id: str | None, user_id: str | None) -> tuple[Organization, User]:
    org: Organization | None
    user: User | None
    if user_id is not None:
        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found: {user_id}")
        org = db.get(Organization, org_id) if org_id is not None else db.get(Organization, user.org_id)
        if org is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
        return org, user
    if org_id is not None:
        org = db.get(Organization, org_id)
        if org is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
        user = db.execute(select(User).where(User.org_id == org.id).order_by(User.created_at.asc())).scalars().first()
        if user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No users exist inside organization {org_id}")
        return org, user
    user = db.execute(select(User).order_by(User.created_at.asc())).scalars().first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No user available to own API key")
    org = db.get(Organization, user.org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Owner organization missing")
    return org, user


def _validate_scopes(scopes: list[str]) -> list[str]:
    valid_set = set(SUPPORTED_KEY_SCOPES)
    deduped: list[str] = []
    for raw in scopes:
        clean = raw.strip().lower()
        if not clean:
            continue
        if clean not in valid_set and clean != "*":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unsupported API key scope: {clean}")
        if clean not in deduped:
            deduped.append(clean)
    return deduped or ["repo:read"]


def _log_key_audit(db: Session, org_id: str, action: str, key_id: str, meta: dict[str, Any]) -> None:
    latest = (
        db.execute(select(AuditLog).where(AuditLog.org_id == org_id).order_by(AuditLog.sequence.desc()))
        .scalars()
        .first()
    )
    redacted = {k: v for k, v in meta.items() if k not in {"raw_key", "api_key", "key_hash"}}
    redacted["scope_count"] = len(redacted.get("scopes", [])) if isinstance(redacted.get("scopes"), list) else 0
    seq = (latest.sequence + 1) if latest else 1
    prev_h = latest.entry_hash if latest else "0" * 64
    entry_h = compute_audit_log_hash(prev_h, seq, "api-keys", action, "api_key", key_id, redacted)
    rec = AuditLog(
        org_id=org_id,
        sequence=seq,
        actor_label="api-keys",
        action=action,
        resource_type="api_key",
        resource_id=key_id,
        payload_json=redacted,
        prev_hash=prev_h,
        entry_hash=entry_h,
    )
    db.add(rec)


@router.get("/enums", summary="List supported API key scopes and states")
def get_key_enums() -> dict[str, Any]:
    return {"scopes": list(SUPPORTED_KEY_SCOPES), "states": ["active", "disabled", "expired", "revoked"], "clone_allowed": False}


@router.get("/scopes", summary="Inspect scope catalog and grouping")
def get_scope_catalog() -> dict[str, Any]:
    grouped: dict[str, list[str]] = {}
    for scope in SUPPORTED_KEY_SCOPES:
        domain = scope.split(":", 1)[0]
        grouped.setdefault(domain, []).append(scope)
    return {"total_scopes": len(SUPPORTED_KEY_SCOPES), "grouped": grouped}


@router.get("/stats", summary="Aggregate API key lifecycle and expiration metrics")
def get_api_key_stats(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    cond = [ApiKey.org_id == org_id] if org_id else []
    rows = db.execute(select(ApiKey).where(*cond)).scalars().all()
    now = utc_now()
    active = 0
    revoked = 0
    expired = 0
    expiring_7d = 0
    for item in rows:
        exp = item.expires_at
        if exp is not None and exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if item.revoked_at is not None:
            revoked += 1
        elif exp is not None and exp <= now:
            expired += 1
        elif item.is_active:
            active += 1
            if exp is not None and exp <= now + timedelta(days=7):
                expiring_7d += 1
    return {
        "total_keys": len(rows),
        "active": active,
        "revoked": revoked,
        "expired": expired,
        "expiring_within_7d": expiring_7d,
    }


@router.get("/expiring", summary="List active API keys approaching expiration")
def list_expiring_keys(
    within_days: int = Query(default=14, ge=1, le=365),
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cutoff = utc_now() + timedelta(days=within_days)
    stmt = select(ApiKey).where(ApiKey.is_active.is_(True), ApiKey.revoked_at.is_(None), ApiKey.expires_at.is_not(None))
    if org_id:
        stmt = stmt.where(ApiKey.org_id == org_id)
    found: list[dict[str, Any]] = []
    for k in db.execute(stmt).scalars().all():
        exp = k.expires_at.replace(tzinfo=timezone.utc) if (k.expires_at and k.expires_at.tzinfo is None) else k.expires_at
        if exp is not None and exp <= cutoff:
            found.append(_present_key(k))
    return {"within_days": within_days, "count": len(found), "items": found}


@router.get("/by-prefix/{prefix}", summary="Find API key metadata by non-secret display prefix")
def lookup_by_prefix(prefix: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    key = db.execute(select(ApiKey).where(ApiKey.key_prefix == prefix.strip())).scalars().first()
    if key is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No API key matches prefix: {prefix}")
    return _present_key(key)


@router.get("/export/csv", summary="Export non-secret API key inventory as OWASP-safe CSV")
def export_keys_csv(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> Response:
    stmt = select(ApiKey).order_by(ApiKey.created_at.desc())
    if org_id:
        stmt = stmt.where(ApiKey.org_id == org_id)
    rows = [
        {
            "id": k.id,
            "org_id": k.org_id,
            "user_id": k.user_id,
            "name": k.name,
            "key_prefix": k.key_prefix,
            "scopes": ",".join(k.scopes_json or []),
            "is_active": k.is_active,
            "expires_at": k.expires_at.isoformat() if k.expires_at else "",
            "revoked_at": k.revoked_at.isoformat() if k.revoked_at else "",
        }
        for k in db.execute(stmt).scalars().all()
    ]
    fname = sanitize_export_filename("anvilgit_api_keys.csv")
    return Response(content=rows_to_csv_bytes(rows), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/export/json", summary="Export non-secret API key inventory as JSONL")
def export_keys_jsonl(
    org_id: str | None = Query(default=None),
    include_revoked: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(ApiKey).order_by(ApiKey.created_at.desc())
    if org_id:
        stmt = stmt.where(ApiKey.org_id == org_id)
    if not include_revoked:
        stmt = stmt.where(ApiKey.revoked_at.is_(None))
    presented = [_present_key(k) for k in db.execute(stmt).scalars().all()]
    body = rows_to_jsonl_bytes(presented)
    fname = sanitize_export_filename("anvilgit_api_keys.jsonl", default_ext=".jsonl")
    return Response(
        content=body,
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "X-Key-Export-Count": str(len(presented)),
            "X-Secrets-Redacted": "true",
        },
    )


@router.get("/scope-coverage", summary="Compute count of active API keys holding each supported scope")
def get_scope_coverage(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(ApiKey).where(ApiKey.is_active.is_(True), ApiKey.revoked_at.is_(None))
    if org_id:
        stmt = stmt.where(ApiKey.org_id == org_id)
    active_rows = list(db.execute(stmt).scalars().all())
    coverage: dict[str, int] = {scope: 0 for scope in SUPPORTED_KEY_SCOPES}
    wildcard_holders: list[str] = []
    for key in active_rows:
        held = list(key.scopes_json or [])
        if "*" in held:
            wildcard_holders.append(key.id)
            for scope in SUPPORTED_KEY_SCOPES:
                coverage[scope] += 1
        else:
            for scope in held:
                if scope in coverage:
                    coverage[scope] += 1
    unused = [scope for scope, cnt in coverage.items() if cnt == 0]
    return {
        "active_key_count": len(active_rows),
        "wildcard_key_ids": wildcard_holders,
        "coverage": coverage,
        "unused_scopes": unused,
    }


@router.get("/hygiene-report", summary="Score API key hygiene (stale, wildcard, never-used, expiring soon)")
def get_key_hygiene_report(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(ApiKey).where(ApiKey.revoked_at.is_(None))
    if org_id:
        stmt = stmt.where(ApiKey.org_id == org_id)
    rows = list(db.execute(stmt).scalars().all())
    now = utc_now()
    no_expiry: list[str] = []
    wildcard: list[str] = []
    never_used: list[str] = []
    expiring_soon: list[str] = []
    for key in rows:
        if key.expires_at is None:
            no_expiry.append(key.id)
        else:
            exp = key.expires_at.replace(tzinfo=timezone.utc) if key.expires_at.tzinfo is None else key.expires_at
            if now < exp <= now + timedelta(days=14):
                expiring_soon.append(key.id)
        if "*" in (key.scopes_json or []):
            wildcard.append(key.id)
        if key.last_used_at is None:
            never_used.append(key.id)
    penalty = len(wildcard) * 15 + len(no_expiry) * 5 + len(expiring_soon) * 2
    score = max(0, 100 - min(penalty, 100))
    return {
        "evaluated_keys": len(rows),
        "hygiene_score": score,
        "grade": "A" if score >= 90 else ("B" if score >= 75 else ("C" if score >= 55 else "D")),
        "wildcard_key_ids": wildcard,
        "no_expiry_key_ids": no_expiry,
        "expiring_14d_key_ids": expiring_soon,
        "never_used_key_ids": never_used,
    }


@router.get("/owner/{user_id}", summary="List API keys owned by a specific user")
def list_user_api_keys(user_id: str, include_revoked: bool = Query(default=False), db: Session = Depends(get_db)) -> dict[str, Any]:
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User not found: {user_id}")
    stmt = select(ApiKey).where(ApiKey.user_id == user_id).order_by(ApiKey.created_at.desc())
    if not include_revoked:
        stmt = stmt.where(ApiKey.revoked_at.is_(None))
    rows = list(db.execute(stmt).scalars().all())
    return {"user_id": user_id, "count": len(rows), "items": [_present_key(k) for k in rows]}


@router.get("", summary="List API keys (never exposes key_hash)")
def list_api_keys(
    org_id: str | None = Query(default=None),
    user_id: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ApiKey).order_by(ApiKey.created_at.desc())
    if org_id:
        stmt = stmt.where(ApiKey.org_id == org_id)
    if user_id:
        stmt = stmt.where(ApiKey.user_id == user_id)
    if is_active is not None:
        stmt = stmt.where(ApiKey.is_active.is_(is_active))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(_present_key)


@router.post("", status_code=status.HTTP_201_CREATED, summary="Mint a new SHA-256 hashed API key")
def create_api_key(payload: ApiKeyCreateRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    org, user = _resolve_owner(db, payload.org_id, payload.user_id)
    scopes = _validate_scopes(payload.scopes)
    raw_key, key_prefix, key_hash = generate_api_key()
    expires_at = utc_now() + timedelta(days=payload.expires_in_days) if payload.expires_in_days else None
    key_name = (payload.name or f"token-{uuid.uuid4().hex[:6]}").strip()
    record = ApiKey(
        org_id=org.id,
        user_id=user.id,
        name=key_name,
        key_prefix=key_prefix,
        key_hash=key_hash,
        scopes_json=scopes,
        is_active=True,
        expires_at=expires_at,
    )
    db.add(record)
    db.flush()
    _log_key_audit(db, org.id, "api_key.created", record.id, {"prefix": key_prefix, "scopes": scopes, "user_id": user.id})
    db.commit()
    db.refresh(record)
    return _present_key(record, raw_secret=raw_key)


@router.post("/verify", summary="Verify raw API key digest and optional scope without mutating key")
def verify_raw_api_key(payload: ApiKeyVerifyRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    raw = payload.raw_key.strip()
    if not raw:
        return {"valid": False, "reason": "empty_key"}
    digest = hash_api_key(raw)
    hit = db.execute(select(ApiKey).where(ApiKey.key_hash == digest)).scalars().first()
    if hit is None or not verify_api_key_hash(raw, hit.key_hash):
        return {"valid": False, "reason": "unknown_key"}
    if hit.revoked_at is not None or not hit.is_active:
        return {"valid": False, "reason": "revoked_or_disabled", "key_id": hit.id}
    now = utc_now()
    exp = hit.expires_at.replace(tzinfo=timezone.utc) if (hit.expires_at and hit.expires_at.tzinfo is None) else hit.expires_at
    if exp is not None and exp <= now:
        return {"valid": False, "reason": "expired", "key_id": hit.id}
    scopes = list(hit.scopes_json or [])
    if payload.required_scope and "*" not in scopes and payload.required_scope not in scopes:
        return {"valid": False, "reason": "missing_scope", "required_scope": payload.required_scope, "key_id": hit.id}
    return {"valid": True, "key_id": hit.id, "org_id": hit.org_id, "user_id": hit.user_id, "scopes": scopes}


@router.post("/bulk-revoke", summary="Revoke multiple API keys in one atomic operation")
def bulk_revoke_keys(payload: ApiKeyBulkRevokeRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    revoked_ids: list[str] = []
    missing_ids: list[str] = []
    now = utc_now()
    for kid in payload.key_ids:
        row = db.get(ApiKey, kid)
        if row is None:
            missing_ids.append(kid)
            continue
        if not payload.dry_run:
            row.is_active = False
            row.revoked_at = row.revoked_at or now
            _log_key_audit(db, row.org_id, "api_key.bulk_revoked", row.id, {"reason": payload.reason})
        revoked_ids.append(kid)
    if not payload.dry_run:
        db.commit()
    return {"dry_run": payload.dry_run, "revoked_ids": revoked_ids, "missing_ids": missing_ids, "count": len(revoked_ids)}


@router.post("/clone/{key_id}", summary="Blocked clone route — API keys cannot be cloned")
def forbid_clone_alt(key_id: str) -> None:
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"API keys cannot be cloned (key_id={key_id}); use POST /api/v1/api-keys/{key_id}/rotate instead.",
    )


@router.get("/{key_id}", summary="Retrieve single API key metadata")
def get_api_key(key_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    record = db.get(ApiKey, key_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"ApiKey not found: {key_id}")
    return _present_key(record)


@router.patch("/{key_id}", summary="Update API key display name, scopes, or active flag")
def update_api_key(key_id: str, payload: ApiKeyUpdateRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    record = db.get(ApiKey, key_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"ApiKey not found: {key_id}")
    if record.revoked_at is not None and payload.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot reactivate a permanently revoked API key")
    if payload.name is not None:
        record.name = payload.name.strip() or record.name
    if payload.scopes is not None:
        record.scopes_json = _validate_scopes(payload.scopes)
    if payload.is_active is not None:
        record.is_active = payload.is_active
    _log_key_audit(db, record.org_id, "api_key.updated", record.id, {"scopes": record.scopes_json, "is_active": record.is_active})
    db.commit()
    db.refresh(record)
    return _present_key(record)


@router.post("/{key_id}/rotate", status_code=status.HTTP_201_CREATED, summary="Atomically revoke existing key and mint replacement")
def rotate_api_key(key_id: str, payload: ApiKeyRotateRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    existing = db.get(ApiKey, key_id)
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"ApiKey not found: {key_id}")
    existing.is_active = False
    existing.revoked_at = utc_now()
    raw_key, new_prefix, new_hash = generate_api_key()
    expires_at = utc_now() + timedelta(days=payload.expires_in_days) if payload.expires_in_days else None
    replacement = ApiKey(
        org_id=existing.org_id,
        user_id=existing.user_id,
        name=f"{existing.name} (rotated)",
        key_prefix=new_prefix,
        key_hash=new_hash,
        scopes_json=list(existing.scopes_json or ["repo:read"]),
        is_active=True,
        expires_at=expires_at,
    )
    db.add(replacement)
    db.flush()
    _log_key_audit(
        db,
        existing.org_id,
        "api_key.rotated",
        replacement.id,
        {"revoked_key_id": existing.id, "new_prefix": new_prefix, "reason": payload.reason},
    )
    db.commit()
    db.refresh(replacement)
    return {"revoked_key_id": existing.id, "replacement": _present_key(replacement, raw_secret=raw_key)}


@router.post("/{key_id}/revoke", summary="Permanently revoke an API key")
def revoke_api_key(key_id: str, reason: str = Query(default="manual_revocation"), db: Session = Depends(get_db)) -> dict[str, Any]:
    record = db.get(ApiKey, key_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"ApiKey not found: {key_id}")
    already = record.revoked_at is not None
    record.is_active = False
    record.revoked_at = record.revoked_at or utc_now()
    _log_key_audit(db, record.org_id, "api_key.revoked", record.id, {"reason": reason, "already_revoked": already})
    db.commit()
    return {"revoked": True, "already_revoked": already, "id": record.id, "key_prefix": record.key_prefix}


@router.post("/{key_id}/status", summary="Enable, disable, or revoke key state")
def set_key_status(key_id: str, payload: ApiKeyStatusRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    record = db.get(ApiKey, key_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"ApiKey not found: {key_id}")
    if record.revoked_at is not None and payload.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Revoked API key cannot be re-enabled")
    record.is_active = payload.is_active
    _log_key_audit(db, record.org_id, "api_key.status_changed", record.id, {"is_active": payload.is_active, "reason": payload.reason})
    db.commit()
    return _present_key(record)


@router.post("/{key_id}/clone", summary="Forbidden clone operation — API key material must never be duplicated")
def forbid_clone_api_key(key_id: str) -> None:
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Cloning API keys is prohibited for security (key_id={key_id}); rotate or create a new key instead.",
    )


@router.delete("/{key_id}", summary="Delete an API key record")
def delete_api_key(key_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    record = db.get(ApiKey, key_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"ApiKey not found: {key_id}")
    org_id = record.org_id
    prefix = record.key_prefix
    db.delete(record)
    _log_key_audit(db, org_id, "api_key.deleted", key_id, {"prefix": prefix})
    db.commit()
    return {"deleted": True, "id": key_id, "key_prefix": prefix}
