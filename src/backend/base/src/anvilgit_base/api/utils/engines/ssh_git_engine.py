"""OpenSSH public key wire parser, SHA-256 fingerprint generator, restricted authorized_keys synthesizer, and key lifecycle engine."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import re
import secrets
import struct
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.db.models import SshKeyRecord
from anvilgit_base.git_core.smart_http import TraversalBlockedError, validate_repo_slug

SUPPORTED_KEY_TYPES = frozenset(
    {
        "ssh-ed25519",
        "ssh-rsa",
        "ecdsa-sha2-nistp256",
        "ecdsa-sha2-nistp384",
        "ecdsa-sha2-nistp521",
    }
)
ALLOWED_SSH_SCOPES = frozenset({"git:read", "git:write", "lfs:transfer", "signing"})
MIN_RSA_BITS = 2048
MAX_KEY_LINE_BYTES = 16_384
ECDSA_CURVE_BITS: dict[str, tuple[str, int]] = {
    "ecdsa-sha2-nistp256": ("nistp256", 256),
    "ecdsa-sha2-nistp384": ("nistp384", 384),
    "ecdsa-sha2-nistp521": ("nistp521", 521),
}
SSH_STATE_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending_verify": frozenset({"active", "revoked", "expired"}),
    "active": frozenset({"revoked", "expired"}),
    "expired": frozenset({"revoked"}),
    "revoked": frozenset(),
}
SAFE_COMMENT_RE = re.compile(r"[^A-Za-z0-9@._+-]")
SHELL_META_RE = re.compile(r"[;&|`$<>()\r\n\x00\\]")
GIT_SSH_CMD_RE = re.compile(
    r"^(?P<verb>git-upload-pack|git-receive-pack|git-lfs-authenticate)\s+'?(?P<path>[^'\s]+)'?(?:\s+(?P<extra>download|upload))?$"
)
SAFE_UUID_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,95}$")


class SshKeyError(ValueError):
    """Raised when an OpenSSH public key, scope, or git command is invalid."""

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ParsedSshKey:
    key_type: str
    blob_b64: str
    fingerprint_sha256: str
    fingerprint_hex: str
    bit_length: int
    comment: str
    warnings: list[str]
    normalized_line: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read_wire_string(blob: bytes, offset: int) -> tuple[bytes, int]:
    if offset + 4 > len(blob):
        raise SshKeyError("Truncated SSH wire buffer (uint32 length missing)")
    (length,) = struct.unpack(">I", blob[offset : offset + 4])
    start = offset + 4
    end = start + length
    if end > len(blob) or length > 8192:
        raise SshKeyError(f"Invalid SSH wire field length: {length}")
    return blob[start:end], end


def _mpint_bit_length(raw: bytes) -> int:
    trimmed = raw.lstrip(b"\x00")
    if not trimmed:
        return 0
    return (len(trimmed) - 1) * 8 + trimmed[0].bit_length()


def sanitize_ssh_comment(raw_comment: str) -> str:
    """Strip quotes, control chars, and OpenSSH option directives from key comments."""
    cleaned = SAFE_COMMENT_RE.sub("-", (raw_comment or "").strip())
    return cleaned[:96].strip("-") or "anvil-key"


def compute_ssh_fingerprints(raw_blob: bytes) -> tuple[str, str]:
    """Return (SHA256:<base64-nopad>, lowercase-hex-sha256) fingerprints."""
    digest = hashlib.sha256(raw_blob).digest()
    b64_nopad = base64.b64encode(digest).decode("ascii").rstrip("=")
    return f"SHA256:{b64_nopad}", digest.hex()


def parse_ssh_public_key(public_key_line: str) -> ParsedSshKey:
    """Parse and strictly validate an OpenSSH RFC 4251 public key line."""
    if not isinstance(public_key_line, str) or not public_key_line.strip():
        raise SshKeyError("SSH public key must be non-empty")
    if "\n" in public_key_line.strip() or "\r" in public_key_line or "\x00" in public_key_line:
        raise SshKeyError("SSH public key must be a single line without control characters")
    if len(public_key_line.encode("utf-8")) > MAX_KEY_LINE_BYTES:
        raise SshKeyError("SSH public key exceeds maximum allowed length")

    parts = public_key_line.strip().split(None, 2)
    if len(parts) < 2:
        raise SshKeyError("SSH public key must contain '<key-type> <base64-blob> [comment]'")
    key_type, blob_b64 = parts[0], parts[1]
    comment = sanitize_ssh_comment(parts[2] if len(parts) == 3 else "")

    if key_type == "ssh-dss":
        raise SshKeyError("DSA (ssh-dss) keys are deprecated and rejected")
    if key_type not in SUPPORTED_KEY_TYPES:
        raise SshKeyError(f"Unsupported SSH key type: {key_type!r}")
    if any(ch in key_type for ch in (",", '"', "=")):
        raise SshKeyError("Malformed SSH key header options rejected")

    try:
        blob = base64.b64decode(blob_b64.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError) as exc:
        raise SshKeyError("SSH public key payload is not valid base64") from exc

    wire_type_bytes, offset = _read_wire_string(blob, 0)
    wire_type = wire_type_bytes.decode("ascii", errors="replace")
    if wire_type != key_type:
        raise SshKeyError(f"Header key type '{key_type}' does not match wire blob '{wire_type}'")

    warnings: list[str] = []
    if key_type == "ssh-ed25519":
        key_bytes, end = _read_wire_string(blob, offset)
        if len(key_bytes) != 32:
            raise SshKeyError(f"ssh-ed25519 public key must be 32 bytes, got {len(key_bytes)}")
        if end != len(blob):
            raise SshKeyError("Unexpected trailing bytes in ssh-ed25519 key blob")
        bit_length = 256
    elif key_type == "ssh-rsa":
        exponent_raw, offset = _read_wire_string(blob, offset)
        modulus_raw, end = _read_wire_string(blob, offset)
        if end != len(blob):
            raise SshKeyError("Unexpected trailing bytes in ssh-rsa key blob")
        exp_val = int.from_bytes(exponent_raw, "big") if exponent_raw else 0
        if exp_val < 3 or exp_val % 2 == 0:
            raise SshKeyError(f"Invalid RSA public exponent: {exp_val}")
        bit_length = _mpint_bit_length(modulus_raw)
        if bit_length < MIN_RSA_BITS:
            raise SshKeyError(f"RSA key too weak ({bit_length} bits); minimum is {MIN_RSA_BITS}")
        if bit_length < 3072:
            warnings.append("Consider upgrading RSA-2048 keys to ssh-ed25519 or RSA-4096.")
    else:
        expected_curve, bit_length = ECDSA_CURVE_BITS[key_type]
        curve_bytes, offset = _read_wire_string(blob, offset)
        point_bytes, end = _read_wire_string(blob, offset)
        if curve_bytes.decode("ascii", errors="replace") != expected_curve:
            raise SshKeyError(f"ECDSA curve mismatch for {key_type}")
        if not point_bytes or point_bytes[0] != 0x04:
            raise SshKeyError("ECDSA public point must use uncompressed SEC1 format (0x04)")
        if end != len(blob):
            raise SshKeyError("Unexpected trailing bytes in ECDSA key blob")

    fp_ssh, fp_hex = compute_ssh_fingerprints(blob)
    canon_blob = base64.b64encode(blob).decode("ascii")
    return ParsedSshKey(
        key_type=key_type,
        blob_b64=canon_blob,
        fingerprint_sha256=fp_ssh,
        fingerprint_hex=fp_hex,
        bit_length=bit_length,
        comment=comment,
        warnings=warnings,
        normalized_line=f"{key_type} {canon_blob} {comment}",
    )


def normalize_ssh_scopes(scopes: Sequence[str] | None) -> list[str]:
    """Normalize and validate SSH key capability scopes."""
    items = list(scopes) if scopes is not None else ["git:read"]
    if not items:
        raise SshKeyError("At least one SSH key scope is required")
    normalized: list[str] = []
    for raw in items:
        val = str(raw).strip().lower()
        if val not in ALLOWED_SSH_SCOPES:
            raise SshKeyError(f"Unsupported SSH scope: {raw!r}")
        if val not in normalized:
            normalized.append(val)
    return sorted(normalized)


def build_restricted_command(
    *,
    shell_binary: str = "/usr/local/bin/anvilgit-ssh-shell",
    user_id: str,
    key_id: str,
    scopes: Sequence[str],
    is_agent_key: bool = False,
) -> str:
    """Synthesize a safe forced-command string for OpenSSH authorized_keys."""
    if not SAFE_UUID_ID_RE.fullmatch(user_id) or not SAFE_UUID_ID_RE.fullmatch(key_id):
        raise SshKeyError("Unsafe identifier characters in authorized_keys command parameters")
    if SHELL_META_RE.search(shell_binary) or not shell_binary.startswith("/"):
        raise SshKeyError(f"Invalid shell binary path: {shell_binary!r}")
    scope_csv = ",".join(normalize_ssh_scopes(scopes))
    agent_flag = " --agent" if is_agent_key else ""
    return f"{shell_binary} --user-id={user_id} --key-id={key_id} --scopes={scope_csv}{agent_flag}"


def build_authorized_keys_line(
    parsed_key: ParsedSshKey,
    *,
    user_id: str,
    key_id: str,
    scopes: Sequence[str],
    is_agent_key: bool = False,
    source_ip_cidr: str | None = None,
    shell_binary: str = "/usr/local/bin/anvilgit-ssh-shell",
) -> str:
    """Emit a hardened OpenSSH authorized_keys entry with forced command and forwarding disabled."""
    forced_cmd = build_restricted_command(
        shell_binary=shell_binary,
        user_id=user_id,
        key_id=key_id,
        scopes=scopes,
        is_agent_key=is_agent_key,
    )
    options = [
        f'command="{forced_cmd}"',
        "no-port-forwarding",
        "no-X11-forwarding",
        "no-agent-forwarding",
        "no-pty",
        "no-user-rc",
    ]
    if source_ip_cidr:
        if SHELL_META_RE.search(source_ip_cidr) or '"' in source_ip_cidr:
            raise SshKeyError(f"Invalid source CIDR restriction: {source_ip_cidr!r}")
        options.insert(1, f'from="{source_ip_cidr.strip()}"')
    return f"{','.join(options)} {parsed_key.key_type} {parsed_key.blob_b64} {parsed_key.comment}"


def parse_and_authorize_git_ssh_command(
    ssh_original_command: str,
    *,
    scopes: Sequence[str],
    allowed_orgs: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Validate SSH_ORIGINAL_COMMAND against strict Git verbs, traversal guards, and key scopes."""
    cmd = (ssh_original_command or "").strip()
    if not cmd or SHELL_META_RE.search(cmd):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsafe or empty SSH_ORIGINAL_COMMAND")
    match = GIT_SSH_CMD_RE.fullmatch(cmd)
    if not match:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Disallowed SSH command: {cmd[:64]!r}")
    verb = match.group("verb")
    raw_path = match.group("path").strip("/")
    extra = match.group("extra") or ""
    if ".." in raw_path.split("/") or not raw_path.endswith(".git"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid repository path in SSH command")
    segments = raw_path[:-4].split("/")
    if len(segments) != 2:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="SSH repository path must be org/repo.git")
    try:
        org = validate_repo_slug(segments[0], label="org")
        repo = validate_repo_slug(segments[1], label="repo")
    except TraversalBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if allowed_orgs is not None and org not in allowed_orgs:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Key not permitted for org '{org}'")

    scope_set = set(normalize_ssh_scopes(scopes))
    if verb == "git-upload-pack":
        required_scope = "git:read"
    elif verb == "git-receive-pack":
        required_scope = "git:write"
    else:
        required_scope = "lfs:transfer"
    allowed = required_scope in scope_set or (verb == "git-upload-pack" and "git:write" in scope_set)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Key missing required scope '{required_scope}' for '{verb}'",
        )
    return {
        "allowed": True,
        "verb": verb,
        "org": org,
        "repo": repo,
        "mode": extra or ("write" if verb == "git-receive-pack" else "read"),
        "required_scope": required_scope,
    }


def generate_verification_challenge(*, key_fingerprint_hex: str, secret: str) -> dict[str, str]:
    """Generate a deterministic HMAC-protected challenge token for SSH key ownership proof."""
    nonce = secrets.token_hex(16)
    msg = f"anvilgit-ssh-verify:{key_fingerprint_hex}:{nonce}"
    sig = hmac.new(secret.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()
    return {"nonce": nonce, "message": msg, "expected_hmac": sig}


def verify_challenge_response(
    *,
    key_fingerprint_hex: str,
    nonce: str,
    supplied_hmac: str,
    secret: str,
) -> bool:
    """Constant-time verification of challenge HMAC response."""
    msg = f"anvilgit-ssh-verify:{key_fingerprint_hex}:{nonce}"
    expected = hmac.new(secret.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, (supplied_hmac or "").strip().lower())


def is_key_usable(
    *,
    state: str,
    expires_at: datetime | None,
    now: datetime | None = None,
) -> tuple[bool, str]:
    """Determine if a key is currently eligible for SSH authentication."""
    if state != "active":
        return False, f"state={state}"
    if expires_at is not None:
        anchor = now or datetime.now(timezone.utc)
        exp = expires_at if expires_at.tzinfo is not None else expires_at.replace(tzinfo=timezone.utc)
        if exp <= anchor:
            return False, "expired"
    return True, "ok"


def render_authorized_keys_bundle(records: Sequence[SshKeyRecord], *, now: datetime | None = None) -> tuple[str, list[str]]:
    """Render complete authorized_keys content for active non-expired keys."""
    lines: list[str] = []
    skipped_codes: list[str] = []
    for rec in sorted(records, key=lambda r: r.key_code):
        usable, _ = is_key_usable(state=rec.state, expires_at=rec.expires_at, now=now)
        if not usable:
            skipped_codes.append(rec.key_code)
            continue
        parsed = parse_ssh_public_key(rec.public_key)
        lines.append(
            build_authorized_keys_line(
                parsed,
                user_id=rec.user_id or rec.org_id,
                key_id=rec.key_code,
                scopes=rec.scopes_json or ["git:read"],
                is_agent_key=rec.is_agent_key,
            )
        )
    return ("\n".join(lines) + ("\n" if lines else "")), skipped_codes


def detect_authorized_keys_drift(expected_bundle: str, live_file_text: str) -> dict[str, Any]:
    """Compare desired authorized_keys bundle against live disk contents."""
    expected_lines = {ln.strip() for ln in expected_bundle.splitlines() if ln.strip() and not ln.startswith("#")}
    live_lines = {ln.strip() for ln in live_file_text.splitlines() if ln.strip() and not ln.startswith("#")}
    missing = sorted(expected_lines - live_lines)
    extra = sorted(live_lines - expected_lines)
    return {
        "in_sync": not missing and not extra,
        "missing_count": len(missing),
        "extra_count": len(extra),
        "missing_lines": missing,
        "extra_lines": extra,
    }


def make_synthetic_ed25519_key(seed_label: str, *, comment: str = "demo@anvil-labs") -> str:
    """Build a syntactically valid RFC 4251 ssh-ed25519 public key from deterministic seed material (tests/seed only)."""
    key_type = b"ssh-ed25519"
    pub_bytes = hashlib.sha256(seed_label.encode("utf-8")).digest()
    wire = struct.pack(">I", len(key_type)) + key_type + struct.pack(">I", len(pub_bytes)) + pub_bytes
    b64 = base64.b64encode(wire).decode("ascii")
    return f"ssh-ed25519 {b64} {sanitize_ssh_comment(comment)}"


def register_ssh_key(
    session: Session,
    *,
    org_id: str,
    user_id: str | None,
    key_code: str,
    title: str,
    public_key: str,
    scopes: Sequence[str] = ("git:read", "git:write"),
    is_agent_key: bool = False,
    is_signing_key: bool = False,
    expires_at: datetime | None = None,
) -> SshKeyRecord:
    """Parse, fingerprint, enforce uniqueness, and store a new SshKeyRecord."""
    parsed = parse_ssh_public_key(public_key)
    norm_scopes = normalize_ssh_scopes(scopes)
    dup = session.execute(
        select(SshKeyRecord).where(SshKeyRecord.fingerprint_sha256 == parsed.fingerprint_hex)
    ).scalar_one_or_none()
    if dup is not None:
        raise SshKeyError(f"SSH key fingerprint already registered ({parsed.fingerprint_sha256})", status_code=409)
    forced_cmd = build_restricted_command(
        user_id=user_id or org_id,
        key_id=key_code,
        scopes=norm_scopes,
        is_agent_key=is_agent_key,
    )
    row = SshKeyRecord(
        org_id=org_id,
        user_id=user_id,
        key_code=key_code,
        title=title[:160],
        key_type=parsed.key_type,
        public_key=parsed.normalized_line,
        fingerprint_sha256=parsed.fingerprint_hex,
        comment=parsed.comment,
        bit_length=parsed.bit_length,
        scopes_json=norm_scopes,
        authorized_command=forced_cmd,
        is_agent_key=is_agent_key,
        is_signing_key=is_signing_key,
        state="active",
        expires_at=expires_at,
    )
    session.add(row)
    session.flush()
    return row


def revoke_ssh_key(session: Session, *, key_row: SshKeyRecord, reason: str = "manual_revocation") -> SshKeyRecord:
    """Transition an SSH key into irreversible revoked state."""
    allowed = SSH_STATE_TRANSITIONS.get(key_row.state, frozenset())
    if "revoked" not in allowed:
        raise SshKeyError(f"SSH key '{key_row.key_code}' cannot be revoked from state '{key_row.state}'", status_code=409)
    key_row.state = "revoked"
    key_row.revoked_at = datetime.now(timezone.utc)
    key_row.revoke_reason = (reason or "manual_revocation")[:240]
    session.flush()
    return key_row


def summarize_key_inventory(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Summarize SSH key distribution across algorithm, state, and agent/human ownership."""
    by_type: dict[str, int] = {}
    by_state: dict[str, int] = {}
    agent_keys = 0
    signing_keys = 0
    for rec in records:
        ktype = str(rec.get("key_type", "unknown"))
        st = str(rec.get("state", "unknown"))
        by_type[ktype] = by_type.get(ktype, 0) + 1
        by_state[st] = by_state.get(st, 0) + 1
        if rec.get("is_agent_key"):
            agent_keys += 1
        if rec.get("is_signing_key"):
            signing_keys += 1
    return {
        "total": len(records),
        "agent_keys": agent_keys,
        "signing_keys": signing_keys,
        "by_type": by_type,
        "by_state": by_state,
    }


SSHSIG_BEGIN = "-----BEGIN SSH SIGNATURE-----"
SSHSIG_END = "-----END SSH SIGNATURE-----"
SSHSIG_MAGIC = b"SSHSIG"


def parse_sshsig_armor(armored_signature: str, *, expected_namespace: str = "git") -> dict[str, Any]:
    """Parse and structurally verify an OpenSSH SSHSIG armored commit signature block."""
    raw = (armored_signature or "").replace("\r\n", "\n").strip()
    if not raw.startswith(SSHSIG_BEGIN) or not raw.endswith(SSHSIG_END):
        raise SshKeyError("Invalid SSHSIG armor delimiters")
    inner_lines = [
        ln.strip()
        for ln in raw.splitlines()[1:-1]
        if ln.strip()
    ]
    if not inner_lines:
        raise SshKeyError("Empty SSHSIG base64 payload")
    try:
        blob = base64.b64decode("".join(inner_lines).encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError) as exc:
        raise SshKeyError("Corrupted SSHSIG base64 encoding") from exc
    if not blob.startswith(SSHSIG_MAGIC):
        raise SshKeyError("Missing SSHSIG magic preamble")
    offset = len(SSHSIG_MAGIC)
    if offset + 4 > len(blob):
        raise SshKeyError("Truncated SSHSIG version header")
    (version,) = struct.unpack(">I", blob[offset : offset + 4])
    if version != 1:
        raise SshKeyError(f"Unsupported SSHSIG version: {version}")
    offset += 4
    pubkey_blob, offset = _read_wire_string(blob, offset)
    namespace_raw, offset = _read_wire_string(blob, offset)
    _reserved, offset = _read_wire_string(blob, offset)
    hash_alg_raw, offset = _read_wire_string(blob, offset)
    sig_blob, offset = _read_wire_string(blob, offset)

    namespace = namespace_raw.decode("ascii", errors="replace")
    hash_alg = hash_alg_raw.decode("ascii", errors="replace")
    if expected_namespace and namespace != expected_namespace:
        raise SshKeyError(f"SSHSIG namespace mismatch: expected '{expected_namespace}', got '{namespace}'")
    if hash_alg not in ("sha256", "sha512"):
        raise SshKeyError(f"Weak or unsupported SSHSIG hash algorithm: {hash_alg!r}")
    if not sig_blob:
        raise SshKeyError("Empty SSHSIG signature blob")
    pub_type_raw, _ = _read_wire_string(pubkey_blob, 0)
    pub_type = pub_type_raw.decode("ascii", errors="replace")
    if pub_type not in SUPPORTED_KEY_TYPES:
        raise SshKeyError(f"Unsupported SSHSIG signer key type: {pub_type!r}")
    fp_ssh, fp_hex = compute_ssh_fingerprints(pubkey_blob)
    return {
        "valid_structure": True,
        "version": version,
        "namespace": namespace,
        "hash_algorithm": hash_alg,
        "signer_key_type": pub_type,
        "signer_fingerprint_sha256": fp_ssh,
        "signer_fingerprint_hex": fp_hex,
        "signature_bytes": len(sig_blob),
        "trailing_bytes": len(blob) - offset,
    }


def build_ssh_config_snippet(
    *,
    host_alias: str = "anvilgit.local",
    hostname: str = "127.0.0.1",
    port: int = 2222,
    user: str = "git",
    identity_file: str = "~/.ssh/id_ed25519_anvil",
) -> str:
    """Generate a hardened OpenSSH client config snippet pinned to modern algorithms."""
    clean_alias = sanitize_ssh_comment(host_alias)
    clean_host = sanitize_ssh_comment(hostname)
    clean_user = sanitize_ssh_comment(user)
    if port < 1 or port > 65535:
        raise SshKeyError(f"Invalid SSH port: {port}")
    if SHELL_META_RE.search(identity_file):
        raise SshKeyError(f"Unsafe identity file path: {identity_file!r}")
    return (
        f"Host {clean_alias}\n"
        f"  HostName {clean_host}\n"
        f"  Port {port}\n"
        f"  User {clean_user}\n"
        f"  IdentityFile {identity_file}\n"
        f"  IdentitiesOnly yes\n"
        f"  PubkeyAcceptedAlgorithms ssh-ed25519,ecdsa-sha2-nistp256,rsa-sha2-512\n"
        f"  StrictHostKeyChecking accept-new\n"
    )


def rotate_ssh_key(
    session: Session,
    *,
    old_key: SshKeyRecord,
    new_key_code: str,
    new_title: str,
    new_public_key: str,
    reason: str = "scheduled_rotation",
) -> dict[str, Any]:
    """Atomically register a replacement SSH key preserving scopes and revoke the predecessor."""
    if old_key.state == "revoked":
        raise SshKeyError(f"Cannot rotate already revoked key '{old_key.key_code}'", status_code=409)
    replacement = register_ssh_key(
        session,
        org_id=old_key.org_id,
        user_id=old_key.user_id,
        key_code=new_key_code,
        title=new_title,
        public_key=new_public_key,
        scopes=old_key.scopes_json or ["git:read"],
        is_agent_key=old_key.is_agent_key,
        is_signing_key=old_key.is_signing_key,
    )
    revoke_ssh_key(session, key_row=old_key, reason=f"{reason}:replaced_by:{replacement.key_code}")
    return {
        "revoked_key_code": old_key.key_code,
        "revoked_fingerprint": old_key.fingerprint_sha256,
        "new_key_code": replacement.key_code,
        "new_fingerprint": replacement.fingerprint_sha256,
        "scopes": replacement.scopes_json,
    }


def expire_overdue_ssh_keys(session: Session, *, now: datetime | None = None) -> list[str]:
    """Mark active SSH keys whose expires_at timestamp has passed as expired."""
    anchor = now or datetime.now(timezone.utc)
    rows = session.execute(select(SshKeyRecord).where(SshKeyRecord.state == "active")).scalars().all()
    expired_codes: list[str] = []
    for row in rows:
        if row.expires_at is None:
            continue
        exp = row.expires_at if row.expires_at.tzinfo is not None else row.expires_at.replace(tzinfo=timezone.utc)
        if exp <= anchor:
            row.state = "expired"
            expired_codes.append(row.key_code)
    if expired_codes:
        session.flush()
    return sorted(expired_codes)
