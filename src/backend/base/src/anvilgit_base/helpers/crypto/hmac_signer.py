"""HMAC-SHA256/SHA512 webhook signer, replay guards, key rotation windows, and HKDF derivation."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from anvilgit_base.security import compute_hmac_sha256

HEADER_SIGNATURE_256 = "X-AnvilGit-Signature-256"
HEADER_SIGNATURE_512 = "X-AnvilGit-Signature-512"
HEADER_TIMESTAMP = "X-AnvilGit-Timestamp"
HEADER_DELIVERY = "X-AnvilGit-Delivery"
HEADER_KEY_ID = "X-AnvilGit-Key-Id"
HEADER_NONCE = "X-AnvilGit-Nonce"

SUPPORTED_ALGORITHMS = ("sha256", "sha512")
VALID_KEY_STATUSES = frozenset({"active", "previous", "grace", "revoked"})
_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")
_SIG_TOKEN_RE = re.compile(r"^\s*([a-zA-Z0-9_-]+)\s*=\s*([0-9a-fA-F]+)\s*$")
_DIGEST_LEN = {"sha256": 32, "sha512": 64}


class SignatureError(ValueError):
    """Raised on malformed HMAC signature headers, inputs, or unsupported algorithms."""


class SignatureExpiredError(SignatureError):
    """Raised when a signed timestamp falls outside the replay tolerance window."""


class KeyDerivationError(SignatureError):
    """Raised when HKDF parameters violate RFC 5869 constraints."""


@dataclass(frozen=True)
class SecretKeySpec:
    """Versioned signing secret participating in rotation and grace windows."""

    key_id: str
    secret: str
    algorithm: str = "sha256"
    status: str = "active"
    not_before: float | None = None
    not_after: float | None = None
    grace_until: float | None = None

    def __post_init__(self) -> None:
        if not self.key_id or not self.key_id.strip():
            raise SignatureError("SecretKeySpec.key_id must be non-empty")
        if not self.secret:
            raise SignatureError("SecretKeySpec.secret must be non-empty")
        if self.algorithm not in SUPPORTED_ALGORITHMS:
            raise SignatureError(f"Unsupported HMAC algorithm: {self.algorithm!r}")
        if self.status not in VALID_KEY_STATUSES:
            raise SignatureError(f"Invalid key status: {self.status!r}")


@dataclass(frozen=True)
class DerivedKeyBundle:
    """Metadata and hex key produced by RFC 5869 HKDF derivation."""

    master_key_id: str
    info: str
    salt_hex: str
    key_hex: str
    length: int
    algorithm: str


@dataclass(frozen=True)
class SignedRequestEnvelope:
    """Signed header set and metadata produced for outbound webhook/API delivery."""

    headers: dict[str, str]
    timestamp: int
    delivery_id: str
    nonce: str
    key_id: str
    algorithm: str
    signature_header: str
    raw_digest: str


@dataclass(frozen=True)
class VerificationOutcome:
    """Structured result of verifying an incoming HMAC-signed request."""

    valid: bool
    reason: str
    matched_key_id: str | None = None
    key_status: str | None = None
    algorithm: str = "sha256"
    timestamp: int | None = None
    age_seconds: float | None = None
    delivery_id: str | None = None
    nonce: str | None = None
    used_rotation_grace: bool = False
    diagnostics: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class BatchVerificationItem:
    """One signed message submitted for constant-time batch verification."""

    item_id: str
    payload: bytes
    headers: Mapping[str, str]
    method: str = ""
    path: str = ""


@dataclass(frozen=True)
class BatchVerificationReport:
    """Aggregate summary for a batch of HMAC signature verifications."""

    total: int
    passed: int
    failed: int
    grace_hits: int
    outcomes: dict[str, VerificationOutcome]


def _resolve_hashlib(algorithm: str) -> tuple[Any, int]:
    """Resolve hashlib constructor and digest byte size for allowed HMAC algorithms."""
    alg = algorithm.lower().strip()
    if alg == "sha256":
        return hashlib.sha256, _DIGEST_LEN["sha256"]
    if alg == "sha512":
        return hashlib.sha512, _DIGEST_LEN["sha512"]
    raise SignatureError(f"Unsupported algorithm {algorithm!r}; expected one of {SUPPORTED_ALGORITHMS}")


def _header_lookup(headers: Mapping[str, str], target: str) -> str | None:
    """Perform case-insensitive HTTP header lookup."""
    needle = target.lower()
    for k, v in headers.items():
        if k.lower() == needle:
            return v
    return None


def hkdf_extract(salt: bytes, ikm: bytes, *, algorithm: str = "sha256") -> bytes:
    """RFC 5869 HKDF-Extract using HMAC-SHA256 or HMAC-SHA512."""
    digest_fn, hash_len = _resolve_hashlib(algorithm)
    if not ikm:
        raise KeyDerivationError("HKDF input keying material (ikm) must not be empty")
    effective_salt = salt if salt else b"\x00" * hash_len
    return hmac.new(effective_salt, ikm, digest_fn).digest()


def hkdf_expand(prk: bytes, info: bytes, length: int, *, algorithm: str = "sha256") -> bytes:
    """RFC 5869 HKDF-Expand producing length bytes of derived key material."""
    digest_fn, hash_len = _resolve_hashlib(algorithm)
    if length <= 0 or length > 255 * hash_len:
        raise KeyDerivationError(f"HKDF output length {length} outside [1, {255 * hash_len}]")
    if len(prk) < hash_len:
        raise KeyDerivationError(f"HKDF PRK length {len(prk)} shorter than hash length {hash_len}")
    blocks: list[bytes] = []
    previous = b""
    counter = 1
    generated = 0
    while generated < length:
        mac = hmac.new(prk, previous + info + bytes([counter]), digest_fn).digest()
        blocks.append(mac)
        previous = mac
        generated += len(mac)
        counter += 1
    return b"".join(blocks)[:length]


def hkdf_derive(
    ikm: bytes,
    *,
    salt: bytes = b"",
    info: bytes = b"",
    length: int = 32,
    algorithm: str = "sha256",
) -> bytes:
    """Derive cryptographically separated subkey bytes via HKDF (RFC 5869)."""
    prk = hkdf_extract(salt, ikm, algorithm=algorithm)
    return hkdf_expand(prk, info, length, algorithm=algorithm)


def derive_scoped_signing_key(
    master_secret: str | bytes,
    scope: str,
    *,
    key_id: str = "master",
    salt: bytes | None = None,
    length: int = 32,
    algorithm: str = "sha256",
) -> DerivedKeyBundle:
    """Derive a domain-scoped webhook or API signing key from a master secret."""
    if not scope or not scope.strip():
        raise KeyDerivationError("Derivation scope must be non-empty")
    raw_ikm = master_secret.encode("utf-8") if isinstance(master_secret, str) else master_secret
    used_salt = salt if salt is not None else hashlib.sha256(f"anvilgit:salt:{key_id}".encode("utf-8")).digest()
    info_bytes = f"anvilgit:hmac-key:v1:{scope.strip()}".encode("utf-8")
    derived = hkdf_derive(raw_ikm, salt=used_salt, info=info_bytes, length=length, algorithm=algorithm)
    return DerivedKeyBundle(
        master_key_id=key_id,
        info=info_bytes.decode("utf-8"),
        salt_hex=used_salt.hex(),
        key_hex=derived.hex(),
        length=length,
        algorithm=algorithm.lower(),
    )


def generate_nonce(nbytes: int = 16) -> str:
    """Generate a cryptographically random URL-safe hex nonce."""
    if nbytes < 8 or nbytes > 64:
        raise SignatureError("Nonce byte length must be between 8 and 64")
    return secrets.token_hex(nbytes)


def generate_delivery_id(prefix: str = "dlv") -> str:
    """Generate a unique delivery identifier suitable for idempotency tracking."""
    clean_prefix = re.sub(r"[^a-zA-Z0-9_-]", "", prefix) or "dlv"
    return f"{clean_prefix}_{uuid.uuid4().hex}"


def generate_signing_secret(nbytes: int = 32, *, prefix: str = "whsec_") -> str:
    """Generate a high-entropy webhook signing secret."""
    if nbytes < 16 or nbytes > 128:
        raise SignatureError("Signing secret length must be between 16 and 128 bytes")
    return f"{prefix}{secrets.token_urlsafe(nbytes)}"


def build_canonical_signing_message(
    payload: bytes,
    timestamp: int,
    *,
    delivery_id: str = "",
    nonce: str = "",
    method: str = "",
    path: str = "",
) -> bytes:
    """Construct canonical HMAC signing input binding timestamp, delivery metadata, and body."""
    if not isinstance(payload, (bytes, bytearray)):
        raise SignatureError("Signing payload must be bytes")
    header_parts = [
        "v1",
        str(int(timestamp)),
        delivery_id.strip(),
        nonce.strip(),
        method.upper().strip(),
        path.strip(),
    ]
    prefix = ".".join(header_parts).encode("utf-8")
    return prefix + b"." + bytes(payload)


def compute_signature(secret: str | bytes, message: bytes, *, algorithm: str = "sha256") -> str:
    """Compute lowercase hexadecimal HMAC-SHA256 or HMAC-SHA512 digest."""
    alg = algorithm.lower().strip()
    if alg == "sha256" and isinstance(secret, str):
        return compute_hmac_sha256(secret, message)
    digest_fn, _ = _resolve_hashlib(alg)
    secret_bytes = secret.encode("utf-8") if isinstance(secret, str) else bytes(secret)
    return hmac.new(secret_bytes, message, digest_fn).hexdigest()


def parse_signature_header(header_value: str) -> list[tuple[str, str]]:
    """Parse single or comma-separated algorithm=hex signature header tokens."""
    if not isinstance(header_value, str) or not header_value.strip():
        raise SignatureError("Signature header is empty")
    parsed: list[tuple[str, str]] = []
    for chunk in header_value.split(","):
        if not chunk.strip():
            continue
        match = _SIG_TOKEN_RE.match(chunk)
        if not match:
            raise SignatureError(f"Malformed signature token: {chunk.strip()!r}")
        scheme = match.group(1).lower()
        digest = match.group(2).lower()
        if len(digest) % 2 != 0 or not _HEX_RE.match(digest):
            raise SignatureError(f"Invalid hexadecimal digest in signature token for scheme {scheme!r}")
        parsed.append((scheme, digest))
    if not parsed:
        raise SignatureError("Signature header contains no valid tokens")
    return parsed


def build_signed_headers(
    secret: str | bytes,
    payload: bytes,
    *,
    key_id: str = "primary",
    algorithm: str = "sha256",
    timestamp: int | None = None,
    delivery_id: str | None = None,
    nonce: str | None = None,
    include_canonical_context: bool = True,
    method: str = "",
    path: str = "",
    extra_headers: Mapping[str, str] | None = None,
) -> SignedRequestEnvelope:
    """Sign an outbound payload and assemble AnvilGit canonical authentication headers."""
    alg = algorithm.lower().strip()
    _resolve_hashlib(alg)
    ts = int(time.time()) if timestamp is None else int(timestamp)
    dlv = delivery_id if delivery_id is not None else generate_delivery_id()
    nc = nonce if nonce is not None else generate_nonce(16)
    message = (
        build_canonical_signing_message(payload, ts, delivery_id=dlv, nonce=nc, method=method, path=path)
        if include_canonical_context
        else bytes(payload)
    )
    digest = compute_signature(secret, message, algorithm=alg)
    header_name = HEADER_SIGNATURE_256 if alg == "sha256" else HEADER_SIGNATURE_512
    sig_value = f"{alg}={digest}"
    headers: dict[str, str] = {
        header_name: sig_value,
        HEADER_TIMESTAMP: str(ts),
        HEADER_DELIVERY: dlv,
        HEADER_KEY_ID: key_id,
        HEADER_NONCE: nc,
    }
    if extra_headers:
        for k, v in extra_headers.items():
            if k.lower() not in {h.lower() for h in headers}:
                headers[k] = v
    return SignedRequestEnvelope(
        headers=headers,
        timestamp=ts,
        delivery_id=dlv,
        nonce=nc,
        key_id=key_id,
        algorithm=alg,
        signature_header=sig_value,
        raw_digest=digest,
    )


def evaluate_key_window(key: SecretKeySpec, now_ts: float) -> tuple[bool, bool, str]:
    """Evaluate whether a signing key is currently usable, in grace window, or expired/revoked."""
    if key.status == "revoked":
        return False, False, "key_revoked"
    if key.not_before is not None and now_ts < key.not_before:
        return False, False, "key_not_yet_valid"
    if key.not_after is not None and now_ts > key.not_after:
        if key.grace_until is not None and now_ts <= key.grace_until:
            return True, True, "key_in_expiry_grace"
        return False, False, "key_expired"
    if key.status == "grace":
        if key.grace_until is not None and now_ts > key.grace_until:
            return False, False, "grace_window_expired"
        return True, True, "key_grace_active"
    if key.status == "previous":
        if key.grace_until is not None and now_ts > key.grace_until:
            return False, False, "previous_window_expired"
        return True, True, "key_previous_active"
    return True, False, "key_active"


def _select_signature_header(headers: Mapping[str, str]) -> tuple[str, str] | tuple[None, None]:
    """Pick the strongest supported AnvilGit signature header present in headers."""
    sig512 = _header_lookup(headers, HEADER_SIGNATURE_512)
    if sig512:
        return "sha512", sig512
    sig256 = _header_lookup(headers, HEADER_SIGNATURE_256)
    if sig256:
        return "sha256", sig256
    return None, None


def verify_signature_with_keys(
    payload: bytes,
    headers: Mapping[str, str],
    keys: Sequence[SecretKeySpec],
    *,
    tolerance_seconds: int = 300,
    max_future_skew_seconds: int = 60,
    now_ts: float | None = None,
    seen_nonces: set[str] | None = None,
    seen_deliveries: set[str] | None = None,
    require_canonical_context: bool = True,
    method: str = "",
    path: str = "",
    allow_raw_body_fallback: bool = False,
) -> VerificationOutcome:
    """Verify HMAC signature headers with replay protection, key rotation, and constant-time checks."""
    diagnostics: list[str] = []
    ref_now = time.time() if now_ts is None else float(now_ts)
    if not keys:
        return VerificationOutcome(False, "no_keys_configured", diagnostics=("key ring is empty",))

    alg, raw_sig_header = _select_signature_header(headers)
    if not alg or not raw_sig_header:
        return VerificationOutcome(False, "missing_signature_header", diagnostics=("expected X-AnvilGit-Signature-256 or -512",))

    try:
        tokens = parse_signature_header(raw_sig_header)
    except SignatureError as exc:
        return VerificationOutcome(False, "malformed_signature_header", algorithm=alg, diagnostics=(str(exc),))

    expected_hex_len = _DIGEST_LEN[alg] * 2
    candidate_digests = [d for scheme, d in tokens if scheme == alg and len(d) == expected_hex_len]
    if not candidate_digests:
        diagnostics.append(f"no token matching {alg} with length {expected_hex_len}")
        return VerificationOutcome(False, "signature_algorithm_mismatch", algorithm=alg, diagnostics=tuple(diagnostics))

    ts_raw = _header_lookup(headers, HEADER_TIMESTAMP)
    dlv = _header_lookup(headers, HEADER_DELIVERY) or ""
    nonce = _header_lookup(headers, HEADER_NONCE) or ""
    claimed_kid = _header_lookup(headers, HEADER_KEY_ID)

    parsed_ts: int | None = None
    age_s: float | None = None
    if require_canonical_context or ts_raw is not None:
        if not ts_raw or not re.fullmatch(r"-?[0-9]+", ts_raw.strip()):
            return VerificationOutcome(False, "missing_or_invalid_timestamp", algorithm=alg, delivery_id=dlv or None, nonce=nonce or None)
        parsed_ts = int(ts_raw.strip())
        age_s = ref_now - float(parsed_ts)
        if age_s > float(tolerance_seconds):
            return VerificationOutcome(False, "timestamp_expired", algorithm=alg, timestamp=parsed_ts, age_seconds=age_s, delivery_id=dlv or None, nonce=nonce or None, diagnostics=(f"age {age_s:.1f}s exceeds {tolerance_seconds}s",))
        if -age_s > float(max_future_skew_seconds):
            return VerificationOutcome(False, "timestamp_in_future", algorithm=alg, timestamp=parsed_ts, age_seconds=age_s, delivery_id=dlv or None, nonce=nonce or None, diagnostics=(f"future skew {-age_s:.1f}s exceeds {max_future_skew_seconds}s",))

    if seen_nonces is not None and nonce and nonce in seen_nonces:
        return VerificationOutcome(False, "replayed_nonce", algorithm=alg, timestamp=parsed_ts, age_seconds=age_s, delivery_id=dlv or None, nonce=nonce, diagnostics=("nonce already observed",))
    if seen_deliveries is not None and dlv and dlv in seen_deliveries:
        return VerificationOutcome(False, "replayed_delivery", algorithm=alg, timestamp=parsed_ts, age_seconds=age_s, delivery_id=dlv, nonce=nonce or None, diagnostics=("delivery_id already observed",))

    messages: list[bytes] = []
    if require_canonical_context and parsed_ts is not None:
        messages.append(build_canonical_signing_message(payload, parsed_ts, delivery_id=dlv, nonce=nonce, method=method, path=path))
    if allow_raw_body_fallback or not require_canonical_context:
        messages.append(bytes(payload))

    ordered_keys = list(keys)
    if claimed_kid:
        ordered_keys.sort(key=lambda k: 0 if k.key_id == claimed_kid else 1)

    matched_key: SecretKeySpec | None = None
    matched_grace = False
    matched_reason = ""
    for key in ordered_keys:
        if key.algorithm != alg:
            diagnostics.append(f"skip {key.key_id}: alg={key.algorithm}")
            continue
        usable, is_grace, win_reason = evaluate_key_window(key, ref_now)
        if not usable:
            diagnostics.append(f"skip {key.key_id}: {win_reason}")
            continue
        for msg in messages:
            expected_sig = compute_signature(key.secret, msg, algorithm=alg)
            for candidate in candidate_digests:
                if hmac.compare_digest(expected_sig, candidate):
                    if matched_key is None:
                        matched_key = key
                        matched_grace = is_grace
                        matched_reason = win_reason

    if matched_key is None:
        return VerificationOutcome(
            False,
            "signature_mismatch",
            algorithm=alg,
            timestamp=parsed_ts,
            age_seconds=age_s,
            delivery_id=dlv or None,
            nonce=nonce or None,
            diagnostics=tuple(diagnostics) or ("no usable key matched digest",),
        )

    if seen_nonces is not None and nonce:
        seen_nonces.add(nonce)
    if seen_deliveries is not None and dlv:
        seen_deliveries.add(dlv)
    return VerificationOutcome(
        True,
        "verified_grace" if matched_grace else "verified",
        matched_key_id=matched_key.key_id,
        key_status=matched_key.status,
        algorithm=alg,
        timestamp=parsed_ts,
        age_seconds=age_s,
        delivery_id=dlv or None,
        nonce=nonce or None,
        used_rotation_grace=matched_grace,
        diagnostics=tuple(diagnostics + [f"matched {matched_key.key_id} ({matched_reason})"]),
    )


def verify_batch_signatures(
    items: Sequence[BatchVerificationItem],
    keys: Sequence[SecretKeySpec],
    **kwargs: Any,
) -> BatchVerificationReport:
    """Verify a batch of signed messages and return aggregate pass/fail and grace telemetry."""
    outcomes: dict[str, VerificationOutcome] = {}
    passed = 0
    grace_hits = 0
    for item in items:
        res = verify_signature_with_keys(
            item.payload,
            item.headers,
            keys,
            method=item.method,
            path=item.path,
            **kwargs,
        )
        outcomes[item.item_id] = res
        if res.valid:
            passed += 1
            if res.used_rotation_grace:
                grace_hits += 1
    return BatchVerificationReport(
        total=len(items),
        passed=passed,
        failed=len(items) - passed,
        grace_hits=grace_hits,
        outcomes=outcomes,
    )


def rotate_key_ring(
    existing: Sequence[SecretKeySpec],
    new_secret: str,
    *,
    new_key_id: str,
    now_ts: float | None = None,
    grace_seconds: int = 86_400,
    algorithm: str = "sha256",
) -> list[SecretKeySpec]:
    """Promote a new active secret and demote existing active/previous keys into bounded grace windows."""
    if grace_seconds < 0:
        raise SignatureError("grace_seconds must be non-negative")
    if any(k.key_id == new_key_id for k in existing):
        raise SignatureError(f"Key ID {new_key_id!r} already exists in key ring")
    ts = time.time() if now_ts is None else float(now_ts)
    grace_end = ts + float(grace_seconds)
    rotated: list[SecretKeySpec] = [
        SecretKeySpec(key_id=new_key_id, secret=new_secret, algorithm=algorithm, status="active", not_before=ts)
    ]
    for old in existing:
        if old.status == "active":
            rotated.append(
                SecretKeySpec(
                    key_id=old.key_id,
                    secret=old.secret,
                    algorithm=old.algorithm,
                    status="previous",
                    not_before=old.not_before,
                    not_after=old.not_after,
                    grace_until=grace_end,
                )
            )
        elif old.status == "previous":
            rotated.append(
                SecretKeySpec(
                    key_id=old.key_id,
                    secret=old.secret,
                    algorithm=old.algorithm,
                    status="grace",
                    not_before=old.not_before,
                    not_after=old.not_after,
                    grace_until=min(old.grace_until, grace_end) if old.grace_until is not None else grace_end,
                )
            )
        else:
            rotated.append(old)
    return rotated


def build_signature_audit_diagnostics(
    outcome: VerificationOutcome,
    *,
    header_names: Sequence[str] = (),
) -> dict[str, Any]:
    """Build secret-free observability telemetry for signature verification audit logs."""
    return {
        "valid": outcome.valid,
        "reason": outcome.reason,
        "matched_key_id": outcome.matched_key_id,
        "key_status": outcome.key_status,
        "algorithm": outcome.algorithm,
        "used_rotation_grace": outcome.used_rotation_grace,
        "timestamp": outcome.timestamp,
        "age_seconds": round(outcome.age_seconds, 3) if outcome.age_seconds is not None else None,
        "delivery_id": outcome.delivery_id,
        "nonce_present": bool(outcome.nonce),
        "header_names_seen": sorted({h.lower() for h in header_names}),
        "diagnostics": list(outcome.diagnostics),
    }
