"""Bidirectional repository mirror synchronization and strict SSRF/secret gate pipeline."""

from __future__ import annotations

import ipaddress
import re
import socket
import urllib.parse
from dataclasses import dataclass
from typing import Any, Callable

from anvilgit_stepflow.evaluators.policy_gate import EvaluatorsPolicyGate
from anvilgit_stepflow.evaluators.tamper_severity import EvaluatorsTamperSeverity
from anvilgit_stepflow.pipelines.base import (
    CheckpointStore,
    ErrorPolicy,
    PipelineContext,
    PipelineResult,
    PipelineSpec,
    RetrySpec,
    StepFlowPipeline,
    StepNode,
    build_hash_chain_digest,
    utc_iso_now,
)
from anvilgit_stepflow.steps.audit_append import StepsAuditAppend
from anvilgit_stepflow.steps.git_diff import StepsGitDiff
from anvilgit_stepflow.steps.mirror_sync import StepsMirrorSync
from anvilgit_stepflow.steps.registry_push import StepsRegistryPush
from anvilgit_stepflow.steps.secret_scan import StepsSecretScan

_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".arpa")
_BLOCKED_HOSTNAMES = frozenset({"localhost", "metadata", "metadata.google.internal", "metadata.goog"})
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_NAT64_NET = ipaddress.ip_network("64:ff9b::/96")
_AWS_V6_META = ipaddress.ip_network("fd00:ec2::/32")
_CTRL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f\\]")
_OUTBOUND_SECRET_RE = re.compile(r"\b(?:AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{22,}|ag_live_[A-Za-z0-9_\-]{16,})\b")
_PEM_RE = re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")


@dataclass(frozen=True, slots=True)
class MirrorPolicy:
    """Security and ref synchronization rules for repository mirroring."""

    direction: str = "bidirectional"
    fast_forward_only: bool = True
    protected_refs: tuple[str, ...] = ("refs/heads/main", "refs/heads/release/*")
    allow_deletes: bool = False
    allowed_hosts: tuple[str, ...] = ()
    block_on_secrets: bool = True
    max_retries: int = 4


def _try_parse_obfuscated_ipv4(host: str) -> ipaddress.IPv4Address | None:
    """Detect decimal integer, hex, octal, and shorthand IPv4 notations."""
    stripped = host.strip("[]")
    if re.fullmatch(r"0[xX][0-9a-fA-F]+", stripped):
        val = int(stripped, 16)
        if 0 <= val <= 0xFFFFFFFF:
            return ipaddress.IPv4Address(val)
    if re.fullmatch(r"\d+", stripped):
        val = int(stripped, 10)
        if 0 <= val <= 0xFFFFFFFF:
            return ipaddress.IPv4Address(val)
    parts = stripped.split(".")
    if 2 <= len(parts) <= 4 and all(re.fullmatch(r"(?:0[xX][0-9a-fA-F]+|0[0-7]*|[1-9]\d*)", p) for p in parts):
        nums: list[int] = []
        for p in parts:
            if p.lower().startswith("0x"):
                nums.append(int(p, 16))
            elif p.startswith("0") and len(p) > 1:
                nums.append(int(p, 8))
            else:
                nums.append(int(p, 10))
        if len(nums) == 2 and 0 <= nums[0] <= 255 and 0 <= nums[1] <= 0xFFFFFF:
            return ipaddress.IPv4Address((nums[0] << 24) | nums[1])
        if len(nums) == 3 and 0 <= nums[0] <= 255 and 0 <= nums[1] <= 255 and 0 <= nums[2] <= 0xFFFF:
            return ipaddress.IPv4Address((nums[0] << 24) | (nums[1] << 16) | nums[2])
        if len(nums) == 4 and all(0 <= n <= 255 for n in nums):
            return ipaddress.IPv4Address((nums[0] << 24) | (nums[1] << 16) | (nums[2] << 8) | nums[3])
    return None


def _check_ip_forbidden(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str | None:
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            inner = _check_ip_forbidden(ip_obj.ipv4_mapped)
            return f"ipv4_mapped:{inner or 'blocked'}"
        if ip_obj in _NAT64_NET:
            return "nat64_embedded_ipv4_blocked"
        if ip_obj in _AWS_V6_META:
            return "ipv6_cloud_metadata_blocked"
    else:
        if ip_obj in _CGNAT_NET:
            return "cgnat_range_blocked"
    if ip_obj.is_loopback:
        return "loopback_blocked"
    if ip_obj.is_private:
        return "rfc1918_private_blocked"
    if ip_obj.is_link_local:
        return "link_local_metadata_blocked"
    if ip_obj.is_multicast:
        return "multicast_blocked"
    if ip_obj.is_reserved:
        return "reserved_range_blocked"
    if ip_obj.is_unspecified:
        return "unspecified_address_blocked"
    return None


def _default_dns_lookup(hostname: str) -> list[str]:
    infos = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos if info and info[4]})


def validate_mirror_url(
    url: str,
    *,
    allowed_hosts: tuple[str, ...] = (),
    dns_resolver: Callable[[str], list[str]] | None = None,
) -> dict[str, Any]:
    """Strictly validate remote Git mirror URL against SSRF, CRLF, credential, and obfuscated-IP attacks."""
    issues: list[str] = []
    if not url or not url.strip():
        return {"valid": False, "url": url, "issues": ["empty_url"], "resolved_ips": []}
    if _CTRL_CHAR_RE.search(url) or any(ch.isspace() for ch in url):
        return {"valid": False, "url": url, "issues": ["crlf_control_or_whitespace_blocked"], "resolved_ips": []}
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        issues.append(f"disallowed_scheme:{scheme or 'none'}")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        issues.append("embedded_credentials_blocked")
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        issues.append("missing_hostname")
        return {"valid": False, "url": url, "issues": issues, "resolved_ips": []}
    try:
        port = parsed.port
        if port is not None and (port < 1 or port > 65535):
            issues.append("invalid_port")
    except ValueError:
        issues.append("invalid_port")
    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith(_BLOCKED_HOST_SUFFIXES):
        issues.append(f"blocked_internal_hostname:{hostname}")
    if allowed_hosts and hostname not in {h.lower().rstrip(".") for h in allowed_hosts}:
        issues.append(f"host_not_allowlisted:{hostname}")

    resolved_ips: list[str] = []
    literal_ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
    try:
        literal_ip = ipaddress.ip_address(hostname.strip("[]"))
    except ValueError:
        literal_ip = _try_parse_obfuscated_ipv4(hostname)
        if literal_ip is not None and hostname != str(literal_ip):
            issues.append(f"obfuscated_ipv4_detected:{literal_ip}")
    if literal_ip is not None:
        resolved_ips.append(str(literal_ip))
        reason = _check_ip_forbidden(literal_ip)
        if reason:
            issues.append(f"ssrf_ip_blocked:{literal_ip}:{reason}")
    elif dns_resolver is not None and not issues:
        try:
            ips = dns_resolver(hostname)
            if not ips:
                issues.append("dns_returned_empty")
            for ip_str in ips:
                resolved_ips.append(ip_str)
                try:
                    ip_obj = ipaddress.ip_address(ip_str)
                except ValueError:
                    issues.append(f"invalid_resolved_ip:{ip_str}")
                    continue
                reason = _check_ip_forbidden(ip_obj)
                if reason:
                    issues.append(f"dns_ssrf_blocked:{ip_str}:{reason}")
        except OSError as exc:
            issues.append(f"dns_lookup_failed:{exc}")

    return {"valid": len(issues) == 0, "url": url, "scheme": scheme, "hostname": hostname, "resolved_ips": resolved_ips, "issues": issues}


def _is_protected_ref(ref_name: str, patterns: tuple[str, ...]) -> bool:
    for pat in patterns:
        if pat.endswith("/*") and ref_name.startswith(pat[:-1]):
            return True
        if ref_name == pat:
            return True
    return False


def _plan_ref_deltas(
    local_refs: dict[str, str],
    remote_refs: dict[str, str],
    *,
    policy: MirrorPolicy,
    ancestry_pairs: set[tuple[str, str]] = frozenset(),  # type: ignore[assignment]
) -> dict[str, Any]:
    if policy.direction not in ("push", "pull", "bidirectional"):
        raise ValueError(f"Unsupported mirror direction: {policy.direction!r}")
    all_refs = sorted(set(local_refs) | set(remote_refs))
    actions: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    lag_count = 0
    for ref in all_refs:
        lsha = local_refs.get(ref)
        rsha = remote_refs.get(ref)
        protected = _is_protected_ref(ref, policy.protected_refs)
        if lsha == rsha:
            actions.append({"ref": ref, "action": "noop", "local_sha": lsha, "remote_sha": rsha, "protected": protected})
            continue
        if lsha is not None and rsha is None:
            if policy.direction in ("push", "bidirectional"):
                actions.append({"ref": ref, "action": "push_create", "local_sha": lsha, "remote_sha": None, "protected": protected})
                lag_count += 1
            elif policy.allow_deletes and not protected:
                actions.append({"ref": ref, "action": "local_delete", "local_sha": lsha, "remote_sha": None, "protected": protected})
            else:
                conflicts.append({"ref": ref, "reason": "delete_blocked_or_protected", "local_sha": lsha, "remote_sha": None})
            continue
        if lsha is None and rsha is not None:
            if policy.direction in ("pull", "bidirectional"):
                actions.append({"ref": ref, "action": "pull_create", "local_sha": None, "remote_sha": rsha, "protected": protected})
                lag_count += 1
            elif policy.allow_deletes and not protected:
                actions.append({"ref": ref, "action": "remote_delete", "local_sha": None, "remote_sha": rsha, "protected": protected})
            else:
                conflicts.append({"ref": ref, "reason": "remote_delete_blocked", "local_sha": None, "remote_sha": rsha})
            continue
        assert lsha is not None and rsha is not None
        local_ahead = (rsha, lsha) in ancestry_pairs
        remote_ahead = (lsha, rsha) in ancestry_pairs
        lag_count += 1
        if local_ahead and policy.direction in ("push", "bidirectional"):
            actions.append({"ref": ref, "action": "push_fast_forward", "local_sha": lsha, "remote_sha": rsha, "protected": protected})
        elif remote_ahead and policy.direction in ("pull", "bidirectional"):
            actions.append({"ref": ref, "action": "pull_fast_forward", "local_sha": lsha, "remote_sha": rsha, "protected": protected})
        elif not policy.fast_forward_only and not protected:
            act = "push_force" if policy.direction == "push" else "pull_force" if policy.direction == "pull" else "diverged_conflict"
            if act == "diverged_conflict":
                conflicts.append({"ref": ref, "reason": "diverged_bidirectional", "local_sha": lsha, "remote_sha": rsha})
            else:
                actions.append({"ref": ref, "action": act, "local_sha": lsha, "remote_sha": rsha, "protected": protected})
        else:
            conflicts.append({"ref": ref, "reason": "non_fast_forward_blocked", "local_sha": lsha, "remote_sha": rsha, "protected": protected})
    return {"direction": policy.direction, "lag_refs": lag_count, "actions": actions, "conflicts": conflicts}


def build_mirror_sync_pipeline(
    *,
    policy: MirrorPolicy | None = None,
    dns_resolver: Callable[[str], list[str]] | None = None,
    checkpoint_store: CheckpointStore | None = None,
) -> StepFlowPipeline:
    """Build StepFlow bidirectional mirror sync and SSRF/secret security gate pipeline."""
    active = policy or MirrorPolicy()
    ev_gate = EvaluatorsPolicyGate()
    ev_sev = EvaluatorsTamperSeverity()
    retry_model = RetrySpec(max_attempts=max(1, active.max_retries), base_delay_ms=500, backoff_factor=2.0, max_delay_ms=16000)

    def _step_validate_url(ctx: PipelineContext) -> dict[str, Any]:
        target_url = str(ctx.get_input("mirror_url", ""))
        result = validate_mirror_url(target_url, allowed_hosts=active.allowed_hosts, dns_resolver=dns_resolver)
        ctx.put_artifact("url_validation", result)
        return {"valid": result["valid"], "issue_count": len(result["issues"]), "issues": result["issues"]}

    def _step_ref_delta(ctx: PipelineContext) -> dict[str, Any]:
        local_refs = dict(ctx.get_input("local_refs", {}) or {})
        remote_refs = dict(ctx.get_input("remote_refs", {}) or {})
        ancestry = {(a, b) for a, b in (ctx.get_input("ancestry_pairs", ()) or ())}
        plan = _plan_ref_deltas(local_refs, remote_refs, policy=active, ancestry_pairs=ancestry)
        ctx.put_artifact("ref_plan", plan)
        return {"lag_refs": plan["lag_refs"], "action_count": len(plan["actions"]), "conflict_count": len(plan["conflicts"])}

    def _step_secret_gate(ctx: PipelineContext) -> dict[str, Any]:
        payloads: dict[str, str] = dict(ctx.get_input("outbound_blobs", {}) or {})
        hits: list[dict[str, Any]] = []
        for path, body in sorted(payloads.items()):
            for line_no, raw in enumerate(body.splitlines(), start=1):
                if _OUTBOUND_SECRET_RE.search(raw) or _PEM_RE.search(raw):
                    hits.append({"path": path, "line_no": line_no, "severity": "critical", "rule": "outbound_credential_leak"})
        severity_score = min(100, len(hits) * 50)
        ctx.record_receipt(ev_sev.run({"outbound_secret_hits": len(hits), "severity_score": severity_score}))
        report = {"hits": hits, "count": len(hits), "blocked": active.block_on_secrets and len(hits) > 0}
        ctx.put_artifact("outbound_secret_scan", report)
        return {"count": len(hits), "blocked": report["blocked"]}

    def _step_policy_gate(ctx: PipelineContext) -> dict[str, Any]:
        url_val = ctx.get_artifact("url_validation", {})
        ref_plan = ctx.get_artifact("ref_plan", {})
        sec = ctx.get_artifact("outbound_secret_scan", {})
        blockers: list[str] = []
        if not url_val.get("valid", False):
            blockers.extend(f"ssrf:{issue}" for issue in url_val.get("issues", ["invalid_url"]))
        if sec.get("blocked", False):
            blockers.append(f"secret_leak:{sec.get('count', 0)}")
        push_actions = [a for a in ref_plan.get("actions", []) if a["action"].startswith("push_")]
        pull_actions = [a for a in ref_plan.get("actions", []) if a["action"].startswith("pull_")]
        if blockers:
            status = "blocked"
        elif ref_plan.get("conflicts"):
            status = "partial_conflict"
        elif not push_actions and not pull_actions:
            status = "in_sync"
        else:
            status = "ready_to_sync"
        gate = {
            "status": status,
            "allowed": len(blockers) == 0,
            "blockers": blockers,
            "push_count": len(push_actions),
            "pull_count": len(pull_actions),
            "conflict_count": len(ref_plan.get("conflicts", [])),
            "retry_backoff_ms": retry_model.schedule() if ref_plan.get("conflicts") or blockers else [],
        }
        ctx.record_receipt(ev_gate.run({"status": status, "allowed": gate["allowed"]}))
        ctx.put_artifact("mirror_gate", gate)
        return gate

    def _step_execute_sync(ctx: PipelineContext) -> dict[str, Any]:
        gate = ctx.get_artifact("mirror_gate", {})
        ref_plan = ctx.get_artifact("ref_plan", {})
        dry_run = bool(ctx.get_input("simulate_only", False))
        if not gate.get("allowed", False):
            result = {"executed": False, "applied_actions": [], "reason": "blocked_by_security_gate"}
        elif dry_run:
            result = {"executed": False, "planned_actions": [a for a in ref_plan.get("actions", []) if a["action"] != "noop"], "reason": "simulate_only"}
        else:
            applied = [a for a in ref_plan.get("actions", []) if a["action"] != "noop"]
            result = {"executed": True, "applied_count": len(applied), "applied_actions": applied, "skipped_conflicts": ref_plan.get("conflicts", [])}
        ctx.put_artifact("sync_execution", result)
        return result

    def _step_audit(ctx: PipelineContext) -> dict[str, Any]:
        gate = ctx.get_artifact("mirror_gate", {})
        url_val = ctx.get_artifact("url_validation", {})
        entry = {
            "ts": utc_iso_now(),
            "repo_slug": ctx.get_input("repo_slug", "anvil-labs/core"),
            "mirror_host": url_val.get("hostname", "invalid"),
            "direction": active.direction,
            "status": gate.get("status"),
            "blockers": gate.get("blockers", []),
        }
        chain = build_hash_chain_digest([entry])
        ctx.put_artifact("mirror_audit", {"entry": entry, "audit_digest": chain["head_hash"]})
        return {"audit_digest": chain["head_hash"], "status": gate.get("status")}

    spec = PipelineSpec(
        name="mirror_sync_pipeline",
        version="1.0.0",
        error_policy=ErrorPolicy.FAIL_FAST,
        description="Bidirectional repository mirror pipeline enforcing strict SSRF validation, outbound secret blocking, and fast-forward safety.",
        nodes=(
            StepNode("validate_url", _step_validate_url, component_ref=StepsMirrorSync(), description="Validate remote mirror URL against SSRF rules"),
            StepNode("ref_delta", _step_ref_delta, depends_on=("validate_url",), component_ref=StepsGitDiff(), description="Compute push/pull/conflict ref delta plan"),
            StepNode("secret_gate", _step_secret_gate, depends_on=("ref_delta",), component_ref=StepsSecretScan(), description="Block outbound mirror push on leaked secrets"),
            StepNode("mirror_policy_gate", _step_policy_gate, depends_on=("secret_gate",), component_ref=EvaluatorsPolicyGate(), description="Evaluate security gate and retry schedule"),
            StepNode("registry_mirror_push", _step_execute_sync, depends_on=("mirror_policy_gate",), component_ref=StepsRegistryPush(), description="Execute or simulate approved mirror ref actions"),
            StepNode("audit_append", _step_audit, depends_on=("registry_mirror_push",), component_ref=StepsAuditAppend(), description="Append signed mirror sync audit record"),
        ),
    )
    return StepFlowPipeline(spec, checkpoint_store=checkpoint_store)


def run_mirror_sync(
    *,
    mirror_url: str,
    local_refs: dict[str, str],
    remote_refs: dict[str, str],
    outbound_blobs: dict[str, str] | None = None,
    ancestry_pairs: set[tuple[str, str]] | None = None,
    policy: MirrorPolicy | None = None,
    dns_resolver: Callable[[str], list[str]] | None = None,
    repo_slug: str = "anvil-labs/core",
    simulate_only: bool = False,
) -> PipelineResult:
    """Execute mirror_sync_pipeline enforcing SSRF, secrets, and ref protection."""
    pipeline = build_mirror_sync_pipeline(policy=policy, dns_resolver=dns_resolver)
    return pipeline.run(
        {
            "repo_slug": repo_slug,
            "mirror_url": mirror_url,
            "local_refs": local_refs,
            "remote_refs": remote_refs,
            "outbound_blobs": outbound_blobs or {},
            "ancestry_pairs": ancestry_pairs or set(),
            "simulate_only": simulate_only,
        }
    )


def filter_refs_by_refspecs(
    refs: dict[str, str],
    include_patterns: tuple[str, ...] = ("refs/heads/*", "refs/tags/*"),
    exclude_patterns: tuple[str, ...] = ("refs/notes/*",),
) -> dict[str, str]:
    """Filter Git refs using include/exclude glob refspec patterns."""
    import fnmatch

    filtered: dict[str, str] = {}
    for ref_name, sha in sorted(refs.items()):
        if not any(fnmatch.fnmatch(ref_name, pat) for pat in include_patterns):
            continue
        if any(fnmatch.fnmatch(ref_name, pat) for pat in exclude_patterns):
            continue
        filtered[ref_name] = sha
    return filtered


def sign_mirror_webhook(payload_bytes: bytes, secret: str, *, timestamp: int) -> str:
    """Generate HMAC-SHA256 webhook signature header binding timestamp and body."""
    import hashlib
    import hmac

    signing_input = f"{timestamp}.".encode("ascii") + payload_bytes
    mac = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={mac}"


def verify_mirror_webhook(
    payload_bytes: bytes,
    secret: str,
    header_value: str,
    *,
    now_ts: int,
    max_skew_seconds: int = 300,
) -> dict[str, Any]:
    """Verify HMAC-SHA256 webhook signature with constant-time compare and replay window."""
    import hashlib
    import hmac

    parts: dict[str, str] = {}
    for chunk in header_value.split(","):
        if "=" in chunk:
            k, v = chunk.strip().split("=", 1)
            parts[k.strip()] = v.strip()
    if "t" not in parts or "v1" not in parts:
        return {"valid": False, "reason": "malformed_signature_header"}
    try:
        ts_val = int(parts["t"])
    except ValueError:
        return {"valid": False, "reason": "invalid_timestamp"}
    skew = abs(now_ts - ts_val)
    if skew > max_skew_seconds:
        return {"valid": False, "reason": f"replay_window_exceeded:{skew}s"}
    expected = hmac.new(secret.encode("utf-8"), f"{ts_val}.".encode("ascii") + payload_bytes, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, parts["v1"].lower()):
        return {"valid": False, "reason": "signature_mismatch"}
    return {"valid": True, "timestamp": ts_val, "skew_seconds": skew}


def suggest_conflict_resolutions(conflicts: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Produce deterministic operator resolution advice for each mirror ref conflict."""
    advice: list[dict[str, str]] = []
    for item in conflicts:
        ref = str(item.get("ref", ""))
        reason = str(item.get("reason", "unknown"))
        if reason == "non_fast_forward_blocked":
            action = "Rebase local branch onto remote or open a review trail instead of force-pushing."
            severity = "high" if item.get("protected") else "medium"
        elif reason == "diverged_bidirectional":
            action = "Fetch remote ref to staging namespace and reconcile merge base before pushing."
            severity = "high"
        elif reason in ("delete_blocked_or_protected", "remote_delete_blocked"):
            action = "Confirm deletion approval with maintainer; protected refs never auto-delete."
            severity = "medium"
        else:
            action = "Inspect ref ancestry and mirror policy rules manually."
            severity = "low"
        advice.append({"ref": ref, "reason": reason, "severity": severity, "recommended_action": action})
    return advice


def compute_mirror_lag_report(
    ref_plan: dict[str, Any],
    *,
    last_sync_seconds_ago: float = 0.0,
    warn_lag_refs: int = 3,
    critical_lag_seconds: float = 900.0,
) -> dict[str, Any]:
    """Classify mirror lag health from ref delta count and elapsed sync age."""
    lag_refs = int(ref_plan.get("lag_refs", 0))
    conflicts = len(ref_plan.get("conflicts", []))
    if conflicts > 0:
        health = "conflicted"
    elif last_sync_seconds_ago >= critical_lag_seconds:
        health = "stale"
    elif lag_refs >= warn_lag_refs:
        health = "drifted"
    elif lag_refs > 0:
        health = "catching_up"
    else:
        health = "in_sync"
    return {
        "health": health,
        "lag_refs": lag_refs,
        "conflict_count": conflicts,
        "last_sync_seconds_ago": round(last_sync_seconds_ago, 2),
        "alert_required": health in ("conflicted", "stale"),
        "advice": suggest_conflict_resolutions(list(ref_plan.get("conflicts", []))),
    }


def plan_mirror_fanout(
    targets: list[dict[str, Any]],
    *,
    local_refs: dict[str, str],
    outbound_blobs: dict[str, str] | None = None,
    ancestry_pairs: set[tuple[str, str]] | None = None,
    policy: MirrorPolicy | None = None,
    dns_resolver: Callable[[str], list[str]] | None = None,
) -> dict[str, Any]:
    """Plan isolated multi-target mirror fan-out blocking unsafe targets without halting healthy ones."""
    results: list[dict[str, Any]] = []
    allowed_count = 0
    blocked_count = 0
    for target in targets:
        name = str(target.get("name", target.get("url", "mirror")))
        url = str(target.get("url", ""))
        remote_refs = dict(target.get("remote_refs", {}) or {})
        res = run_mirror_sync(
            mirror_url=url,
            local_refs=local_refs,
            remote_refs=remote_refs,
            outbound_blobs=outbound_blobs,
            ancestry_pairs=ancestry_pairs,
            policy=policy,
            dns_resolver=dns_resolver,
            simulate_only=True,
        )
        gate = res.artifacts.get("mirror_gate", {})
        is_allowed = bool(gate.get("allowed", False))
        if is_allowed:
            allowed_count += 1
        else:
            blocked_count += 1
        results.append({
            "name": name,
            "url": url,
            "status": gate.get("status"),
            "allowed": is_allowed,
            "blockers": list(gate.get("blockers", [])),
            "push_count": gate.get("push_count", 0),
            "pull_count": gate.get("pull_count", 0),
            "conflict_count": gate.get("conflict_count", 0),
            "audit_digest": res.artifacts.get("mirror_audit", {}).get("audit_digest"),
        })
    return {
        "total_targets": len(results),
        "allowed_count": allowed_count,
        "blocked_count": blocked_count,
        "partial_success": allowed_count > 0 and blocked_count > 0,
        "targets": results,
    }
