"""Domain mappers, SSRF guard wrappers, SHA-256 audit chain helpers, secret scanner, and CSV projectors."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.v1.mappers.git_mappers import ensure_org_or_404
from anvilgit_base.api.v1.schemas.security_ops import (
    compute_retry_backoff_seconds,
    estimate_shannon_entropy,
    mask_secret_preview,
)
from anvilgit_base.db.models import (
    AuditLog,
    McpToolInvocation,
    RepoMirror,
    SecretScanFinding,
    WebhookDelivery,
    WebhookEndpoint,
    compute_audit_log_hash,
)
from anvilgit_base.security import check_ssrf_url, compute_hmac_sha256, validate_ssrf_url

GENESIS_AUDIT_HASH = "0" * 64

SECRET_SCAN_RULES: tuple[dict[str, Any], ...] = (
    {
        "rule_id": "aws_access_key",
        "severity": "critical",
        "pattern": re.compile(r"AKIA[0-9A-Z]{16}"),
        "description": "AWS IAM static access key ID",
        "min_entropy": 3.0,
    },
    {
        "rule_id": "github_pat",
        "severity": "critical",
        "pattern": re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
        "description": "GitHub personal or OAuth access token",
        "min_entropy": 3.2,
    },
    {
        "rule_id": "slack_token",
        "severity": "high",
        "pattern": re.compile(r"xox[baprs]-[A-Za-z0-9-]{16,}"),
        "description": "Slack bot or user bearer token",
        "min_entropy": 3.0,
    },
    {
        "rule_id": "private_key_pem",
        "severity": "critical",
        "pattern": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
        "description": "Embedded PEM private key header",
        "min_entropy": 2.5,
    },
    {
        "rule_id": "generic_api_key",
        "severity": "medium",
        "pattern": re.compile(r"(?:api[_-]?key|secret|token)\s*[:=]\s*['\"]([A-Za-z0-9_/\-+=]{18,})['\"]", re.IGNORECASE),
        "description": "Hardcoded API credential literal assignment",
        "min_entropy": 3.5,
    },
    {
        "rule_id": "anvilgit_live_key",
        "severity": "high",
        "pattern": re.compile(r"ag_live_[A-Za-z0-9_\-]{16,}"),
        "description": "AnvilGit live API key committed to source",
        "min_entropy": 3.2,
    },
)


def _utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    normalized = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return normalized.isoformat()


def enforce_safe_outbound_url(raw_url: str, *, allow_http: bool = True) -> str:
    """Delegate strictly to anvilgit_base.security.validate_ssrf_url (HTTP 400 on SSRF/syntax issue)."""
    return validate_ssrf_url(raw_url, allow_http=allow_http)


def assess_outbound_url(raw_url: str, *, allow_http: bool = True) -> dict[str, Any]:
    """Run non-throwing SSRF assessment returning scheme, host, allowed flag, and reason."""
    ok, reason = check_ssrf_url(raw_url, allow_http=allow_http)
    scheme = ""
    hostname = ""
    if isinstance(raw_url, str) and raw_url.strip():
        try:
            parsed = urlsplit(raw_url.strip())
            scheme = parsed.scheme.lower()
            hostname = (parsed.hostname or "").lower()
        except ValueError:
            scheme = ""
            hostname = ""
    return {
        "url": raw_url if isinstance(raw_url, str) else "",
        "allowed": ok,
        "reason": reason,
        "scheme": scheme,
        "hostname": hostname,
    }


def extract_candidate_url_from_mapping(payload: dict[str, Any]) -> str:
    """Pull first explicit URL alias from a webhook or mirror request payload."""
    for key in ("url", "target_url", "remote_url"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val
    return ""


def record_chain_audit_entry(
    db: Session,
    *,
    org_id: str | None,
    action: str,
    resource_type: str,
    resource_id: str = "",
    actor_label: str = "system",
    actor_id: str | None = None,
    payload: dict[str, Any] | None = None,
    ip_address: str = "127.0.0.1",
) -> AuditLog:
    """Append an immutable SHA-256 hash-chained AuditLog entry for an organization."""
    resolved_org_id = org_id or ensure_org_or_404(db, None).id
    latest = (
        db.execute(
            select(AuditLog)
            .where(AuditLog.org_id == resolved_org_id)
            .order_by(desc(AuditLog.sequence))
        )
        .scalars()
        .first()
    )
    prev_hash = latest.entry_hash if latest is not None else GENESIS_AUDIT_HASH
    seq = (latest.sequence + 1) if latest is not None else 1
    body = dict(payload or {})
    entry_hash = compute_audit_log_hash(prev_hash, seq, actor_label, action, resource_type, resource_id, body)
    row = AuditLog(
        org_id=resolved_org_id,
        sequence=seq,
        actor_id=actor_id,
        actor_label=actor_label,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        payload_json=body,
        prev_hash=prev_hash,
        entry_hash=entry_hash,
        ip_address=ip_address,
    )
    db.add(row)
    db.flush()
    return row


def compute_merkle_digest(hashes: list[str]) -> str:
    """Compute binary SHA-256 Merkle root over an ordered sequence of hex digests."""
    if not hashes:
        return GENESIS_AUDIT_HASH
    layer = list(hashes)
    while len(layer) > 1:
        next_layer: list[str] = []
        for idx in range(0, len(layer), 2):
            left = layer[idx]
            right = layer[idx + 1] if idx + 1 < len(layer) else left
            combined = hashlib.sha256(f"{left}:{right}".encode("utf-8")).hexdigest()
            next_layer.append(combined)
        layer = next_layer
    return layer[0]


def verify_audit_sequence(rows: list[AuditLog]) -> dict[str, Any]:
    """Recompute every AuditLog hash link and detect sequence or payload tampering."""
    ordered = sorted(rows, key=lambda r: r.sequence)
    prev = GENESIS_AUDIT_HASH
    collected: list[str] = []
    for row in ordered:
        recomputed = compute_audit_log_hash(
            prev,
            row.sequence,
            row.actor_label,
            row.action,
            row.resource_type,
            row.resource_id,
            dict(row.payload_json or {}),
        )
        if row.prev_hash != prev or row.entry_hash != recomputed:
            return {
                "valid": False,
                "checked_count": len(collected) + 1,
                "merkle_root": compute_merkle_digest(collected),
                "first_tampered_id": row.id,
                "first_tampered_sequence": row.sequence,
                "detail": f"Hash mismatch detected at sequence {row.sequence}",
            }
        prev = row.entry_hash
        collected.append(row.entry_hash)
    return {
        "valid": True,
        "checked_count": len(collected),
        "merkle_root": compute_merkle_digest(collected),
        "first_tampered_id": None,
        "first_tampered_sequence": None,
        "detail": "All audit chain links verified intact",
    }


def ensure_webhook_or_404(db: Session, endpoint_id: str | None) -> WebhookEndpoint:
    """Resolve explicit endpoint_id (404 when missing) or bootstrap a safe WebhookEndpoint."""
    if endpoint_id:
        row = db.execute(select(WebhookEndpoint).where(WebhookEndpoint.id == endpoint_id)).scalars().first()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"WebhookEndpoint '{endpoint_id}' not found")
        return row
    existing = db.execute(select(WebhookEndpoint).order_by(WebhookEndpoint.created_at.asc())).scalars().first()
    if existing is not None:
        return existing
    org = ensure_org_or_404(db, None)
    hook = WebhookEndpoint(
        org_id=org.id,
        name="bootstrap-webhook",
        target_url="https://hooks.example.com/anvilgit",
        events_json=["push"],
        is_active=True,
    )
    db.add(hook)
    db.flush()
    return hook


def map_repo_mirror(row: RepoMirror) -> dict[str, Any]:
    """Serialize RepoMirror ORM row with SSRF safety status indicator."""
    ssrf_ok, ssrf_reason = check_ssrf_url(row.remote_url, allow_http=True)
    return {
        "id": row.id,
        "repo_id": row.repo_id,
        "provider": row.provider,
        "direction": row.direction,
        "remote_url": row.remote_url,
        "branch_filter": row.branch_filter,
        "status": row.status,
        "sync_interval_minutes": row.sync_interval_minutes,
        "last_synced_sha": row.last_synced_sha,
        "last_error": row.last_error,
        "url_ssrf_safe": ssrf_ok,
        "url_ssrf_note": ssrf_reason,
        "last_synced_at": _utc_iso(row.last_synced_at),
        "created_at": _utc_iso(row.created_at),
    }


def map_secret_finding(row: SecretScanFinding) -> dict[str, Any]:
    """Serialize SecretScanFinding with risk classification."""
    risk_band = "critical" if (row.severity == "critical" or row.entropy_bits >= 4.5) else row.severity
    return {
        "id": row.id,
        "repo_id": row.repo_id,
        "commit_sha": row.commit_sha,
        "rule_id": row.rule_id,
        "severity": row.severity,
        "risk_band": risk_band,
        "file_path": row.file_path,
        "lineno": row.lineno,
        "preview": row.preview,
        "entropy_bits": row.entropy_bits,
        "fingerprint": row.fingerprint,
        "status": row.status,
        "created_at": _utc_iso(row.created_at),
    }


def map_webhook_endpoint(row: WebhookEndpoint) -> dict[str, Any]:
    """Serialize WebhookEndpoint safely, omitting secret_hash."""
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "name": row.name,
        "target_url": row.target_url,
        "events_json": list(row.events_json or []),
        "is_active": row.is_active,
        "failure_count": row.failure_count,
        "has_secret": bool(row.secret_hash),
        "last_delivery_at": _utc_iso(row.last_delivery_at),
        "created_at": _utc_iso(row.created_at),
    }


def map_webhook_delivery(row: WebhookDelivery) -> dict[str, Any]:
    """Serialize WebhookDelivery including next recommended retry backoff."""
    next_backoff = compute_retry_backoff_seconds(row.attempt_number) if row.status in {"retrying", "failed"} else 0
    return {
        "id": row.id,
        "endpoint_id": row.endpoint_id,
        "event_type": row.event_type,
        "request_payload_json": dict(row.request_payload_json or {}),
        "signature_header": row.signature_header,
        "response_status": row.response_status,
        "response_body": row.response_body,
        "duration_ms": row.duration_ms,
        "status": row.status,
        "attempt_number": row.attempt_number,
        "next_backoff_seconds": next_backoff,
        "delivered_at": _utc_iso(row.delivered_at),
    }


def map_audit_log_entry(row: AuditLog) -> dict[str, Any]:
    """Serialize AuditLog ORM entity."""
    return {
        "id": row.id,
        "org_id": row.org_id,
        "sequence": row.sequence,
        "actor_id": row.actor_id,
        "actor_label": row.actor_label,
        "action": row.action,
        "resource_type": row.resource_type,
        "resource_id": row.resource_id,
        "payload_json": dict(row.payload_json or {}),
        "prev_hash": row.prev_hash,
        "entry_hash": row.entry_hash,
        "ip_address": row.ip_address,
        "created_at": _utc_iso(row.created_at),
    }


def map_mcp_invocation(row: McpToolInvocation) -> dict[str, Any]:
    """Serialize McpToolInvocation ORM entity."""
    return {
        "id": row.id,
        "org_id": row.org_id,
        "session_id": row.session_id,
        "tool_name": row.tool_name,
        "arguments_json": dict(row.arguments_json or {}),
        "result_summary_json": dict(row.result_summary_json or {}),
        "status": row.status,
        "duration_ms": row.duration_ms,
        "error_message": row.error_message,
        "invoked_at": _utc_iso(row.invoked_at),
    }


def scan_content_for_secrets(content: str, file_path: str = "unknown.txt") -> list[dict[str, Any]]:
    """Scan text content line-by-line against SECRET_SCAN_RULES and Shannon entropy."""
    hits: list[dict[str, Any]] = []
    for lineno, line in enumerate((content or "").splitlines(), start=1):
        for rule in SECRET_SCAN_RULES:
            match = rule["pattern"].search(line)
            if not match:
                continue
            token = match.group(1) if match.lastindex else match.group(0)
            entropy = estimate_shannon_entropy(token)
            if entropy < rule["min_entropy"]:
                continue
            digest = hashlib.sha256(f"{rule['rule_id']}:{file_path}:{lineno}:{token}".encode("utf-8")).hexdigest()
            hits.append(
                {
                    "rule_id": rule["rule_id"],
                    "severity": rule["severity"],
                    "file_path": file_path,
                    "lineno": lineno,
                    "preview": mask_secret_preview(token),
                    "entropy_bits": entropy,
                    "fingerprint": digest,
                }
            )
    return hits


def build_signed_webhook_envelope(secret: str, payload: dict[str, Any], event_type: str) -> tuple[bytes, str]:
    """Serialize webhook payload canonically and compute sha256= HMAC signature header."""
    raw = json.dumps({"event": event_type, "data": payload}, sort_keys=True, separators=(",", ":")).encode("utf-8")
    sig = compute_hmac_sha256(secret or "anvilgit-ephemeral-signing-key", raw)
    return raw, f"sha256={sig}"


def compute_delivery_sla_metrics(deliveries: list[WebhookDelivery]) -> dict[str, Any]:
    """Calculate delivery success rate, SSRF block tally, and latency percentiles."""
    total = len(deliveries)
    if total == 0:
        return {
            "total": 0,
            "delivered": 0,
            "failed": 0,
            "retrying": 0,
            "blocked_ssrf": 0,
            "success_rate": 0.0,
            "avg_duration_ms": 0.0,
            "p95_duration_ms": 0,
        }
    durations = sorted(d.duration_ms for d in deliveries)
    delivered = sum(1 for d in deliveries if d.status == "delivered")
    failed = sum(1 for d in deliveries if d.status == "failed")
    retrying = sum(1 for d in deliveries if d.status == "retrying")
    blocked = sum(1 for d in deliveries if d.status == "blocked_ssrf")
    p95_idx = min(total - 1, int(total * 0.95))
    return {
        "total": total,
        "delivered": delivered,
        "failed": failed,
        "retrying": retrying,
        "blocked_ssrf": blocked,
        "success_rate": round(delivered / total, 4),
        "avg_duration_ms": round(sum(durations) / total, 2),
        "p95_duration_ms": durations[p95_idx],
    }


def simulate_mirror_ref_sync(mirror: RepoMirror, branch_names: list[str], *, direction_override: str | None = None) -> dict[str, Any]:
    """Simulate bidirectional/pull/push mirror branch matching without network egress."""
    ok, reason = check_ssrf_url(mirror.remote_url, allow_http=True)
    effective_dir = direction_override or mirror.direction
    pattern = mirror.branch_filter or "*"
    matched = [b for b in branch_names if pattern == "*" or b.startswith(pattern.rstrip("*"))]
    return {
        "mirror_id": mirror.id,
        "provider": mirror.provider,
        "direction": effective_dir,
        "ssrf_allowed": ok,
        "ssrf_reason": reason,
        "matched_branches": matched,
        "refs_evaluated": len(matched),
    }


def project_mirrors_csv(rows: list[RepoMirror]) -> list[dict[str, Any]]:
    """Project RepoMirror rows for CSV export."""
    return [
        {
            "id": r.id,
            "repo_id": r.repo_id,
            "provider": r.provider,
            "direction": r.direction,
            "remote_url": r.remote_url,
            "branch_filter": r.branch_filter,
            "status": r.status,
            "sync_interval_minutes": r.sync_interval_minutes,
            "last_synced_sha": r.last_synced_sha,
        }
        for r in rows
    ]


def project_secret_findings_csv(rows: list[SecretScanFinding]) -> list[dict[str, Any]]:
    """Project SecretScanFinding rows for CSV export."""
    return [
        {
            "id": r.id,
            "repo_id": r.repo_id,
            "commit_sha": r.commit_sha,
            "rule_id": r.rule_id,
            "severity": r.severity,
            "file_path": r.file_path,
            "lineno": r.lineno,
            "entropy_bits": r.entropy_bits,
            "status": r.status,
        }
        for r in rows
    ]


def project_webhooks_csv(rows: list[WebhookEndpoint]) -> list[dict[str, Any]]:
    """Project WebhookEndpoint rows for CSV export (never exporting secrets)."""
    return [
        {
            "id": r.id,
            "org_id": r.org_id,
            "repo_id": r.repo_id or "",
            "name": r.name,
            "target_url": r.target_url,
            "events": ",".join(r.events_json or []),
            "is_active": r.is_active,
            "failure_count": r.failure_count,
        }
        for r in rows
    ]


def project_deliveries_csv(rows: list[WebhookDelivery]) -> list[dict[str, Any]]:
    """Project WebhookDelivery rows for CSV export."""
    return [
        {
            "id": r.id,
            "endpoint_id": r.endpoint_id,
            "event_type": r.event_type,
            "status": r.status,
            "response_status": r.response_status or "",
            "duration_ms": r.duration_ms,
            "attempt_number": r.attempt_number,
        }
        for r in rows
    ]


__all__ = [
    "GENESIS_AUDIT_HASH",
    "SECRET_SCAN_RULES",
    "assess_outbound_url",
    "build_signed_webhook_envelope",
    "compute_delivery_sla_metrics",
    "compute_merkle_digest",
    "enforce_safe_outbound_url",
    "ensure_webhook_or_404",
    "extract_candidate_url_from_mapping",
    "map_audit_log_entry",
    "map_mcp_invocation",
    "map_repo_mirror",
    "map_secret_finding",
    "map_webhook_delivery",
    "map_webhook_endpoint",
    "project_deliveries_csv",
    "project_mirrors_csv",
    "project_secret_findings_csv",
    "project_webhooks_csv",
    "record_chain_audit_entry",
    "scan_content_for_secrets",
    "simulate_mirror_ref_sync",
    "verify_audit_sequence",
]
