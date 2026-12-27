"""Pre-receive and post-receive policy gate: secret/entropy scan, branch protection, stack depth, blob size, SHA-256 audit chain."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import math
import re
import threading
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Sequence

from anvilgit_base.git_core.pkt_line import PushCommand, format_report_status

MAX_STACK_DEPTH = 5
DEFAULT_MAX_BLOB_BYTES = 25 * 1024 * 1024
GENESIS_AUDIT_HASH = "0" * 64

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "critical"),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b"), "critical"),
    ("github_pat_fine", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{35,}\b"), "critical"),
    ("openai_api_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}\b"), "critical"),
    ("anthropic_api_key", re.compile(r"\bsk-ant-api03-[A-Za-z0-9_-]{30,}\b"), "critical"),
    ("slack_token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{20,}\b"), "high"),
    ("stripe_live_key", re.compile(r"\bsk_live_[0-9A-Za-z]{20,}\b"), "critical"),
    ("private_key_pem", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"), "critical"),
    ("jwt_compact_token", re.compile(r"\beyJ[A-Za-z0-9_-]{12,}\.eyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\b"), "high"),
    ("generic_assignment", re.compile(r"(?i)\b(?:api_key|secret_key|access_token|password)\s*[:=]\s*['\"]([A-Za-z0-9+/=_-]{24,})['\"]"), "high"),
)

_HIGH_ENTROPY_TOKEN_RE = re.compile(r"\b[A-Za-z0-9+/=_-]{32,128}\b")
_FALSE_POSITIVE_MARKERS = ("example", "placeholder", "replace-with", "changeme", "dummy", "fake_", "test_token")


@dataclass(frozen=True)
class SecretHit:
    rule_id: str
    severity: str
    file_path: str
    lineno: int
    preview: str
    entropy_bits: float
    fingerprint: str


@dataclass(frozen=True)
class BranchRule:
    pattern: str
    block_force_push: bool = True
    block_delete: bool = True
    require_trail_gate: bool = False
    require_signed_commits: bool = False
    allowed_roles: tuple[str, ...] = ("maintainer", "admin")


@dataclass(frozen=True)
class PolicyViolation:
    gate: str
    severity: str
    ref_name: str
    message: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PreReceiveDecision:
    allowed: bool
    violations: tuple[PolicyViolation, ...]
    secret_hits: tuple[SecretHit, ...]
    ref_results: dict[str, str | None]
    audit_hash: str


@dataclass(frozen=True)
class HookAuditEntry:
    sequence: int
    timestamp: float
    event_type: str
    org: str
    repo: str
    actor: str
    payload: dict[str, Any]
    prev_hash: str
    entry_hash: str


def shannon_entropy_bits(token: str) -> float:
    if not token:
        return 0.0
    counts = Counter(token)
    length = len(token)
    return round(-sum((cnt / length) * math.log2(cnt / length) for cnt in counts.values()), 4)


def mask_secret_preview(value: str) -> str:
    clean = value.strip()
    if len(clean) <= 8:
        return "*" * len(clean)
    return f"{clean[:4]}...{clean[-4:]}"


def _looks_placeholder(line: str, token: str) -> bool:
    low_line = line.lower()
    low_tok = token.lower()
    if any(marker in low_line for marker in _FALSE_POSITIVE_MARKERS):
        return True
    if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", low_tok):
        return True
    if re.fullmatch(r"[A-Za-z0-9_]+", token) and "_" in token and token.isupper():
        return True
    return False


def scan_content_secrets(
    content: str,
    *,
    file_path: str = "unknown",
    entropy_threshold: float = 4.65,
) -> list[SecretHit]:
    hits: list[SecretHit] = []
    seen_fingerprints: set[str] = set()
    for lineno, line in enumerate(content.splitlines(), start=1):
        if len(line) > 4096:
            continue
        matched_rule = False
        for rule_id, pattern, severity in _SECRET_PATTERNS:
            for match in pattern.finditer(line):
                token = match.group(1) if match.lastindex else match.group(0)
                if rule_id == "generic_assignment" and _looks_placeholder(line, token):
                    continue
                if rule_id == "jwt_compact_token" and "example" in line.lower():
                    continue
                fp = hashlib.sha256(f"{file_path}:{lineno}:{rule_id}:{token}".encode("utf-8")).hexdigest()[:16]
                if fp in seen_fingerprints:
                    continue
                seen_fingerprints.add(fp)
                hits.append(
                    SecretHit(
                        rule_id=rule_id,
                        severity=severity,
                        file_path=file_path,
                        lineno=lineno,
                        preview=mask_secret_preview(token),
                        entropy_bits=shannon_entropy_bits(token),
                        fingerprint=fp,
                    )
                )
                matched_rule = True
        if matched_rule:
            continue
        for match in _HIGH_ENTROPY_TOKEN_RE.finditer(line):
            tok = match.group(0)
            if _looks_placeholder(line, tok):
                continue
            has_mixed = any(c.isdigit() for c in tok) and any(c.isalpha() for c in tok)
            if not has_mixed:
                continue
            ent = shannon_entropy_bits(tok)
            if ent >= entropy_threshold:
                fp = hashlib.sha256(f"{file_path}:{lineno}:entropy:{tok}".encode("utf-8")).hexdigest()[:16]
                if fp in seen_fingerprints:
                    continue
                seen_fingerprints.add(fp)
                hits.append(
                    SecretHit(
                        rule_id="high_entropy_token",
                        severity="medium",
                        file_path=file_path,
                        lineno=lineno,
                        preview=mask_secret_preview(tok),
                        entropy_bits=ent,
                        fingerprint=fp,
                    )
                )
    return hits


def match_branch_rule(ref_name: str, rules: Sequence[BranchRule]) -> BranchRule | None:
    short = ref_name[len("refs/heads/") :] if ref_name.startswith("refs/heads/") else ref_name
    for rule in rules:
        if fnmatch.fnmatch(short, rule.pattern) or fnmatch.fnmatch(ref_name, rule.pattern):
            return rule
    return None


def evaluate_branch_protection(
    command: PushCommand,
    rules: Sequence[BranchRule],
    *,
    is_fast_forward: bool = True,
    actor_role: str = "developer",
    trail_gate_passed: bool = True,
    commits_signed: bool = True,
) -> list[PolicyViolation]:
    rule = match_branch_rule(command.ref_name, rules)
    if rule is None:
        return []
    violations: list[PolicyViolation] = []
    if command.is_delete and rule.block_delete:
        violations.append(
            PolicyViolation(
                gate="branch_protection",
                severity="critical",
                ref_name=command.ref_name,
                message=f"Deleting protected ref '{command.ref_name}' is blocked by rule '{rule.pattern}'",
            )
        )
    if command.is_update and not is_fast_forward and rule.block_force_push:
        violations.append(
            PolicyViolation(
                gate="branch_protection",
                severity="critical",
                ref_name=command.ref_name,
                message=f"Non-fast-forward force-push to '{command.ref_name}' is blocked by rule '{rule.pattern}'",
            )
        )
    if rule.require_trail_gate and not trail_gate_passed:
        violations.append(
            PolicyViolation(
                gate="trail_gate",
                severity="high",
                ref_name=command.ref_name,
                message=f"Protected ref '{command.ref_name}' requires passing Agent Trail Gate before merge",
            )
        )
    if rule.require_signed_commits and not commits_signed:
        violations.append(
            PolicyViolation(
                gate="signed_commits",
                severity="high",
                ref_name=command.ref_name,
                message=f"Protected ref '{command.ref_name}' requires signed commits",
            )
        )
    if actor_role not in rule.allowed_roles and (command.is_delete or (command.is_update and not is_fast_forward)):
        violations.append(
            PolicyViolation(
                gate="role_guard",
                severity="high",
                ref_name=command.ref_name,
                message=f"Role '{actor_role}' is not authorized to rewrite protected ref '{command.ref_name}'",
            )
        )
    return violations


def check_stack_depth(depth: int, *, max_depth: int = MAX_STACK_DEPTH) -> PolicyViolation | None:
    if depth < 0:
        return PolicyViolation(
            gate="stack_depth",
            severity="high",
            ref_name="refs/stacks",
            message=f"Invalid negative stack depth: {depth}",
        )
    if depth > max_depth:
        return PolicyViolation(
            gate="stack_depth",
            severity="high",
            ref_name="refs/stacks",
            message=f"Stack depth {depth} exceeds MAX_STACK_DEPTH={max_depth}; split stack before pushing",
            metadata={"depth": depth, "max_depth": max_depth},
        )
    return None


def check_blob_sizes(blob_sizes: dict[str, int], *, max_bytes: int = DEFAULT_MAX_BLOB_BYTES, ref_name: str = "refs/heads/main") -> list[PolicyViolation]:
    violations: list[PolicyViolation] = []
    for path, size in sorted(blob_sizes.items()):
        if size > max_bytes:
            violations.append(
                PolicyViolation(
                    gate="blob_size",
                    severity="high",
                    ref_name=ref_name,
                    message=f"Blob '{path}' ({size} bytes) exceeds limit ({max_bytes} bytes)",
                    metadata={"path": path, "size_bytes": size, "limit_bytes": max_bytes},
                )
            )
    return violations


def compute_entry_hash(prev_hash: str, sequence: int, timestamp: float, event_type: str, org: str, repo: str, actor: str, payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        {
            "prev_hash": prev_hash,
            "sequence": sequence,
            "timestamp": round(timestamp, 6),
            "event_type": event_type,
            "org": org,
            "repo": repo,
            "actor": actor,
            "payload": payload,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class AuditChainRecorder:
    """Append-only SHA-256 hash-chained audit ledger for Git hook events."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: list[HookAuditEntry] = []

    def append(self, event_type: str, org: str, repo: str, actor: str, payload: dict[str, Any]) -> HookAuditEntry:
        with self._lock:
            prev_hash = self._entries[-1].entry_hash if self._entries else GENESIS_AUDIT_HASH
            seq = len(self._entries) + 1
            ts = time.time()
            entry_hash = compute_entry_hash(prev_hash, seq, ts, event_type, org, repo, actor, payload)
            entry = HookAuditEntry(
                sequence=seq,
                timestamp=ts,
                event_type=event_type,
                org=org,
                repo=repo,
                actor=actor,
                payload=dict(payload),
                prev_hash=prev_hash,
                entry_hash=entry_hash,
            )
            self._entries.append(entry)
            return entry

    def entries(self) -> list[dict[str, Any]]:
        with self._lock:
            return [asdict(item) for item in self._entries]

    def head_hash(self) -> str:
        with self._lock:
            return self._entries[-1].entry_hash if self._entries else GENESIS_AUDIT_HASH

    def verify_chain(self) -> tuple[bool, int, str | None]:
        with self._lock:
            expected_prev = GENESIS_AUDIT_HASH
            for idx, entry in enumerate(self._entries, start=1):
                if entry.sequence != idx or entry.prev_hash != expected_prev:
                    return False, idx - 1, f"Chain linkage broken at sequence {idx}"
                recomputed = compute_entry_hash(
                    entry.prev_hash,
                    entry.sequence,
                    entry.timestamp,
                    entry.event_type,
                    entry.org,
                    entry.repo,
                    entry.actor,
                    entry.payload,
                )
                if recomputed != entry.entry_hash:
                    return False, idx - 1, f"Digest mismatch at sequence {idx}"
                expected_prev = entry.entry_hash
            return True, len(self._entries), None


class HookGuard:
    """Unified pre-receive and post-receive policy gate for AnvilGit."""

    def __init__(
        self,
        *,
        rules: Sequence[BranchRule] | None = None,
        max_stack_depth: int = MAX_STACK_DEPTH,
        max_blob_bytes: int = DEFAULT_MAX_BLOB_BYTES,
        entropy_threshold: float = 4.65,
        audit_recorder: AuditChainRecorder | None = None,
    ) -> None:
        self.rules = tuple(rules) if rules is not None else (
            BranchRule(pattern="main", block_force_push=True, block_delete=True, require_trail_gate=False),
            BranchRule(pattern="release/*", block_force_push=True, block_delete=True, require_trail_gate=False),
        )
        self.max_stack_depth = max_stack_depth
        self.max_blob_bytes = max_blob_bytes
        self.entropy_threshold = entropy_threshold
        self.audit = audit_recorder or AuditChainRecorder()

    def evaluate_pre_receive(
        self,
        org: str,
        repo: str,
        commands: Sequence[PushCommand],
        *,
        actor: str = "agent",
        actor_role: str = "developer",
        blobs_by_path: dict[str, str] | None = None,
        blob_sizes: dict[str, int] | None = None,
        stack_depth: int = 0,
        non_fast_forward_refs: set[str] | None = None,
        trail_gate_passed: bool = True,
        commits_signed: bool = True,
    ) -> PreReceiveDecision:
        violations: list[PolicyViolation] = []
        secret_hits: list[SecretHit] = []
        ref_results: dict[str, str | None] = {cmd.ref_name: None for cmd in commands}
        non_ff = non_fast_forward_refs or set()

        depth_violation = check_stack_depth(stack_depth, max_depth=self.max_stack_depth)
        if depth_violation is not None:
            violations.append(depth_violation)

        for path, text in sorted((blobs_by_path or {}).items()):
            hits = scan_content_secrets(text, file_path=path, entropy_threshold=self.entropy_threshold)
            secret_hits.extend(hits)
            for hit in hits:
                if hit.severity in ("critical", "high"):
                    violations.append(
                        PolicyViolation(
                            gate="secret_scan",
                            severity=hit.severity,
                            ref_name=commands[0].ref_name if commands else "refs/heads/main",
                            message=f"Secret ({hit.rule_id}) detected in {hit.file_path}:{hit.lineno}",
                            metadata={"fingerprint": hit.fingerprint, "preview": hit.preview},
                        )
                    )

        size_violations = check_blob_sizes(
            blob_sizes or {},
            max_bytes=self.max_blob_bytes,
            ref_name=commands[0].ref_name if commands else "refs/heads/main",
        )
        violations.extend(size_violations)

        for cmd in commands:
            cmd_violations = evaluate_branch_protection(
                cmd,
                self.rules,
                is_fast_forward=(cmd.ref_name not in non_ff),
                actor_role=actor_role,
                trail_gate_passed=trail_gate_passed,
                commits_signed=commits_signed,
            )
            violations.extend(cmd_violations)
            if cmd_violations:
                ref_results[cmd.ref_name] = cmd_violations[0].message

        if violations:
            first_msg = violations[0].message
            for ref_key, current_msg in list(ref_results.items()):
                if current_msg is None:
                    ref_results[ref_key] = first_msg

        allowed = len(violations) == 0
        entry = self.audit.append(
            "pre_receive_allow" if allowed else "pre_receive_block",
            org,
            repo,
            actor,
            {
                "refs": [cmd.ref_name for cmd in commands],
                "violation_count": len(violations),
                "secret_count": len(secret_hits),
                "gates_triggered": sorted({v.gate for v in violations}),
            },
        )
        return PreReceiveDecision(
            allowed=allowed,
            violations=tuple(violations),
            secret_hits=tuple(secret_hits),
            ref_results=ref_results,
            audit_hash=entry.entry_hash,
        )

    def record_post_receive(
        self,
        org: str,
        repo: str,
        commands: Sequence[PushCommand],
        *,
        actor: str = "agent",
    ) -> HookAuditEntry:
        return self.audit.append(
            "post_receive",
            org,
            repo,
            actor,
            {
                "updates": [
                    {"ref": cmd.ref_name, "old": cmd.old_oid[:12], "new": cmd.new_oid[:12]}
                    for cmd in commands
                ]
            },
        )

    def format_rejection_report(self, decision: PreReceiveDecision) -> bytes:
        status_msg = "ok" if decision.allowed else "blocked by anvilgit hook_guard"
        return format_report_status(unpack_status=status_msg, ref_results=decision.ref_results)


PROTECTED_SYSTEM_PATHS = (
    ".git/",
    ".github/workflows/",
    "CODEOWNERS",
    "infra/prod/",
)


def scan_diff_additions_for_secrets(diff_text: str, *, entropy_threshold: float = 4.65) -> list[SecretHit]:
    """Scan only added (+) lines in a unified diff for secrets while preserving new-file line numbers."""
    from anvilgit_base.git_core.diff_blame import parse_unified_diff

    hits: list[SecretHit] = []
    for fdiff in parse_unified_diff(diff_text):
        for hunk in fdiff.hunks:
            for dl in hunk.lines:
                if dl.kind != "add":
                    continue
                line_hits = scan_content_secrets(dl.content, file_path=fdiff.path, entropy_threshold=entropy_threshold)
                for item in line_hits:
                    hits.append(
                        SecretHit(
                            rule_id=item.rule_id,
                            severity=item.severity,
                            file_path=fdiff.path,
                            lineno=dl.new_lineno or hunk.new_start,
                            preview=item.preview,
                            entropy_bits=item.entropy_bits,
                            fingerprint=item.fingerprint,
                        )
                    )
    return hits


def check_protected_paths(
    changed_paths: Sequence[str],
    *,
    actor_role: str = "developer",
    protected_prefixes: Sequence[str] = PROTECTED_SYSTEM_PATHS,
    exempt_roles: tuple[str, ...] = ("maintainer", "admin", "owner"),
) -> list[PolicyViolation]:
    """Reject unauthorized edits to sensitive repository control files."""
    if actor_role in exempt_roles:
        return []
    violations: list[PolicyViolation] = []
    for raw_path in changed_paths:
        norm = raw_path.replace("\\", "/").lstrip("/")
        for prefix in protected_prefixes:
            if norm == prefix.rstrip("/") or norm.startswith(prefix):
                violations.append(
                    PolicyViolation(
                        gate="protected_path",
                        severity="high",
                        ref_name="refs/heads/main",
                        message=f"Role '{actor_role}' cannot modify protected path '{norm}'",
                        metadata={"path": norm, "rule_prefix": prefix},
                    )
                )
                break
    return violations


def build_post_receive_dispatch_plan(
    org: str,
    repo: str,
    commands: Sequence[PushCommand],
    *,
    default_branch: str = "main",
) -> dict[str, Any]:
    """Classify post-receive ref events into CI, mirror sync, and webhook dispatch queues."""
    ci_refs: list[str] = []
    mirror_refs: list[str] = []
    deleted_refs: list[str] = []
    tags_pushed: list[str] = []
    for cmd in commands:
        if cmd.is_delete:
            deleted_refs.append(cmd.ref_name)
            mirror_refs.append(cmd.ref_name)
            continue
        mirror_refs.append(cmd.ref_name)
        if cmd.ref_name.startswith("refs/tags/"):
            tags_pushed.append(cmd.ref_name)
            ci_refs.append(cmd.ref_name)
        elif cmd.ref_name == f"refs/heads/{default_branch}" or cmd.ref_name.startswith("refs/heads/stack/"):
            ci_refs.append(cmd.ref_name)
    return {
        "org": org,
        "repo": repo,
        "trigger_ci": bool(ci_refs),
        "ci_refs": sorted(ci_refs),
        "trigger_mirror_sync": bool(mirror_refs),
        "mirror_refs": sorted(mirror_refs),
        "deleted_refs": sorted(deleted_refs),
        "tags_pushed": sorted(tags_pushed),
        "webhook_events": (
            (["push"] if any(not c.is_delete for c in commands) else [])
            + (["delete"] if deleted_refs else [])
            + (["tag"] if tags_pushed else [])
        ),
    }


def verify_serialized_audit_chain(entries: Sequence[dict[str, Any]]) -> tuple[bool, int, str | None]:
    """Verify integrity of an exported list of hook audit log dictionaries."""
    expected_prev = GENESIS_AUDIT_HASH
    for idx, item in enumerate(entries, start=1):
        seq = int(item.get("sequence", -1))
        prev_hash = str(item.get("prev_hash", ""))
        if seq != idx or prev_hash != expected_prev:
            return False, idx - 1, f"Broken linkage at entry {idx}"
        recomputed = compute_entry_hash(
            prev_hash,
            seq,
            float(item.get("timestamp", 0.0)),
            str(item.get("event_type", "")),
            str(item.get("org", "")),
            str(item.get("repo", "")),
            str(item.get("actor", "")),
            dict(item.get("payload") or {}),
        )
        if recomputed != str(item.get("entry_hash", "")):
            return False, idx - 1, f"Tampered payload hash at entry {idx}"
        expected_prev = recomputed
    return True, len(entries), None
