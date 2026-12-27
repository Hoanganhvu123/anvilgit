"""Hardened SSRF URL guard, threat classifier, HMAC-SHA256 webhook signer, circuit breaker, and delivery retry engine."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import re
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import unquote, urlsplit

from fastapi import HTTPException, status

from anvilgit_base.security import check_ssrf_url, compute_hmac_sha256

EXTRA_BLOCKED_NETWORKS: tuple[tuple[str, ipaddress.IPv4Network | ipaddress.IPv6Network], ...] = (
    ("unspecified_ipv4", ipaddress.ip_network("0.0.0.0/8")),
    ("rfc1918_10", ipaddress.ip_network("10.0.0.0/8")),
    ("cgnat_shared", ipaddress.ip_network("100.64.0.0/10")),
    ("loopback_ipv4", ipaddress.ip_network("127.0.0.0/8")),
    ("link_local_metadata", ipaddress.ip_network("169.254.0.0/16")),
    ("rfc1918_172", ipaddress.ip_network("172.16.0.0/12")),
    ("ietf_protocol", ipaddress.ip_network("192.0.0.0/24")),
    ("testnet_1", ipaddress.ip_network("192.0.2.0/24")),
    ("rfc1918_192", ipaddress.ip_network("192.168.0.0/16")),
    ("benchmarking_198_18", ipaddress.ip_network("198.18.0.0/15")),
    ("testnet_2", ipaddress.ip_network("198.51.100.0/24")),
    ("testnet_3", ipaddress.ip_network("203.0.113.0/24")),
    ("multicast_ipv4", ipaddress.ip_network("224.0.0.0/4")),
    ("reserved_ipv4", ipaddress.ip_network("240.0.0.0/4")),
    ("unspecified_ipv6", ipaddress.ip_network("::/128")),
    ("loopback_ipv6", ipaddress.ip_network("::1/128")),
    ("ipv4_mapped_ipv6", ipaddress.ip_network("::ffff:0:0/96")),
    ("nat64_well_known", ipaddress.ip_network("64:ff9b::/96")),
    ("discard_ipv6", ipaddress.ip_network("100::/64")),
    ("ula_ipv6", ipaddress.ip_network("fc00::/7")),
    ("aws_ipv6_metadata", ipaddress.ip_network("fd00:ec2::/32")),
    ("link_local_ipv6", ipaddress.ip_network("fe80::/10")),
    ("multicast_ipv6", ipaddress.ip_network("ff00::/8")),
)

EXACT_BLOCKED_HOSTS = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "metadata.aws",
        "metadata.azure.internal",
        "100.100.100.200",
        "169.254.169.254",
        "fd00:ec2::254",
        "instance-data",
        "kubernetes.default",
        "kubernetes.default.svc",
        "kubernetes.default.svc.cluster.local",
    }
)

BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".svc.cluster.local", ".nip.io", ".xip.io")
_CRLF_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_NUMERIC_LABEL_RE = re.compile(r"^(?:0[xX][0-9a-fA-F]+|0[0-7]+|[0-9]+)$")
_SECRET_KEYS = frozenset({"password", "secret", "token", "api_key", "authorization", "private_key", "signature", "access_token"})

SUPPORTED_WEBHOOK_EVENTS = (
    "push",
    "delete",
    "tag",
    "trail.created",
    "trail.evaluated",
    "trail.blocked",
    "trail.approved",
    "tamper.detected",
    "waiver.requested",
    "waiver.approved",
    "stack.restacked",
    "queue.enqueued",
    "queue.merged",
    "queue.bisect_culprit",
    "pipeline.started",
    "pipeline.passed",
    "pipeline.failed",
    "package.published",
    "mirror.synced",
    "mirror.error",
    "secret.detected",
)


@dataclass(frozen=True)
class UrlAuditVerdict:
    """Detailed SSRF analysis verdict suitable for API responses and audit logs."""

    url: str
    allowed: bool
    threat_class: str
    reason: str
    normalized_scheme: str
    normalized_host: str
    risk_score: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _decode_iteratively(raw: str, *, rounds: int = 3) -> str:
    current = raw
    for _ in range(rounds):
        nxt = unquote(current)
        if nxt == current:
            break
        current = nxt
    return current


def _is_obfuscated_ipv4(host: str) -> str | None:
    stripped = host.rstrip(".")
    if not stripped:
        return "empty_host"
    parts = stripped.split(".")
    if len(parts) > 4:
        return None
    if not all(_NUMERIC_LABEL_RE.match(p) for p in parts):
        return None
    if len(parts) == 1:
        return "single_integer_ipv4"
    if len(parts) < 4:
        return "shorthand_ipv4"
    for p in parts:
        if p.lower().startswith("0x"):
            return "hex_ipv4"
        if len(p) > 1 and p.startswith("0"):
            return "octal_ipv4"
    return None


def _match_blocked_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str | None:
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return "ipv4_mapped_ipv6"
    if isinstance(addr, ipaddress.IPv6Address) and str(addr) == "fd00:ec2::254":
        return "aws_ipv6_metadata"
    for label, net in EXTRA_BLOCKED_NETWORKS:
        if addr in net:
            return label
    if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_multicast or addr.is_unspecified:
        return "non_public_ip"
    return None


def audit_outbound_url(raw_url: str, *, allow_http: bool = True) -> UrlAuditVerdict:
    """Inspect an outbound webhook/mirror URL against all SSRF bypass encodings."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        return UrlAuditVerdict("", False, "empty_url", "URL must be a non-empty string", "", "", 100)
    if _CRLF_CTRL_RE.search(raw_url) or "\\" in raw_url:
        return UrlAuditVerdict(raw_url[:120], False, "crlf_or_backslash", "Control characters, CRLF, or backslashes rejected", "", "", 100)
    trimmed = raw_url.strip()
    if any(ch.isspace() for ch in trimmed):
        return UrlAuditVerdict(trimmed[:120], False, "embedded_whitespace", "Embedded whitespace is forbidden", "", "", 95)

    unwrapped = _decode_iteratively(trimmed, rounds=3)
    if _CRLF_CTRL_RE.search(unwrapped) or "\\" in unwrapped:
        return UrlAuditVerdict(trimmed[:120], False, "encoded_crlf_injection", "Percent-encoded CRLF/control characters detected", "", "", 100)

    try:
        parsed = urlsplit(trimmed)
    except ValueError:
        return UrlAuditVerdict(trimmed[:120], False, "malformed_url", "Malformed URL syntax", "", "", 90)

    scheme = parsed.scheme.lower()
    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    if scheme not in allowed_schemes:
        return UrlAuditVerdict(trimmed[:120], False, "disallowed_scheme", f"Scheme '{scheme or '<empty>'}' is blocked", scheme, "", 95)
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return UrlAuditVerdict(trimmed[:120], False, "embedded_credentials", "Embedded userinfo credentials are forbidden", scheme, "", 95)
    if not parsed.netloc or not parsed.hostname:
        return UrlAuditVerdict(trimmed[:120], False, "missing_host", "URL hostname is missing", scheme, "", 90)

    try:
        port = parsed.port
    except ValueError:
        return UrlAuditVerdict(trimmed[:120], False, "invalid_port", "Invalid URL port", scheme, "", 90)
    if port is not None and not (1 <= port <= 65535):
        return UrlAuditVerdict(trimmed[:120], False, "port_out_of_range", "Port outside 1..65535", scheme, "", 90)

    host = parsed.hostname.lower().strip()
    if "%" in host:
        return UrlAuditVerdict(trimmed[:120], False, "ipv6_zone_id", "IPv6 zone identifier is forbidden", scheme, host, 95)
    norm_host = host.rstrip(".")
    if not norm_host:
        return UrlAuditVerdict(trimmed[:120], False, "empty_host", "Empty host after normalization", scheme, host, 90)
    if norm_host in EXACT_BLOCKED_HOSTS or norm_host.endswith(BLOCKED_HOST_SUFFIXES):
        return UrlAuditVerdict(trimmed[:120], False, "blocked_hostname", f"Hostname '{norm_host}' is blocked", scheme, norm_host, 100)

    if ":" in norm_host:
        try:
            v6 = ipaddress.IPv6Address(norm_host)
        except ValueError:
            return UrlAuditVerdict(trimmed[:120], False, "malformed_ipv6", "Malformed IPv6 literal", scheme, norm_host, 95)
        match_label = _match_blocked_ip(v6)
        if match_label:
            return UrlAuditVerdict(trimmed[:120], False, match_label, f"IPv6 address blocked ({match_label})", scheme, norm_host, 100)
    else:
        try:
            v4 = ipaddress.IPv4Address(norm_host)
        except ValueError:
            obf = _is_obfuscated_ipv4(norm_host)
            if obf:
                return UrlAuditVerdict(trimmed[:120], False, obf, f"Obfuscated IPv4 literal blocked ({obf})", scheme, norm_host, 100)
            if "[" in norm_host or "]" in norm_host or ".." in norm_host or not re.match(r"^[a-z0-9.-]+$", norm_host):
                return UrlAuditVerdict(trimmed[:120], False, "invalid_hostname", "Invalid hostname syntax", scheme, norm_host, 90)
        else:
            match_label = _match_blocked_ip(v4)
            if match_label:
                return UrlAuditVerdict(trimmed[:120], False, match_label, f"IPv4 address blocked ({match_label})", scheme, norm_host, 100)
            obf = _is_obfuscated_ipv4(host)
            if obf:
                return UrlAuditVerdict(trimmed[:120], False, obf, f"Obfuscated IPv4 representation blocked ({obf})", scheme, norm_host, 100)

    base_ok, base_reason = check_ssrf_url(trimmed, allow_http=allow_http)
    if not base_ok:
        return UrlAuditVerdict(trimmed[:120], False, "security_guard_block", base_reason, scheme, norm_host, 95)
    return UrlAuditVerdict(trimmed, True, "safe", "ok", scheme, norm_host, 0)


def enforce_safe_url(raw_url: str, *, allow_http: bool = True) -> str:
    """Validate URL strictly or raise HTTP 400 with structured SSRF rejection detail."""
    verdict = audit_outbound_url(raw_url, allow_http=allow_http)
    if not verdict.allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"SSRF blocked ({verdict.threat_class}): {verdict.reason}",
        )
    return verdict.url


def batch_audit_urls(urls: Sequence[str], *, allow_http: bool = True) -> dict[str, Any]:
    """Audit a batch of candidate URLs and return safe/blocked tallies."""
    results = [audit_outbound_url(u, allow_http=allow_http).to_dict() for u in urls]
    blocked = [r for r in results if not r["allowed"]]
    threat_counts: dict[str, int] = {}
    for r in blocked:
        tc = r["threat_class"]
        threat_counts[tc] = threat_counts.get(tc, 0) + 1
    return {
        "total": len(results),
        "allowed_count": len(results) - len(blocked),
        "blocked_count": len(blocked),
        "threat_counts": threat_counts,
        "results": results,
    }


def redact_sensitive_fields(payload: Any) -> Any:
    """Recursively mask credentials, bearer tokens, and secrets before persisting webhook logs."""
    if isinstance(payload, dict):
        redacted: dict[str, Any] = {}
        for k, v in payload.items():
            if str(k).lower() in _SECRET_KEYS:
                redacted[k] = "[REDACTED]"
            else:
                redacted[k] = redact_sensitive_fields(v)
        return redacted
    if isinstance(payload, list):
        return [redact_sensitive_fields(item) for item in payload]
    if isinstance(payload, str) and (payload.startswith("ag_live_") or payload.startswith("sk-")):
        return f"{payload[:6]}...REDACTED"
    return payload


def sign_webhook_payload(secret: str, payload: dict[str, Any], *, timestamp: int | None = None) -> dict[str, Any]:
    """Sign canonical JSON payload with timestamped HMAC-SHA256 replay-resistant headers."""
    ts = int(time.time()) if timestamp is None else int(timestamp)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    signed_material = f"{ts}.".encode("ascii") + canonical
    sig_hex = compute_hmac_sha256(secret or "anvilgit-default-secret", signed_material)
    return {
        "timestamp": ts,
        "body_bytes": canonical,
        "signature_header": f"sha256={sig_hex}",
        "headers": {
            "X-AnvilGit-Timestamp": str(ts),
            "X-AnvilGit-Signature-256": f"sha256={sig_hex}",
            "Content-Type": "application/json",
        },
    }


def verify_webhook_signature(
    secret: str,
    body_bytes: bytes,
    timestamp_header: str,
    signature_header: str,
    *,
    tolerance_seconds: int = 300,
    now_ts: int | None = None,
) -> tuple[bool, str]:
    """Verify timestamp freshness and constant-time HMAC-SHA256 webhook signature."""
    try:
        ts = int(timestamp_header.strip())
    except (ValueError, AttributeError):
        return False, "invalid_timestamp_header"
    ref_now = int(time.time()) if now_ts is None else int(now_ts)
    if abs(ref_now - ts) > tolerance_seconds:
        return False, "timestamp_outside_replay_window"
    signed_material = f"{ts}.".encode("ascii") + body_bytes
    expected = "sha256=" + compute_hmac_sha256(secret, signed_material)
    if not hmac.compare_digest(expected.lower(), (signature_header or "").strip().lower()):
        return False, "signature_mismatch"
    return True, "ok"


def matches_event_subscription(event_type: str, subscribed_events: Sequence[str]) -> bool:
    """Determine if a webhook endpoint subscribes to the given domain event."""
    if not subscribed_events:
        return False
    ev = (event_type or "").strip().lower()
    for pat in subscribed_events:
        clean = str(pat).strip().lower()
        if clean in ("*", "all", ev):
            return True
        if clean.endswith(".*") and ev.startswith(clean[:-1]):
            return True
    return False


def evaluate_circuit_breaker(
    failure_count: int,
    *,
    open_threshold: int = 5,
    half_open_cooldown_s: int = 300,
    seconds_since_last_attempt: int | None = None,
) -> dict[str, Any]:
    """Compute webhook endpoint circuit-breaker state and next retry policy."""
    if failure_count < open_threshold:
        return {
            "state": "closed",
            "allow_delivery": True,
            "failure_count": failure_count,
            "open_threshold": open_threshold,
            "retry_after_seconds": 0,
        }
    elapsed = 0 if seconds_since_last_attempt is None else max(0, seconds_since_last_attempt)
    if elapsed >= half_open_cooldown_s:
        return {
            "state": "half_open",
            "allow_delivery": True,
            "failure_count": failure_count,
            "open_threshold": open_threshold,
            "retry_after_seconds": 0,
        }
    return {
        "state": "open",
        "allow_delivery": False,
        "failure_count": failure_count,
        "open_threshold": open_threshold,
        "retry_after_seconds": half_open_cooldown_s - elapsed,
    }


def plan_delivery_backoff(attempt_number: int, *, base_seconds: int = 15, max_seconds: int = 3600, seed: str = "anvil") -> dict[str, Any]:
    """Compute deterministic jittered retry backoff schedule for failed webhook deliveries."""
    attempt = max(1, min(attempt_number, 8))
    raw_delay = min(max_seconds, base_seconds * (2 ** (attempt - 1)))
    jitter_hash = int(hashlib.sha256(f"{seed}:{attempt}".encode("utf-8")).hexdigest()[:4], 16)
    jitter = int((jitter_hash / 65535.0) * min(30, raw_delay * 0.2))
    return {
        "attempt_number": attempt,
        "base_delay_seconds": raw_delay,
        "jitter_seconds": jitter,
        "scheduled_delay_seconds": min(max_seconds, raw_delay + jitter),
        "terminal_dlq": attempt >= 6,
    }


def build_delivery_envelope(
    event_type: str,
    org_id: str,
    payload: dict[str, Any],
    *,
    repo_id: str | None = None,
    secret: str = "anvilgit-hmac-placeholder",
) -> dict[str, Any]:
    """Build sanitized, signed outbound webhook envelope without performing live egress."""
    clean_payload = redact_sensitive_fields(payload)
    envelope = {
        "event": event_type,
        "org_id": org_id,
        "repo_id": repo_id,
        "timestamp": int(time.time()),
        "data": clean_payload,
    }
    signed = sign_webhook_payload(secret, envelope, timestamp=envelope["timestamp"])
    return {
        "event_type": event_type,
        "envelope": envelope,
        "signature_header": signed["signature_header"],
        "headers": signed["headers"],
        "payload_size_bytes": len(signed["body_bytes"]),
    }


def list_ssrf_defense_vectors() -> dict[str, Any]:
    """Return catalog of blocked CIDR ranges, hostnames, and bypass classes enforced."""
    return {
        "blocked_cidrs": [{"label": lbl, "cidr": str(net)} for lbl, net in EXTRA_BLOCKED_NETWORKS],
        "blocked_exact_hosts": sorted(EXACT_BLOCKED_HOSTS),
        "blocked_suffixes": list(BLOCKED_HOST_SUFFIXES),
        "blocked_encodings": [
            "decimal_single_int_ipv4",
            "hex_ipv4",
            "octal_ipv4",
            "shorthand_ipv4",
            "ipv4_mapped_ipv6_ffff",
            "ipv6_zone_id",
            "embedded_credentials",
            "crlf_raw_and_percent_encoded",
            "non_http_schemes",
        ],
        "supported_events": list(SUPPORTED_WEBHOOK_EVENTS),
    }


def validate_webhook_registration(
    target_url: str,
    events: Sequence[str],
    *,
    allow_http: bool = True,
) -> dict[str, Any]:
    """Validate webhook destination URL (raising HTTP 400 on SSRF) and subscribed event names."""
    safe_url = enforce_safe_url(target_url, allow_http=allow_http)
    supported_set = set(SUPPORTED_WEBHOOK_EVENTS)
    normalized_events: list[str] = []
    invalid_events: list[str] = []
    for ev in events:
        clean = str(ev).strip().lower()
        if not clean:
            continue
        if clean in ("*", "all") or clean in supported_set or clean.endswith(".*"):
            if clean not in normalized_events:
                normalized_events.append(clean)
        else:
            invalid_events.append(clean)
    return {
        "target_url": safe_url,
        "ssrf_status": "safe",
        "accepted_events": normalized_events or ["push", "trail.evaluated"],
        "unknown_events": invalid_events,
    }


def check_dns_rebinding_heuristics(raw_url: str) -> dict[str, Any]:
    """Heuristic check detecting wildcard DNS rebinding domains and suspicious numeric subdomains."""
    verdict = audit_outbound_url(raw_url)
    host = verdict.normalized_host
    warnings: list[str] = []
    rebinding_tokens = ("nip.io", "xip.io", "sslip.io", "localtest.me", "vcap.me", "127.0.0.1.", "169.254.")
    for tok in rebinding_tokens:
        if tok in host:
            warnings.append(f"Host contains known DNS-rebinding marker '{tok}'")
    if re.search(r"\b\d{1,3}[-.]\d{1,3}[-.]\d{1,3}[-.]\d{1,3}\b", host):
        warnings.append("Host embeds IPv4 octet pattern susceptible to DNS-to-IP tricks")
    if len(host.split(".")) >= 6:
        warnings.append("Unusually deep subdomain chain")
    return {
        "url": raw_url[:160],
        "base_allowed": verdict.allowed,
        "threat_class": verdict.threat_class,
        "rebinding_risk": bool(warnings),
        "warnings": warnings,
    }


def defang_url(raw_url: str) -> str:
    """Defang untrusted URL for safe display inside security reports and alerts."""
    text = (raw_url or "").strip()
    text = re.sub(r"^https://", "hxxps://", text, flags=re.IGNORECASE)
    text = re.sub(r"^http://", "hxxp://", text, flags=re.IGNORECASE)
    return text.replace(".", "[.]")


def compute_delivery_sla_metrics(deliveries: Sequence[Any]) -> dict[str, Any]:
    """Aggregate success rate, SSRF block tally, and p50/p95 latency from WebhookDelivery rows."""
    if not deliveries:
        return {
            "total": 0,
            "delivered": 0,
            "failed": 0,
            "blocked_ssrf": 0,
            "retrying": 0,
            "success_rate_pct": 100.0,
            "p50_ms": 0,
            "p95_ms": 0,
        }
    statuses: dict[str, int] = {}
    durations: list[int] = []
    for item in deliveries:
        st = str(getattr(item, "status", "unknown"))
        statuses[st] = statuses.get(st, 0) + 1
        durations.append(max(0, int(getattr(item, "duration_ms", 0) or 0)))
    durations.sort()
    p50_idx = int((len(durations) - 1) * 0.50)
    p95_idx = int((len(durations) - 1) * 0.95)
    delivered = statuses.get("delivered", 0)
    total = len(deliveries)
    return {
        "total": total,
        "delivered": delivered,
        "failed": statuses.get("failed", 0),
        "blocked_ssrf": statuses.get("blocked_ssrf", 0),
        "retrying": statuses.get("retrying", 0),
        "success_rate_pct": round((delivered / total) * 100.0, 2),
        "p50_ms": durations[p50_idx],
        "p95_ms": durations[p95_idx],
    }


def evaluate_event_routing_matrix(endpoints: Sequence[Any], event_type: str) -> dict[str, Any]:
    """Evaluate which active webhook endpoints match an event and pass SSRF + circuit breaker checks."""
    matched: list[dict[str, Any]] = []
    skipped_inactive = 0
    skipped_breaker = 0
    blocked_ssrf = 0
    for ep in endpoints:
        if not getattr(ep, "is_active", False):
            skipped_inactive += 1
            continue
        if not matches_event_subscription(event_type, list(getattr(ep, "events_json", None) or [])):
            continue
        verdict = audit_outbound_url(str(getattr(ep, "target_url", "")))
        if not verdict.allowed:
            blocked_ssrf += 1
            continue
        breaker = evaluate_circuit_breaker(int(getattr(ep, "failure_count", 0) or 0))
        if not breaker["allow_delivery"]:
            skipped_breaker += 1
            continue
        matched.append(
            {
                "endpoint_id": getattr(ep, "id", ""),
                "name": getattr(ep, "name", ""),
                "target_url": verdict.url,
                "breaker_state": breaker["state"],
            }
        )
    return {
        "event_type": event_type,
        "matched_count": len(matched),
        "matched_endpoints": matched,
        "skipped_inactive": skipped_inactive,
        "skipped_breaker_open": skipped_breaker,
        "blocked_ssrf": blocked_ssrf,
    }


def summarize_secret_scan_triage(findings: Sequence[Any]) -> dict[str, Any]:
    """Prioritize SecretScanFinding rows by severity, entropy, and unresolved exposure."""
    sev_weight = {"critical": 4, "high": 3, "medium": 2, "low": 1}
    open_rows = [f for f in findings if getattr(f, "status", "open") == "open"]
    prioritized = sorted(
        open_rows,
        key=lambda f: (sev_weight.get(str(getattr(f, "severity", "low")), 1), float(getattr(f, "entropy_bits", 0.0) or 0.0)),
        reverse=True,
    )
    by_rule: dict[str, int] = {}
    for row in open_rows:
        rid = str(getattr(row, "rule_id", "unknown"))
        by_rule[rid] = by_rule.get(rid, 0) + 1
    return {
        "total_findings": len(findings),
        "open_count": len(open_rows),
        "critical_open": sum(1 for f in open_rows if getattr(f, "severity", "") == "critical"),
        "by_rule": by_rule,
        "top_priority": [
            {
                "id": getattr(f, "id", ""),
                "rule_id": getattr(f, "rule_id", ""),
                "severity": getattr(f, "severity", ""),
                "file_path": getattr(f, "file_path", ""),
                "entropy_bits": getattr(f, "entropy_bits", 0.0),
                "preview": getattr(f, "preview", ""),
            }
            for f in prioritized[:15]
        ],
    }
