"""Typed synchronous SDK resource for AnvilGit /api/v1/webhooks endpoints and HMAC utilities."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit

from ..exceptions import AnvilGitSSRFError
from ..pagination import Page
from .base import (
    BaseSyncResource,
    BulkOperationReport,
    ExportArtifact,
    FilterBuilder,
    ValidationReport,
    canonical_json_bytes,
    coerce_bool,
    coerce_float,
    coerce_int,
    coerce_str_list,
    compact_dict,
)

SIGNATURE_HEADER = "X-AnvilGit-Signature-256"
TIMESTAMP_HEADER = "X-AnvilGit-Timestamp"
DELIVERY_HEADER = "X-AnvilGit-Delivery"
DEFAULT_EVENTS: tuple[str, ...] = (
    "push",
    "trail.created",
    "trail.evaluated",
    "trail.tamper_blocked",
    "stack.rebased",
    "merge_queue.batched",
    "merge_queue.culprit_found",
    "pipeline.completed",
    "package.published",
    "mirror.synced",
)
_BLOCKED_WEBHOOK_SUFFIXES: tuple[str, ...] = (".localhost", ".local", ".internal", ".home.arpa", ".svc")
_METADATA_HOST_SET: frozenset[str] = frozenset(
    {"localhost", "metadata", "metadata.google.internal", "metadata.goog", "metadata.aws", "instance-data"}
)


def compute_webhook_signature(secret: str, payload: bytes, *, timestamp: int | None = None) -> str:
    if not secret:
        raise ValueError("Webhook signing secret must be non-empty")
    body = payload if timestamp is None else f"{int(timestamp)}.".encode("ascii") + payload
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def build_signed_webhook_headers(
    secret: str,
    payload: Mapping[str, Any] | bytes,
    *,
    delivery_id: str,
    event_type: str = "push",
    timestamp: int | None = None,
) -> dict[str, str]:
    raw_bytes = payload if isinstance(payload, bytes) else canonical_json_bytes(payload)
    ts = int(timestamp if timestamp is not None else time.time())
    sig = compute_webhook_signature(secret, raw_bytes, timestamp=ts)
    return {
        "Content-Type": "application/json",
        "X-AnvilGit-Event": event_type,
        DELIVERY_HEADER: delivery_id,
        TIMESTAMP_HEADER: str(ts),
        SIGNATURE_HEADER: sig,
    }


def verify_webhook_signature(
    secret: str,
    payload: bytes,
    signature_header: str,
    *,
    timestamp_header: str | int | None = None,
    tolerance_seconds: int = 300,
    now_ts: float | None = None,
    previous_secrets: Sequence[str] = (),
) -> tuple[bool, str]:
    if not signature_header or not secret:
        return False, "missing_secret_or_signature"
    candidate = signature_header.strip().lower()
    if candidate.startswith("sha256="):
        candidate = candidate[7:]
    if len(candidate) != 64:
        return False, "malformed_signature_length"
    ts_val: int | None = None
    if timestamp_header is not None:
        try:
            ts_val = int(timestamp_header)
        except (TypeError, ValueError):
            return False, "invalid_timestamp_header"
        current = float(now_ts if now_ts is not None else time.time())
        if abs(current - ts_val) > max(1, int(tolerance_seconds)):
            return False, "timestamp_outside_replay_window"
    secrets_to_try = [secret, *[s for s in previous_secrets if s]]
    signed_bytes = payload if ts_val is None else f"{ts_val}.".encode("ascii") + payload
    for idx, key in enumerate(secrets_to_try):
        expected = hmac.new(key.encode("utf-8"), signed_bytes, hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, candidate):
            return True, "matched_active" if idx == 0 else f"matched_previous_{idx}"
    return False, "signature_mismatch"


def check_webhook_target_safety(url: str) -> tuple[bool, str]:
    text = str(url or "").strip()
    if not text or any(ord(ch) < 32 or ord(ch) == 127 for ch in text) or "\\" in text:
        return False, "Empty URL or forbidden control/backslash characters"
    parts = urlsplit(text)
    if parts.scheme.lower() not in {"https", "http"}:
        return False, f"Scheme {parts.scheme!r} disallowed for webhooks"
    if parts.username or parts.password or "@" in parts.netloc:
        return False, "Credentials embedded in webhook URL are forbidden"
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or "%" in host:
        return False, "Missing hostname or zone identifier"
    if host in _METADATA_HOST_SET or host.endswith(_BLOCKED_WEBHOOK_SUFFIXES):
        return False, f"Internal webhook host {host!r} blocked"
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        if all(seg.isdigit() or seg.lower().startswith("0x") for seg in host.split(".")) and len(host.split(".")) <= 4:
            return False, "Numeric obfuscated IPv4 host blocked"
        return True, "ok"
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return False, "Mapped IPv6 literal blocked"
    if ip_obj in ipaddress.ip_network("100.64.0.0/10") or ip_obj in ipaddress.ip_network("198.18.0.0/15"):
        return False, "Reserved CGNAT/benchmark range blocked"
    if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_reserved or ip_obj.is_unspecified:
        return False, "Non-public IP target blocked"
    return True, "ok"


def validate_header_overrides(headers: Mapping[str, str]) -> tuple[bool, list[str]]:
    forbidden = {"host", "content-length", "transfer-encoding", "authorization", "cookie"}
    errs: list[str] = []
    for k, v in headers.items():
        kl = str(k).strip().lower()
        vs = str(v)
        if not kl or "\r" in kl or "\n" in kl or ":" in kl:
            errs.append(f"Invalid header name: {k!r}")
        elif kl in forbidden:
            errs.append(f"Forbidden header override: {k!r}")
        if "\r" in vs or "\n" in vs or "\x00" in vs:
            errs.append(f"CRLF/NUL injection detected in value for {k!r}")
    return (not errs, errs)


def match_event_subscription(subscribed: Sequence[str], event_type: str) -> bool:
    ev = str(event_type or "").strip().lower()
    if not ev:
        return False
    for pat in subscribed:
        norm = pat.strip().lower()
        if norm in {"*", "all"} or norm == ev:
            return True
        if norm.endswith(".*") and ev.startswith(norm[:-1]):
            return True
    return False


@dataclass(slots=True)
class WebhookRecord:
    id: str
    repo_id: str = ""
    org_id: str = ""
    name: str = ""
    target_url: str = ""
    events: list[str] = field(default_factory=list)
    active: bool = True
    paused: bool = False
    failure_count: int = 0
    success_rate: float = 1.0
    content_type: str = "application/json"
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_failing(self) -> bool:
        return self.failure_count >= 3 or self.success_rate < 0.8

    @property
    def circuit_state(self) -> str:
        if self.paused or not self.active:
            return "disabled"
        if self.failure_count >= 10:
            return "open"
        if self.failure_count >= 3:
            return "half_open"
        return "closed"

    def subscribes_to(self, event_type: str) -> bool:
        return match_event_subscription(self.events, event_type)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> WebhookRecord:
        return cls(
            id=str(data.get("id") or ""),
            repo_id=str(data.get("repo_id") or ""),
            org_id=str(data.get("org_id") or ""),
            name=str(data.get("name") or ""),
            target_url=str(data.get("target_url") or data.get("url") or ""),
            events=coerce_str_list(data.get("events")),
            active=coerce_bool(data.get("active", data.get("is_active")), True),
            paused=coerce_bool(data.get("paused", data.get("is_paused")), False),
            failure_count=max(0, coerce_int(data.get("failure_count", data.get("consecutive_failures")), 0)),
            success_rate=max(0.0, min(1.0, coerce_float(data.get("success_rate"), 1.0))),
            content_type=str(data.get("content_type") or "application/json"),
            raw=dict(data),
        )


@dataclass(slots=True)
class WebhookSlaSummary:
    webhook_id: str
    delivery_count: int = 0
    success_count: int = 0
    failure_count: int = 0
    availability_pct: float = 100.0
    p95_latency_ms: float = 0.0
    meets_sla: bool = True
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, webhook_id: str, data: Mapping[str, Any]) -> WebhookSlaSummary:
        avail = coerce_float(data.get("availability_pct", data.get("success_pct")), 100.0)
        return cls(
            webhook_id=webhook_id,
            delivery_count=coerce_int(data.get("delivery_count", data.get("total")), 0),
            success_count=coerce_int(data.get("success_count", data.get("succeeded")), 0),
            failure_count=coerce_int(data.get("failure_count", data.get("failed")), 0),
            availability_pct=round(avail, 3),
            p95_latency_ms=round(coerce_float(data.get("p95_latency_ms"), 0.0), 2),
            meets_sla=coerce_bool(data.get("meets_sla"), avail >= 99.0),
            raw=dict(data),
        )


def compute_retry_schedule(max_attempts: int = 5, *, base_seconds: float = 15.0) -> list[float]:
    attempts = max(1, min(12, int(max_attempts)))
    return [round(min(3600.0, base_seconds * (2**idx)), 1) for idx in range(attempts)]


def summarize_webhook_health(hooks: Sequence[WebhookRecord]) -> dict[str, Any]:
    circuits: Counter[str] = Counter()
    events_cov: Counter[str] = Counter()
    failing_ids: list[str] = []
    for hook in hooks:
        circuits[hook.circuit_state] += 1
        if hook.is_failing:
            failing_ids.append(hook.id)
        for ev in hook.events:
            events_cov[ev] += 1
    return {
        "total": len(hooks),
        "circuit_states": dict(circuits),
        "failing_ids": failing_ids,
        "event_subscriptions": dict(events_cov.most_common()),
        "default_retry_schedule_s": compute_retry_schedule(),
    }


class WebhooksResource(BaseSyncResource[WebhookRecord]):
    """Typed client for SSRF-guarded webhook endpoints, HMAC rotation, dispatch, and SLA."""

    resource_path = "/api/v1/webhooks"
    resource_name = "webhook"
    model_factory = staticmethod(WebhookRecord.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        active: bool | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        params = FilterBuilder().eq("repo_id", repo_id).flag("is_active", active).search(query).build()
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def list_typed(self) -> list[WebhookRecord]:
        return [WebhookRecord.from_payload(r) for r in self._iter_raw_all(page_size=100)]

    def get(self, webhook_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get_item(webhook_id))

    def get_typed(self, webhook_id: str) -> WebhookRecord:
        return WebhookRecord.from_payload(self.get(webhook_id))

    def create(self, payload: Mapping[str, Any] | None = None, *, preflight_ssrf: bool = False) -> dict[str, Any]:
        body = dict(payload or {})
        url_val = body.get("target_url") or body.get("url")
        if preflight_ssrf and url_val:
            ok, reason = check_webhook_target_safety(str(url_val))
            if not ok:
                raise AnvilGitSSRFError(f"SSRF blocked webhook URL: {reason}", status_code=400, code="WEBHOOK_SSRF")
        return self._expect_dict(self._post("", body=body))

    def update(self, webhook_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        return self._expect_dict(self._patch_item(webhook_id, "", body=dict(changes)))

    def replace(self, webhook_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        return self._expect_dict(self._put_item(webhook_id, "", body=dict(payload)))

    def delete(self, webhook_id: str) -> dict[str, Any]:
        return self._expect_dict(self._delete_item(webhook_id))

    def audit_trail(self) -> list[dict[str, Any]]:
        return self._expect_list(self._get("audit-trail"))

    def batch_validate(self, urls: Sequence[str]) -> dict[str, Any]:
        return self._expect_dict(self._post("batch-validate", body={"urls": list(urls)}))

    def bulk_delete(self, webhook_ids: Sequence[str]) -> BulkOperationReport:
        return self._bulk_post("bulk-delete", "webhook_bulk_delete", {"webhook_ids": list(webhook_ids)}, requested_count=len(webhook_ids))

    def bulk_toggle(self, webhook_ids: Sequence[str], *, active: bool) -> BulkOperationReport:
        body = {"webhook_ids": list(webhook_ids), "active": active, "is_active": active}
        return self._bulk_post("bulk-toggle", "webhook_bulk_toggle", body, requested_count=len(webhook_ids))

    def events_catalog(self) -> dict[str, Any]:
        return self._expect_dict(self._get("events-catalog"))

    def failing(self) -> list[dict[str, Any]]:
        return self._expect_list(self._get("failing"))

    def inactive(self) -> list[dict[str, Any]]:
        return self._expect_list(self._get("inactive"))

    def ssrf_policy(self) -> dict[str, Any]:
        return self._expect_dict(self._get("ssrf-policy"))

    def stats(self) -> dict[str, Any]:
        return self._expect_dict(self._get("stats"))

    def summary(self) -> dict[str, Any]:
        return self._expect_dict(self._get("summary"))

    def ssrf_check(self, url: str) -> ValidationReport:
        return ValidationReport.from_payload(url, self._post("ssrf-check", body={"url": url}))

    def validate(self, payload: Mapping[str, Any]) -> ValidationReport:
        return ValidationReport.from_payload("webhook", self._post("validate", body=dict(payload)))

    def validate_url(self, url: str) -> ValidationReport:
        return ValidationReport.from_payload(url, self._post("validate-url", body={"url": url}))

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        return self._export_artifact("export.csv", fmt="csv")

    def deliveries(self, webhook_id: str) -> list[dict[str, Any]]:
        return self._expect_list(self._get_item(webhook_id, "deliveries"))

    def dispatch(
        self,
        webhook_id: str,
        *,
        event_type: str = "push",
        payload: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        body = {"event_type": event_type, "payload": dict(payload or {})}
        return self._expect_dict(self._post_item(webhook_id, "dispatch", body=body))

    def pause(self, webhook_id: str, *, reason: str = "") -> dict[str, Any]:
        return self._expect_dict(self._post_item(webhook_id, "pause", body=compact_dict({"reason": reason or None})))

    def resume(self, webhook_id: str) -> dict[str, Any]:
        return self._expect_dict(self._post_item(webhook_id, "resume", body={}))

    def reset_failures(self, webhook_id: str) -> dict[str, Any]:
        return self._expect_dict(self._post_item(webhook_id, "reset-failures", body={}))

    def rotate_secret(self, webhook_id: str, *, grace_seconds: int = 86400) -> dict[str, Any]:
        return self._expect_dict(self._post_item(webhook_id, "rotate-secret", body={"grace_seconds": max(0, grace_seconds)}))

    def sla(self, webhook_id: str) -> WebhookSlaSummary:
        return WebhookSlaSummary.from_payload(webhook_id, self._expect_dict(self._get_item(webhook_id, "sla")))

    def test_fire(self, webhook_id: str, *, event_type: str = "ping") -> dict[str, Any]:
        return self._expect_dict(self._post_item(webhook_id, "test-fire", body={"event_type": event_type}))

    def health_overview(self) -> dict[str, Any]:
        return summarize_webhook_health(self.list_typed())

    def heal_recovered_circuits(self, *, min_success_rate: float = 0.9) -> list[str]:
        reset_ids: list[str] = []
        for hook in self.list_typed():
            if hook.failure_count > 0 and hook.success_rate >= min_success_rate and hook.active:
                self.reset_failures(hook.id)
                reset_ids.append(hook.id)
        return reset_ids


@dataclass(slots=True)
class SecretRotationWindow:
    active_secret: str
    previous_secret: str = ""
    grace_until_ts: float = 0.0

    def accepted_secrets(self, *, now_ts: float | None = None) -> list[str]:
        now_val = float(now_ts if now_ts is not None else time.time())
        keys = [self.active_secret] if self.active_secret else []
        if self.previous_secret and now_val <= self.grace_until_ts:
            keys.append(self.previous_secret)
        return keys

    def is_in_grace_window(self, *, now_ts: float | None = None) -> bool:
        now_val = float(now_ts if now_ts is not None else time.time())
        return bool(self.previous_secret) and now_val <= self.grace_until_ts


@dataclass(slots=True)
class WebhookDeliveryRecord:
    id: str
    webhook_id: str = ""
    event_type: str = "push"
    status_code: int = 0
    latency_ms: float = 0.0
    attempt: int = 1
    succeeded: bool = False
    error_reason: str = ""

    @property
    def failure_class(self) -> str:
        if self.succeeded or (200 <= self.status_code < 300):
            return "none"
        if self.status_code == 429:
            return "rate_limited"
        if 500 <= self.status_code < 600:
            return "upstream_5xx"
        if 400 <= self.status_code < 500:
            return "client_4xx"
        if "timeout" in self.error_reason.lower():
            return "timeout"
        return "transport_error"

    @property
    def should_retry(self) -> bool:
        return self.failure_class in {"rate_limited", "upstream_5xx", "timeout", "transport_error"}

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> WebhookDeliveryRecord:
        code = coerce_int(data.get("status_code", data.get("http_status")), 0)
        return cls(
            id=str(data.get("id") or ""),
            webhook_id=str(data.get("webhook_id") or ""),
            event_type=str(data.get("event_type") or "push"),
            status_code=code,
            latency_ms=max(0.0, coerce_float(data.get("latency_ms", data.get("duration_ms")), 0.0)),
            attempt=max(1, coerce_int(data.get("attempt"), 1)),
            succeeded=coerce_bool(data.get("succeeded", data.get("ok")), 200 <= code < 300),
            error_reason=str(data.get("error_reason") or data.get("error") or ""),
        )


def compute_delivery_sla_metrics(deliveries: Sequence[WebhookDeliveryRecord], *, sla_target_pct: float = 99.0) -> dict[str, Any]:
    if not deliveries:
        return {
            "total": 0,
            "succeeded": 0,
            "failed": 0,
            "availability_pct": 100.0,
            "p50_latency_ms": 0.0,
            "p95_latency_ms": 0.0,
            "meets_sla": True,
            "failure_classes": {},
        }
    latencies = sorted(d.latency_ms for d in deliveries)
    succ = sum(1 for d in deliveries if d.succeeded)
    fail_counts = Counter(d.failure_class for d in deliveries if d.failure_class != "none")
    p50_idx = int((len(latencies) - 1) * 0.5)
    p95_idx = int((len(latencies) - 1) * 0.95)
    avail = round((succ / len(deliveries)) * 100.0, 3)
    return {
        "total": len(deliveries),
        "succeeded": succ,
        "failed": len(deliveries) - succ,
        "availability_pct": avail,
        "p50_latency_ms": round(latencies[p50_idx], 2),
        "p95_latency_ms": round(latencies[p95_idx], 2),
        "meets_sla": avail >= sla_target_pct,
        "failure_classes": dict(fail_counts),
    }


def validate_webhook_payload_size(payload: Mapping[str, Any] | bytes, *, max_bytes: int = 512 * 1024) -> tuple[bool, int]:
    raw = payload if isinstance(payload, bytes) else canonical_json_bytes(payload)
    size = len(raw)
    return (size <= max_bytes, size)


def verify_batch_webhook_signatures(
    secret: str,
    deliveries: Sequence[tuple[bytes, str, int | None]],
    *,
    tolerance_seconds: int = 300,
    now_ts: float | None = None,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for idx, (body, sig, ts) in enumerate(deliveries):
        ok, reason = verify_webhook_signature(
            secret,
            body,
            sig,
            timestamp_header=ts,
            tolerance_seconds=tolerance_seconds,
            now_ts=now_ts,
        )
        results.append({"index": idx, "valid": ok, "reason": reason})
    return results


def redacted_webhook_target(url: str) -> str:
    parts = urlsplit(str(url or "").strip())
    if not parts.scheme or not parts.hostname:
        return "<invalid-url>"
    port = f":{parts.port}" if parts.port else ""
    path_hint = parts.path.split("/", 2)
    safe_path = f"/{path_hint[1]}/..." if len(path_hint) > 2 else (parts.path or "/")
    return f"{parts.scheme}://{parts.hostname}{port}{safe_path}"


def advise_circuit_action(hook: WebhookRecord, deliveries: Sequence[WebhookDeliveryRecord]) -> dict[str, Any]:
    sla = compute_delivery_sla_metrics(deliveries)
    recent_retryable = sum(1 for d in deliveries[-5:] if d.should_retry)
    if hook.circuit_state == "open" and recent_retryable >= 3:
        action = "pause_and_alert"
    elif hook.circuit_state == "half_open" and sla["availability_pct"] >= 95.0:
        action = "reset_failures"
    elif sla["failure_classes"].get("client_4xx", 0) >= 3:
        action = "inspect_endpoint_config"
    else:
        action = "keep_active"
    return {
        "webhook_id": hook.id,
        "circuit_state": hook.circuit_state,
        "recommended_action": action,
        "availability_pct": sla["availability_pct"],
        "target_redacted": redacted_webhook_target(hook.target_url),
    }
