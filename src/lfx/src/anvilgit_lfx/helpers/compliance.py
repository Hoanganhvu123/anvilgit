"""Governance, SPDX license compatibility, secret scanning, CODEOWNERS, SOC2/SLSA, and waiver compliance helpers."""

from __future__ import annotations

import datetime as dt
import fnmatch
import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from anvilgit_lfx.helpers.checksums import sha256_hex

_LICENSE_CATEGORIES: dict[str, str] = {
    "MIT": "permissive",
    "Apache-2.0": "permissive",
    "BSD-2-Clause": "permissive",
    "BSD-3-Clause": "permissive",
    "ISC": "permissive",
    "Unlicense": "permissive",
    "CC0-1.0": "permissive",
    "MPL-2.0": "weak_copyleft",
    "LGPL-2.1-only": "weak_copyleft",
    "LGPL-2.1-or-later": "weak_copyleft",
    "LGPL-3.0-only": "weak_copyleft",
    "LGPL-3.0-or-later": "weak_copyleft",
    "GPL-2.0-only": "strong_copyleft",
    "GPL-2.0-or-later": "strong_copyleft",
    "GPL-3.0-only": "strong_copyleft",
    "GPL-3.0-or-later": "strong_copyleft",
    "AGPL-3.0-only": "network_copyleft",
    "AGPL-3.0-or-later": "network_copyleft",
    "Proprietary": "proprietary",
}
_LICENSE_ALIASES: dict[str, str] = {
    "GPL-2.0+": "GPL-2.0-or-later",
    "GPL-3.0+": "GPL-3.0-or-later",
    "LGPL-2.1+": "LGPL-2.1-or-later",
    "LGPL-3.0+": "LGPL-3.0-or-later",
    "AGPL-3.0+": "AGPL-3.0-or-later",
    "APACHE2": "Apache-2.0",
    "APACHE-2": "Apache-2.0",
}
_INCOMPATIBLE_WITH_APACHE2 = frozenset({"GPL-2.0-only", "AGPL-3.0-only", "AGPL-3.0-or-later", "Proprietary"})
_SPDX_TOKEN_RE = re.compile(r"\(|\)|AND|OR|WITH|LicenseRef-[A-Za-z0-9.\-]+|DocumentRef-[A-Za-z0-9.\-]+:LicenseRef-[A-Za-z0-9.\-]+|[A-Za-z0-9.\-+]+")


@dataclass(frozen=True, slots=True)
class SpdxNode:
    """AST node representing a parsed SPDX license expression."""

    kind: str
    value: str = ""
    left: SpdxNode | None = None
    right: SpdxNode | None = None
    exception: str = ""

    def leaf_licenses(self) -> set[str]:
        """Collect all normalized license identifiers referenced in the tree."""
        if self.kind == "license":
            return {self.value}
        found: set[str] = set()
        if self.left is not None:
            found.update(self.left.leaf_licenses())
        if self.right is not None:
            found.update(self.right.leaf_licenses())
        return found


class _SpdxParser:
    """Recursive-descent parser for SPDX 2.3 license expressions."""

    def __init__(self, tokens: list[str]) -> None:
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> str | None:
        """Return current token without consuming it."""
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def consume(self) -> str:
        """Consume and return current token."""
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse(self) -> SpdxNode:
        """Parse full token stream enforcing trailing token exhaustion."""
        if not self.tokens:
            raise ValueError("Empty SPDX license expression")
        node = self._parse_or()
        if self.pos != len(self.tokens):
            raise ValueError(f"Unexpected trailing SPDX token: {self.tokens[self.pos]!r}")
        return node

    def _parse_or(self) -> SpdxNode:
        left = self._parse_and()
        while self.peek() == "OR":
            self.consume()
            right = self._parse_and()
            left = SpdxNode(kind="or", left=left, right=right)
        return left

    def _parse_and(self) -> SpdxNode:
        left = self._parse_primary()
        while self.peek() == "AND":
            self.consume()
            right = self._parse_primary()
            left = SpdxNode(kind="and", left=left, right=right)
        return left

    def _parse_primary(self) -> SpdxNode:
        tok = self.peek()
        if tok is None:
            raise ValueError("Unexpected end of SPDX expression")
        if tok == "(":
            self.consume()
            inner = self._parse_or()
            if self.peek() != ")":
                raise ValueError("Unclosed '(' in SPDX expression")
            self.consume()
            return inner
        if tok in (")", "AND", "OR", "WITH"):
            raise ValueError(f"Unexpected SPDX operator {tok!r}")
        lic = _normalize_spdx_id(self.consume())
        exc = ""
        if self.peek() == "WITH":
            self.consume()
            if self.peek() is None or self.peek() in ("(", ")", "AND", "OR", "WITH"):
                raise ValueError("Expected exception identifier after WITH")
            exc = self.consume()
        return SpdxNode(kind="license", value=lic, exception=exc)


def _normalize_spdx_id(raw: str) -> str:
    """Normalize common license aliases to canonical SPDX casing."""
    if raw.upper() in _LICENSE_ALIASES:
        return _LICENSE_ALIASES[raw.upper()]
    for canonical in _LICENSE_CATEGORIES:
        if canonical.lower() == raw.lower():
            return canonical
    return raw


def parse_spdx_expression(expression: str) -> SpdxNode:
    """Parse an SPDX license expression string into an AST."""
    cleaned = expression.strip()
    tokens = _SPDX_TOKEN_RE.findall(cleaned)
    rejoined = "".join(tokens)
    compact = re.sub(r"\s+", "", cleaned)
    if rejoined != compact:
        raise ValueError(f"Invalid characters in SPDX expression: {expression!r}")
    return _SpdxParser(tokens).parse()


def _node_satisfies(node: SpdxNode, predicate: Any) -> bool:
    if node.kind == "license":
        return bool(predicate(node.value))
    if node.kind == "and":
        return _node_satisfies(node.left, predicate) and _node_satisfies(node.right, predicate)  # type: ignore[arg-type]
    if node.kind == "or":
        return _node_satisfies(node.left, predicate) or _node_satisfies(node.right, predicate)  # type: ignore[arg-type]
    return False


def evaluate_license_policy(
    project_license: str,
    dependency_expressions: dict[str, str],
    *,
    allow_weak_copyleft: bool = True,
    blocked_licenses: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Evaluate SPDX dependency expressions against project license for copyleft taint and blockers."""
    proj = _normalize_spdx_id(project_license.strip())
    proj_cat = _LICENSE_CATEGORIES.get(proj, "unknown")
    violations: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    summary_counts: Counter[str] = Counter()

    def _is_compatible(dep_id: str) -> bool:
        if dep_id in blocked_licenses:
            return False
        cat = _LICENSE_CATEGORIES.get(dep_id, "unknown")
        if proj == "Apache-2.0" and dep_id in _INCOMPATIBLE_WITH_APACHE2:
            return False
        if proj_cat == "permissive" and cat in ("strong_copyleft", "network_copyleft", "proprietary"):
            return False
        if cat == "weak_copyleft" and not allow_weak_copyleft:
            return False
        return True

    for pkg, expr in sorted(dependency_expressions.items()):
        try:
            ast_node = parse_spdx_expression(expr)
        except ValueError as exc:
            violations.append({"package": pkg, "expression": expr, "reason": f"parse_error: {exc}", "severity": "high"})
            continue
        leaves = ast_node.leaf_licenses()
        for lic in leaves:
            summary_counts[_LICENSE_CATEGORIES.get(lic, "unknown")] += 1
        if not _node_satisfies(ast_node, _is_compatible):
            taints = sorted(lic for lic in leaves if not _is_compatible(lic))
            severity = "critical" if any(_LICENSE_CATEGORIES.get(t) == "network_copyleft" for t in taints) else "high"
            violations.append({"package": pkg, "expression": expr, "reason": f"incompatible_or_taint:{','.join(taints)}", "severity": severity})
        elif any(_LICENSE_CATEGORIES.get(lic) == "unknown" for lic in leaves):
            warnings.append({"package": pkg, "expression": expr, "reason": "unknown_license_requires_legal_review"})
        elif any(_LICENSE_CATEGORIES.get(lic) == "weak_copyleft" for lic in leaves):
            warnings.append({"package": pkg, "expression": expr, "reason": "weak_copyleft_notice_required"})

    return {
        "project_license": proj,
        "compatible": len(violations) == 0,
        "checked_packages": len(dependency_expressions),
        "category_counts": dict(sorted(summary_counts.items())),
        "violations": violations,
        "warnings": warnings,
    }


@dataclass(frozen=True, slots=True)
class SecretRule:
    """Regex + entropy definition for secret-leak detection."""

    rule_id: str
    severity: str
    pattern: re.Pattern[str]
    min_entropy: float = 0.0
    remediation: str = "Rotate credential immediately and move it to vault/secret manager."


_SECRET_RULES: tuple[SecretRule, ...] = (
    SecretRule("aws_access_key", "critical", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), 3.2),
    SecretRule("aws_secret_assign", "critical", re.compile(r"(?i)aws_secret_access_key\s*[:=]\s*['\"]?([A-Za-z0-9/+=]{40})['\"]?"), 4.2),
    SecretRule("gcp_api_key", "high", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"), 3.5),
    SecretRule("github_token", "critical", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,64}\b"), 3.5),
    SecretRule("github_pat", "critical", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,82}\b"), 3.5),
    SecretRule("anvilgit_live_key", "critical", re.compile(r"\bag_live_[A-Za-z0-9_\-]{16,64}\b"), 3.2),
    SecretRule("anvilgit_test_key", "medium", re.compile(r"\bag_test_[A-Za-z0-9_\-]{16,64}\b"), 3.0),
    SecretRule("slack_token", "high", re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{10,64}\b"), 3.2),
    SecretRule("jwt_token", "high", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"), 3.6),
    SecretRule("private_key_pem", "critical", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"), 0.0),
)


def shannon_entropy(text: str) -> float:
    """Calculate Shannon entropy in bits per character."""
    if not text:
        return 0.0
    counts = Counter(text)
    length = len(text)
    return -sum((freq / length) * math.log2(freq / length) for freq in counts.values())


def mask_secret_value(secret: str) -> str:
    """Redact secret preserving at most 3 leading and 2 trailing characters."""
    if len(secret) <= 6:
        return "*" * len(secret)
    return f"{secret[:3]}...{secret[-2:]}(len={len(secret)})"


@dataclass(frozen=True, slots=True)
class SecretFinding:
    """Redacted secret-leak finding with entropy and remediation guidance."""

    rule_id: str
    severity: str
    file_path: str
    line_no: int
    masked_match: str
    entropy_bits: float
    remediation: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize finding cleanly without exposing raw secret material."""
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "file_path": self.file_path,
            "line_no": self.line_no,
            "masked_match": self.masked_match,
            "entropy_bits": round(self.entropy_bits, 3),
            "remediation": self.remediation,
        }


def scan_text_for_secrets(
    content: str,
    *,
    file_path: str = "<memory>",
    allowlist_paths: tuple[str, ...] = (),
    allowlist_regexes: tuple[str, ...] = (),
    extra_rules: tuple[SecretRule, ...] = (),
) -> list[SecretFinding]:
    """Scan text content for secret patterns using Shannon entropy and allowlist filtering."""
    if any(fnmatch.fnmatch(file_path, pat) for pat in allowlist_paths):
        return []
    compiled_allow = [re.compile(pat) for pat in allowlist_regexes]
    rules = (*_SECRET_RULES, *extra_rules)
    findings: list[SecretFinding] = []
    for line_no, line in enumerate(content.splitlines(), start=1):
        if "pragma: allowlist secret" in line or "noqa: secret" in line:
            continue
        if any(allow.search(line) for allow in compiled_allow):
            continue
        for rule in rules:
            for match in rule.pattern.finditer(line):
                token = match.group(1) if match.lastindex else match.group(0)
                ent = shannon_entropy(token)
                if ent < rule.min_entropy:
                    continue
                findings.append(
                    SecretFinding(
                        rule_id=rule.rule_id,
                        severity=rule.severity,
                        file_path=file_path,
                        line_no=line_no,
                        masked_match=mask_secret_value(token),
                        entropy_bits=ent,
                        remediation=rule.remediation,
                    )
                )
    return findings


@dataclass(frozen=True, slots=True)
class CodeownersRule:
    """Single parsed CODEOWNERS mapping rule."""

    pattern: str
    owners: tuple[str, ...]
    line_no: int


def parse_codeowners(text: str) -> list[CodeownersRule]:
    """Parse CODEOWNERS content ignoring comments and blank lines."""
    rules: list[CodeownersRule] = []
    for idx, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        if len(parts) < 2:
            continue
        rules.append(CodeownersRule(pattern=parts[0], owners=tuple(parts[1:]), line_no=idx))
    return rules


def _codeowners_match(pattern: str, path: str) -> bool:
    norm_path = path.lstrip("/")
    if pattern == "*":
        return True
    if pattern.endswith("/"):
        prefix = pattern.lstrip("/")
        return norm_path.startswith(prefix) or f"/{prefix}" in f"/{norm_path}"
    anchored = pattern.startswith("/")
    clean_pat = pattern.lstrip("/")
    if anchored:
        return fnmatch.fnmatch(norm_path, clean_pat)
    if "/" not in clean_pat:
        return fnmatch.fnmatch(norm_path.rsplit("/", 1)[-1], clean_pat) or fnmatch.fnmatch(norm_path, f"*/{clean_pat}")
    return fnmatch.fnmatch(norm_path, clean_pat) or fnmatch.fnmatch(norm_path, f"*/{clean_pat}")


def resolve_codeowners(rules: list[CodeownersRule], paths: list[str]) -> dict[str, tuple[str, ...]]:
    """Resolve effective owners per path using last-matching-rule-wins semantics."""
    resolved: dict[str, tuple[str, ...]] = {}
    for path in paths:
        owners: tuple[str, ...] = ()
        for rule in rules:
            if _codeowners_match(rule.pattern, path):
                owners = rule.owners
        resolved[path] = owners
    return resolved


def audit_branch_and_codeowners(
    branch_policy: dict[str, Any],
    codeowners_text: str,
    sensitive_paths: list[str],
) -> dict[str, Any]:
    """Audit branch protection controls and CODEOWNERS coverage for sensitive paths."""
    required_flags = (
        ("block_force_push", "critical"),
        ("block_delete", "critical"),
        ("require_signed_commits", "high"),
        ("require_trail_gate", "high"),
        ("require_linear_history", "medium"),
        ("enforce_admins", "medium"),
    )
    gaps: list[dict[str, str]] = []
    for key, severity in required_flags:
        if not bool(branch_policy.get(key, False)):
            gaps.append({"control": key, "severity": severity, "issue": f"Missing branch protection flag: {key}"})
    min_reviews = int(branch_policy.get("required_approving_reviews", 0) or 0)
    if min_reviews < 1:
        gaps.append({"control": "required_approving_reviews", "severity": "high", "issue": "At least 1 approving review required"})
    if not list(branch_policy.get("required_status_checks") or []):
        gaps.append({"control": "required_status_checks", "severity": "high", "issue": "No required CI status checks configured"})
    rules = parse_codeowners(codeowners_text)
    ownership = resolve_codeowners(rules, sensitive_paths)
    uncovered = sorted(path for path, owners in ownership.items() if not owners)
    for path in uncovered:
        gaps.append({"control": "codeowners_coverage", "severity": "medium", "issue": f"Sensitive path has no CODEOWNERS: {path}"})
    score = max(0, 100 - sum(20 if g["severity"] == "critical" else 10 if g["severity"] == "high" else 5 for g in gaps))
    return {
        "compliant": not any(g["severity"] in ("critical", "high") for g in gaps),
        "score": score,
        "codeowners_rule_count": len(rules),
        "uncovered_sensitive_paths": uncovered,
        "gaps": gaps,
    }


def compute_soc2_slsa_scorecard(evidence: dict[str, bool]) -> dict[str, Any]:
    """Evaluate SOC2 CC6/CC7/CC8 controls and determine SLSA provenance level (0-4)."""
    soc2_weights: dict[str, tuple[str, int]] = {
        "rbac_enforced": ("CC6.1", 15),
        "mfa_required": ("CC6.2", 10),
        "encryption_at_rest": ("CC6.7", 10),
        "audit_log_hash_chained": ("CC7.2", 15),
        "secret_scanning_enabled": ("CC7.1", 10),
        "ci_gate_required": ("CC8.1", 15),
        "branch_protection_active": ("CC8.1", 15),
        "waiver_expiry_enforced": ("CC8.1", 10),
    }
    earned = 0
    missing: list[str] = []
    controls: dict[str, dict[str, Any]] = {}
    for key, (domain, weight) in soc2_weights.items():
        present = bool(evidence.get(key, False))
        controls[key] = {"domain": domain, "weight": weight, "satisfied": present}
        if present:
            earned += weight
        else:
            missing.append(key)
    slsa_level = 0
    if evidence.get("build_scripted", False) and evidence.get("provenance_generated", False):
        slsa_level = 1
        if evidence.get("hosted_build_service", False) and evidence.get("provenance_signed", False):
            slsa_level = 2
            if evidence.get("ephemeral_isolated_build", False) and evidence.get("non_falsifiable_provenance", False):
                slsa_level = 3
                if evidence.get("hermetic_reproducible", False) and evidence.get("two_party_reviewed", False):
                    slsa_level = 4
    return {
        "soc2_score": earned,
        "soc2_ready": earned >= 85 and not {"rbac_enforced", "audit_log_hash_chained"} & set(missing),
        "missing_controls": missing,
        "controls": controls,
        "slsa_level": slsa_level,
    }


@dataclass(frozen=True, slots=True)
class WaiverRecord:
    """Time-bound policy waiver submitted for a specific finding or path scope."""

    waiver_id: str
    rule_id: str
    scope_pattern: str
    requester: str
    approvers: tuple[str, ...]
    expires_at: str
    justification: str
    override_tamper: bool = False


def _parse_iso_utc(raw: str) -> dt.datetime:
    cleaned = raw.strip()
    if cleaned.endswith("Z"):
        cleaned = f"{cleaned[:-1]}+00:00"
    parsed = dt.datetime.fromisoformat(cleaned)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=dt.timezone.utc)


def validate_waiver(
    waiver: WaiverRecord,
    *,
    target_rule_id: str,
    target_path: str = "*",
    min_approvers: int = 2,
    max_ttl_hours: float = 168.0,
    now: dt.datetime | None = None,
    allow_tamper_override: bool = False,
) -> dict[str, Any]:
    """Validate waiver TTL, approver quorum, self-approval ban, scope match, and tamper guard."""
    ref_now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    errors: list[str] = []
    if len(waiver.justification.strip()) < 12:
        errors.append("justification_too_short")
    if waiver.rule_id not in (target_rule_id, "*"):
        errors.append("rule_id_mismatch")
    if not fnmatch.fnmatch(target_path, waiver.scope_pattern):
        errors.append("scope_pattern_mismatch")
    unique_approvers = {a.strip().lower() for a in waiver.approvers if a.strip()}
    requester_norm = waiver.requester.strip().lower()
    if requester_norm in unique_approvers:
        errors.append("self_approval_forbidden")
    effective_approvers = sorted(unique_approvers - {requester_norm})
    if len(effective_approvers) < min_approvers:
        errors.append(f"quorum_not_met:{len(effective_approvers)}<{min_approvers}")
    if waiver.override_tamper and not allow_tamper_override:
        errors.append("tamper_override_disallowed")
    remaining_hours = 0.0
    try:
        expiry = _parse_iso_utc(waiver.expires_at).astimezone(dt.timezone.utc)
        remaining_hours = (expiry - ref_now).total_seconds() / 3600.0
        if remaining_hours <= 0:
            errors.append("waiver_expired")
        elif remaining_hours > max_ttl_hours:
            errors.append(f"ttl_exceeds_max:{remaining_hours:.1f}h>{max_ttl_hours:.1f}h")
    except ValueError:
        errors.append("invalid_expires_at")
    return {
        "waiver_id": waiver.waiver_id,
        "valid": len(errors) == 0,
        "effective_approvers": effective_approvers,
        "remaining_hours": round(max(remaining_hours, 0.0), 2),
        "errors": errors,
    }


def build_compliance_bundle(
    repo_slug: str,
    *,
    license_report: dict[str, Any],
    secret_findings: list[SecretFinding],
    branch_audit: dict[str, Any],
    scorecard: dict[str, Any],
    waiver_results: list[dict[str, Any]] = (),  # type: ignore[assignment]
) -> dict[str, Any]:
    """Assemble signed SHA-256 compliance bundle with prioritized remediation plan."""
    remediation: list[dict[str, str]] = []
    if not license_report.get("compatible", True):
        for item in license_report.get("violations", []):
            remediation.append({"priority": "P0" if item["severity"] == "critical" else "P1", "area": "license", "action": f"Replace/relicense {item['package']} ({item['reason']})"})
    for sf in secret_findings:
        remediation.append({"priority": "P0" if sf.severity == "critical" else "P1", "area": "secret", "action": f"{sf.file_path}:{sf.line_no} {sf.rule_id} -> {sf.remediation}"})
    for gap in branch_audit.get("gaps", []):
        remediation.append({"priority": "P1" if gap["severity"] in ("critical", "high") else "P2", "area": "branch_policy", "action": gap["issue"]})
    for ctrl in scorecard.get("missing_controls", []):
        remediation.append({"priority": "P2", "area": "soc2", "action": f"Implement missing control: {ctrl}"})
    remediation.sort(key=lambda r: (r["priority"], r["area"], r["action"]))
    waivers_list = list(waiver_results)
    passed = (
        bool(license_report.get("compatible", True))
        and not any(f.severity in ("critical", "high") for f in secret_findings)
        and bool(branch_audit.get("compliant", False))
        and bool(scorecard.get("soc2_ready", False))
    )
    body = {
        "repo_slug": repo_slug,
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "passed": passed,
        "license": license_report,
        "secret_count": len(secret_findings),
        "secrets": [f.to_dict() for f in secret_findings],
        "branch_audit": branch_audit,
        "scorecard": scorecard,
        "waivers": waivers_list,
        "remediation": remediation,
    }
    digest_material = f"{repo_slug}|{passed}|{len(secret_findings)}|{scorecard.get('soc2_score', 0)}|{len(remediation)}".encode("utf-8")
    body["bundle_sha256"] = sha256_hex(digest_material)
    return body
