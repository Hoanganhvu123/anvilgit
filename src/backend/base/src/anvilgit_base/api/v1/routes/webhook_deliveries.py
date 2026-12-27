"""API v1 router for WebhookDelivery ledger, SLA telemetry, HMAC signature checks, and retry planning."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers.security_mappers import (
    build_signed_webhook_envelope,
    compute_delivery_sla_metrics,
    ensure_webhook_or_404,
    map_webhook_delivery,
    project_deliveries_csv,
    record_chain_audit_entry,
)
from anvilgit_base.api.v1.schemas.security_ops import (
    DeliveryStatus,
    WebhookDeliveryCreate,
    WebhookDeliveryUpdate,
    classify_delivery_http_status,
    compute_retry_backoff_seconds,
)
from anvilgit_base.db.models import WebhookDelivery, WebhookEndpoint
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/webhook-deliveries", tags=["webhook-deliveries"])


def _load_delivery_record(db: Session, delivery_id: str) -> WebhookDelivery:
    record = db.execute(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id)).scalars().first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"WebhookDelivery '{delivery_id}' not found",
        )
    return record


@router.get("")
def list_deliveries(
    endpoint_id: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    min_attempt: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List webhook delivery logs filterable by endpoint, event type, status, or retry count."""
    stmt = select(WebhookDelivery).order_by(desc(WebhookDelivery.delivered_at))
    if endpoint_id:
        stmt = stmt.where(WebhookDelivery.endpoint_id == endpoint_id)
    if event_type:
        stmt = stmt.where(WebhookDelivery.event_type == event_type.strip().lower())
    if status_filter:
        stmt = stmt.where(WebhookDelivery.status == status_filter.strip().lower())
    if min_attempt is not None:
        stmt = stmt.where(WebhookDelivery.attempt_number >= min_attempt)
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "items": [map_webhook_delivery(row) for row in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_delivery_record(
    payload: WebhookDeliveryCreate = Body(default_factory=WebhookDeliveryCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Record a webhook delivery attempt with automatic HMAC signing when omitted."""
    endpoint = ensure_webhook_or_404(db, payload.endpoint_id)
    event_name = payload.event_type.strip().lower() or "push"
    sig_header = payload.signature_header
    if not sig_header:
        _, sig_header = build_signed_webhook_envelope(
            endpoint.secret_hash or "default-signing-key",
            payload.request_payload_json,
            event_name,
        )
    derived_status = payload.status.value
    if "status" not in payload.model_fields_set and payload.response_status is not None:
        derived_status = classify_delivery_http_status(payload.response_status).value
    delivery = WebhookDelivery(
        endpoint_id=endpoint.id,
        event_type=event_name,
        request_payload_json=dict(payload.request_payload_json or {}),
        signature_header=sig_header,
        response_status=payload.response_status if payload.response_status is not None else 200,
        response_body=payload.response_body or "ok",
        duration_ms=payload.duration_ms,
        status=derived_status,
        attempt_number=payload.attempt_number,
    )
    if derived_status in {"failed", "blocked_ssrf"}:
        endpoint.failure_count += 1
    endpoint.last_delivery_at = datetime.now(timezone.utc)
    db.add(delivery)
    db.commit()
    db.refresh(delivery)
    return map_webhook_delivery(delivery)


@router.get("/stats")
def get_delivery_stats(
    endpoint_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return global or per-endpoint delivery SLA counters and latency stats."""
    stmt = select(WebhookDelivery)
    if endpoint_id:
        stmt = stmt.where(WebhookDelivery.endpoint_id == endpoint_id)
    deliveries = list(db.execute(stmt).scalars().all())
    metrics = compute_delivery_sla_metrics(deliveries)
    by_event: dict[str, int] = {}
    for item in deliveries:
        by_event[item.event_type] = by_event.get(item.event_type, 0) + 1
    metrics["by_event"] = dict(sorted(by_event.items(), key=lambda kv: (-kv[1], kv[0])))
    return metrics


@router.get("/export", response_model=None)
def export_deliveries(
    fmt: str = Query(default="json", alias="format"),
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export webhook delivery logs as JSON or OWASP-safe CSV."""
    stmt = select(WebhookDelivery).order_by(desc(WebhookDelivery.delivered_at))
    if status_filter:
        stmt = stmt.where(WebhookDelivery.status == status_filter)
    rows = list(db.execute(stmt).scalars().all())
    if fmt.lower() == "csv":
        content = rows_to_csv_bytes(project_deliveries_csv(rows))
        name = sanitize_export_filename("webhook_deliveries.csv")
        return Response(
            content=content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )
    return {"format": "json", "count": len(rows), "items": [map_webhook_delivery(r) for r in rows]}


@router.get("/export.csv")
def export_deliveries_csv(db: Session = Depends(get_db)) -> Response:
    """Download all webhook delivery attempts as formula-neutralized CSV."""
    rows = list(db.execute(select(WebhookDelivery).order_by(desc(WebhookDelivery.delivered_at))).scalars().all())
    blob = rows_to_csv_bytes(project_deliveries_csv(rows))
    return Response(
        content=blob,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="deliveries_audit.csv"'},
    )


@router.get("/sla")
def get_global_delivery_sla(
    window_hours: int = Query(default=24, ge=1, le=720),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute SLA success rate and p95 latency inside the requested rolling time window."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=window_hours)
    rows = list(db.execute(select(WebhookDelivery)).scalars().all())
    windowed: list[WebhookDelivery] = []
    for row in rows:
        stamp = row.delivered_at if row.delivered_at.tzinfo else row.delivered_at.replace(tzinfo=timezone.utc)
        if stamp >= cutoff:
            windowed.append(row)
    return {"window_hours": window_hours, **compute_delivery_sla_metrics(windowed)}


@router.get("/failures")
def list_failed_deliveries(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List permanently failed webhook deliveries needing operator inspection."""
    rows = list(
        db.execute(
            select(WebhookDelivery)
            .where(WebhookDelivery.status == DeliveryStatus.FAILED.value)
            .order_by(desc(WebhookDelivery.delivered_at))
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return {"count": len(rows), "items": [map_webhook_delivery(r) for r in rows]}


@router.get("/ssrf-blocked")
def list_ssrf_blocked_deliveries(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List webhook dispatch attempts blocked by the outbound SSRF guard."""
    rows = list(
        db.execute(
            select(WebhookDelivery)
            .where(WebhookDelivery.status == DeliveryStatus.BLOCKED_SSRF.value)
            .order_by(desc(WebhookDelivery.delivered_at))
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return {"blocked_count": len(rows), "items": [map_webhook_delivery(r) for r in rows]}


@router.get("/retrying")
def list_retrying_deliveries(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List deliveries awaiting exponential backoff retry."""
    rows = list(
        db.execute(
            select(WebhookDelivery)
            .where(WebhookDelivery.status == DeliveryStatus.RETRYING.value)
            .order_by(WebhookDelivery.attempt_number.asc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return {
        "retrying_count": len(rows),
        "items": [map_webhook_delivery(r) for r in rows],
    }


@router.get("/latency-histogram")
def get_latency_histogram(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Bucket webhook delivery durations into sub-50ms, 50-200ms, 200-1000ms, and >1s bands."""
    durations = [row.duration_ms for row in db.execute(select(WebhookDelivery)).scalars().all()]
    buckets = {"under_50ms": 0, "ms_50_to_200": 0, "ms_200_to_1000": 0, "over_1000ms": 0}
    for ms in durations:
        if ms < 50:
            buckets["under_50ms"] += 1
        elif ms < 200:
            buckets["ms_50_to_200"] += 1
        elif ms < 1000:
            buckets["ms_200_to_1000"] += 1
        else:
            buckets["over_1000ms"] += 1
    return {"total_samples": len(durations), "buckets": buckets}


@router.get("/by-event")
def aggregate_deliveries_by_event(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Summarize success and failure counts grouped by event_type."""
    rows = list(db.execute(select(WebhookDelivery)).scalars().all())
    summary: dict[str, dict[str, int]] = {}
    for row in rows:
        entry = summary.setdefault(row.event_type, {"total": 0, "delivered": 0, "failed": 0, "blocked_ssrf": 0})
        entry["total"] += 1
        if row.status == "delivered":
            entry["delivered"] += 1
        elif row.status == "failed":
            entry["failed"] += 1
        elif row.status == "blocked_ssrf":
            entry["blocked_ssrf"] += 1
    return {"events": summary, "event_type_count": len(summary)}


@router.get("/recent-summary")
def get_recent_delivery_digest(
    limit: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return compact digest of the newest delivery attempts."""
    newest = list(
        db.execute(select(WebhookDelivery).order_by(desc(WebhookDelivery.delivered_at)).limit(limit)).scalars().all()
    )
    return {
        "count": len(newest),
        "recent": [
            {
                "id": d.id,
                "endpoint_id": d.endpoint_id,
                "event_type": d.event_type,
                "status": d.status,
                "response_status": d.response_status,
                "duration_ms": d.duration_ms,
            }
            for d in newest
        ],
    }


@router.get("/signature-policy")
def get_webhook_signature_policy() -> dict[str, Any]:
    """Describe HMAC-SHA256 signing format and retry ceiling used by webhook deliveries."""
    return {
        "algorithm": "HMAC-SHA256",
        "header_name": "X-AnvilGit-Signature-256",
        "prefix": "sha256=",
        "max_attempts": 20,
        "base_backoff_seconds": 15,
        "max_backoff_seconds": 3600,
    }


@router.post("/simulate-backoff")
def simulate_retry_schedule(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Generate exponential retry schedule across requested attempt count."""
    attempts = max(1, min(int(body.get("max_attempts", 6)), 10))
    schedule = []
    cumulative = 0
    for attempt in range(1, attempts + 1):
        delay = compute_retry_backoff_seconds(attempt)
        cumulative += delay
        schedule.append({"attempt": attempt, "delay_seconds": delay, "cumulative_seconds": cumulative})
    return {"max_attempts": attempts, "total_window_seconds": cumulative, "schedule": schedule}


@router.post("/record-ssrf-block", status_code=status.HTTP_201_CREATED)
def record_blocked_ssrf_attempt(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Log an outbound webhook dispatch that was intercepted by SSRF policy."""
    endpoint = ensure_webhook_or_404(db, body.get("endpoint_id"))
    blocked_url = str(body.get("blocked_url", ""))
    reason = str(body.get("reason", "SSRF guard rejected outbound target"))
    delivery = WebhookDelivery(
        endpoint_id=endpoint.id,
        event_type=str(body.get("event_type", "push")),
        request_payload_json={"blocked_url": blocked_url, "reason": reason},
        signature_header="",
        response_status=None,
        response_body=reason,
        duration_ms=0,
        status=DeliveryStatus.BLOCKED_SSRF.value,
        attempt_number=1,
    )
    endpoint.failure_count += 1
    db.add(delivery)
    record_chain_audit_entry(
        db,
        org_id=endpoint.org_id,
        action="webhook.delivery_blocked_ssrf",
        resource_type="webhook_delivery",
        resource_id=endpoint.id,
        payload={"blocked_url": blocked_url, "reason": reason},
    )
    db.commit()
    db.refresh(delivery)
    return map_webhook_delivery(delivery)


@router.post("/bulk-retry")
def bulk_retry_deliveries(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Queue failed or retrying deliveries for another retry attempt."""
    ids = [str(x) for x in body.get("delivery_ids", []) if str(x).strip()]
    if not ids:
        rows = list(
            db.execute(
                select(WebhookDelivery).where(WebhookDelivery.status.in_(["failed", "retrying"])).limit(25)
            )
            .scalars()
            .all()
        )
    else:
        rows = list(db.execute(select(WebhookDelivery).where(WebhookDelivery.id.in_(ids))).scalars().all())
    retried_ids: list[str] = []
    skipped_ssrf: list[str] = []
    for row in rows:
        if row.status == DeliveryStatus.BLOCKED_SSRF.value:
            skipped_ssrf.append(row.id)
            continue
        row.attempt_number = min(20, row.attempt_number + 1)
        row.status = DeliveryStatus.RETRYING.value
        retried_ids.append(row.id)
    db.commit()
    return {"retried_count": len(retried_ids), "retried_ids": retried_ids, "skipped_ssrf_ids": skipped_ssrf}


@router.post("/purge-older")
def purge_old_deliveries(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Dry-run or execute retention cleanup for deliveries older than N days."""
    older_days = max(1, min(int(body.get("older_than_days", 30)), 3650))
    dry_run = bool(body.get("dry_run", True))
    cutoff = datetime.now(timezone.utc) - timedelta(days=older_days)
    all_rows = list(db.execute(select(WebhookDelivery)).scalars().all())
    candidates = [
        r
        for r in all_rows
        if (r.delivered_at if r.delivered_at.tzinfo else r.delivered_at.replace(tzinfo=timezone.utc)) < cutoff
    ]
    if not dry_run:
        for row in candidates:
            db.delete(row)
        db.commit()
    return {
        "dry_run": dry_run,
        "older_than_days": older_days,
        "candidate_count": len(candidates),
        "deleted_count": 0 if dry_run else len(candidates),
    }


@router.get("/{delivery_id}")
def get_delivery_detail(delivery_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a single WebhookDelivery record with owning endpoint name."""
    delivery = _load_delivery_record(db, delivery_id)
    hook = db.execute(select(WebhookEndpoint).where(WebhookEndpoint.id == delivery.endpoint_id)).scalars().first()
    mapped = map_webhook_delivery(delivery)
    mapped["endpoint_name"] = hook.name if hook else None
    mapped["endpoint_url"] = hook.target_url if hook else None
    return mapped


@router.patch("/{delivery_id}")
def update_delivery_record(
    delivery_id: str,
    payload: WebhookDeliveryUpdate = Body(default_factory=WebhookDeliveryUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update delivery status, HTTP response metadata, duration, or attempt count."""
    delivery = _load_delivery_record(db, delivery_id)
    changed = payload.model_fields_set
    if "response_status" in changed and payload.response_status is not None:
        delivery.response_status = payload.response_status
    if "response_body" in changed and payload.response_body is not None:
        delivery.response_body = payload.response_body
    if "duration_ms" in changed and payload.duration_ms is not None:
        delivery.duration_ms = payload.duration_ms
    if "status" in changed and payload.status is not None:
        delivery.status = payload.status.value
    if "attempt_number" in changed and payload.attempt_number is not None:
        delivery.attempt_number = payload.attempt_number
    db.commit()
    db.refresh(delivery)
    return map_webhook_delivery(delivery)


@router.delete("/{delivery_id}")
def delete_delivery_record(delivery_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a webhook delivery log entry."""
    delivery = _load_delivery_record(db, delivery_id)
    endpoint_id = delivery.endpoint_id
    db.delete(delivery)
    db.commit()
    return {"deleted": True, "id": delivery_id, "endpoint_id": endpoint_id}


@router.get("/{delivery_id}/verify-signature")
def verify_delivery_signature(delivery_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Verify recorded sha256 HMAC signature against the endpoint's stored secret hash."""
    delivery = _load_delivery_record(db, delivery_id)
    hook = db.execute(select(WebhookEndpoint).where(WebhookEndpoint.id == delivery.endpoint_id)).scalars().first()
    signing_basis = (hook.secret_hash if hook and hook.secret_hash else "default-signing-key")
    _, expected_sig = build_signed_webhook_envelope(
        signing_basis,
        dict(delivery.request_payload_json or {}),
        delivery.event_type,
    )
    matches = bool(delivery.signature_header and delivery.signature_header.lower() == expected_sig.lower())
    return {
        "delivery_id": delivery.id,
        "has_signature": bool(delivery.signature_header),
        "signature_matches": matches,
        "recorded_prefix": (delivery.signature_header or "")[:20],
    }


@router.get("/{delivery_id}/retry-plan")
def get_delivery_retry_plan(delivery_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Calculate next backoff delay and eligibility for a delivery record."""
    delivery = _load_delivery_record(db, delivery_id)
    eligible = delivery.status in {"failed", "retrying"} and delivery.attempt_number < 20
    next_attempt = delivery.attempt_number + 1
    delay = compute_retry_backoff_seconds(next_attempt) if eligible else 0
    return {
        "delivery_id": delivery.id,
        "status": delivery.status,
        "eligible_for_retry": eligible,
        "next_attempt_number": next_attempt if eligible else None,
        "delay_seconds": delay,
    }


@router.post("/{delivery_id}/retry")
def retry_single_delivery(delivery_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Transition a failed delivery into retrying state and increment attempt_number."""
    delivery = _load_delivery_record(db, delivery_id)
    if delivery.status == DeliveryStatus.BLOCKED_SSRF.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot retry a delivery blocked by SSRF guard",
        )
    delivery.attempt_number = min(20, delivery.attempt_number + 1)
    delivery.status = DeliveryStatus.RETRYING.value
    delivery.delivered_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(delivery)
    return {
        "retried": True,
        "next_backoff_seconds": compute_retry_backoff_seconds(delivery.attempt_number),
        "delivery": map_webhook_delivery(delivery),
    }


@router.post("/{delivery_id}/mark-delivered")
def mark_delivery_delivered(
    delivery_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Mark a retrying or failed delivery as delivered after out-of-band confirmation."""
    delivery = _load_delivery_record(db, delivery_id)
    delivery.status = DeliveryStatus.DELIVERED.value
    delivery.response_status = int(body.get("response_status", 200))
    delivery.response_body = str(body.get("response_body", "confirmed_delivered"))
    db.commit()
    db.refresh(delivery)
    return map_webhook_delivery(delivery)
