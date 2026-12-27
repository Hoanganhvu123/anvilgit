"""Strictly immutable SHA-256 hash-chained audit logs with Merkle root verification."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.db.models import AuditLog, Organization, User, compute_audit_log_hash
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/audit-logs", tags=["audit-logs"])

GENESIS_AUDIT_HASH = "0" * 64
IMMUTABLE_ERROR = "Audit logs are strictly immutable and append-only; modification, cloning, or deletion is forbidden."


class AuditAppendPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    org_id: str | None = None
    actor_id: str | None = None
    actor_label: str = "system"
    action: str = "audit.manual_note"
    resource_type: str = "system"
    resource_id: str = ""
    payload_json: dict[str, Any] = Field(default_factory=dict)
    ip_address: str | None = None


class AuditMutationAttempt(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ids: list[str] = Field(default_factory=list)
    status: str | None = None
    reason: str | None = None


class AuditTamperSimPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    org_id: str | None = None
    corrupt_sequence: int | None = None
    corrupt_payload_key: str = "tampered"


def _compute_merkle_tree(leaves: list[str]) -> tuple[str, list[list[str]]]:
    if not leaves:
        return GENESIS_AUDIT_HASH, [[GENESIS_AUDIT_HASH]]
    level = [leaf.lower() for leaf in leaves]
    levels: list[list[str]] = [level]
    while len(level) > 1:
        next_level: list[str] = []
        for idx in range(0, len(level), 2):
            left = level[idx]
            right = level[idx + 1] if idx + 1 < len(level) else left
            combined = hashlib.sha256(f"{left}:{right}".encode("ascii")).hexdigest()
            next_level.append(combined)
        level = next_level
        levels.append(level)
    return level[0], levels


def _build_merkle_proof(leaves: list[str], target_index: int) -> dict[str, Any]:
    root, levels = _compute_merkle_tree(leaves)
    proof: list[dict[str, str]] = []
    idx = target_index
    for level in levels[:-1]:
        if idx % 2 == 0:
            sibling_idx = idx + 1 if idx + 1 < len(level) else idx
            proof.append({"position": "right", "hash": level[sibling_idx]})
        else:
            proof.append({"position": "left", "hash": level[idx - 1]})
        idx //= 2
    return {"root": root, "leaf_index": target_index, "leaf_hash": leaves[target_index], "proof": proof}


def _verify_org_chain(rows: list[AuditLog]) -> dict[str, Any]:
    expected_prev = GENESIS_AUDIT_HASH
    expected_seq = 1
    tampered: list[dict[str, Any]] = []
    leaves: list[str] = []
    for entry in rows:
        leaves.append(entry.entry_hash)
        recomputed = compute_audit_log_hash(
            entry.prev_hash,
            entry.sequence,
            entry.actor_label,
            entry.action,
            entry.resource_type,
            entry.resource_id,
            entry.payload_json or {},
        )
        reasons: list[str] = []
        if entry.sequence != expected_seq:
            reasons.append(f"sequence_gap:expected={expected_seq}:actual={entry.sequence}")
        if entry.prev_hash != expected_prev:
            reasons.append(f"prev_hash_mismatch:expected={expected_prev[:12]}:actual={entry.prev_hash[:12]}")
        if entry.entry_hash != recomputed:
            reasons.append("entry_hash_tampered")
        if reasons:
            tampered.append(
                {
                    "id": entry.id,
                    "sequence": entry.sequence,
                    "action": entry.action,
                    "reasons": reasons,
                    "expected_hash": recomputed,
                    "stored_hash": entry.entry_hash,
                }
            )
        expected_prev = entry.entry_hash
        expected_seq = entry.sequence + 1
    merkle_root, _ = _compute_merkle_tree(leaves)
    first_broken = tampered[0] if tampered else None
    return {
        "valid": len(tampered) == 0,
        "checked_count": len(rows),
        "genesis_hash": GENESIS_AUDIT_HASH,
        "head_hash": rows[-1].entry_hash if rows else GENESIS_AUDIT_HASH,
        "merkle_root": merkle_root,
        "tampered_count": len(tampered),
        "broken_at_sequence": first_broken["sequence"] if first_broken else None,
        "broken_id": first_broken["id"] if first_broken else None,
        "tampered_rows": tampered,
    }


def _format_audit_row(entry: AuditLog) -> dict[str, Any]:
    return {
        "id": entry.id,
        "org_id": entry.org_id,
        "sequence": entry.sequence,
        "actor_id": entry.actor_id,
        "actor_label": entry.actor_label,
        "action": entry.action,
        "resource_type": entry.resource_type,
        "resource_id": entry.resource_id,
        "payload_json": entry.payload_json or {},
        "prev_hash": entry.prev_hash,
        "entry_hash": entry.entry_hash,
        "ip_address": entry.ip_address,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
    }


def _resolve_audit_org(db: Session, org_id: str | None) -> Organization:
    if org_id is not None:
        org = db.get(Organization, org_id)
        if org is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
        return org
    org = db.execute(select(Organization).order_by(Organization.created_at.asc())).scalars().first()
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No organization exists for audit log")
    return org


@router.get("/enums", summary="List immutability policy invariants and hash algorithms")
def get_audit_policy_enums() -> dict[str, Any]:
    return {
        "hash_algorithm": "sha256",
        "merkle_mode": "binary_sha256_duplicated_odd",
        "genesis_hash": GENESIS_AUDIT_HASH,
        "immutable": True,
        "blocked_verbs": ["PATCH", "PUT", "DELETE"],
        "blocked_operations": ["status", "bulk-status", "bulk-delete", "clone"],
    }


@router.get("/verify-chain", summary="Verify SHA-256 hash chain integrity and return Merkle root header")
def verify_audit_chain(
    response: Response,
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    org = _resolve_audit_org(db, org_id)
    rows = list(
        db.execute(select(AuditLog).where(AuditLog.org_id == org.id).order_by(AuditLog.sequence.asc()))
        .scalars()
        .all()
    )
    report = _verify_org_chain(rows)
    report["org_id"] = org.id
    report["org_slug"] = org.slug
    response.headers["X-Audit-Merkle-Root"] = report["merkle_root"]
    response.headers["X-Audit-Chain-Valid"] = "true" if report["valid"] else "false"
    response.headers["X-Audit-Checked-Count"] = str(report["checked_count"])
    return report


@router.get("/merkle-root", summary="Compute current Merkle root for organization audit chain")
def get_merkle_root(
    response: Response,
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    org = _resolve_audit_org(db, org_id)
    hashes = list(
        db.execute(select(AuditLog.entry_hash).where(AuditLog.org_id == org.id).order_by(AuditLog.sequence.asc()))
        .scalars()
        .all()
    )
    root, levels = _compute_merkle_tree(hashes)
    response.headers["X-Audit-Merkle-Root"] = root
    return {
        "org_id": org.id,
        "leaf_count": len(hashes),
        "tree_height": len(levels),
        "merkle_root": root,
        "head_hash": hashes[-1] if hashes else GENESIS_AUDIT_HASH,
    }


@router.get("/chain-head", summary="Return latest sequence and entry_hash for organization chain")
def get_chain_head(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    org = _resolve_audit_org(db, org_id)
    latest = (
        db.execute(select(AuditLog).where(AuditLog.org_id == org.id).order_by(AuditLog.sequence.desc()))
        .scalars()
        .first()
    )
    if latest is None:
        return {"org_id": org.id, "sequence": 0, "head_hash": GENESIS_AUDIT_HASH, "empty": True}
    return {
        "org_id": org.id,
        "id": latest.id,
        "sequence": latest.sequence,
        "head_hash": latest.entry_hash,
        "action": latest.action,
        "created_at": latest.created_at.isoformat() if latest.created_at else None,
        "empty": False,
    }


@router.get("/stats", summary="Aggregate audit volume by action, resource type, and actor")
def get_audit_stats(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    base_filter = [AuditLog.org_id == org_id] if org_id else []
    total = int(db.execute(select(func.count()).select_from(AuditLog).where(*base_filter)).scalar_one() or 0)
    action_rows = db.execute(
        select(AuditLog.action, func.count()).where(*base_filter).group_by(AuditLog.action).order_by(func.count().desc()).limit(25)
    ).all()
    res_rows = db.execute(
        select(AuditLog.resource_type, func.count()).where(*base_filter).group_by(AuditLog.resource_type)
    ).all()
    actor_rows = db.execute(
        select(AuditLog.actor_label, func.count()).where(*base_filter).group_by(AuditLog.actor_label).order_by(func.count().desc()).limit(15)
    ).all()
    return {
        "total_entries": total,
        "by_action": {str(a): int(c) for a, c in action_rows},
        "by_resource_type": {str(r): int(c) for r, c in res_rows},
        "top_actors": {str(u): int(c) for u, c in actor_rows},
    }


@router.get("/actors", summary="List distinct actors observed in audit logs")
def list_audit_actors(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(AuditLog.actor_label, func.count(), func.max(AuditLog.created_at)).group_by(AuditLog.actor_label)
    if org_id:
        stmt = stmt.where(AuditLog.org_id == org_id)
    rows = db.execute(stmt.order_by(func.count().desc())).all()
    return {
        "count": len(rows),
        "actors": [
            {"actor_label": str(lbl), "event_count": int(cnt), "last_seen_at": ts.isoformat() if ts else None}
            for lbl, cnt, ts in rows
        ],
    }


@router.get("/actions", summary="List distinct actions recorded in audit logs")
def list_audit_actions(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(AuditLog.action, func.count()).group_by(AuditLog.action)
    if org_id:
        stmt = stmt.where(AuditLog.org_id == org_id)
    rows = db.execute(stmt.order_by(AuditLog.action.asc())).all()
    return {"count": len(rows), "actions": [{"action": str(act), "count": int(cnt)} for act, cnt in rows]}


@router.get("/integrity-report", summary="Run full chain integrity report across all organizations")
def get_global_integrity_report(response: Response, db: Session = Depends(get_db)) -> dict[str, Any]:
    orgs = db.execute(select(Organization).order_by(Organization.slug.asc())).scalars().all()
    per_org: list[dict[str, Any]] = []
    all_roots: list[str] = []
    all_valid = True
    for org in orgs:
        entries = list(
            db.execute(select(AuditLog).where(AuditLog.org_id == org.id).order_by(AuditLog.sequence.asc()))
            .scalars()
            .all()
        )
        res = _verify_org_chain(entries)
        all_roots.append(res["merkle_root"])
        if not res["valid"]:
            all_valid = False
        per_org.append(
            {
                "org_id": org.id,
                "slug": org.slug,
                "valid": res["valid"],
                "checked_count": res["checked_count"],
                "merkle_root": res["merkle_root"],
                "tampered_count": res["tampered_count"],
            }
        )
    global_root, _ = _compute_merkle_tree(all_roots)
    response.headers["X-Audit-Merkle-Root"] = global_root
    return {"all_valid": all_valid, "organization_count": len(orgs), "global_merkle_root": global_root, "organizations": per_org}


@router.get("/resources/{resource_type}/{resource_id}", summary="Retrieve full audit trail for a specific resource")
def list_resource_audit_history(
    resource_type: str,
    resource_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        db.execute(
            select(AuditLog)
            .where(AuditLog.resource_type == resource_type, AuditLog.resource_id == resource_id)
            .order_by(AuditLog.sequence.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return {"resource_type": resource_type, "resource_id": resource_id, "count": len(rows), "items": [_format_audit_row(r) for r in rows]}


@router.get("/export/csv", summary="Export audit logs as OWASP-neutralized CSV with Merkle root header")
def export_audit_csv(
    org_id: str | None = Query(default=None),
    action: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(AuditLog).order_by(AuditLog.sequence.asc())
    if org_id:
        stmt = stmt.where(AuditLog.org_id == org_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    entries = list(db.execute(stmt).scalars().all())
    root, _ = _compute_merkle_tree([e.entry_hash for e in entries])
    csv_rows = [
        {
            "sequence": e.sequence,
            "org_id": e.org_id,
            "actor_label": e.actor_label,
            "action": e.action,
            "resource_type": e.resource_type,
            "resource_id": e.resource_id,
            "payload_json": e.payload_json,
            "prev_hash": e.prev_hash,
            "entry_hash": e.entry_hash,
            "ip_address": e.ip_address,
            "created_at": e.created_at.isoformat() if e.created_at else "",
        }
        for e in entries
    ]
    fname = sanitize_export_filename("anvilgit_audit_logs.csv")
    return Response(
        content=rows_to_csv_bytes(csv_rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"', "X-Audit-Merkle-Root": root},
    )


@router.get("/export/json", summary="Export audit logs as JSONL with Merkle root header")
def export_audit_jsonl(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> Response:
    stmt = select(AuditLog).order_by(AuditLog.sequence.asc())
    if org_id:
        stmt = stmt.where(AuditLog.org_id == org_id)
    entries = list(db.execute(stmt).scalars().all())
    root, _ = _compute_merkle_tree([e.entry_hash for e in entries])
    fname = sanitize_export_filename("anvilgit_audit_logs.jsonl", default_ext=".jsonl")
    return Response(
        content=rows_to_jsonl_bytes([_format_audit_row(e) for e in entries]),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="{fname}"', "X-Audit-Merkle-Root": root},
    )


@router.get("/merkle-proof/{log_id}", summary="Generate cryptographic Merkle inclusion proof for one audit log")
def get_audit_merkle_proof(log_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    target = db.get(AuditLog, log_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"AuditLog not found: {log_id}")
    rows = list(
        db.execute(select(AuditLog).where(AuditLog.org_id == target.org_id).order_by(AuditLog.sequence.asc()))
        .scalars()
        .all()
    )
    leaves = [r.entry_hash for r in rows]
    idx = next((i for i, r in enumerate(rows) if r.id == target.id), -1)
    if idx < 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Entry not located in org chain")
    proof = _build_merkle_proof(leaves, idx)
    proof["log_id"] = target.id
    proof["sequence"] = target.sequence
    proof["org_id"] = target.org_id
    return proof


@router.get("", summary="List immutable audit logs with filtering and pagination")
def list_audit_logs(
    org_id: str | None = Query(default=None),
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    resource_id: str | None = Query(default=None),
    actor_label: str | None = Query(default=None),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(AuditLog).order_by(AuditLog.sequence.desc())
    if org_id:
        stmt = stmt.where(AuditLog.org_id == org_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if resource_type:
        stmt = stmt.where(AuditLog.resource_type == resource_type)
    if resource_id:
        stmt = stmt.where(AuditLog.resource_id == resource_id)
    if actor_label:
        stmt = stmt.where(AuditLog.actor_label.ilike(f"%{actor_label.strip()}%"))
    if since:
        stmt = stmt.where(AuditLog.created_at >= since)
    if until:
        stmt = stmt.where(AuditLog.created_at <= until)
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return page.to_dict(_format_audit_row)


@router.post("", status_code=status.HTTP_201_CREATED, summary="Append a new SHA-256 hash-chained audit record")
def append_audit_log(payload: AuditAppendPayload, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    org = _resolve_audit_org(db, payload.org_id)
    if payload.actor_id is not None and db.get(User, payload.actor_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Actor user not found: {payload.actor_id}")
    last = (
        db.execute(select(AuditLog).where(AuditLog.org_id == org.id).order_by(AuditLog.sequence.desc()))
        .scalars()
        .first()
    )
    next_seq = (last.sequence + 1) if last is not None else 1
    prev_hash = last.entry_hash if last is not None else GENESIS_AUDIT_HASH
    resource_id = payload.resource_id or f"note-{uuid.uuid4().hex[:8]}"
    entry_hash = compute_audit_log_hash(
        prev_hash,
        next_seq,
        payload.actor_label,
        payload.action,
        payload.resource_type,
        resource_id,
        payload.payload_json,
    )
    client_ip = payload.ip_address or (request.client.host if request.client else "127.0.0.1")
    row = AuditLog(
        org_id=org.id,
        sequence=next_seq,
        actor_id=payload.actor_id,
        actor_label=payload.actor_label,
        action=payload.action,
        resource_type=payload.resource_type,
        resource_id=resource_id,
        payload_json=dict(payload.payload_json),
        prev_hash=prev_hash,
        entry_hash=entry_hash,
        ip_address=client_ip,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _format_audit_row(row)


@router.post("/simulate-verify", summary="Dry-run tamper simulation against current chain without mutating DB")
def simulate_tamper_verification(payload: AuditTamperSimPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    org = _resolve_audit_org(db, payload.org_id)
    rows = list(
        db.execute(select(AuditLog).where(AuditLog.org_id == org.id).order_by(AuditLog.sequence.asc()))
        .scalars()
        .all()
    )
    baseline = _verify_org_chain(rows)
    if not rows:
        return {"org_id": org.id, "baseline_valid": baseline["valid"], "simulated_valid": True, "note": "empty_chain"}
    target_seq = payload.corrupt_sequence if payload.corrupt_sequence is not None else rows[0].sequence
    simulated_tampered: list[dict[str, Any]] = []
    expected_prev = GENESIS_AUDIT_HASH
    for entry in rows:
        effective_payload = dict(entry.payload_json or {})
        if entry.sequence == target_seq:
            effective_payload[payload.corrupt_payload_key] = True
        digest = compute_audit_log_hash(
            entry.prev_hash,
            entry.sequence,
            entry.actor_label,
            entry.action,
            entry.resource_type,
            entry.resource_id,
            effective_payload,
        )
        if digest != entry.entry_hash or entry.prev_hash != expected_prev:
            simulated_tampered.append({"sequence": entry.sequence, "stored": entry.entry_hash, "recomputed": digest})
        expected_prev = entry.entry_hash
    return {
        "org_id": org.id,
        "simulated_corrupt_sequence": target_seq,
        "baseline_valid": baseline["valid"],
        "simulated_valid": len(simulated_tampered) == 0,
        "detected_count": len(simulated_tampered),
        "detections": simulated_tampered,
    }


@router.post("/bulk-status", summary="Forbidden bulk-status endpoint enforcing audit immutability")
def block_bulk_status(_payload: AuditMutationAttempt | None = None) -> None:
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=IMMUTABLE_ERROR)


@router.post("/bulk-delete", summary="Forbidden bulk-delete endpoint enforcing audit immutability")
def block_bulk_delete_post(_payload: AuditMutationAttempt | None = None) -> None:
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=IMMUTABLE_ERROR)


@router.delete("/bulk-delete", summary="Forbidden bulk-delete endpoint enforcing audit immutability")
def block_bulk_delete(_payload: AuditMutationAttempt | None = None) -> None:
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=IMMUTABLE_ERROR)


@router.post("/clone/{log_id}", summary="Forbidden clone endpoint enforcing audit immutability")
def block_clone_alt(log_id: str) -> None:
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"{IMMUTABLE_ERROR} (id={log_id})")


@router.get("/{log_id}", summary="Read a single immutable audit log entry")
def get_audit_log(log_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    entry = db.get(AuditLog, log_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"AuditLog not found: {log_id}")
    return _format_audit_row(entry)


@router.patch("/{log_id}", summary="Forbidden PATCH enforcing strict audit immutability")
def block_patch_audit(log_id: str) -> None:
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"{IMMUTABLE_ERROR} (id={log_id})")


@router.put("/{log_id}", summary="Forbidden PUT enforcing strict audit immutability")
def block_put_audit(log_id: str) -> None:
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"{IMMUTABLE_ERROR} (id={log_id})")


@router.delete("/{log_id}", summary="Forbidden DELETE enforcing strict audit immutability")
def block_delete_audit(log_id: str) -> None:
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"{IMMUTABLE_ERROR} (id={log_id})")


@router.post("/{log_id}/status", summary="Forbidden status mutation enforcing strict audit immutability")
def block_post_status_audit(log_id: str) -> None:
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"{IMMUTABLE_ERROR} (id={log_id})")


@router.patch("/{log_id}/status", summary="Forbidden status patch enforcing strict audit immutability")
def block_patch_status_audit(log_id: str) -> None:
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"{IMMUTABLE_ERROR} (id={log_id})")


@router.post("/{log_id}/clone", summary="Forbidden clone enforcing strict audit immutability")
def block_clone_audit(log_id: str) -> None:
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"{IMMUTABLE_ERROR} (id={log_id})")
