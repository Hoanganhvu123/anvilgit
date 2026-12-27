"""Security primitives: password hashing, PyJWT HS256 + JTI revocation, API keys, HMAC, and strict SSRF guard."""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import re
import secrets
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import unquote, urlsplit

import jwt
from fastapi import HTTPException, status

from anvilgit_base.config import get_settings

_REVOKED_JTIS_LOCK = threading.Lock()
_REVOKED_JTIS: dict[str, float] = {}

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "metadata.aws",
        "instance-data",
        "kubernetes.default",
        "kubernetes.default.svc",
    }
)

_BLOCKED_NETWORKS = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("::ffff:0:0/96"),
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("100::/64"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fd00:ec2::/32"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("ff00::/8"),
)

_OBFUSCATED_IPV4_PART_RE = re.compile(r"^(?:0[xX][0-9a-fA-F]+|0[0-7]+|[0-9]+)$")
_CONTROL_OR_CRLF_RE = re.compile(r"[\x00-\x1f\x7f]")


def utc_now() -> datetime:
    """Return timezone-aware current UTC datetime."""
    return datetime.now(timezone.utc)


def hash_password(password: str, *, iterations: int | None = None) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    if not password:
        raise ValueError("Password must not be empty")
    rounds = iterations or get_settings().pbkdf2_iterations
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    salt_b64 = base64.urlsafe_b64encode(salt).decode("ascii")
    dig_b64 = base64.urlsafe_b64encode(digest).decode("ascii")
    return f"pbkdf2_sha256${rounds}${salt_b64}${dig_b64}"


def verify_password(password: str, encoded: str) -> bool:
    """Verify plaintext password against stored PBKDF2-HMAC-SHA256 string."""
    try:
        scheme, rounds_s, salt_b64, expected_b64 = encoded.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        rounds = int(rounds_s)
        if rounds < 10_000:
            return False
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(expected_b64.encode("ascii"))
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return hmac.compare_digest(actual, expected)


def hash_api_key(raw_key: str) -> str:
    """Compute SHA-256 hex digest for API key storage and lookup."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_api_key(prefix: str | None = None) -> tuple[str, str, str]:
    """Generate (raw_key, key_prefix, sha256_hash) for an API key."""
    pfx = prefix or get_settings().api_key_prefix
    token = secrets.token_urlsafe(32)
    raw = f"{pfx}{token}"
    display_prefix = raw[: len(pfx) + 8]
    return raw, display_prefix, hash_api_key(raw)


def verify_api_key_hash(raw_key: str, expected_hash: str) -> bool:
    """Constant-time compare SHA-256 digest of a raw API key."""
    return hmac.compare_digest(hash_api_key(raw_key), expected_hash)


def compute_hmac_sha256(secret: str, payload: bytes) -> str:
    """Compute lowercase HMAC-SHA256 hex signature."""
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def verify_hmac_sha256(secret: str, payload: bytes, signature: str) -> bool:
    """Constant-time verify HMAC-SHA256 signature (accepts optional sha256= prefix)."""
    candidate = signature.strip()
    if candidate.startswith("sha256="):
        candidate = candidate[7:]
    expected = compute_hmac_sha256(secret, payload)
    return hmac.compare_digest(expected, candidate.lower())


def revoke_jti(jti: str, exp_timestamp: float | None = None) -> None:
    """Add a JWT ID to the revocation registry."""
    if not jti:
        return
    expiry = exp_timestamp if exp_timestamp is not None else (utc_now().timestamp() + 86_400)
    now_ts = utc_now().timestamp()
    with _REVOKED_JTIS_LOCK:
        stale = [k for k, v in _REVOKED_JTIS.items() if v < now_ts]
        for k in stale:
            _REVOKED_JTIS.pop(k, None)
        _REVOKED_JTIS[jti] = expiry


def is_jti_revoked(jti: str) -> bool:
    """Return True if the JWT ID has been revoked."""
    if not jti:
        return True
    with _REVOKED_JTIS_LOCK:
        exp_ts = _REVOKED_JTIS.get(jti)
        if exp_ts is None:
            return False
        if exp_ts < utc_now().timestamp():
            _REVOKED_JTIS.pop(jti, None)
            return False
        return True


def clear_revoked_jtis() -> None:
    """Clear in-memory JTI revocation registry (intended for tests)."""
    with _REVOKED_JTIS_LOCK:
        _REVOKED_JTIS.clear()


def create_access_token(
    subject: str,
    *,
    org_id: str | None = None,
    role: str = "developer",
    email: str | None = None,
    expires_minutes: int | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Issue a signed HS256 JWT with a unique JTI."""
    settings = get_settings()
    now = utc_now()
    ttl = settings.jwt_expire_minutes if expires_minutes is None else expires_minutes
    exp = now + timedelta(minutes=ttl)
    jti = str(uuid.uuid4())
    claims: dict[str, Any] = {
        "sub": subject,
        "jti": jti,
        "role": role,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    if org_id is not None:
        claims["org_id"] = org_id
    if email is not None:
        claims["email"] = email
    if extra_claims:
        for key, value in extra_claims.items():
            if key not in {"sub", "jti", "iss", "aud", "iat", "exp"}:
                claims[key] = value
    token = jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, claims


def decode_access_token(token: str, *, check_revocation: bool = True) -> dict[str, Any]:
    """Decode and validate HS256 JWT signature, expiry, issuer, audience, and revocation."""
    settings = get_settings()
    if not token or token.count(".") != 2:
        raise ValueError("Malformed JWT token")
    claims = jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[settings.jwt_algorithm],
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
        options={"require": ["sub", "exp", "iat", "jti"]},
    )
    if check_revocation and is_jti_revoked(str(claims.get("jti", ""))):
        raise ValueError("Token has been revoked")
    return claims


def _parse_obfuscated_ipv4_numeric(host: str) -> bool:
    """Detect decimal, hex, octal, or shorthand IPv4 host representations."""
    stripped = host.rstrip(".")
    if not stripped:
        return True
    parts = stripped.split(".")
    if len(parts) > 4:
        return False
    if not all(_OBFUSCATED_IPV4_PART_RE.match(p) for p in parts):
        return False
    if len(parts) < 4:
        return True
    for p in parts:
        if p.lower().startswith("0x"):
            return True
        if len(p) > 1 and p.startswith("0"):
            return True
    return False


def _is_ip_blocked(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str | None:
    """Return block reason if IP falls inside any disallowed range."""
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return "IPv4-mapped IPv6 address (::ffff:*) is blocked"
    for net in _BLOCKED_NETWORKS:
        if addr in net:
            return f"IP address falls in blocked network {net}"
    if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_multicast or addr.is_unspecified:
        return "Non-public IP address is blocked"
    return None


def check_ssrf_url(raw_url: str, *, allow_http: bool = True) -> tuple[bool, str]:
    """Validate outbound webhook/mirror URL against SSRF vectors without performing DNS egress."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        return False, "URL must be a non-empty string"
    if _CONTROL_OR_CRLF_RE.search(raw_url) or "\\" in raw_url:
        return False, "URL contains forbidden control characters, CRLF, or backslashes"
    if any(ch.isspace() for ch in raw_url.strip()):
        return False, "URL contains embedded whitespace"
    decoded_once = unquote(raw_url)
    if _CONTROL_OR_CRLF_RE.search(decoded_once):
        return False, "Percent-encoded control characters or CRLF detected"
    try:
        parsed = urlsplit(raw_url.strip())
    except ValueError:
        return False, "Malformed URL syntax"

    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    scheme = parsed.scheme.lower()
    if scheme not in allowed_schemes:
        return False, f"Disallowed URL scheme '{scheme or '<empty>'}'"
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return False, "Embedded URL credentials are forbidden"
    if not parsed.netloc or not parsed.hostname:
        return False, "URL hostname is missing"

    try:
        port = parsed.port
    except ValueError:
        return False, "Invalid URL port"
    if port is not None and (port < 1 or port > 65535):
        return False, "URL port out of range"

    host = parsed.hostname.lower().strip()
    if "%" in host:
        return False, "IPv6 zone identifier is forbidden"
    normalized_host = host.rstrip(".")
    if not normalized_host:
        return False, "Empty hostname after normalization"
    if normalized_host in _BLOCKED_HOSTNAMES or normalized_host.endswith(
        (".localhost", ".local", ".internal", ".home.arpa")
    ):
        return False, f"Hostname '{normalized_host}' is blocked"

    if ":" in normalized_host:
        try:
            ipv6 = ipaddress.IPv6Address(normalized_host)
        except ValueError:
            return False, "Malformed IPv6 literal"
        reason = _is_ip_blocked(ipv6)
        if reason:
            return False, reason
        return True, "ok"

    try:
        ipv4 = ipaddress.IPv4Address(normalized_host)
    except ValueError:
        if _parse_obfuscated_ipv4_numeric(normalized_host):
            return False, "Obfuscated decimal/hex/octal/shorthand IPv4 literal is blocked"
        if normalized_host.startswith("[") or normalized_host.endswith("]"):
            return False, "Malformed bracketed host"
        if ".." in normalized_host or not re.match(r"^[a-z0-9.-]+$", normalized_host):
            return False, "Invalid hostname characters"
        return True, "ok"

    reason = _is_ip_blocked(ipv4)
    if reason:
        return False, reason
    if _parse_obfuscated_ipv4_numeric(host):
        return False, "Obfuscated IPv4 literal is blocked"
    return True, "ok"


def validate_ssrf_url(raw_url: str, *, allow_http: bool = True) -> str:
    """Validate outbound URL or raise HTTP 400 on any SSRF/syntax violation."""
    ok, reason = check_ssrf_url(raw_url, allow_http=allow_http)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Blocked unsafe URL: {reason}",
        )
    return raw_url.strip()


def validate_slug(value: str, *, label: str = "slug") -> str:
    """Validate URL-safe repository/org slug."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", value or "") or ".." in value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label}: must match safe slug pattern",
        )
    return value
