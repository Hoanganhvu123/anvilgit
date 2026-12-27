"""Typed synchronous SDK resource for AnvilGit /api/v1/mirrors endpoints with SSRF guards."""

from __future__ import annotations

import fnmatch
import ipaddress
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal
from urllib.parse import unquote, urlsplit

from ..exceptions import AnvilGitSSRFError
from ..pagination import Page
from .base import (
    BaseSyncResource,
    BulkOperationReport,
    ExportArtifact,
    FilterBuilder,
    ValidationReport,
    coerce_bool,
    coerce_int,
    compact_dict,
    parse_iso_timestamp,
)

MirrorDirection = Literal["pull", "push", "bidirectional"]
MirrorStatus = Literal["active", "paused", "syncing", "error"]

_MIRROR_BLOCKED_HOSTS: frozenset[str] = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "metadata.aws",
        "instance-data",
        "kubernetes.default",
        "kubernetes.default.svc",
    }
)
_MIRROR_BLOCKED_NETS = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("::ffff:0:0/96"),
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fd00:ec2::/32"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("ff00::/8"),
)
_NUM_PART_RE = re.compile(r"^(?:0[xX][0-9a-fA-F]+|0[0-7]+|[0-9]+)$")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _looks_obfuscated_ipv4(host: str) -> bool:
    parts = host.rstrip(".").split(".")
    if not parts or len(parts) > 4:
        return False
    if not all(_NUM_PART_RE.fullmatch(p) for p in parts):
        return False
    if len(parts) < 4:
        return True
    return any(p.lower().startswith("0x") or (len(p) > 1 and p.startswith("0")) for p in parts)


def _check_ip_safety(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str | None:
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return "IPv4-mapped IPv6 literal blocked"
    for net in _MIRROR_BLOCKED_NETS:
        if addr in net:
            return f"Address in blocked range {net}"
    if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_reserved or addr.is_unspecified:
        return "Non-public IP address blocked"
    return None


def inspect_mirror_remote_url(raw_url: str, *, require_https: bool = False) -> tuple[bool, str]:
    if not isinstance(raw_url, str) or not raw_url.strip():
        return False, "Mirror remote URL must be non-empty"
    if _CTRL_RE.search(raw_url) or "\\" in raw_url or _CTRL_RE.search(unquote(raw_url)):
        return False, "Mirror URL contains control characters, CRLF, or backslashes"
    if any(ch.isspace() for ch in raw_url.strip()):
        return False, "Mirror URL contains embedded whitespace"
    parsed = urlsplit(raw_url.strip())
    scheme = parsed.scheme.lower()
    allowed = {"https"} if require_https else {"https", "http"}
    if scheme not in allowed:
        return False, f"Mirror URL scheme {scheme!r} is disallowed"
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return False, "Embedded credentials in mirror URL are forbidden"
    host = (parsed.hostname or "").lower().strip()
    if not host or "%" in host:
        return False, "Missing hostname or forbidden IPv6 zone ID"
    norm = host.rstrip(".")
    if norm in _MIRROR_BLOCKED_HOSTS or norm.endswith((".localhost", ".local", ".internal", ".home.arpa")):
        return False, f"Blocked internal mirror hostname {norm!r}"
    if ":" in norm:
        try:
            addr6 = ipaddress.IPv6Address(norm)
        except ValueError:
            return False, "Malformed IPv6 mirror host"
        blocked = _check_ip_safety(addr6)
        return (blocked is None, blocked or "ok")
    try:
        addr4 = ipaddress.IPv4Address(norm)
    except ValueError:
        if _looks_obfuscated_ipv4(norm):
            return False, "Obfuscated decimal/hex/octal/shorthand IPv4 literal blocked"
        if ".." in norm or not re.fullmatch(r"[a-z0-9.-]+", norm):
            return False, "Invalid hostname characters in mirror URL"
        return True, "ok"
    blocked = _check_ip_safety(addr4)
    if blocked:
        return False, blocked
    if _looks_obfuscated_ipv4(host):
        return False, "Obfuscated IPv4 literal blocked"
    return True, "ok"


def enforce_safe_mirror_url(raw_url: str, *, require_https: bool = False) -> str:
    ok, reason = inspect_mirror_remote_url(raw_url, require_https=require_https)
    if not ok:
        raise AnvilGitSSRFError(
            f"SSRF blocked mirror URL: {reason}",
            status_code=400,
            code="MIRROR_SSRF_BLOCKED",
        )
    return raw_url.strip()


def match_branch_globs(branch_names: Sequence[str], patterns: Sequence[str]) -> list[str]:
    if not patterns:
        return sorted(set(branch_names))
    matched: list[str] = []
    for name in sorted(set(branch_names)):
        if any(fnmatch.fnmatchcase(name, pat.strip()) for pat in patterns if pat.strip()):
            matched.append(name)
    return matched


def compute_sync_backoff_seconds(consecutive_errors: int, *, base_seconds: int = 30, cap_seconds: int = 3600) -> int:
    errs = max(0, int(consecutive_errors))
    if errs == 0:
        return 0
    return min(cap_seconds, base_seconds * (2 ** min(errs - 1, 10)))


@dataclass(slots=True)
class MirrorRecord:
    id: str
    repo_id: str = ""
    name: str = ""
    provider: str = "generic"
    remote_url: str = ""
    direction: str = "pull"
    status: str = "active"
    interval_seconds: int = 300
    branch_patterns: list[str] = field(default_factory=list)
    consecutive_errors: int = 0
    last_error: str = ""
    last_synced_at: datetime | None = None
    paused: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    def lag_seconds(self, *, now: datetime | None = None) -> float | None:
        if self.last_synced_at is None:
            return None
        ref = now or datetime.now(timezone.utc)
        return max(0.0, round((ref - self.last_synced_at).total_seconds(), 2))

    def is_lagging(self, *, multiplier: float = 2.0, now: datetime | None = None) -> bool:
        if self.paused or self.status == "paused":
            return False
        lag = self.lag_seconds(now=now)
        if lag is None:
            return True
        return lag > (max(60, self.interval_seconds) * max(1.0, multiplier))

    @property
    def next_retry_delay_seconds(self) -> int:
        return compute_sync_backoff_seconds(self.consecutive_errors)

    @property
    def is_safe_url(self) -> bool:
        if not self.remote_url:
            return False
        ok, _ = inspect_mirror_remote_url(self.remote_url)
        return ok

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> MirrorRecord:
        raw_pats = data.get("branch_patterns") or data.get("branches") or []
        if isinstance(raw_pats, str):
            pats = [p.strip() for p in raw_pats.split(",") if p.strip()]
        else:
            pats = [str(p).strip() for p in raw_pats if str(p).strip()]
        status_val = str(data.get("status") or "active").lower()
        return cls(
            id=str(data.get("id") or ""),
            repo_id=str(data.get("repo_id") or ""),
            name=str(data.get("name") or ""),
            provider=str(data.get("provider") or "generic"),
            remote_url=str(data.get("remote_url") or data.get("url") or ""),
            direction=str(data.get("direction") or "pull"),
            status=status_val,
            interval_seconds=max(60, coerce_int(data.get("interval_seconds", data.get("sync_interval_seconds")), 300)),
            branch_patterns=pats,
            consecutive_errors=max(0, coerce_int(data.get("consecutive_errors", data.get("error_count")), 0)),
            last_error=str(data.get("last_error") or ""),
            last_synced_at=parse_iso_timestamp(data.get("last_synced_at")),
            paused=coerce_bool(data.get("paused", data.get("is_paused")), status_val == "paused"),
            raw=dict(data),
        )


@dataclass(slots=True)
class RefSyncDeltaPlan:
    direction: str
    refs_to_pull: list[str] = field(default_factory=list)
    refs_to_push: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    skipped_protected: list[str] = field(default_factory=list)

    @property
    def is_noop(self) -> bool:
        return not self.refs_to_pull and not self.refs_to_push and not self.conflicts


def compute_bidirectional_ref_plan(
    local_refs: Mapping[str, str],
    remote_refs: Mapping[str, str],
    *,
    direction: MirrorDirection = "bidirectional",
    patterns: Sequence[str] = (),
    protected_refs: Sequence[str] = (),
) -> RefSyncDeltaPlan:
    all_names = match_branch_globs(list(set(local_refs.keys()) | set(remote_refs.keys())), patterns)
    protected = set(protected_refs)
    plan = RefSyncDeltaPlan(direction=direction)
    for name in all_names:
        loc = local_refs.get(name)
        rem = remote_refs.get(name)
        if loc == rem:
            continue
        if loc is None and rem is not None:
            if direction in {"pull", "bidirectional"}:
                if name in protected:
                    plan.skipped_protected.append(name)
                else:
                    plan.refs_to_pull.append(name)
        elif rem is None and loc is not None:
            if direction in {"push", "bidirectional"}:
                plan.refs_to_push.append(name)
        else:
            if direction == "pull":
                if name in protected:
                    plan.skipped_protected.append(name)
                else:
                    plan.refs_to_pull.append(name)
            elif direction == "push":
                plan.refs_to_push.append(name)
            else:
                plan.conflicts.append(name)
    return plan


def summarize_mirror_fleet(mirrors: Sequence[MirrorRecord], *, now: datetime | None = None) -> dict[str, Any]:
    by_dir: Counter[str] = Counter()
    by_status: Counter[str] = Counter()
    by_provider: Counter[str] = Counter()
    lagging: list[str] = []
    unsafe: list[str] = []
    for mirror in mirrors:
        by_dir[mirror.direction] += 1
        by_status[mirror.status] += 1
        by_provider[mirror.provider] += 1
        if mirror.is_lagging(now=now):
            lagging.append(mirror.id)
        if mirror.remote_url and not mirror.is_safe_url:
            unsafe.append(mirror.id)
    return {
        "total": len(mirrors),
        "by_direction": dict(by_dir),
        "by_status": dict(by_status),
        "by_provider": dict(by_provider),
        "lagging_ids": lagging,
        "unsafe_url_ids": unsafe,
    }


class MirrorsResource(BaseSyncResource[MirrorRecord]):
    """Typed client for SSRF-guarded repository mirroring and bidirectional sync."""

    resource_path = "/api/v1/mirrors"
    resource_name = "mirror"
    model_factory = staticmethod(MirrorRecord.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        status: str | None = None,
        direction: str | None = None,
        provider: str | None = None,
    ) -> Page[dict[str, Any]]:
        params = (
            FilterBuilder()
            .eq("repo_id", repo_id)
            .eq("status", status)
            .eq("direction", direction)
            .eq("provider", provider)
            .build()
        )
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def list_typed(self) -> list[MirrorRecord]:
        return [MirrorRecord.from_payload(r) for r in self._iter_raw_all(page_size=100)]

    def get(self, mirror_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get_item(mirror_id))

    def get_typed(self, mirror_id: str) -> MirrorRecord:
        return MirrorRecord.from_payload(self.get(mirror_id))

    def create(self, payload: Mapping[str, Any] | None = None, *, preflight_ssrf: bool = False) -> dict[str, Any]:
        body = dict(payload or {})
        if preflight_ssrf and body.get("remote_url"):
            body["remote_url"] = enforce_safe_mirror_url(str(body["remote_url"]))
        return self._expect_dict(self._post("", body=body))

    def update(self, mirror_id: str, changes: Mapping[str, Any], *, preflight_ssrf: bool = False) -> dict[str, Any]:
        body = dict(changes)
        if preflight_ssrf and body.get("remote_url"):
            body["remote_url"] = enforce_safe_mirror_url(str(body["remote_url"]))
        return self._expect_dict(self._patch_item(mirror_id, "", body=body))

    def delete(self, mirror_id: str) -> dict[str, Any]:
        return self._expect_dict(self._delete_item(mirror_id))

    def directions(self) -> dict[str, Any]:
        return self._expect_dict(self._get("directions"))

    def providers(self) -> dict[str, Any]:
        return self._expect_dict(self._get("providers"))

    def errors(self) -> list[dict[str, Any]]:
        return self._expect_list(self._get("errors"))

    def lagging(self) -> list[dict[str, Any]]:
        return self._expect_list(self._get("lagging"))

    def paused(self) -> list[dict[str, Any]]:
        return self._expect_list(self._get("paused"))

    def schedule_health(self) -> dict[str, Any]:
        return self._expect_dict(self._get("schedule-health"))

    def stats(self) -> dict[str, Any]:
        return self._expect_dict(self._get("stats"))

    def simulate_schedule(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return self._expect_dict(self._post("simulate-schedule", body=dict(payload)))

    def ssrf_check(self, url: str) -> ValidationReport:
        return ValidationReport.from_payload(url, self._post("ssrf-check", body={"url": url}))

    def validate_url(self, url: str) -> ValidationReport:
        return ValidationReport.from_payload(url, self._post("validate-url", body={"url": url}))

    def bulk_pause(self, mirror_ids: Sequence[str], *, reason: str = "maintenance") -> BulkOperationReport:
        body = {"mirror_ids": list(mirror_ids), "reason": reason}
        return self._bulk_post("bulk-pause", "mirror_bulk_pause", body, requested_count=len(mirror_ids))

    def bulk_resume(self, mirror_ids: Sequence[str]) -> BulkOperationReport:
        body = {"mirror_ids": list(mirror_ids)}
        return self._bulk_post("bulk-resume", "mirror_bulk_resume", body, requested_count=len(mirror_ids))

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        return self._export_artifact("export.csv", fmt="csv")

    def audit_history(self, mirror_id: str) -> list[dict[str, Any]]:
        return self._expect_list(self._get_item(mirror_id, "audit-history"))

    def branches_matched(self, mirror_id: str) -> list[dict[str, Any]]:
        return self._expect_list(self._get_item(mirror_id, "branches-matched"))

    def health_report(self, mirror_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get_item(mirror_id, "health-report"))

    def mark_error(self, mirror_id: str, error_message: str) -> dict[str, Any]:
        return self._expect_dict(self._post_item(mirror_id, "mark-error", body={"error": error_message}))

    def pause(self, mirror_id: str, *, reason: str = "") -> dict[str, Any]:
        return self._expect_dict(self._post_item(mirror_id, "pause", body=compact_dict({"reason": reason or None})))

    def reset_error(self, mirror_id: str) -> dict[str, Any]:
        return self._expect_dict(self._post_item(mirror_id, "reset-error", body={}))

    def resume(self, mirror_id: str) -> dict[str, Any]:
        return self._expect_dict(self._post_item(mirror_id, "resume", body={}))

    def simulate_sync(self, mirror_id: str, *, dry_run: bool = True) -> dict[str, Any]:
        return self._expect_dict(self._post_item(mirror_id, "simulate-sync", body={"dry_run": dry_run}))

    def sync(self, mirror_id: str, *, force: bool = False) -> dict[str, Any]:
        return self._expect_dict(self._post_item(mirror_id, "sync", body={"force": force}))

    def audit_policy_fleet(self) -> dict[str, Any]:
        return summarize_mirror_fleet(self.list_typed())


_CONFUSABLE_HOST_CHARS: frozenset[str] = frozenset({"а", "е", "о", "р", "с", "у", "х", "і", "ј"})
_PROVIDER_DOMAIN_MAP: tuple[tuple[str, str], ...] = (
    ("github.com", "github"),
    ("gitlab.com", "gitlab"),
    ("bitbucket.org", "bitbucket"),
    ("codeberg.org", "forgejo"),
    ("gitea.com", "gitea"),
    ("sr.ht", "sourcehut"),
)


def classify_mirror_provider(remote_url: str) -> str:
    host = (urlsplit(str(remote_url or "").strip()).hostname or "").lower()
    for suffix, label in _PROVIDER_DOMAIN_MAP:
        if host == suffix or host.endswith(f".{suffix}"):
            return label
    if "gitlab" in host:
        return "gitlab"
    if "gitea" in host:
        return "gitea"
    if "forgejo" in host:
        return "forgejo"
    return "generic"


def detect_host_homoglyphs(remote_url: str) -> list[str]:
    host = (urlsplit(str(remote_url or "").strip()).hostname or "")
    hits: list[str] = []
    if "xn--" in host.lower():
        hits.append("punycode_label_detected")
    for ch in host:
        if ord(ch) > 127:
            hits.append(f"non_ascii_char:U+{ord(ch):04X}")
        elif ch in _CONFUSABLE_HOST_CHARS:
            hits.append(f"confusable_char:{ch}")
    return sorted(set(hits))


def check_redirect_chain_safety(hops: Sequence[str], *, max_hops: int = 3, require_https: bool = True) -> dict[str, Any]:
    if len(hops) > max(1, max_hops):
        return {"safe": False, "reason": f"Redirect chain length {len(hops)} exceeds limit {max_hops}", "blocked_hop": hops[max_hops]}
    seen: set[str] = set()
    for idx, url in enumerate(hops):
        norm = str(url).strip()
        if norm in seen:
            return {"safe": False, "reason": "Redirect loop detected", "blocked_hop": norm, "hop_index": idx}
        seen.add(norm)
        ok, reason = inspect_mirror_remote_url(norm, require_https=require_https)
        if not ok:
            return {"safe": False, "reason": reason, "blocked_hop": norm, "hop_index": idx}
    return {"safe": True, "reason": "ok", "hop_count": len(hops)}


def evaluate_lag_budget(
    mirror: MirrorRecord,
    *,
    sla_multiplier: float = 2.0,
    critical_multiplier: float = 5.0,
    now: datetime | None = None,
) -> dict[str, Any]:
    if mirror.paused or mirror.status == "paused":
        return {"mirror_id": mirror.id, "severity": "paused", "lag_seconds": None, "budget_seconds": mirror.interval_seconds}
    lag = mirror.lag_seconds(now=now)
    warn_budget = mirror.interval_seconds * max(1.0, sla_multiplier)
    crit_budget = mirror.interval_seconds * max(sla_multiplier, critical_multiplier)
    if lag is None:
        severity = "never_synced"
    elif lag > crit_budget:
        severity = "critical"
    elif lag > warn_budget:
        severity = "warning"
    else:
        severity = "healthy"
    return {
        "mirror_id": mirror.id,
        "severity": severity,
        "lag_seconds": lag,
        "warn_budget_seconds": round(warn_budget, 1),
        "critical_budget_seconds": round(crit_budget, 1),
        "next_retry_delay_seconds": mirror.next_retry_delay_seconds,
    }


def compute_ref_convergence_score(local_refs: Mapping[str, str], remote_refs: Mapping[str, str]) -> float:
    all_keys = set(local_refs.keys()) | set(remote_refs.keys())
    if not all_keys:
        return 1.0
    matching = sum(1 for key in all_keys if local_refs.get(key) == remote_refs.get(key))
    return round(matching / len(all_keys), 4)


def validate_mirror_config_local(payload: Mapping[str, Any], *, require_https: bool = False) -> ValidationReport:
    reasons: list[str] = []
    warnings: list[str] = []
    url = str(payload.get("remote_url") or payload.get("url") or "").strip()
    if not url:
        reasons.append("remote_url is required")
    else:
        ok, err = inspect_mirror_remote_url(url, require_https=require_https)
        if not ok:
            reasons.append(err)
        homoglyphs = detect_host_homoglyphs(url)
        if homoglyphs:
            warnings.extend(homoglyphs)
    direction = str(payload.get("direction") or "pull").lower()
    if direction not in {"pull", "push", "bidirectional"}:
        reasons.append(f"Unsupported mirror direction: {direction!r}")
    interval = coerce_int(payload.get("interval_seconds", 300), 300)
    if interval < 60:
        reasons.append("interval_seconds must be at least 60")
    elif interval > 86_400:
        warnings.append("interval_seconds exceeds 24 hours")
    return ValidationReport(valid=not reasons, subject=url or "mirror", reasons=reasons, warnings=warnings)


def build_push_pull_schedule_matrix(
    mirrors: Sequence[MirrorRecord],
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for mirror in mirrors:
        budget = evaluate_lag_budget(mirror, now=now)
        rows.append(
            {
                "mirror_id": mirror.id,
                "name": mirror.name,
                "provider": classify_mirror_provider(mirror.remote_url),
                "direction": mirror.direction,
                "severity": budget["severity"],
                "lag_seconds": budget["lag_seconds"],
                "backoff_seconds": mirror.next_retry_delay_seconds,
                "safe_url": mirror.is_safe_url,
            }
        )
    priority = {"critical": 0, "never_synced": 1, "warning": 2, "healthy": 3, "paused": 4}
    rows.sort(key=lambda r: (priority.get(r["severity"], 5), -(r["lag_seconds"] or 0.0), r["mirror_id"]))
    return rows


def plan_safe_mirror_sync_order(mirrors: Sequence[MirrorRecord], *, now: datetime | None = None) -> list[str]:
    matrix = build_push_pull_schedule_matrix(mirrors, now=now)
    return [row["mirror_id"] for row in matrix if row["safe_url"] and row["severity"] != "paused"]
