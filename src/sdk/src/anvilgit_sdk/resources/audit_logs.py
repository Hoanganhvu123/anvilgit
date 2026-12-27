"""Typed synchronous SDK resource for immutable SHA-256 hash-chained /api/v1/audit-logs."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..exceptions import AnvilGitForbiddenError
from ..pagination import Page
from .base import (
    BaseSyncResource,
    ExportArtifact,
    FilterBuilder,
    canonical_json_bytes,
    coerce_bool,
    coerce_int,
    parse_iso_timestamp,
)

GENESIS_PREV_HASH = "0" * 64


class ImmutableAuditLogError(AnvilGitForbiddenError):
    """Raised client-side when attempting to mutate or delete immutable audit logs."""


def hash_audit_pair(left_hex: str, right_hex: str) -> str:
    combined = f"{left_hex}:{right_hex}".encode("utf-8")
    return hashlib.sha256(combined).hexdigest()


def compute_local_entry_hash(
    *,
    prev_hash: str,
    actor_id: str,
    action: str,
    resource_type: str,
    resource_id: str,
    payload: Mapping[str, Any] | None = None,
    created_at: str = "",
) -> str:
    canonical = canonical_json_bytes(
        {
            "prev_hash": prev_hash,
            "actor_id": actor_id,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "payload": dict(payload or {}),
            "created_at": created_at,
        }
    )
    return hashlib.sha256(canonical).hexdigest()


def build_merkle_root(leaf_hashes: Sequence[str]) -> str:
    if not leaf_hashes:
        return GENESIS_PREV_HASH
    level = [h.strip().lower() for h in leaf_hashes]
    while len(level) > 1:
        next_level: list[str] = []
        for idx in range(0, len(level), 2):
            left = level[idx]
            right = level[idx + 1] if idx + 1 < len(level) else left
            next_level.append(hash_audit_pair(left, right))
        level = next_level
    return level[0]


def build_merkle_inclusion_proof(leaf_hashes: Sequence[str], target_index: int) -> list[dict[str, str]]:
    if not leaf_hashes:
        return []
    if target_index < 0 or target_index >= len(leaf_hashes):
        raise IndexError(f"target_index {target_index} out of range for {len(leaf_hashes)} leaves")
    level = [h.strip().lower() for h in leaf_hashes]
    idx = target_index
    proof: list[dict[str, str]] = []
    while len(level) > 1:
        if idx % 2 == 0:
            sib_idx = idx + 1 if idx + 1 < len(level) else idx
            proof.append({"position": "right", "hash": level[sib_idx]})
        else:
            proof.append({"position": "left", "hash": level[idx - 1]})
        next_level: list[str] = []
        for pos in range(0, len(level), 2):
            left = level[pos]
            right = level[pos + 1] if pos + 1 < len(level) else left
            next_level.append(hash_audit_pair(left, right))
        level = next_level
        idx //= 2
    return proof


def verify_merkle_inclusion_proof(
    leaf_hash: str,
    proof: Sequence[Mapping[str, str]],
    expected_root: str,
) -> bool:
    current = leaf_hash.strip().lower()
    for step in proof:
        sibling = str(step.get("hash") or "").strip().lower()
        position = str(step.get("position") or "right").strip().lower()
        if position == "left":
            current = hash_audit_pair(sibling, current)
        else:
            current = hash_audit_pair(current, sibling)
    return current == expected_root.strip().lower()


@dataclass(slots=True)
class AuditLogEntry:
    id: str
    seq: int = 0
    actor_id: str = ""
    actor_email: str = ""
    action: str = ""
    resource_type: str = ""
    resource_id: str = ""
    prev_hash: str = ""
    entry_hash: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    created_at: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_genesis(self) -> bool:
        return self.prev_hash == GENESIS_PREV_HASH or self.prev_hash == ""

    @property
    def is_privileged_action(self) -> bool:
        lower = self.action.lower()
        return any(k in lower for k in ("delete", "revoke", "role", "waive", "admin", "secret", "rotate"))

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> AuditLogEntry:
        raw_payload = data.get("payload") or data.get("metadata") or {}
        payload_dict = dict(raw_payload) if isinstance(raw_payload, Mapping) else {}
        return cls(
            id=str(data.get("id") or ""),
            seq=coerce_int(data.get("seq", data.get("sequence_number")), 0),
            actor_id=str(data.get("actor_id") or data.get("user_id") or ""),
            actor_email=str(data.get("actor_email") or ""),
            action=str(data.get("action") or ""),
            resource_type=str(data.get("resource_type") or ""),
            resource_id=str(data.get("resource_id") or ""),
            prev_hash=str(data.get("prev_hash") or ""),
            entry_hash=str(data.get("entry_hash") or data.get("record_hash") or ""),
            payload=payload_dict,
            created_at=parse_iso_timestamp(data.get("created_at") or data.get("timestamp")),
            raw=dict(data),
        )


@dataclass(slots=True)
class ChainVerificationReport:
    valid: bool
    checked_count: int = 0
    head_hash: str = ""
    merkle_root: str = ""
    broken_at_id: str | None = None
    reason: str = ""
    timestamp_inversions: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> ChainVerificationReport:
        broken = data.get("broken_at_id") or data.get("first_invalid_id")
        return cls(
            valid=coerce_bool(data.get("valid", data.get("ok")), False),
            checked_count=coerce_int(data.get("checked_count", data.get("checked")), 0),
            head_hash=str(data.get("head_hash") or ""),
            merkle_root=str(data.get("merkle_root") or ""),
            broken_at_id=str(broken) if broken is not None else None,
            reason=str(data.get("reason") or ""),
            timestamp_inversions=[str(x) for x in (data.get("timestamp_inversions") or [])],
            raw=dict(data),
        )


def verify_local_hash_chain(entries: Sequence[AuditLogEntry]) -> ChainVerificationReport:
    if not entries:
        return ChainVerificationReport(valid=True, checked_count=0, head_hash=GENESIS_PREV_HASH, merkle_root=GENESIS_PREV_HASH)
    prev = entries[0].prev_hash
    inversions: list[str] = []
    last_ts: datetime | None = None
    leaf_hashes: list[str] = []
    for idx, item in enumerate(entries):
        if idx > 0 and item.prev_hash != prev:
            return ChainVerificationReport(
                valid=False,
                checked_count=idx + 1,
                head_hash=prev,
                merkle_root=build_merkle_root(leaf_hashes),
                broken_at_id=item.id,
                reason=f"prev_hash mismatch at index {idx}",
                timestamp_inversions=inversions,
            )
        if not item.entry_hash:
            return ChainVerificationReport(
                valid=False,
                checked_count=idx + 1,
                head_hash=prev,
                merkle_root=build_merkle_root(leaf_hashes),
                broken_at_id=item.id,
                reason="missing entry_hash",
                timestamp_inversions=inversions,
            )
        if last_ts is not None and item.created_at is not None and item.created_at < last_ts:
            inversions.append(item.id)
        if item.created_at is not None:
            last_ts = item.created_at
        prev = item.entry_hash
        leaf_hashes.append(item.entry_hash)
    return ChainVerificationReport(
        valid=True,
        checked_count=len(entries),
        head_hash=prev,
        merkle_root=build_merkle_root(leaf_hashes),
        timestamp_inversions=inversions,
    )


def summarize_actor_activity(entries: Sequence[AuditLogEntry]) -> dict[str, Any]:
    actors: Counter[str] = Counter()
    actions: Counter[str] = Counter()
    resources: Counter[str] = Counter()
    privileged = 0
    for entry in entries:
        actors[entry.actor_email or entry.actor_id or "system"] += 1
        actions[entry.action or "unknown"] += 1
        resources[entry.resource_type or "unknown"] += 1
        if entry.is_privileged_action:
            privileged += 1
    return {
        "total_events": len(entries),
        "privileged_events": privileged,
        "privileged_ratio": round(privileged / len(entries), 4) if entries else 0.0,
        "top_actors": dict(actors.most_common(10)),
        "top_actions": dict(actions.most_common(15)),
        "by_resource_type": dict(resources.most_common()),
    }


def detect_burst_anomalies(
    entries: Sequence[AuditLogEntry],
    *,
    window_seconds: int = 60,
    threshold: int = 20,
) -> list[dict[str, Any]]:
    by_actor: dict[str, list[datetime]] = {}
    for entry in entries:
        if entry.created_at is None:
            continue
        key = entry.actor_email or entry.actor_id or "system"
        by_actor.setdefault(key, []).append(entry.created_at)
    alerts: list[dict[str, Any]] = []
    for actor, timestamps in by_actor.items():
        ordered = sorted(timestamps)
        left = 0
        peak = 0
        for right, ts in enumerate(ordered):
            while (ts - ordered[left]).total_seconds() > window_seconds:
                left += 1
            count = right - left + 1
            if count > peak:
                peak = count
        if peak >= threshold:
            alerts.append({"actor": actor, "peak_events_in_window": peak, "window_seconds": window_seconds})
    alerts.sort(key=lambda a: (-a["peak_events_in_window"], a["actor"]))
    return alerts


class AuditLogsResource(BaseSyncResource[AuditLogEntry]):
    """Typed client for immutable SHA-256 hash-chained audit logs and Merkle verification."""

    resource_path = "/api/v1/audit-logs"
    resource_name = "audit_log"
    model_factory = staticmethod(AuditLogEntry.from_payload)

    def _guard_immutable(self, operation: str, allow_server_probe: bool) -> None:
        if not allow_server_probe:
            raise ImmutableAuditLogError(
                f"Audit logs are strictly immutable; '{operation}' is blocked client-side",
                status_code=403,
                code="AUDIT_LOG_IMMUTABLE",
            )

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        actor_id: str | None = None,
        action: str | None = None,
        resource_type: str | None = None,
        resource_id: str | None = None,
        since: str | datetime | None = None,
        until: str | datetime | None = None,
    ) -> Page[dict[str, Any]]:
        params = (
            FilterBuilder()
            .eq("actor_id", actor_id)
            .eq("action", action)
            .eq("resource_type", resource_type)
            .eq("resource_id", resource_id)
            .window(since=since, until=until)
            .build()
        )
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def list_typed(self, *, page_size: int = 100) -> list[AuditLogEntry]:
        return [AuditLogEntry.from_payload(r) for r in self._iter_raw_all(page_size=page_size)]

    def get(self, log_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get_item(log_id))

    def get_typed(self, log_id: str) -> AuditLogEntry:
        return AuditLogEntry.from_payload(self.get(log_id))

    def append(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return self._expect_dict(self._post("", body=dict(payload)))

    def actions(self) -> list[str]:
        raw = self._get("actions")
        if isinstance(raw, list):
            return [str(x) for x in raw]
        if isinstance(raw, dict):
            return [str(x) for x in (raw.get("actions") or raw.get("items") or [])]
        return []

    def actors(self) -> list[dict[str, Any]]:
        return self._expect_list(self._get("actors"))

    def chain_head(self) -> dict[str, Any]:
        return self._expect_dict(self._get("chain-head"))

    def enums(self) -> dict[str, Any]:
        return self._expect_dict(self._get("enums"))

    def stats(self) -> dict[str, Any]:
        return self._expect_dict(self._get("stats"))

    def integrity_report(self) -> dict[str, Any]:
        return self._expect_dict(self._get("integrity-report"))

    def merkle_root(self) -> dict[str, Any]:
        return self._expect_dict(self._get("merkle-root"))

    def merkle_proof(self, log_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get(f"merkle-proof/{log_id.strip()}"))

    def resource_timeline(self, resource_type: str, resource_id: str) -> list[dict[str, Any]]:
        return self._expect_list(self._get(f"resources/{resource_type.strip()}/{resource_id.strip()}"))

    def simulate_verify(self, payload: Mapping[str, Any]) -> ChainVerificationReport:
        return ChainVerificationReport.from_payload(self._expect_dict(self._post("simulate-verify", body=dict(payload))))

    def verify_chain(self) -> ChainVerificationReport:
        return ChainVerificationReport.from_payload(self._expect_dict(self._get("verify-chain")))

    def export_csv(self) -> ExportArtifact:
        return self._export_artifact("export/csv", fmt="csv")

    def export_json(self) -> ExportArtifact:
        return self._export_artifact("export/json", fmt="json")

    def update(
        self,
        log_id: str,
        changes: Mapping[str, Any],
        *,
        allow_server_probe: bool = False,
    ) -> dict[str, Any]:
        self._guard_immutable("patch", allow_server_probe)
        return self._expect_dict(self._patch_item(log_id, "", body=dict(changes)))

    def replace(
        self,
        log_id: str,
        payload: Mapping[str, Any],
        *,
        allow_server_probe: bool = False,
    ) -> dict[str, Any]:
        self._guard_immutable("put", allow_server_probe)
        return self._expect_dict(self._put_item(log_id, "", body=dict(payload)))

    def delete(self, log_id: str, *, allow_server_probe: bool = False) -> dict[str, Any]:
        self._guard_immutable("delete", allow_server_probe)
        return self._expect_dict(self._delete_item(log_id))

    def clone(self, log_id: str, *, allow_server_probe: bool = False) -> dict[str, Any]:
        self._guard_immutable("clone", allow_server_probe)
        return self._expect_dict(self._post_item(log_id, "clone", body={}))

    def clone_legacy(self, log_id: str, *, allow_server_probe: bool = False) -> dict[str, Any]:
        self._guard_immutable("clone_legacy", allow_server_probe)
        return self._expect_dict(self._post(f"clone/{log_id.strip()}", body={}))

    def set_status(self, log_id: str, status: str, *, allow_server_probe: bool = False) -> dict[str, Any]:
        self._guard_immutable("status", allow_server_probe)
        return self._expect_dict(self._post_item(log_id, "status", body={"status": status}))

    def bulk_delete(self, log_ids: Sequence[str], *, allow_server_probe: bool = False) -> dict[str, Any]:
        self._guard_immutable("bulk_delete", allow_server_probe)
        return self._expect_dict(self._post("bulk-delete", body={"log_ids": list(log_ids)}))

    def bulk_status(self, log_ids: Sequence[str], status: str, *, allow_server_probe: bool = False) -> dict[str, Any]:
        self._guard_immutable("bulk_status", allow_server_probe)
        return self._expect_dict(self._post("bulk-status", body={"log_ids": list(log_ids), "status": status}))

    def full_forensic_audit(self, *, burst_threshold: int = 20) -> dict[str, Any]:
        server_verify = self.verify_chain()
        entries = self.list_typed(page_size=100)
        local_verify = verify_local_hash_chain(entries)
        return {
            "server_valid": server_verify.valid,
            "local_valid": local_verify.valid,
            "server_checked": server_verify.checked_count,
            "local_checked": local_verify.checked_count,
            "local_merkle_root": local_verify.merkle_root,
            "actor_summary": summarize_actor_activity(entries),
            "burst_anomalies": detect_burst_anomalies(entries, threshold=burst_threshold),
        }


@dataclass(slots=True)
class AuditCheckpoint:
    checkpoint_id: str
    entry_count: int
    head_hash: str
    merkle_root: str
    created_at: str = ""

    def fingerprint(self) -> str:
        raw = canonical_json_bytes(
            {
                "checkpoint_id": self.checkpoint_id,
                "entry_count": self.entry_count,
                "head_hash": self.head_hash,
                "merkle_root": self.merkle_root,
            }
        )
        return hashlib.sha256(raw).hexdigest()


def build_audit_checkpoint(checkpoint_id: str, entries: Sequence[AuditLogEntry]) -> AuditCheckpoint:
    report = verify_local_hash_chain(entries)
    ts = entries[-1].created_at.isoformat() if entries and entries[-1].created_at else ""
    return AuditCheckpoint(
        checkpoint_id=checkpoint_id,
        entry_count=len(entries),
        head_hash=report.head_hash,
        merkle_root=report.merkle_root,
        created_at=ts,
    )


def compare_audit_checkpoints(baseline: AuditCheckpoint, current: AuditCheckpoint) -> dict[str, Any]:
    if current.entry_count < baseline.entry_count:
        return {
            "status": "truncated",
            "entry_delta": current.entry_count - baseline.entry_count,
            "head_changed": current.head_hash != baseline.head_hash,
            "merkle_changed": current.merkle_root != baseline.merkle_root,
        }
    if current.entry_count == baseline.entry_count and current.head_hash != baseline.head_hash:
        return {
            "status": "tampered_rewrite",
            "entry_delta": 0,
            "head_changed": True,
            "merkle_changed": current.merkle_root != baseline.merkle_root,
        }
    return {
        "status": "extended" if current.entry_count > baseline.entry_count else "unchanged",
        "entry_delta": current.entry_count - baseline.entry_count,
        "head_changed": current.head_hash != baseline.head_hash,
        "merkle_changed": current.merkle_root != baseline.merkle_root,
    }


def detect_sequence_gaps(entries: Sequence[AuditLogEntry]) -> list[dict[str, int]]:
    seqs = sorted(e.seq for e in entries if e.seq > 0)
    gaps: list[dict[str, int]] = []
    for prev_s, curr_s in zip(seqs, seqs[1:], strict=False):
        if curr_s > prev_s + 1:
            gaps.append({"after_seq": prev_s, "before_seq": curr_s, "missing_count": curr_s - prev_s - 1})
    return gaps


def detect_prev_hash_forks(entries: Sequence[AuditLogEntry]) -> dict[str, list[str]]:
    children_by_prev: dict[str, list[str]] = {}
    for entry in entries:
        if entry.prev_hash and entry.prev_hash != GENESIS_PREV_HASH:
            children_by_prev.setdefault(entry.prev_hash, []).append(entry.id)
    return {prev: ids for prev, ids in children_by_prev.items() if len(ids) > 1}


def filter_audit_entries(
    entries: Sequence[AuditLogEntry],
    *,
    actor: str | None = None,
    action_prefix: str | None = None,
    resource_type: str | None = None,
    privileged_only: bool = False,
) -> list[AuditLogEntry]:
    actor_l = actor.strip().lower() if actor else None
    prefix_l = action_prefix.strip().lower() if action_prefix else None
    rtype_l = resource_type.strip().lower() if resource_type else None
    matched: list[AuditLogEntry] = []
    for item in entries:
        if actor_l and actor_l not in (item.actor_email.lower(), item.actor_id.lower()):
            continue
        if prefix_l and not item.action.lower().startswith(prefix_l):
            continue
        if rtype_l and item.resource_type.lower() != rtype_l:
            continue
        if privileged_only and not item.is_privileged_action:
            continue
        matched.append(item)
    return matched


def compute_actor_risk_scores(entries: Sequence[AuditLogEntry]) -> list[dict[str, Any]]:
    weights = {"delete": 5, "revoke": 4, "role": 6, "waive": 4, "secret": 5, "rotate": 3}
    scores: dict[str, dict[str, Any]] = {}
    for item in entries:
        actor = item.actor_email or item.actor_id or "system"
        bucket = scores.setdefault(actor, {"actor": actor, "events": 0, "risk_score": 0, "privileged_events": 0})
        bucket["events"] += 1
        lower_act = item.action.lower()
        evt_pts = 0
        for tok, pts in weights.items():
            if tok in lower_act:
                evt_pts = max(evt_pts, pts)
        if evt_pts > 0:
            bucket["privileged_events"] += 1
            bucket["risk_score"] += evt_pts
    ranked = list(scores.values())
    ranked.sort(key=lambda row: (-row["risk_score"], -row["events"], row["actor"]))
    return ranked


def build_compliance_evidence_pack(
    entries: Sequence[AuditLogEntry],
    *,
    pack_id: str = "soc2-evidence",
) -> dict[str, Any]:
    chain_check = verify_local_hash_chain(entries)
    gaps = detect_sequence_gaps(entries)
    forks = detect_prev_hash_forks(entries)
    return {
        "pack_id": pack_id,
        "entry_count": len(entries),
        "chain_valid": chain_check.valid,
        "merkle_root": chain_check.merkle_root,
        "head_hash": chain_check.head_hash,
        "sequence_gaps": gaps,
        "prev_hash_forks": forks,
        "timestamp_inversions": chain_check.timestamp_inversions,
        "actor_risk": compute_actor_risk_scores(entries),
        "activity_summary": summarize_actor_activity(entries),
        "compliant": chain_check.valid and not gaps and not forks,
    }


def verify_entry_rehash(entry: AuditLogEntry) -> bool:
    created = entry.created_at.isoformat() if entry.created_at else ""
    recomputed = compute_local_entry_hash(
        prev_hash=entry.prev_hash,
        actor_id=entry.actor_id,
        action=entry.action,
        resource_type=entry.resource_type,
        resource_id=entry.resource_id,
        payload=entry.payload,
        created_at=created,
    )
    return bool(entry.entry_hash) and recomputed == entry.entry_hash.strip().lower()
