"""SHA-256 hash-chained audit ledger, Merkle proofs, checkpoints, and forensic verification."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Mapping, Sequence

GENESIS_PREV_HASH = "0" * 64
HASH_ALGORITHM = "sha256"
DOMAIN_EVENT_PREFIX = b"anvilgit:audit:v1:"
DOMAIN_LEAF_PREFIX = b"\x00anvilgit:leaf:v1:"
DOMAIN_NODE_PREFIX = b"\x01anvilgit:node:v1:"
DOMAIN_CHECKPOINT_PREFIX = b"anvilgit:ckpt:v1:"
HEX_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")


class AuditChainError(ValueError):
    """Raised when audit chain construction or verification encounters invalid input."""


class CanonicalizationError(AuditChainError):
    """Raised when a value cannot be serialized into canonical JSON."""


class MerkleProofError(AuditChainError):
    """Raised when Merkle tree construction or proof indexing fails."""


@dataclass(frozen=True)
class AuditEvent:
    """Immutable hash-chained audit ledger record."""

    index: int
    event_id: str
    timestamp: str
    actor: str
    action: str
    resource: str
    payload: dict[str, Any]
    prev_hash: str
    entry_hash: str
    signature: str | None = None
    key_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """Serialize event into a JSON-compatible dictionary."""
        return {"index": self.index, "event_id": self.event_id, "timestamp": self.timestamp, "actor": self.actor, "action": self.action, "resource": self.resource, "payload": self.payload, "prev_hash": self.prev_hash, "entry_hash": self.entry_hash, "signature": self.signature, "key_id": self.key_id}


@dataclass(frozen=True)
class ChainViolation:
    """Single integrity or policy defect detected in an audit ledger."""

    index: int
    event_id: str
    code: str
    severity: str
    message: str
    expected: str | None = None
    actual: str | None = None

    def to_record(self) -> dict[str, Any]:
        """Export violation details for structured forensic logs."""
        out: dict[str, Any] = {"index": self.index, "event_id": self.event_id, "code": self.code, "severity": self.severity, "message": self.message}
        if self.expected is not None:
            out["expected"] = self.expected
        if self.actual is not None:
            out["actual"] = self.actual
        return out


@dataclass(frozen=True)
class MerkleProofStep:
    """One sibling hash step along a Merkle inclusion path."""

    sibling_hash: str
    position: str


@dataclass(frozen=True)
class MerkleProof:
    """Inclusion proof binding a single leaf hash to a Merkle root."""

    leaf_hash: str
    leaf_index: int
    tree_size: int
    root_hash: str
    steps: tuple[MerkleProofStep, ...]

    def to_bundle(self) -> dict[str, Any]:
        """Return portable JSON representation of the inclusion proof."""
        return {"leaf_hash": self.leaf_hash, "leaf_index": self.leaf_index, "tree_size": self.tree_size, "root_hash": self.root_hash, "steps": [{"sibling_hash": s.sibling_hash, "position": s.position} for s in self.steps]}


@dataclass(frozen=True)
class ChainCheckpoint:
    """Signed immutable snapshot anchoring chain length, head hash, and Merkle root."""

    checkpoint_id: str
    sequence_end: int
    entry_hash: str
    merkle_root: str
    created_at: str
    entry_count: int
    signer_key_id: str
    signature: str


@dataclass(frozen=True)
class CheckpointDiff:
    """Comparison summary between two audit chain checkpoints."""

    left_checkpoint_id: str
    right_checkpoint_id: str
    sequence_delta: int
    count_delta: int
    is_forward_extension: bool
    root_changed: bool
    prefix_verified: bool | None
    warnings: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ChainVerificationReport:
    """Full result of verifying an audit ledger sequence."""

    valid: bool
    total_entries: int
    verified_entries: int
    head_hash: str | None
    merkle_root: str | None
    violations: tuple[ChainViolation, ...]
    duplicate_ids: tuple[str, ...]
    gap_indices: tuple[int, ...]
    timestamp_regressions: tuple[int, ...]
    first_invalid_index: int | None
    summary: str


@dataclass(frozen=True)
class BatchVerificationSummary:
    """Aggregate report across multiple independently verified audit chains."""

    total_chains: int
    valid_chains: int
    invalid_chains: int
    total_entries: int
    total_violations: int
    results: dict[str, ChainVerificationReport]


def _normalize_value(value: Any, *, depth: int = 0) -> Any:
    """Recursively normalize Python objects into deterministic JSON primitives."""
    if depth > 64:
        raise CanonicalizationError("Maximum canonicalization nesting depth (64) exceeded")
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise CanonicalizationError(f"Non-finite float not permitted in canonical JSON: {value!r}")
        return 0.0 if value == 0.0 else value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CanonicalizationError(f"Non-finite Decimal not permitted: {value!r}")
        return format(value.normalize(), "f")
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex()
    if isinstance(value, Mapping):
        normalized_map: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise CanonicalizationError(f"JSON object keys must be strings, got {type(key).__name__}")
            normalized_map[key] = _normalize_value(item, depth=depth + 1)
        return {k: normalized_map[k] for k in sorted(normalized_map)}
    if isinstance(value, (list, tuple)):
        return [_normalize_value(item, depth=depth + 1) for item in value]
    raise CanonicalizationError(f"Unsupported type for canonical JSON: {type(value).__name__}")


def canonical_json_str(value: Any) -> str:
    """Serialize value as deterministic UTF-8 JSON with sorted keys and no extra whitespace."""
    normalized = _normalize_value(value)
    return json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def canonical_json_bytes(value: Any) -> bytes:
    """Serialize value to canonical UTF-8 JSON bytes."""
    return canonical_json_str(value).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    """Return lowercase 64-character SHA-256 hex digest."""
    return hashlib.sha256(data).hexdigest()


def is_valid_sha256_hex(digest: str | None) -> bool:
    """Validate that input is a lowercase 64-character hexadecimal SHA-256 digest."""
    return isinstance(digest, str) and bool(HEX_DIGEST_RE.match(digest))


def format_utc_timestamp(value: str | float | int | datetime | None = None) -> str:
    """Normalize a timestamp input into canonical ISO-8601 UTC string ending with Z."""
    if value is None:
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, (int, float)):
        if math.isnan(float(value)) or math.isinf(float(value)):
            raise AuditChainError("Numeric timestamp must be finite")
        return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat().replace("+00:00", "Z")
    parsed = parse_iso_timestamp(value)
    return datetime.fromtimestamp(parsed, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def parse_iso_timestamp(value: str | float | int | datetime) -> float:
    """Parse ISO-8601 timestamp or numeric epoch into UTC epoch seconds."""
    if isinstance(value, (int, float)):
        fval = float(value)
        if not math.isfinite(fval):
            raise AuditChainError("Epoch timestamp must be finite")
        return fval
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).timestamp()
    if not isinstance(value, str) or not value.strip():
        raise AuditChainError("Timestamp must be a non-empty ISO-8601 string")
    raw = value.strip()
    if raw.endswith("Z"):
        raw = f"{raw[:-1]}+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise AuditChainError(f"Invalid ISO-8601 timestamp: {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).timestamp()


def _coerce_event_fields(item: AuditEvent | Mapping[str, Any]) -> dict[str, Any]:
    """Normalize an AuditEvent or raw mapping into standard audit record fields."""
    if isinstance(item, AuditEvent):
        return item.as_dict()
    if not isinstance(item, Mapping):
        raise AuditChainError(f"Expected AuditEvent or mapping, got {type(item).__name__}")
    required = ("index", "event_id", "timestamp", "actor", "action", "resource", "prev_hash", "entry_hash")
    missing = [k for k in required if k not in item]
    if missing:
        raise AuditChainError(f"Audit event mapping missing required fields: {', '.join(missing)}")
    payload = item.get("payload", {})
    if not isinstance(payload, Mapping):
        raise AuditChainError("Audit event payload must be a JSON object mapping")
    return {"index": item["index"], "event_id": item["event_id"], "timestamp": item["timestamp"], "actor": item["actor"], "action": item["action"], "resource": item["resource"], "payload": dict(payload), "prev_hash": item["prev_hash"], "entry_hash": item["entry_hash"], "signature": item.get("signature"), "key_id": item.get("key_id")}


def compute_event_hash(event: AuditEvent | Mapping[str, Any], prev_hash: str) -> str:
    """Compute domain-separated SHA-256 hash over canonical event body and previous hash."""
    if not is_valid_sha256_hex(prev_hash):
        raise AuditChainError(f"Invalid prev_hash format: {prev_hash!r}")
    if isinstance(event, AuditEvent):
        body = {"index": event.index, "event_id": event.event_id, "timestamp": event.timestamp, "actor": event.actor, "action": event.action, "resource": event.resource, "payload": event.payload, "prev_hash": prev_hash}
    else:
        body = {"index": int(event["index"]), "event_id": str(event["event_id"]), "timestamp": str(event["timestamp"]), "actor": str(event["actor"]), "action": str(event["action"]), "resource": str(event["resource"]), "payload": dict(event.get("payload") or {}), "prev_hash": prev_hash}
    return sha256_hex(DOMAIN_EVENT_PREFIX + canonical_json_bytes(body))


def _sign_digest(secret: str, digest_hex: str) -> str:
    """Compute HMAC-SHA256 hex signature over a lowercase SHA-256 digest string."""
    return hmac.new(secret.encode("utf-8"), digest_hex.encode("ascii"), hashlib.sha256).hexdigest()


def build_audit_event(
    *,
    index: int,
    actor: str,
    action: str,
    resource: str,
    payload: Mapping[str, Any] | None = None,
    prev_hash: str = GENESIS_PREV_HASH,
    event_id: str | None = None,
    timestamp: str | float | int | datetime | None = None,
    signing_secret: str | None = None,
    key_id: str | None = None,
) -> AuditEvent:
    """Construct a canonically hashed (and optionally HMAC-signed) AuditEvent."""
    if index < 0:
        raise AuditChainError("Audit event index must be non-negative")
    eid = event_id or str(uuid.uuid4())
    ts_str = format_utc_timestamp(timestamp)
    payload_copy = dict(payload or {})
    digest = compute_event_hash({"index": index, "event_id": eid, "timestamp": ts_str, "actor": actor, "action": action, "resource": resource, "payload": payload_copy}, prev_hash)
    signature = _sign_digest(signing_secret, digest) if signing_secret else None
    resolved_key_id = (key_id or "default") if signing_secret else key_id
    return AuditEvent(index=index, event_id=eid, timestamp=ts_str, actor=actor, action=action, resource=resource, payload=payload_copy, prev_hash=prev_hash, entry_hash=digest, signature=signature, key_id=resolved_key_id)


def build_audit_chain(
    records: Sequence[Mapping[str, Any]],
    *,
    genesis_hash: str = GENESIS_PREV_HASH,
    signing_secret: str | None = None,
    key_id: str | None = None,
) -> list[AuditEvent]:
    """Build a contiguous hash-chained ledger from raw audit event dictionaries."""
    if not is_valid_sha256_hex(genesis_hash):
        raise AuditChainError("genesis_hash must be a lowercase 64-char SHA-256 hex digest")
    chain: list[AuditEvent] = []
    prev = genesis_hash
    for idx, rec in enumerate(records):
        event = build_audit_event(index=idx, actor=str(rec.get("actor", "system")), action=str(rec.get("action", "event")), resource=str(rec.get("resource", "*")), payload=rec.get("payload") or {}, prev_hash=prev, event_id=rec.get("event_id"), timestamp=rec.get("timestamp"), signing_secret=signing_secret, key_id=key_id)
        chain.append(event)
        prev = event.entry_hash
    return chain


def append_audit_event(
    chain: list[AuditEvent],
    record: Mapping[str, Any],
    *,
    genesis_hash: str = GENESIS_PREV_HASH,
    signing_secret: str | None = None,
    key_id: str | None = None,
) -> AuditEvent:
    """Append a newly hashed audit record onto an existing chain list."""
    next_index = chain[-1].index + 1 if chain else 0
    prev_hash = chain[-1].entry_hash if chain else genesis_hash
    event = build_audit_event(index=next_index, actor=str(record.get("actor", "system")), action=str(record.get("action", "event")), resource=str(record.get("resource", "*")), payload=record.get("payload") or {}, prev_hash=prev_hash, event_id=record.get("event_id"), timestamp=record.get("timestamp"), signing_secret=signing_secret, key_id=key_id)
    chain.append(event)
    return event


def _hash_leaf(digest_hex: str) -> str:
    """Domain-separate a leaf SHA-256 digest before Merkle folding."""
    if not is_valid_sha256_hex(digest_hex):
        raise MerkleProofError(f"Invalid leaf SHA-256 digest: {digest_hex!r}")
    return sha256_hex(DOMAIN_LEAF_PREFIX + bytes.fromhex(digest_hex))


def _hash_pair(left_hex: str, right_hex: str) -> str:
    """Domain-separate an internal Merkle node from ordered left and right child hashes."""
    return sha256_hex(DOMAIN_NODE_PREFIX + bytes.fromhex(left_hex) + bytes.fromhex(right_hex))


def build_merkle_tree_levels(leaf_hashes: Sequence[str]) -> list[list[str]]:
    """Build Merkle tree levels from bottom leaf level (index 0) up to root level."""
    if not leaf_hashes:
        return [[sha256_hex(b"anvilgit:empty-merkle:v1")]]
    current = [_hash_leaf(h) for h in leaf_hashes]
    levels: list[list[str]] = [current]
    while len(current) > 1:
        nxt: list[str] = []
        for pos in range(0, len(current), 2):
            if pos + 1 < len(current):
                nxt.append(_hash_pair(current[pos], current[pos + 1]))
            else:
                nxt.append(current[pos])
        levels.append(nxt)
        current = nxt
    return levels


def compute_merkle_root(leaf_hashes: Sequence[str]) -> str:
    """Compute domain-separated Merkle root over ordered SHA-256 leaf digests."""
    return build_merkle_tree_levels(leaf_hashes)[-1][0]


def generate_merkle_proof(leaf_hashes: Sequence[str], leaf_index: int) -> MerkleProof:
    """Generate a verifiable Merkle inclusion proof for leaf at leaf_index."""
    if not leaf_hashes:
        raise MerkleProofError("Cannot generate inclusion proof for an empty tree")
    if leaf_index < 0 or leaf_index >= len(leaf_hashes):
        raise MerkleProofError(f"leaf_index {leaf_index} out of bounds for tree size {len(leaf_hashes)}")
    levels = build_merkle_tree_levels(leaf_hashes)
    idx = leaf_index
    steps: list[MerkleProofStep] = []
    for level in levels[:-1]:
        if idx % 2 == 0:
            if idx + 1 < len(level):
                steps.append(MerkleProofStep(sibling_hash=level[idx + 1], position="right"))
        else:
            steps.append(MerkleProofStep(sibling_hash=level[idx - 1], position="left"))
        idx //= 2
    return MerkleProof(leaf_hash=leaf_hashes[leaf_index], leaf_index=leaf_index, tree_size=len(leaf_hashes), root_hash=levels[-1][0], steps=tuple(steps))


def verify_merkle_proof(proof: MerkleProof) -> bool:
    """Verify a Merkle inclusion proof against its claimed root hash."""
    if proof.tree_size <= 0 or proof.leaf_index < 0 or proof.leaf_index >= proof.tree_size:
        return False
    if not is_valid_sha256_hex(proof.leaf_hash) or not is_valid_sha256_hex(proof.root_hash):
        return False
    cursor = _hash_leaf(proof.leaf_hash)
    for step in proof.steps:
        if not is_valid_sha256_hex(step.sibling_hash):
            return False
        if step.position == "right":
            cursor = _hash_pair(cursor, step.sibling_hash)
        elif step.position == "left":
            cursor = _hash_pair(step.sibling_hash, cursor)
        else:
            return False
    return hmac.compare_digest(cursor, proof.root_hash)


def verify_audit_chain(
    entries: Sequence[AuditEvent | Mapping[str, Any]],
    *,
    expected_genesis: str = GENESIS_PREV_HASH,
    expected_head: str | None = None,
    strict_monotonic_ts: bool = True,
    max_future_skew_s: float = 300.0,
    now_ts: float | None = None,
    signing_secrets: Mapping[str, str] | None = None,
    require_signatures: bool = False,
) -> ChainVerificationReport:
    """Verify chain continuity, canonical hashes, timestamps, replays, gaps, and signatures."""
    if not entries:
        valid = expected_head is None
        violations = () if valid else (
            ChainViolation(-1, "", "HEAD_MISMATCH", "critical", "Empty chain cannot match expected head", expected_head, None),
        )
        return ChainVerificationReport(valid=valid, total_entries=0, verified_entries=0, head_hash=None, merkle_root=compute_merkle_root(()), violations=violations, duplicate_ids=(), gap_indices=(), timestamp_regressions=(), first_invalid_index=None if valid else -1, summary="empty-valid" if valid else "empty-head-mismatch")
    violations: list[ChainViolation] = []
    seen_ids: set[str] = set()
    dup_ids: list[str] = []
    gaps: list[int] = []
    ts_regressions: list[int] = []
    leaf_hashes: list[str] = []
    expected_prev = expected_genesis
    prev_ts: float | None = None
    verified_count = 0
    ref_now = now_ts if now_ts is not None else datetime.now(timezone.utc).timestamp()

    for pos, raw in enumerate(entries):
        try:
            rec = _coerce_event_fields(raw)
        except AuditChainError as exc:
            violations.append(ChainViolation(pos, "", "SCHEMA_ERROR", "critical", str(exc)))
            continue
        idx = rec["index"]
        eid = str(rec["event_id"])
        entry_ok = True

        if not isinstance(idx, int) or isinstance(idx, bool) or idx != pos:
            gaps.append(pos)
            violations.append(ChainViolation(pos, eid, "SEQUENCE_GAP", "high", "Index does not match contiguous position", str(pos), str(idx)))
            entry_ok = False
        if not eid:
            violations.append(ChainViolation(pos, eid, "EMPTY_EVENT_ID", "high", "Audit event_id must not be empty"))
            entry_ok = False
        elif eid in seen_ids:
            dup_ids.append(eid)
            violations.append(ChainViolation(pos, eid, "REPLAY_DUPLICATE_ID", "critical", f"Duplicate event_id detected: {eid}"))
            entry_ok = False
        else:
            seen_ids.add(eid)

        if rec["prev_hash"] != expected_prev:
            code = "GENESIS_MISMATCH" if pos == 0 else "BROKEN_CHAIN_LINK"
            violations.append(ChainViolation(pos, eid, code, "critical", "prev_hash does not match prior entry_hash", expected_prev, str(rec["prev_hash"])))
            entry_ok = False

        claimed_hash = rec["entry_hash"]
        if not is_valid_sha256_hex(claimed_hash):
            violations.append(ChainViolation(pos, eid, "INVALID_HASH_FORMAT", "critical", "entry_hash is not valid SHA-256 hex", actual=str(claimed_hash)))
            entry_ok = False
        else:
            try:
                recomputed = compute_event_hash(rec, str(rec["prev_hash"]))
            except (AuditChainError, CanonicalizationError, TypeError, ValueError) as exc:
                violations.append(ChainViolation(pos, eid, "HASH_COMPUTE_ERROR", "critical", str(exc)))
                entry_ok = False
            else:
                if not hmac.compare_digest(recomputed, claimed_hash):
                    violations.append(ChainViolation(pos, eid, "TAMPERED_ENTRY_HASH", "critical", "Recomputed event hash differs from recorded hash", recomputed, claimed_hash))
                    entry_ok = False

        try:
            cur_ts = parse_iso_timestamp(rec["timestamp"])
        except AuditChainError as exc:
            violations.append(ChainViolation(pos, eid, "INVALID_TIMESTAMP", "medium", str(exc)))
            entry_ok = False
        else:
            if strict_monotonic_ts and prev_ts is not None and cur_ts < prev_ts:
                ts_regressions.append(pos)
                violations.append(ChainViolation(pos, eid, "TIMESTAMP_REGRESSION", "high", "Event timestamp precedes previous entry", str(prev_ts), str(cur_ts)))
                entry_ok = False
            if cur_ts > ref_now + max_future_skew_s:
                violations.append(ChainViolation(pos, eid, "TIMESTAMP_FUTURE_SKEW", "medium", "Event timestamp exceeds allowed future clock skew", str(ref_now + max_future_skew_s), str(cur_ts)))
                entry_ok = False
            prev_ts = cur_ts

        sig = rec.get("signature")
        kid = str(rec.get("key_id") or "default")
        if sig is not None:
            if not signing_secrets or kid not in signing_secrets:
                violations.append(ChainViolation(pos, eid, "UNKNOWN_SIGNING_KEY", "high", f"No verification secret configured for key_id={kid!r}"))
                entry_ok = False
            else:
                expected_sig = _sign_digest(signing_secrets[kid], str(claimed_hash))
                if not hmac.compare_digest(expected_sig, str(sig).lower()):
                    violations.append(ChainViolation(pos, eid, "INVALID_SIGNATURE", "critical", "Entry HMAC signature verification failed", kid, "mismatch"))
                    entry_ok = False
        elif require_signatures:
            violations.append(ChainViolation(pos, eid, "MISSING_SIGNATURE", "high", "Audit policy requires HMAC signature on every entry"))
            entry_ok = False

        if is_valid_sha256_hex(claimed_hash):
            leaf_hashes.append(claimed_hash)
            expected_prev = claimed_hash
        if entry_ok:
            verified_count += 1

    try:
        head_hash: str | None = str(_coerce_event_fields(entries[-1])["entry_hash"])
    except AuditChainError:
        head_hash = None
    if expected_head is not None and head_hash != expected_head:
        violations.append(ChainViolation(len(entries) - 1, "", "HEAD_MISMATCH", "critical", "Ledger head hash does not match anchored expectation", expected_head, head_hash))

    merkle_root = compute_merkle_root(leaf_hashes) if len(leaf_hashes) == len(entries) else None
    first_bad = min((v.index for v in violations), default=None)
    is_valid = not violations
    summary = "verified" if is_valid else f"failed with {len(violations)} violation(s); first at index {first_bad}"
    return ChainVerificationReport(valid=is_valid, total_entries=len(entries), verified_entries=verified_count, head_hash=head_hash, merkle_root=merkle_root, violations=tuple(violations), duplicate_ids=tuple(sorted(set(dup_ids))), gap_indices=tuple(gaps), timestamp_regressions=tuple(ts_regressions), first_invalid_index=first_bad, summary=summary)


def _checkpoint_payload(checkpoint_id: str, sequence_end: int, entry_hash: str, merkle_root: str, created_at: str, entry_count: int, signer_key_id: str) -> bytes:
    """Build domain-separated canonical bytes for signing or verifying a checkpoint."""
    body = {"checkpoint_id": checkpoint_id, "sequence_end": sequence_end, "entry_hash": entry_hash, "merkle_root": merkle_root, "created_at": created_at, "entry_count": entry_count, "signer_key_id": signer_key_id}
    return DOMAIN_CHECKPOINT_PREFIX + canonical_json_bytes(body)


def create_checkpoint(
    chain: Sequence[AuditEvent],
    *,
    checkpoint_id: str,
    signing_secret: str,
    key_id: str = "default",
    created_at: str | float | int | datetime | None = None,
) -> ChainCheckpoint:
    """Sign a chain checkpoint anchoring sequence_end, head hash, and Merkle root."""
    if not chain:
        raise AuditChainError("Cannot checkpoint an empty audit chain")
    if not signing_secret:
        raise AuditChainError("signing_secret must not be empty")
    ts_str = format_utc_timestamp(created_at)
    head = chain[-1]
    root = compute_merkle_root([e.entry_hash for e in chain])
    msg = _checkpoint_payload(checkpoint_id, head.index, head.entry_hash, root, ts_str, len(chain), key_id)
    sig = hmac.new(signing_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return ChainCheckpoint(checkpoint_id=checkpoint_id, sequence_end=head.index, entry_hash=head.entry_hash, merkle_root=root, created_at=ts_str, entry_count=len(chain), signer_key_id=key_id, signature=sig)


def verify_checkpoint(
    checkpoint: ChainCheckpoint,
    chain: Sequence[AuditEvent] | None = None,
    *,
    signing_secrets: Mapping[str, str],
) -> tuple[bool, list[str]]:
    """Verify checkpoint HMAC signature and optionally match against a concrete chain prefix."""
    errors: list[str] = []
    secret = signing_secrets.get(checkpoint.signer_key_id)
    if not secret:
        return False, [f"Unknown signer_key_id: {checkpoint.signer_key_id!r}"]
    msg = _checkpoint_payload(checkpoint.checkpoint_id, checkpoint.sequence_end, checkpoint.entry_hash, checkpoint.merkle_root, checkpoint.created_at, checkpoint.entry_count, checkpoint.signer_key_id)
    expected = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, checkpoint.signature.lower()):
        errors.append("Checkpoint HMAC signature mismatch")
    if chain is not None:
        if len(chain) < checkpoint.entry_count:
            errors.append(f"Chain length {len(chain)} shorter than checkpoint entry_count {checkpoint.entry_count}")
        else:
            prefix = chain[: checkpoint.entry_count]
            if prefix[-1].index != checkpoint.sequence_end:
                errors.append("Checkpoint sequence_end does not match chain prefix")
            if not hmac.compare_digest(prefix[-1].entry_hash, checkpoint.entry_hash):
                errors.append("Checkpoint head entry_hash does not match chain prefix")
            prefix_root = compute_merkle_root([e.entry_hash for e in prefix])
            if not hmac.compare_digest(prefix_root, checkpoint.merkle_root):
                errors.append("Checkpoint merkle_root does not match chain prefix")
    return not errors, errors


def diff_checkpoints(
    left: ChainCheckpoint,
    right: ChainCheckpoint,
    *,
    right_chain: Sequence[AuditEvent] | None = None,
) -> CheckpointDiff:
    """Compare two checkpoints and verify append-only extension when right_chain is provided."""
    warnings: list[str] = []
    seq_delta = right.sequence_end - left.sequence_end
    count_delta = right.entry_count - left.entry_count
    root_changed = not hmac.compare_digest(left.merkle_root, right.merkle_root)
    prefix_verified: bool | None = None
    if count_delta < 0 or seq_delta < 0:
        warnings.append("Right checkpoint regressed behind left checkpoint sequence")
    elif count_delta == 0 and (root_changed or left.entry_hash != right.entry_hash):
        warnings.append("Checkpoints have equal length but diverging hashes (equivocation detected)")
    if right_chain is not None and count_delta >= 0:
        if len(right_chain) >= left.entry_count:
            prefix = right_chain[: left.entry_count]
            prefix_root = compute_merkle_root([e.entry_hash for e in prefix])
            prefix_verified = hmac.compare_digest(prefix[-1].entry_hash, left.entry_hash) and hmac.compare_digest(prefix_root, left.merkle_root)
            if not prefix_verified:
                warnings.append("History rewrite detected: left checkpoint is not a prefix of right_chain")
        else:
            warnings.append("Provided right_chain is shorter than left checkpoint")
    is_forward = count_delta >= 0 and seq_delta >= 0 and not warnings
    return CheckpointDiff(left_checkpoint_id=left.checkpoint_id, right_checkpoint_id=right.checkpoint_id, sequence_delta=seq_delta, count_delta=count_delta, is_forward_extension=is_forward, root_changed=root_changed, prefix_verified=prefix_verified, warnings=tuple(warnings))


def verify_batch_chains(
    chains: Mapping[str, Sequence[AuditEvent | Mapping[str, Any]]],
    **kwargs: Any,
) -> BatchVerificationSummary:
    """Verify multiple named audit chains and aggregate counts and violations."""
    results: dict[str, ChainVerificationReport] = {}
    valid_count = 0
    total_entries = 0
    total_violations = 0
    for name, entries in chains.items():
        rep = verify_audit_chain(entries, **kwargs)
        results[name] = rep
        if rep.valid:
            valid_count += 1
        total_entries += rep.total_entries
        total_violations += len(rep.violations)
    return BatchVerificationSummary(total_chains=len(chains), valid_chains=valid_count, invalid_chains=len(chains) - valid_count, total_entries=total_entries, total_violations=total_violations, results=results)


def build_forensic_report(
    report: ChainVerificationReport,
    *,
    chain_name: str = "default",
    entries: Sequence[AuditEvent] | None = None,
    include_merkle_sample: bool = True,
) -> dict[str, Any]:
    """Produce a structured JSON-ready forensic report summarizing defects and recommendations."""
    code_counts: dict[str, int] = {}
    severity_counts: dict[str, int] = {}
    for v in report.violations:
        code_counts[v.code] = code_counts.get(v.code, 0) + 1
        severity_counts[v.severity] = severity_counts.get(v.severity, 0) + 1
    remediation: list[str] = []
    if "TAMPERED_ENTRY_HASH" in code_counts or "BROKEN_CHAIN_LINK" in code_counts:
        remediation.append("Quarantine ledger segment starting at first_invalid_index and restore from last signed checkpoint.")
    if "REPLAY_DUPLICATE_ID" in code_counts:
        remediation.append("Audit ingestion idempotency keys and block replayed delivery producers.")
    if "INVALID_SIGNATURE" in code_counts or "UNKNOWN_SIGNING_KEY" in code_counts:
        remediation.append("Rotate compromised HMAC keys and verify key ring synchronization across replicas.")
    if "TIMESTAMP_REGRESSION" in code_counts or "TIMESTAMP_FUTURE_SKEW" in code_counts:
        remediation.append("Inspect host NTP clock synchronization on emitting services.")
    if not remediation:
        remediation.append("No integrity remediation required; continue periodic checkpoint anchoring.")
    sample_proof: dict[str, Any] | None = None
    if include_merkle_sample and entries and report.merkle_root:
        sample_proof = generate_merkle_proof([e.entry_hash for e in entries], len(entries) - 1).to_bundle()
    return {
        "chain_name": chain_name,
        "status": "VALID" if report.valid else "COMPROMISED",
        "total_entries": report.total_entries,
        "verified_entries": report.verified_entries,
        "first_invalid_index": report.first_invalid_index,
        "head_hash": report.head_hash,
        "merkle_root": report.merkle_root,
        "violation_counts_by_code": dict(sorted(code_counts.items())),
        "violation_counts_by_severity": dict(sorted(severity_counts.items())),
        "duplicate_ids": list(report.duplicate_ids),
        "gap_indices": list(report.gap_indices),
        "timestamp_regressions": list(report.timestamp_regressions),
        "violations": [v.to_record() for v in report.violations],
        "remediation": remediation,
        "anchor_proof_sample": sample_proof,
    }
