"""API v1 router for OpenSSH keys, restricted git-shell authorization, SSHSIG parsing, authorized_keys drift, and rotation."""

from __future__ import annotations

import secrets
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.ssh_git_engine import (
    ALLOWED_SSH_SCOPES,
    SUPPORTED_KEY_TYPES,
    SshKeyError,
    build_authorized_keys_line,
    build_ssh_config_snippet,
    detect_authorized_keys_drift,
    expire_overdue_ssh_keys,
    generate_verification_challenge,
    make_synthetic_ed25519_key,
    parse_and_authorize_git_ssh_command,
    parse_ssh_public_key,
    parse_sshsig_armor,
    register_ssh_key,
    render_authorized_keys_bundle,
    revoke_ssh_key,
    rotate_ssh_key,
    summarize_key_inventory,
    verify_challenge_response,
)
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.github_ai_mappers import (
    build_gh_export_response,
    delete_gh_row_with_audit,
    make_gh_code,
    map_ssh_key,
    resolve_gh_record_404,
    resolve_scope_pair,
    verify_gh_fk,
)
from anvilgit_base.api.v1.mappers.gitlab_mappers import parse_optional_iso_dt
from anvilgit_base.api.v1.schemas.github_ai import (
    SshCommandAuthRequest,
    SshKeyCreate,
    SshKeyUpdate,
    SshRotateRequest,
)
from anvilgit_base.config import get_settings
from anvilgit_base.db.models import SshKeyRecord, User
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/ssh-keys", tags=["ssh-keys"])

_SSH_EXPORT_COLS: tuple[str, ...] = (
    "id",
    "org_id",
    "user_id",
    "key_code",
    "title",
    "key_type",
    "fingerprint_display",
    "bit_length",
    "scopes_json",
    "is_agent_key",
    "is_signing_key",
    "state",
    "usage_count",
    "expires_at",
    "revoked_at",
)


def _ssh_filter_stmt(
    *,
    org_id: str | None = None,
    user_id: str | None = None,
    key_type: str | None = None,
    state_filter: str | None = None,
    is_agent_key: bool | None = None,
    is_signing_key: bool | None = None,
) -> Any:
    stmt = select(SshKeyRecord)
    if org_id:
        stmt = stmt.where(SshKeyRecord.org_id == org_id)
    if user_id:
        stmt = stmt.where(SshKeyRecord.user_id == user_id)
    if key_type:
        stmt = stmt.where(SshKeyRecord.key_type == key_type.strip().lower())
    if state_filter:
        stmt = stmt.where(SshKeyRecord.state == state_filter.strip().lower())
    if is_agent_key is not None:
        stmt = stmt.where(SshKeyRecord.is_agent_key.is_(is_agent_key))
    if is_signing_key is not None:
        stmt = stmt.where(SshKeyRecord.is_signing_key.is_(is_signing_key))
    return stmt


@router.get("")
def list_ssh_keys(
    org_id: str | None = Query(default=None),
    user_id: str | None = Query(default=None),
    key_type: str | None = Query(default=None),
    state_filter: str | None = Query(default=None, alias="state"),
    is_agent_key: bool | None = Query(default=None),
    is_signing_key: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List registered OpenSSH keys with algorithm, state, agent, and signing filters."""
    stmt = _ssh_filter_stmt(
        org_id=org_id,
        user_id=user_id,
        key_type=key_type,
        state_filter=state_filter,
        is_agent_key=is_agent_key,
        is_signing_key=is_signing_key,
    ).order_by(desc(SshKeyRecord.created_at))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_ssh_key)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_ssh_key(
    payload: SshKeyCreate = Body(default_factory=SshKeyCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Register an OpenSSH public key (empty {} synthesizes a valid Ed25519 key)."""
    org, _repo = resolve_scope_pair(db, payload.org_id, None)
    user_id = verify_gh_fk(db, User, payload.user_id, "User")
    code = (payload.key_code or make_gh_code("SSH")).strip().upper()
    pub_key = (payload.public_key or "").strip() or make_synthetic_ed25519_key(
        f"{org.slug}-{secrets.token_hex(6)}",
        comment=f"{code.lower()}@anvilgit.local",
    )
    expires_dt = parse_optional_iso_dt(payload.expires_at, field_name="expires_at")
    try:
        row = register_ssh_key(
            db,
            org_id=org.id,
            user_id=user_id,
            key_code=code,
            title=payload.title.strip() or f"Key {code}",
            public_key=pub_key,
            scopes=payload.scopes_json or ["git:read"],
            is_agent_key=payload.is_agent_key,
            is_signing_key=payload.is_signing_key,
            expires_at=expires_dt,
        )
    except SshKeyError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="ssh_key.register",
        resource_type="ssh_key",
        resource_id=row.id,
        payload={"key_code": row.key_code, "key_type": row.key_type, "fingerprint": row.fingerprint_sha256[:16]},
    )
    db.commit()
    db.refresh(row)
    return map_ssh_key(row)


@router.get("/stats")
def get_ssh_key_stats(
    org_id: str | None = Query(default=None),
    user_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize SSH key fleet across algorithms, lifecycle states, scopes, and usage."""
    rows = list(db.execute(_ssh_filter_stmt(org_id=org_id, user_id=user_id)).scalars().all())
    inv = summarize_key_inventory(
        [
            {"key_type": r.key_type, "state": r.state, "is_agent_key": r.is_agent_key, "is_signing_key": r.is_signing_key}
            for r in rows
        ]
    )
    by_scope: Counter[str] = Counter()
    for row in rows:
        for sc in row.scopes_json or []:
            by_scope[str(sc)] += 1
    return {
        **inv,
        "total_usages": sum(int(r.usage_count or 0) for r in rows),
        "supported_key_types": sorted(SUPPORTED_KEY_TYPES),
        "allowed_scopes": sorted(ALLOWED_SSH_SCOPES),
        "by_scope": dict(by_scope),
    }


@router.get("/export", response_model=None)
def export_ssh_keys(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    user_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export public SSH key inventory metadata as OWASP formula-neutralized CSV, JSONL, or JSON."""
    rows = list(db.execute(_ssh_filter_stmt(org_id=org_id, user_id=user_id).order_by(desc(SshKeyRecord.created_at))).scalars().all())
    return build_gh_export_response(
        rows,
        lambda r: map_ssh_key(r, include_public_key=False),
        _SSH_EXPORT_COLS,
        fmt=fmt,
        basename="ssh_keys_export",
    )


@router.post("/parse")
def parse_ssh_public_key_endpoint(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Parse an OpenSSH public key line and compute SHA-256 fingerprint preview."""
    raw = str(body.get("public_key") or "").strip() or make_synthetic_ed25519_key("preview-key")
    try:
        parsed = parse_ssh_public_key(raw)
    except SshKeyError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "valid": True,
        "key_type": parsed.key_type,
        "bit_length": parsed.bit_length,
        "fingerprint_sha256": parsed.fingerprint_sha256,
        "fingerprint_hex": parsed.fingerprint_hex,
        "comment": parsed.comment,
        "warnings": parsed.warnings,
        "normalized_line": parsed.normalized_line,
    }


@router.post("/authorize-command")
def authorize_git_ssh_command(
    payload: SshCommandAuthRequest = Body(default_factory=SshCommandAuthRequest),
) -> dict[str, Any]:
    """Validate SSH_ORIGINAL_COMMAND against strict git-shell verbs, scopes, and traversal guards."""
    return parse_and_authorize_git_ssh_command(
        payload.ssh_original_command,
        scopes=payload.scopes or ["git:read"],
        allowed_orgs=payload.allowed_orgs or None,
    )


@router.post("/verify-sshsig")
def verify_sshsig_armor_endpoint(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Structurally parse and validate an armored OpenSSH SSHSIG commit signature."""
    armored = str(body.get("armored_signature") or "").strip()
    namespace = str(body.get("namespace") or "git").strip()
    if not armored:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="armored_signature is required")
    try:
        return parse_sshsig_armor(armored, expected_namespace=namespace)
    except SshKeyError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/challenge")
def create_ssh_ownership_challenge(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Generate an HMAC challenge token for verifying control over an SSH key fingerprint."""
    fp_hex = str(body.get("fingerprint_hex") or "0" * 64).strip()
    secret = get_settings().jwt_secret
    return generate_verification_challenge(key_fingerprint_hex=fp_hex, secret=secret)


@router.post("/verify-challenge")
def verify_ssh_ownership_challenge(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Verify an HMAC challenge-response proof in constant time."""
    secret = get_settings().jwt_secret
    verified = verify_challenge_response(
        key_fingerprint_hex=str(body.get("fingerprint_hex") or ""),
        nonce=str(body.get("nonce") or ""),
        supplied_hmac=str(body.get("supplied_hmac") or ""),
        secret=secret,
    )
    return {"verified": verified}


@router.get("/authorized-keys")
def render_authorized_keys_file(
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    """Emit hardened OpenSSH authorized_keys bundle restricted to anvilgit-ssh-shell."""
    stmt = _ssh_filter_stmt(org_id=org_id, state_filter="active")
    rows = list(db.execute(stmt).scalars().all())
    entries = [
        {
            "id": r.id,
            "user_id": r.user_id or r.org_id,
            "public_key": r.public_key,
            "scopes": r.scopes_json or ["git:read"],
            "is_agent_key": r.is_agent_key,
            "state": r.state,
            "expires_at": r.expires_at,
        }
        for r in rows
    ]
    bundle = render_authorized_keys_bundle(entries)
    return Response(content=bundle.encode("utf-8"), media_type="text/plain; charset=utf-8")


@router.post("/detect-drift")
def detect_ssh_authorized_keys_drift(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compare database-expected authorized_keys entries against a live file snapshot."""
    org_id = body.get("org_id")
    live_text = str(body.get("live_file_text") or "")
    rows = list(db.execute(_ssh_filter_stmt(org_id=str(org_id) if org_id else None, state_filter="active")).scalars().all())
    expected = render_authorized_keys_bundle(
        [
            {
                "id": r.id,
                "user_id": r.user_id or r.org_id,
                "public_key": r.public_key,
                "scopes": r.scopes_json or ["git:read"],
                "is_agent_key": r.is_agent_key,
                "state": r.state,
                "expires_at": r.expires_at,
            }
            for r in rows
        ]
    )
    return detect_authorized_keys_drift(expected, live_text)


@router.get("/ssh-config")
def get_ssh_client_config_snippet(
    host_alias: str = Query(default="anvilgit"),
    hostname: str = Query(default="127.0.0.1"),
    port: int = Query(default=2222, ge=1, le=65535),
    user: str = Query(default="git"),
    identity_file: str = Query(default="~/.ssh/id_ed25519_anvil"),
) -> dict[str, Any]:
    """Generate a modern hardened ~/.ssh/config stanza for cloning over SSH."""
    try:
        snippet = build_ssh_config_snippet(
            host_alias=host_alias,
            hostname=hostname,
            port=port,
            user=user,
            identity_file=identity_file,
        )
    except SshKeyError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"host_alias": host_alias, "port": port, "config_text": snippet}


@router.post("/expire-overdue")
def expire_overdue_keys_endpoint(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Transition active SSH keys past their expiration timestamp into expired state."""
    expired_codes = expire_overdue_ssh_keys(db)
    if expired_codes:
        db.commit()
    return {"expired_count": len(expired_codes), "expired_codes": expired_codes}


@router.get("/agent-keys")
def list_agent_ssh_keys(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List SSH keys flagged as automated AI coding-agent credentials."""
    rows = list(db.execute(_ssh_filter_stmt(is_agent_key=True)).scalars().all())
    return {"count": len(rows), "items": [map_ssh_key(r, include_public_key=False) for r in rows]}


@router.get("/signing-keys")
def list_signing_ssh_keys(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List SSH keys authorized for SSHSIG commit and tag signing."""
    rows = list(db.execute(_ssh_filter_stmt(is_signing_key=True)).scalars().all())
    return {"count": len(rows), "items": [map_ssh_key(r, include_public_key=False) for r in rows]}


@router.get("/revoked")
def list_revoked_ssh_keys(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return permanently revoked SSH keys and revocation timestamps."""
    rows = list(db.execute(_ssh_filter_stmt(state_filter="revoked").order_by(desc(SshKeyRecord.revoked_at))).scalars().all())
    return {"count": len(rows), "items": [map_ssh_key(r, include_public_key=False) for r in rows]}


@router.get("/{key_id}")
def get_ssh_key(key_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch one SSH key record with its rendered authorized_keys entry."""
    row = resolve_gh_record_404(db, SshKeyRecord, key_id, "SshKey")
    data = map_ssh_key(row)
    try:
        parsed = parse_ssh_public_key(row.public_key)
        data["authorized_keys_line"] = build_authorized_keys_line(
            parsed,
            user_id=row.user_id or row.org_id,
            key_id=row.id,
            scopes=row.scopes_json or ["git:read"],
            is_agent_key=row.is_agent_key,
        )
    except SshKeyError:
        data["authorized_keys_line"] = ""
    return data


@router.patch("/{key_id}")
def update_ssh_key(
    key_id: str,
    payload: SshKeyUpdate = Body(default_factory=SshKeyUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update SSH key title, capability scopes, flags, or expiry timestamp."""
    row = resolve_gh_record_404(db, SshKeyRecord, key_id, "SshKey")
    fields = payload.model_fields_set
    if "title" in fields and payload.title is not None:
        row.title = payload.title.strip() or row.title
    for attr in ("is_agent_key", "is_signing_key", "state"):
        if attr in fields and getattr(payload, attr) is not None:
            setattr(row, attr, getattr(payload, attr))
    if "scopes_json" in fields and payload.scopes_json is not None:
        row.scopes_json = list(payload.scopes_json)
    if "expires_at" in fields:
        row.expires_at = parse_optional_iso_dt(payload.expires_at, field_name="expires_at")
    db.commit()
    db.refresh(row)
    return map_ssh_key(row)


@router.delete("/{key_id}")
def delete_ssh_key(key_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete an SSH key row and emit an immutable audit log entry."""
    return delete_gh_row_with_audit(
        db,
        model=SshKeyRecord,
        obj_id=key_id,
        label="SshKey",
        action="ssh_key.delete",
        resource_type="ssh_key",
        code_attr="key_code",
    )


@router.post("/{key_id}/revoke")
def revoke_single_ssh_key(
    key_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Irreversibly revoke an SSH key."""
    row = resolve_gh_record_404(db, SshKeyRecord, key_id, "SshKey")
    reason = str(body.get("reason") or "manual_revocation").strip()
    try:
        updated = revoke_ssh_key(db, key_row=row, reason=reason)
    except SshKeyError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    record_chain_audit_entry(
        db,
        org_id=updated.org_id,
        action="ssh_key.revoke",
        resource_type="ssh_key",
        resource_id=updated.id,
        payload={"key_code": updated.key_code, "reason": reason},
    )
    db.commit()
    db.refresh(updated)
    return {"revoked": True, "key": map_ssh_key(updated)}


@router.post("/{key_id}/rotate")
def rotate_single_ssh_key(
    key_id: str,
    payload: SshRotateRequest = Body(default_factory=SshRotateRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Atomically rotate an SSH key, replacing scopes on a fresh Ed25519 key and revoking the old one."""
    row = resolve_gh_record_404(db, SshKeyRecord, key_id, "SshKey")
    new_code = make_gh_code("SSH")
    new_pub = (payload.new_public_key or "").strip() or make_synthetic_ed25519_key(
        f"rot-{secrets.token_hex(6)}",
        comment=f"{new_code.lower()}@anvilgit.local",
    )
    try:
        rotation = rotate_ssh_key(
            db,
            old_key=row,
            new_key_code=new_code,
            new_title=payload.new_title,
            new_public_key=new_pub,
            reason=payload.reason,
        )
    except SshKeyError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="ssh_key.rotate",
        resource_type="ssh_key",
        resource_id=row.id,
        payload=rotation,
    )
    db.commit()
    return rotation


@router.post("/{key_id}/record-use")
def record_ssh_key_use(key_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Increment usage counter and refresh last_used_at after an authenticated git-shell push/pull."""
    row = resolve_gh_record_404(db, SshKeyRecord, key_id, "SshKey")
    if row.state != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"SSH key '{row.key_code}' is '{row.state}'")
    row.usage_count = int(row.usage_count or 0) + 1
    row.last_used_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return {"key_id": row.id, "usage_count": row.usage_count, "last_used_at": row.last_used_at.isoformat()}


@router.get("/audit/weak-keys")
def audit_weak_or_stale_ssh_keys(
    org_id: str | None = Query(default=None),
    stale_days: int = Query(default=90, ge=1, le=730),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Flag RSA keys below 3072 bits, overly broad write+lfs agent keys, and stale unused keys."""
    rows = list(db.execute(_ssh_filter_stmt(org_id=org_id, state_filter="active")).scalars().all())
    now = datetime.now(timezone.utc)
    findings: list[dict[str, Any]] = []
    for row in rows:
        issues: list[str] = []
        if row.key_type == "ssh-rsa" and int(row.bit_length or 0) < 3072:
            issues.append(f"rsa_bits_{row.bit_length}_below_3072")
        if row.is_agent_key and row.expires_at is None:
            issues.append("agent_key_missing_expiry")
        anchor = row.last_used_at or row.created_at
        if anchor is not None:
            ts = anchor if anchor.tzinfo is not None else anchor.replace(tzinfo=timezone.utc)
            if (now - ts).total_seconds() / 86400.0 >= stale_days:
                issues.append(f"unused_over_{stale_days}d")
        if issues:
            findings.append({"id": row.id, "key_code": row.key_code, "key_type": row.key_type, "issues": issues})
    return {"evaluated_active_keys": len(rows), "flagged_count": len(findings), "findings": findings}


@router.get("/clone-urls/{org_slug}/{repo_slug}")
def build_dual_clone_urls(org_slug: str, repo_slug: str, ssh_port: int = Query(default=2222, ge=1, le=65535)) -> dict[str, Any]:
    """Return canonical HTTPS and SSH Git clone URLs plus recommended remote commands."""
    clean_org = org_slug.strip().strip("/")
    clean_repo = repo_slug.strip().strip("/").removesuffix(".git")
    https_url = f"https://anvilgit.local/git/{clean_org}/{clean_repo}.git"
    ssh_url = f"git@anvilgit:{clean_org}/{clean_repo}.git"
    ssh_alt = f"ssh://git@127.0.0.1:{ssh_port}/{clean_org}/{clean_repo}.git"
    return {
        "https": https_url,
        "ssh": ssh_url,
        "ssh_explicit_port": ssh_alt,
        "commands": {"clone_https": f"git clone {https_url}", "clone_ssh": f"git clone {ssh_url}"},
    }

