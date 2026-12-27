"""Append-only SHA-256 hash-chained AuditLog ledger, Merkle root/proof engine, compliance reporter, and anomaly detector."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes
from anvilgit_base.db.models import AuditLog, compute_audit_log_hash

GENESIS_HASH = "0" * 64

HIGH_RISK_ACTIONS = frozenset(
    {
        "auth.admin_blocked",
        "api_key.created",
        "api_key.revoked",
        "api_key.rotated",
        "role.assigned",
        "role.revoked",
        "waiver.approved",
        "waiver.break_glass",
        "audit.tamper_detected",
        "webhook.ssrf_blocked",
        "mirror.ssrf_blocked",
        "secret.detected",
        "branch_protection.deleted",
        "repository.deleted",
    }
)


@dataclass(frozen=True)
class ChainVerificationResult:
    """Integrity verification report across an ordered sequence of AuditLog records."""

    org_id: str | None
    valid: bool
    checked_count: int
    genesis_hash: str
    head_hash: str
    merkle_root: str
    broken_at_sequence: int | None
    error_kind: str | None
    error_detail: str | None
    anomalies: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _hash_pair(left_hex: str, right_hex: str) -> str:
    combined = f"{left_hex}:{right_hex}".encode("ascii")
    return hashlib.sha256(combined).hexdigest()


def compute_merkle_root(leaf_hashes: Sequence[str]) -> str:
    """Compute binary SHA-256 Merkle root over ordered AuditLog entry hashes."""
    if not leaf_hashes:
        return GENESIS_HASH
    level = [str(h).lower() for h in leaf_hashes]
    while len(level) > 1:
        if len(level) % 2 == 1:
            level.append(level[-1])
        next_level: list[str] = []
        for idx in range(0, len(level), 2):
            next_level.append(_hash_pair(level[idx], level[idx + 1]))
        level = next_level
    return level[0]


def generate_merkle_proof(leaf_hashes: Sequence[str], target_index: int) -> dict[str, Any]:
    """Build Merkle inclusion proof siblings for the leaf at target_index."""
    if not leaf_hashes or target_index < 0 or target_index >= len(leaf_hashes):
        return {"valid": False, "reason": "index_out_of_range", "proof": [], "root": GENESIS_HASH}
    level = [str(h).lower() for h in leaf_hashes]
    idx = target_index
    target_hash = level[idx]
    proof: list[dict[str, str]] = []
    while len(level) > 1:
        if len(level) % 2 == 1:
            level.append(level[-1])
        if idx % 2 == 0:
            sibling = level[idx + 1]
            proof.append({"position": "right", "hash": sibling})
        else:
            sibling = level[idx - 1]
            proof.append({"position": "left", "hash": sibling})
        level = [_hash_pair(level[i], level[i + 1]) for i in range(0, len(level), 2)]
        idx //= 2
    return {
        "valid": True,
        "leaf_index": target_index,
        "leaf_hash": target_hash,
        "root": level[0],
        "proof": proof,
    }


def verify_merkle_proof(leaf_hash: str, proof: Sequence[dict[str, str]], expected_root: str) -> bool:
    """Verify Merkle inclusion proof against expected root hash."""
    current = (leaf_hash or "").strip().lower()
    for step in proof:
        pos = step.get("position")
        sibling = str(step.get("hash", "")).strip().lower()
        if pos == "right":
            current = _hash_pair(current, sibling)
        elif pos == "left":
            current = _hash_pair(sibling, current)
        else:
            return False
    return current == (expected_root or "").strip().lower()


def verify_audit_chain_rows(rows: Sequence[AuditLog], *, org_id: str | None = None) -> ChainVerificationResult:
    """Verify sequence monotonicity, prev_hash links, SHA-256 entry hashes, and uniqueness."""
    ordered = sorted(rows, key=lambda r: r.sequence)
    if not ordered:
        return ChainVerificationResult(
            org_id=org_id,
            valid=True,
            checked_count=0,
            genesis_hash=GENESIS_HASH,
            head_hash=GENESIS_HASH,
            merkle_root=GENESIS_HASH,
            broken_at_sequence=None,
            error_kind=None,
            error_detail=None,
            anomalies=[],
        )

    expected_prev = GENESIS_HASH
    seen_hashes: set[str] = set()
    anomalies: list[dict[str, Any]] = []
    leaves: list[str] = []
    prev_dt: datetime | None = None

    for idx, row in enumerate(ordered, start=1):
        leaves.append(row.entry_hash)
        if row.entry_hash in seen_hashes:
            return ChainVerificationResult(
                org_id=org_id or row.org_id,
                valid=False,
                checked_count=idx - 1,
                genesis_hash=GENESIS_HASH,
                head_hash=expected_prev,
                merkle_root=compute_merkle_root(leaves),
                broken_at_sequence=row.sequence,
                error_kind="duplicate_entry_hash",
                error_detail=f"Duplicate entry_hash detected at sequence {row.sequence}",
                anomalies=anomalies,
            )
        seen_hashes.add(row.entry_hash)

        if row.sequence != idx:
            return ChainVerificationResult(
                org_id=org_id or row.org_id,
                valid=False,
                checked_count=idx - 1,
                genesis_hash=GENESIS_HASH,
                head_hash=expected_prev,
                merkle_root=compute_merkle_root(leaves),
                broken_at_sequence=row.sequence,
                error_kind="sequence_gap",
                error_detail=f"Expected sequence {idx}, found {row.sequence}",
                anomalies=anomalies,
            )

        if row.prev_hash != expected_prev:
            return ChainVerificationResult(
                org_id=org_id or row.org_id,
                valid=False,
                checked_count=idx - 1,
                genesis_hash=GENESIS_HASH,
                head_hash=expected_prev,
                merkle_root=compute_merkle_root(leaves),
                broken_at_sequence=row.sequence,
                error_kind="broken_prev_hash",
                error_detail=f"prev_hash mismatch at sequence {row.sequence}",
                anomalies=anomalies,
            )

        recomputed = compute_audit_log_hash(
            row.prev_hash,
            row.sequence,
            row.actor_label,
            row.action,
            row.resource_type,
            row.resource_id,
            dict(row.payload_json or {}),
        )
        if recomputed != row.entry_hash:
            return ChainVerificationResult(
                org_id=org_id or row.org_id,
                valid=False,
                checked_count=idx - 1,
                genesis_hash=GENESIS_HASH,
                head_hash=expected_prev,
                merkle_root=compute_merkle_root(leaves),
                broken_at_sequence=row.sequence,
                error_kind="digest_tamper",
                error_detail=f"Entry digest mismatch at sequence {row.sequence}: content altered",
                anomalies=anomalies,
            )

        cur_dt = row.created_at
        if cur_dt is not None:
            if cur_dt.tzinfo is None:
                cur_dt = cur_dt.replace(tzinfo=timezone.utc)
            if prev_dt is not None and cur_dt < prev_dt:
                anomalies.append(
                    {
                        "sequence": row.sequence,
                        "kind": "clock_regression",
                        "detail": f"Entry {row.sequence} timestamp precedes entry {row.sequence - 1}",
                    }
                )
            prev_dt = cur_dt
        expected_prev = row.entry_hash

    return ChainVerificationResult(
        org_id=org_id or ordered[0].org_id,
        valid=True,
        checked_count=len(ordered),
        genesis_hash=GENESIS_HASH,
        head_hash=expected_prev,
        merkle_root=compute_merkle_root(leaves),
        broken_at_sequence=None,
        error_kind=None,
        error_detail=None,
        anomalies=anomalies,
    )


def verify_org_audit_chain(db: Session, org_id: str) -> ChainVerificationResult:
    """Load and verify the full AuditLog hash chain for one organization."""
    rows = list(
        db.execute(
            select(AuditLog).where(AuditLog.org_id == org_id).order_by(AuditLog.sequence.asc())
        ).scalars().all()
    )
    return verify_audit_chain_rows(rows, org_id=org_id)


def append_audit_event(
    db: Session,
    *,
    org_id: str,
    actor_label: str,
    action: str,
    resource_type: str,
    resource_id: str = "",
    payload: dict[str, Any] | None = None,
    actor_id: str | None = None,
    ip_address: str = "127.0.0.1",
    commit: bool = True,
) -> AuditLog:
    """Append a strictly sequential SHA-256 hash-chained AuditLog entry."""
    latest = db.execute(
        select(AuditLog).where(AuditLog.org_id == org_id).order_by(AuditLog.sequence.desc()).limit(1)
    ).scalars().first()
    next_seq = (latest.sequence + 1) if latest is not None else 1
    prev_hash = latest.entry_hash if latest is not None else GENESIS_HASH
    body = dict(payload or {})
    entry_hash = compute_audit_log_hash(prev_hash, next_seq, actor_label, action, resource_type, resource_id, body)
    row = AuditLog(
        org_id=org_id,
        sequence=next_seq,
        actor_id=actor_id,
        actor_label=actor_label,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        payload_json=body,
        prev_hash=prev_hash,
        entry_hash=entry_hash,
        ip_address=ip_address,
        created_at=datetime.now(timezone.utc),
    )
    db.add(row)
    if commit:
        db.commit()
        db.refresh(row)
    else:
        db.flush()
    return row


def detect_audit_anomalies(rows: Sequence[AuditLog], *, burst_threshold: int = 10, window_seconds: int = 60) -> dict[str, Any]:
    """Identify security-relevant bursts, repeated SSRF blocks, and high-risk actions."""
    ordered = sorted(rows, key=lambda r: r.sequence)
    high_risk_events = []
    ssrf_blocks = 0
    actor_counter = Counter(r.actor_label for r in ordered)
    action_counter = Counter(r.action for r in ordered)
    bursts: list[dict[str, Any]] = []

    for row in ordered:
        if row.action in HIGH_RISK_ACTIONS:
            high_risk_events.append(
                {
                    "sequence": row.sequence,
                    "action": row.action,
                    "actor_label": row.actor_label,
                    "resource_type": row.resource_type,
                    "resource_id": row.resource_id,
                    "entry_hash": row.entry_hash[:16],
                }
            )
        if "ssrf" in row.action.lower():
            ssrf_blocks += 1

    window = timedelta(seconds=max(10, window_seconds))
    left = 0
    for right, row in enumerate(ordered):
        r_dt = row.created_at
        if r_dt is None:
            continue
        if r_dt.tzinfo is None:
            r_dt = r_dt.replace(tzinfo=timezone.utc)
        while left < right:
            l_dt = ordered[left].created_at
            if l_dt is None:
                left += 1
                continue
            if l_dt.tzinfo is None:
                l_dt = l_dt.replace(tzinfo=timezone.utc)
            if r_dt - l_dt > window:
                left += 1
            else:
                break
        if (right - left + 1) >= burst_threshold:
            bursts.append(
                {
                    "start_sequence": ordered[left].sequence,
                    "end_sequence": row.sequence,
                    "event_count": right - left + 1,
                    "window_seconds": window_seconds,
                }
            )
            left = right

    return {
        "total_events": len(ordered),
        "high_risk_count": len(high_risk_events),
        "ssrf_block_count": ssrf_blocks,
        "burst_windows": bursts[:20],
        "high_risk_events": high_risk_events[:50],
        "top_actors": [{"actor": a, "events": c} for a, c in actor_counter.most_common(10)],
        "top_actions": [{"action": a, "events": c} for a, c in action_counter.most_common(10)],
    }


def serialize_audit_rows_for_export(rows: Sequence[AuditLog]) -> list[dict[str, Any]]:
    """Convert AuditLog ORM rows into flat compliance export dictionaries."""
    ordered = sorted(rows, key=lambda r: r.sequence)
    return [
        {
            "sequence": r.sequence,
            "id": r.id,
            "org_id": r.org_id,
            "actor_label": r.actor_label,
            "action": r.action,
            "resource_type": r.resource_type,
            "resource_id": r.resource_id,
            "ip_address": r.ip_address,
            "prev_hash": r.prev_hash,
            "entry_hash": r.entry_hash,
            "payload_json": r.payload_json or {},
            "created_at": r.created_at.isoformat() if r.created_at else "",
        }
        for r in ordered
    ]


def export_audit_bundle(rows: Sequence[AuditLog], *, fmt: str = "csv") -> tuple[bytes, str, str]:
    """Export immutable audit chain in OWASP-safe CSV or NDJSON format with Merkle root header."""
    flat = serialize_audit_rows_for_export(rows)
    merkle = compute_merkle_root([item["entry_hash"] for item in flat])
    mode = (fmt or "csv").strip().lower()
    if mode in ("jsonl", "ndjson"):
        return rows_to_jsonl_bytes(flat), "application/x-ndjson", merkle
    fields = (
        "sequence",
        "id",
        "org_id",
        "actor_label",
        "action",
        "resource_type",
        "resource_id",
        "ip_address",
        "prev_hash",
        "entry_hash",
        "payload_json",
        "created_at",
    )
    return rows_to_csv_bytes(flat, fieldnames=fields), "text/csv; charset=utf-8", merkle


def build_compliance_attestation(db: Session, org_id: str, *, framework: str = "SOC2") -> dict[str, Any]:
    """Generate signed-style compliance summary covering hash chain, Merkle root, and controls."""
    rows = list(
        db.execute(
            select(AuditLog).where(AuditLog.org_id == org_id).order_by(AuditLog.sequence.asc())
        ).scalars().all()
    )
    verification = verify_audit_chain_rows(rows, org_id=org_id)
    anomalies = detect_audit_anomalies(rows)
    total_orgs = int(db.execute(select(func.count(func.distinct(AuditLog.org_id)))).scalar_one() or 0)
    digest_material = f"{framework}:{org_id}:{verification.head_hash}:{verification.merkle_root}:{verification.checked_count}"
    attestation_id = hashlib.sha256(digest_material.encode("utf-8")).hexdigest()[:24]
    return {
        "attestation_id": attestation_id,
        "framework": framework.upper(),
        "org_id": org_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "chain_valid": verification.valid,
        "checked_entries": verification.checked_count,
        "head_hash": verification.head_hash,
        "merkle_root": verification.merkle_root,
        "tracked_organizations": total_orgs,
        "controls": {
            "immutable_append_only_ledger": True,
            "sha256_hash_chaining": verification.valid,
            "merkle_checkpoint_enabled": True,
            "high_risk_events_logged": anomalies["high_risk_count"],
            "ssrf_blocks_recorded": anomalies["ssrf_block_count"],
        },
        "anomalies": anomalies["burst_windows"],
    }


def diff_audit_checkpoints(old_rows: Sequence[AuditLog], new_rows: Sequence[AuditLog]) -> dict[str, Any]:
    """Compare two audit snapshots to verify append-only prefix stability."""
    old_map = {r.sequence: r.entry_hash for r in old_rows}
    new_map = {r.sequence: r.entry_hash for r in new_rows}
    mutated = sorted(seq for seq, h in old_map.items() if seq in new_map and new_map[seq] != h)
    deleted = sorted(seq for seq in old_map if seq not in new_map)
    added = sorted(seq for seq in new_map if seq not in old_map)
    return {
        "prefix_intact": not mutated and not deleted,
        "mutated_sequences": mutated,
        "deleted_sequences": deleted,
        "added_sequences": added,
        "old_count": len(old_map),
        "new_count": len(new_map),
    }


def build_retention_preview(rows: Sequence[AuditLog], *, retention_days: int = 365) -> dict[str, Any]:
    """Preview audit records eligible for cold archival (never deletion of active ledger)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(30, retention_days))
    archivable = 0
    active = 0
    for r in rows:
        dt = r.created_at
        if dt is None:
            active += 1
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if dt < cutoff:
            archivable += 1
        else:
            active += 1
    return {
        "retention_days": max(30, retention_days),
        "cutoff_iso": cutoff.isoformat(),
        "total_records": len(rows),
        "active_hot_records": active,
        "archivable_cold_records": archivable,
        "immutable_note": "Cold archival preserves full SHA-256 chain links and Merkle roots.",
    }


def build_audit_timeline_buckets(rows: Sequence[AuditLog], *, bucket_hours: int = 1) -> list[dict[str, Any]]:
    """Group audit events into deterministic UTC time buckets with action counts."""
    width = max(1, min(bucket_hours, 24))
    buckets: dict[str, dict[str, Any]] = {}
    for row in rows:
        dt = row.created_at
        if dt is None:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        hour_slot = (dt.hour // width) * width
        bucket_dt = dt.replace(hour=hour_slot, minute=0, second=0, microsecond=0)
        key = bucket_dt.isoformat()
        entry = buckets.setdefault(
            key,
            {
                "bucket_start": key,
                "total": 0,
                "high_risk": 0,
                "actions": {},
            },
        )
        entry["total"] += 1
        if row.action in HIGH_RISK_ACTIONS:
            entry["high_risk"] += 1
        entry["actions"][row.action] = entry["actions"].get(row.action, 0) + 1
    return [buckets[k] for k in sorted(buckets.keys())]


def summarize_actor_activity(rows: Sequence[AuditLog], *, actor_label: str | None = None) -> dict[str, Any]:
    """Summarize distinct actions, resource types, IP addresses, and risk profile per actor."""
    filtered = [r for r in rows if not actor_label or r.actor_label == actor_label]
    profile_map: dict[str, dict[str, Any]] = {}
    for row in filtered:
        prof = profile_map.setdefault(
            row.actor_label,
            {
                "actor_label": row.actor_label,
                "event_count": 0,
                "high_risk_count": 0,
                "actions": set(),
                "resource_types": set(),
                "ip_addresses": set(),
                "first_sequence": row.sequence,
                "last_sequence": row.sequence,
            },
        )
        prof["event_count"] += 1
        if row.action in HIGH_RISK_ACTIONS:
            prof["high_risk_count"] += 1
        prof["actions"].add(row.action)
        prof["resource_types"].add(row.resource_type)
        prof["ip_addresses"].add(row.ip_address)
        prof["first_sequence"] = min(prof["first_sequence"], row.sequence)
        prof["last_sequence"] = max(prof["last_sequence"], row.sequence)
    actors = [
        {
            "actor_label": p["actor_label"],
            "event_count": p["event_count"],
            "high_risk_count": p["high_risk_count"],
            "unique_actions": sorted(p["actions"]),
            "unique_resource_types": sorted(p["resource_types"]),
            "ip_addresses": sorted(p["ip_addresses"]),
            "sequence_span": [p["first_sequence"], p["last_sequence"]],
        }
        for p in sorted(profile_map.values(), key=lambda x: x["event_count"], reverse=True)
    ]
    return {"actor_count": len(actors), "actors": actors}


def export_checkpoint_manifest(rows: Sequence[AuditLog], *, org_id: str, signing_key: str = "anvilgit-checkpoint") -> dict[str, Any]:
    """Create a verifiable Merkle checkpoint manifest anchored by an HMAC-SHA256 seal."""
    import hmac

    ordered = sorted(rows, key=lambda r: r.sequence)
    merkle = compute_merkle_root([r.entry_hash for r in ordered])
    head_hash = ordered[-1].entry_hash if ordered else GENESIS_HASH
    count = len(ordered)
    body = f"{org_id}|{count}|{head_hash}|{merkle}"
    seal = hmac.new(signing_key.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "org_id": org_id,
        "entry_count": count,
        "head_sequence": ordered[-1].sequence if ordered else 0,
        "head_hash": head_hash,
        "merkle_root": merkle,
        "seal_algorithm": "HMAC-SHA256",
        "seal_digest": seal,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def verify_checkpoint_manifest(manifest: dict[str, Any], *, signing_key: str = "anvilgit-checkpoint") -> bool:
    """Constant-time verify HMAC-SHA256 checkpoint manifest seal."""
    import hmac

    body = f"{manifest.get('org_id', '')}|{manifest.get('entry_count', 0)}|{manifest.get('head_hash', '')}|{manifest.get('merkle_root', '')}"
    expected = hmac.new(signing_key.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(manifest.get("seal_digest", "")).strip().lower())


def simulate_tamper_impact(rows: Sequence[AuditLog], *, target_sequence: int) -> dict[str, Any]:
    """Dry-run simulation demonstrating how altering one sequence breaks downstream hashes."""
    ordered = sorted(rows, key=lambda r: r.sequence)
    if not ordered:
        return {"found": False, "target_sequence": target_sequence, "affected_downstream_count": 0}
    idx_match = next((i for i, r in enumerate(ordered) if r.sequence == target_sequence), None)
    if idx_match is None:
        return {"found": False, "target_sequence": target_sequence, "affected_downstream_count": 0}
    target = ordered[idx_match]
    tampered_hash = compute_audit_log_hash(
        target.prev_hash,
        target.sequence,
        target.actor_label,
        f"{target.action}.tampered",
        target.resource_type,
        target.resource_id,
        dict(target.payload_json or {}),
    )
    downstream = ordered[idx_match + 1 :]
    return {
        "found": True,
        "target_sequence": target_sequence,
        "original_hash": target.entry_hash,
        "simulated_tampered_hash": tampered_hash,
        "digest_changed": tampered_hash != target.entry_hash,
        "affected_downstream_count": len(downstream),
        "first_broken_link_sequence": downstream[0].sequence if downstream else target.sequence,
        "original_merkle_root": compute_merkle_root([r.entry_hash for r in ordered]),
        "tampered_merkle_root": compute_merkle_root(
            [tampered_hash if i == idx_match else r.entry_hash for i, r in enumerate(ordered)]
        ),
    }
