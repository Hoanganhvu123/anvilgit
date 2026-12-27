"""API v1 router for WebhookEndpoint management with strict SSRF HTTP 400 enforcement."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers.git_mappers import ensure_org_or_404, ensure_repo_or_404
from anvilgit_base.api.v1.mappers.security_mappers import (
    assess_outbound_url,
    build_signed_webhook_envelope,
    compute_delivery_sla_metrics,
    enforce_safe_outbound_url,
    extract_candidate_url_from_mapping,
    map_webhook_delivery,
    map_webhook_endpoint,
    project_webhooks_csv,
    record_chain_audit_entry,
)
from anvilgit_base.api.v1.schemas.security_ops import (
    SUPPORTED_WEBHOOK_EVENTS,
    UrlValidationRequest,
    WebhookBatchValidateRequest,
    WebhookEndpointCreate,
    WebhookEndpointUpdate,
    WebhookTestFireRequest,
    normalize_webhook_events,
)
from anvilgit_base.db.models import AuditLog, WebhookDelivery, WebhookEndpoint
from anvilgit_base.db.session import get_db
from anvilgit_base.security import hash_api_key

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

DEFAULT_SAFE_WEBHOOK_URL = "https://hooks.example.com/anvilgit"


def _fetch_endpoint(db: Session, webhook_id: str) -> WebhookEndpoint:
    hook = db.execute(select(WebhookEndpoint).where(WebhookEndpoint.id == webhook_id)).scalars().first()
    if hook is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Webhook endpoint '{webhook_id}' does not exist",
        )
    return hook


def _resolve_url_or_400(raw: str | None, *, fallback: str | None = None, allow_http: bool = True) -> str:
    candidate = raw if raw is not None else fallback
    if candidate is None or not str(candidate).strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Webhook URL must be provided")
    return enforce_safe_outbound_url(str(candidate), allow_http=allow_http)


@router.get("")
def list_webhook_endpoints(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    event: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List webhook endpoints with filtering by org, repo, status, event subscription, or name."""
    stmt = select(WebhookEndpoint).order_by(desc(WebhookEndpoint.created_at))
    if org_id:
        stmt = stmt.where(WebhookEndpoint.org_id == org_id)
    if repo_id:
        stmt = stmt.where(WebhookEndpoint.repo_id == repo_id)
    if is_active is not None:
        stmt = stmt.where(WebhookEndpoint.is_active.is_(is_active))
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(WebhookEndpoint.name.ilike(pattern) | WebhookEndpoint.target_url.ilike(pattern))
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    rows = page.items
    if event:
        evt_lower = event.strip().lower()
        rows = [w for w in rows if evt_lower in {e.lower() for e in (w.events_json or [])} or "*" in (w.events_json or [])]
    return {
        "items": [map_webhook_endpoint(w) for w in rows],
        "total": page.total if not event else len(rows),
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more if not event else False,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_webhook_endpoint(
    payload: WebhookEndpointCreate = Body(default_factory=WebhookEndpointCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Register a webhook endpoint after strict SSRF URL validation (HTTP 400 on unsafe URL)."""
    org = ensure_org_or_404(db, payload.org_id)
    repo_id: str | None = None
    if payload.repo_id is not None:
        repo = ensure_repo_or_404(db, payload.repo_id)
        repo_id = repo.id
    explicit_url = payload.target_url if payload.target_url is not None else payload.url
    safe_url = _resolve_url_or_400(explicit_url, fallback=DEFAULT_SAFE_WEBHOOK_URL, allow_http=True)
    raw_events = payload.events if payload.events is not None else payload.events_json
    events = normalize_webhook_events(raw_events)
    secret_hash = hash_api_key(payload.secret) if payload.secret else ""
    hook_name = (payload.name or f"webhook-{secrets.token_hex(3)}").strip()
    endpoint = WebhookEndpoint(
        org_id=org.id,
        repo_id=repo_id,
        name=hook_name,
        target_url=safe_url,
        events_json=events,
        secret_hash=secret_hash,
        is_active=payload.is_active,
        failure_count=payload.failure_count,
    )
    db.add(endpoint)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="webhook.created",
        resource_type="webhook_endpoint",
        resource_id=endpoint.id,
        payload={"name": endpoint.name, "target_url": safe_url, "events": events},
    )
    db.commit()
    db.refresh(endpoint)
    return map_webhook_endpoint(endpoint)


@router.get("/stats")
def get_webhook_stats(
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute webhook health, active/inactive breakdown, failure totals, and event demand."""
    stmt = select(WebhookEndpoint)
    if org_id:
        stmt = stmt.where(WebhookEndpoint.org_id == org_id)
    endpoints = list(db.execute(stmt).scalars().all())
    active_cnt = sum(1 for w in endpoints if w.is_active)
    failing_cnt = sum(1 for w in endpoints if w.failure_count > 0)
    signed_cnt = sum(1 for w in endpoints if bool(w.secret_hash))
    event_hist: dict[str, int] = {}
    for w in endpoints:
        for ev in w.events_json or []:
            event_hist[ev] = event_hist.get(ev, 0) + 1
    delivery_total = int(db.execute(select(func.count()).select_from(WebhookDelivery)).scalar_one() or 0)
    ssrf_blocks = int(
        db.execute(
            select(func.count()).select_from(WebhookDelivery).where(WebhookDelivery.status == "blocked_ssrf")
        ).scalar_one()
        or 0
    )
    return {
        "total_endpoints": len(endpoints),
        "active_endpoints": active_cnt,
        "inactive_endpoints": len(endpoints) - active_cnt,
        "failing_endpoints": failing_cnt,
        "signed_endpoints": signed_cnt,
        "total_deliveries": delivery_total,
        "ssrf_blocked_deliveries": ssrf_blocks,
        "event_subscriptions": dict(sorted(event_hist.items(), key=lambda kv: (-kv[1], kv[0]))),
    }


@router.get("/export", response_model=None)
def export_webhooks(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export webhook endpoints as JSON or OWASP-safe CSV (never exporting secret hashes)."""
    stmt = select(WebhookEndpoint).order_by(desc(WebhookEndpoint.created_at))
    if org_id:
        stmt = stmt.where(WebhookEndpoint.org_id == org_id)
    hooks = list(db.execute(stmt).scalars().all())
    if fmt.lower() == "csv":
        data = rows_to_csv_bytes(project_webhooks_csv(hooks))
        filename = sanitize_export_filename("anvilgit_webhooks.csv")
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    return {"format": "json", "count": len(hooks), "items": [map_webhook_endpoint(w) for w in hooks]}


@router.get("/export.csv")
def export_webhooks_csv(
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    """Download webhook endpoints as OWASP formula-neutralized CSV."""
    query = select(WebhookEndpoint).order_by(WebhookEndpoint.name.asc())
    if org_id:
        query = query.where(WebhookEndpoint.org_id == org_id)
    items = list(db.execute(query).scalars().all())
    csv_bytes = rows_to_csv_bytes(project_webhooks_csv(items))
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="webhooks_export.csv"'},
    )


@router.get("/events-catalog")
def list_supported_webhook_events() -> dict[str, Any]:
    """Return canonical AnvilGit webhook event types organized by domain prefix."""
    grouped: dict[str, list[str]] = {}
    for name in sorted(SUPPORTED_WEBHOOK_EVENTS):
        domain = name.split(".", 1)[0] if "." in name else "git"
        grouped.setdefault(domain, []).append(name)
    return {"events": sorted(SUPPORTED_WEBHOOK_EVENTS), "count": len(SUPPORTED_WEBHOOK_EVENTS), "by_domain": grouped}


@router.get("/ssrf-policy")
def describe_ssrf_policy() -> dict[str, Any]:
    """Document outbound SSRF defenses enforced on every webhook write and validation route."""
    return {
        "enforcement": "fail-closed HTTP 400",
        "allowed_schemes": ["https", "http"],
        "blocked_ipv4_ranges": [
            "0.0.0.0/8",
            "10.0.0.0/8",
            "100.64.0.0/10",
            "127.0.0.0/8",
            "169.254.0.0/16",
            "172.16.0.0/12",
            "192.168.0.0/16",
            "198.18.0.0/15",
            "224.0.0.0/4",
        ],
        "blocked_ipv6_ranges": ["::1/128", "::ffff:0:0/96", "fc00::/7", "fd00:ec2::/32", "fe80::/10"],
        "blocks_obfuscated_ipv4": ["decimal", "hexadecimal", "octal", "shorthand"],
        "blocks_embedded_credentials": True,
        "blocks_crlf_and_control_chars": True,
        "blocks_cloud_metadata_hosts": True,
    }


@router.post("/validate")
def validate_webhook_url(
    payload: UrlValidationRequest = Body(default_factory=UrlValidationRequest),
) -> dict[str, Any]:
    """Validate candidate webhook URL and reject SSRF/obfuscated addresses with HTTP 400."""
    raw = extract_candidate_url_from_mapping(payload.model_dump())
    safe = _resolve_url_or_400(raw, fallback=None, allow_http=payload.allow_http)
    assessment = assess_outbound_url(safe, allow_http=payload.allow_http)
    return {"valid": True, **assessment}


@router.post("/validate-url")
def validate_webhook_url_alias(
    payload: UrlValidationRequest = Body(default_factory=UrlValidationRequest),
) -> dict[str, Any]:
    """Alias endpoint verifying outbound webhook URL against strict SSRF policy (HTTP 400)."""
    candidate = payload.url or payload.target_url or payload.remote_url or ""
    enforced = enforce_safe_outbound_url(candidate, allow_http=payload.allow_http)
    report = assess_outbound_url(enforced, allow_http=payload.allow_http)
    return {"ok": True, "normalized_url": enforced, "report": report}


@router.post("/ssrf-check")
def check_webhook_ssrf_strict(
    payload: UrlValidationRequest = Body(default_factory=UrlValidationRequest),
) -> dict[str, Any]:
    """Run strict SSRF guard on URL input and raise HTTP 400 when disallowed."""
    target = payload.target_url or payload.url or payload.remote_url
    if not target:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing URL to check for SSRF")
    checked = enforce_safe_outbound_url(target, allow_http=payload.allow_http)
    info = assess_outbound_url(checked, allow_http=payload.allow_http)
    return {"ssrf_safe": True, "checked_url": checked, "scheme": info["scheme"], "hostname": info["hostname"]}


@router.post("/batch-validate")
def batch_validate_webhook_urls(
    payload: WebhookBatchValidateRequest = Body(default_factory=WebhookBatchValidateRequest),
) -> dict[str, Any]:
    """Assess up to 100 URLs non-destructively against the SSRF policy without raising 400."""
    urls = payload.urls[:100]
    results = [assess_outbound_url(u, allow_http=payload.allow_http) for u in urls]
    allowed_cnt = sum(1 for r in results if r["allowed"])
    return {
        "checked_count": len(results),
        "allowed_count": allowed_cnt,
        "blocked_count": len(results) - allowed_cnt,
        "results": results,
    }


@router.get("/failing")
def list_failing_webhooks(
    min_failures: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List webhook endpoints exceeding the consecutive failure threshold."""
    rows = list(
        db.execute(
            select(WebhookEndpoint)
            .where(WebhookEndpoint.failure_count >= min_failures)
            .order_by(desc(WebhookEndpoint.failure_count))
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return {"min_failures": min_failures, "count": len(rows), "items": [map_webhook_endpoint(r) for r in rows]}


@router.get("/inactive")
def list_inactive_webhooks(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List paused or deactivated webhook endpoints."""
    rows = list(
        db.execute(
            select(WebhookEndpoint)
            .where(WebhookEndpoint.is_active.is_(False))
            .order_by(desc(WebhookEndpoint.created_at))
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return {"count": len(rows), "items": [map_webhook_endpoint(r) for r in rows]}


@router.get("/summary")
def get_webhook_summary_by_org(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Group endpoint counts and active status totals per organization."""
    rows = list(db.execute(select(WebhookEndpoint)).scalars().all())
    by_org: dict[str, dict[str, int]] = {}
    for hook in rows:
        bucket = by_org.setdefault(hook.org_id, {"total": 0, "active": 0, "failing": 0})
        bucket["total"] += 1
        if hook.is_active:
            bucket["active"] += 1
        if hook.failure_count > 0:
            bucket["failing"] += 1
    return {"organizations": by_org, "org_count": len(by_org), "total_endpoints": len(rows)}


@router.get("/audit-trail")
def get_webhook_audit_events(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retrieve recent tamper-evident AuditLog records associated with webhooks."""
    entries = list(
        db.execute(
            select(AuditLog)
            .where(AuditLog.resource_type == "webhook_endpoint")
            .order_by(desc(AuditLog.sequence))
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return {
        "count": len(entries),
        "items": [
            {
                "id": e.id,
                "sequence": e.sequence,
                "action": e.action,
                "resource_id": e.resource_id,
                "payload_json": dict(e.payload_json or {}),
                "entry_hash": e.entry_hash,
            }
            for e in entries
        ],
    }


@router.post("/bulk-toggle")
def bulk_toggle_webhooks(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Activate or pause multiple webhook endpoints in a single transaction."""
    ids = [str(x) for x in body.get("webhook_ids", []) if str(x).strip()]
    target_state = bool(body.get("is_active", True))
    if not ids:
        return {"updated_count": 0, "is_active": target_state, "updated_ids": []}
    found = list(db.execute(select(WebhookEndpoint).where(WebhookEndpoint.id.in_(ids))).scalars().all())
    updated_ids: list[str] = []
    for hook in found:
        hook.is_active = target_state
        updated_ids.append(hook.id)
    if found:
        record_chain_audit_entry(
            db,
            org_id=found[0].org_id,
            action="webhook.bulk_toggle",
            resource_type="webhook_endpoint",
            resource_id=",".join(updated_ids[:5]),
            payload={"count": len(updated_ids), "is_active": target_state},
        )
    db.commit()
    return {"updated_count": len(updated_ids), "is_active": target_state, "updated_ids": updated_ids}


@router.post("/bulk-delete")
def bulk_delete_webhooks(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Remove specified webhook endpoints and report missing IDs cleanly."""
    ids = [str(x) for x in body.get("webhook_ids", []) if str(x).strip()]
    if not ids:
        return {"deleted_count": 0, "deleted_ids": [], "missing_ids": []}
    found = list(db.execute(select(WebhookEndpoint).where(WebhookEndpoint.id.in_(ids))).scalars().all())
    found_map = {h.id: h for h in found}
    deleted: list[str] = []
    missing: list[str] = []
    for wid in ids:
        row = found_map.get(wid)
        if row is None:
            missing.append(wid)
        else:
            db.delete(row)
            deleted.append(wid)
    db.commit()
    return {"deleted_count": len(deleted), "deleted_ids": deleted, "missing_ids": missing}


@router.get("/{webhook_id}")
def get_webhook_endpoint(webhook_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch single webhook endpoint metadata with recent delivery counts."""
    hook = _fetch_endpoint(db, webhook_id)
    count = int(
        db.execute(
            select(func.count()).select_from(WebhookDelivery).where(WebhookDelivery.endpoint_id == hook.id)
        ).scalar_one()
        or 0
    )
    data = map_webhook_endpoint(hook)
    data["deliveries_count"] = count
    return data


@router.patch("/{webhook_id}")
def update_webhook_endpoint(
    webhook_id: str,
    payload: WebhookEndpointUpdate = Body(default_factory=WebhookEndpointUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update webhook configuration; re-runs strict SSRF guard (HTTP 400) whenever URL changes."""
    hook = _fetch_endpoint(db, webhook_id)
    fields = payload.model_fields_set
    if "target_url" in fields or "url" in fields:
        new_url = payload.target_url if payload.target_url is not None else payload.url
        hook.target_url = _resolve_url_or_400(new_url, fallback=None, allow_http=True)
    if "name" in fields and payload.name is not None:
        hook.name = payload.name.strip()
    if "events_json" in fields or "events" in fields:
        ev_list = payload.events if payload.events is not None else payload.events_json
        hook.events_json = normalize_webhook_events(ev_list)
    if "secret" in fields and payload.secret is not None:
        hook.secret_hash = hash_api_key(payload.secret) if payload.secret else ""
    if "is_active" in fields and payload.is_active is not None:
        hook.is_active = payload.is_active
    if "failure_count" in fields and payload.failure_count is not None:
        hook.failure_count = payload.failure_count
    record_chain_audit_entry(
        db,
        org_id=hook.org_id,
        action="webhook.updated",
        resource_type="webhook_endpoint",
        resource_id=hook.id,
        payload={"changed_fields": sorted(fields), "target_url": hook.target_url},
    )
    db.commit()
    db.refresh(hook)
    return map_webhook_endpoint(hook)


@router.put("/{webhook_id}")
def replace_webhook_endpoint_url(
    webhook_id: str,
    payload: WebhookEndpointUpdate = Body(default_factory=WebhookEndpointUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Replace webhook mutable attributes while enforcing SSRF protection (HTTP 400)."""
    return update_webhook_endpoint(webhook_id=webhook_id, payload=payload, db=db)


@router.delete("/{webhook_id}")
def delete_webhook_endpoint(webhook_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete webhook endpoint and record immutable audit log event."""
    hook = _fetch_endpoint(db, webhook_id)
    org_id = hook.org_id
    name = hook.name
    db.delete(hook)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="webhook.deleted",
        resource_type="webhook_endpoint",
        resource_id=webhook_id,
        payload={"name": name},
    )
    db.commit()
    return {"deleted": True, "id": webhook_id, "name": name}


@router.get("/{webhook_id}/deliveries")
def list_endpoint_deliveries(
    webhook_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List delivery attempts recorded for a specific webhook endpoint."""
    _fetch_endpoint(db, webhook_id)
    stmt = (
        select(WebhookDelivery)
        .where(WebhookDelivery.endpoint_id == webhook_id)
        .order_by(desc(WebhookDelivery.delivered_at))
    )
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "endpoint_id": webhook_id,
        "items": [map_webhook_delivery(d) for d in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.get("/{webhook_id}/sla")
def get_endpoint_sla(webhook_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compute delivery success rate and latency metrics for one webhook endpoint."""
    hook = _fetch_endpoint(db, webhook_id)
    deliveries = list(
        db.execute(select(WebhookDelivery).where(WebhookDelivery.endpoint_id == hook.id)).scalars().all()
    )
    return {"endpoint_id": hook.id, "target_url": hook.target_url, **compute_delivery_sla_metrics(deliveries)}


@router.post("/{webhook_id}/rotate-secret")
def rotate_webhook_signing_secret(webhook_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Rotate webhook HMAC-SHA256 signing secret, returning the new plaintext secret once."""
    hook = _fetch_endpoint(db, webhook_id)
    raw_secret = f"ag_whsec_{secrets.token_urlsafe(24)}"
    hook.secret_hash = hash_api_key(raw_secret)
    record_chain_audit_entry(
        db,
        org_id=hook.org_id,
        action="webhook.secret_rotated",
        resource_type="webhook_endpoint",
        resource_id=hook.id,
        payload={"preview": f"{raw_secret[:12]}..."},
    )
    db.commit()
    return {
        "endpoint_id": hook.id,
        "rotated": True,
        "secret_preview": f"{raw_secret[:12]}***",
        "signing_secret": raw_secret,
    }


@router.post("/{webhook_id}/pause")
def pause_webhook_endpoint(webhook_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Pause outbound deliveries for a webhook endpoint."""
    hook = _fetch_endpoint(db, webhook_id)
    hook.is_active = False
    record_chain_audit_entry(
        db, org_id=hook.org_id, action="webhook.paused", resource_type="webhook_endpoint", resource_id=hook.id
    )
    db.commit()
    db.refresh(hook)
    return map_webhook_endpoint(hook)


@router.post("/{webhook_id}/resume")
def resume_webhook_endpoint(webhook_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Resume outbound deliveries after re-checking endpoint target_url against SSRF policy."""
    hook = _fetch_endpoint(db, webhook_id)
    enforce_safe_outbound_url(hook.target_url, allow_http=True)
    hook.is_active = True
    record_chain_audit_entry(
        db, org_id=hook.org_id, action="webhook.resumed", resource_type="webhook_endpoint", resource_id=hook.id
    )
    db.commit()
    db.refresh(hook)
    return map_webhook_endpoint(hook)


@router.post("/{webhook_id}/reset-failures")
def reset_webhook_failure_counter(webhook_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Reset consecutive failure count on a recovered webhook endpoint."""
    hook = _fetch_endpoint(db, webhook_id)
    previous = hook.failure_count
    hook.failure_count = 0
    db.commit()
    db.refresh(hook)
    return {"id": hook.id, "previous_failure_count": previous, "failure_count": hook.failure_count}


@router.post("/{webhook_id}/test-fire")
def test_fire_webhook_endpoint(
    webhook_id: str,
    payload: WebhookTestFireRequest = Body(default_factory=WebhookTestFireRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Simulate signed webhook dispatch after enforcing SSRF policy (no external network egress)."""
    hook = _fetch_endpoint(db, webhook_id)
    safe_url = enforce_safe_outbound_url(hook.target_url, allow_http=True)
    raw_body, sig = build_signed_webhook_envelope(
        hook.secret_hash or "ephemeral",
        payload.payload or {"ping": True, "webhook_id": hook.id},
        payload.event_type,
    )
    delivery = WebhookDelivery(
        endpoint_id=hook.id,
        event_type=payload.event_type,
        request_payload_json=payload.payload or {"ping": True},
        signature_header=sig,
        response_status=200 if payload.dry_run else 202,
        response_body='{"simulated":true}',
        duration_ms=12,
        status="delivered",
        attempt_number=1,
    )
    hook.last_delivery_at = datetime.now(timezone.utc)
    db.add(delivery)
    db.commit()
    db.refresh(delivery)
    return {
        "dispatched": True,
        "dry_run": payload.dry_run,
        "target_url": safe_url,
        "payload_bytes": len(raw_body),
        "signature_header": sig,
        "delivery": map_webhook_delivery(delivery),
    }


@router.post("/{webhook_id}/dispatch")
def dispatch_signed_event_alias(
    webhook_id: str,
    payload: WebhookTestFireRequest = Body(default_factory=WebhookTestFireRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Dispatch simulated signed event to webhook endpoint with SSRF check."""
    hook = _fetch_endpoint(db, webhook_id)
    if not hook.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot dispatch to a paused webhook")
    safe_target = enforce_safe_outbound_url(hook.target_url, allow_http=True)
    _, signature = build_signed_webhook_envelope(hook.secret_hash or "dispatch", payload.payload, payload.event_type)
    rec = WebhookDelivery(
        endpoint_id=hook.id,
        event_type=payload.event_type,
        request_payload_json=dict(payload.payload or {}),
        signature_header=signature,
        response_status=200,
        response_body="accepted",
        duration_ms=9,
        status="delivered",
        attempt_number=1,
    )
    hook.last_delivery_at = datetime.now(timezone.utc)
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return {"target_url": safe_target, "delivery_id": rec.id, "signature_header": signature, "status": rec.status}
