"""Full git-check-ref-format rules, refspecs, branch protection precedence, symbolic cycles, SemVer, and CAS leases."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from typing import Mapping, Sequence

ZERO_OID_SHA1 = "0" * 40
ZERO_OID_SHA256 = "0" * 64
PSEUDO_REFS = frozenset({"HEAD", "FETCH_HEAD", "ORIG_HEAD", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_HEAD"})
_FORBIDDEN_CHARS = frozenset({" ", "~", "^", ":", "?", "*", "[", "\\"})
_OID_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_SEMVER_RE = re.compile(
    r"^(?P<prefix>v)?(?P<major>0|[1-9][0-9]*)\.(?P<minor>0|[1-9][0-9]*)\.(?P<patch>0|[1-9][0-9]*)"
    r"(?:-(?P<prerelease>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+(?P<build>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


@dataclass(frozen=True)
class RefValidationResult:
    """Result of validating a Git ref name against git-check-ref-format rules."""

    ref: str
    valid: bool
    violations: tuple[str, ...] = field(default_factory=tuple)
    normalized: str | None = None
    is_pseudoref: bool = False


@dataclass(frozen=True)
class ParsedRefspec:
    """Structured representation of a Git fetch or push refspec."""

    raw: str
    force: bool
    source: str | None
    destination: str | None
    is_delete: bool
    is_wildcard: bool
    valid: bool
    error: str | None = None


@dataclass(frozen=True)
class BranchProtectionRule:
    """Rule matching branch/tag ref patterns with explicit precedence priority."""

    rule_id: str
    pattern: str
    priority: int = 0
    require_pr: bool = True
    required_approvals: int = 1
    allow_force_push: bool = False
    allow_deletion: bool = False
    require_signed_commits: bool = False
    required_checks: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ProtectionMatch:
    """Winning branch protection rule and tie-breaking diagnostics."""

    ref: str
    matched: bool
    rule: BranchProtectionRule | None
    all_matching_ids: tuple[str, ...] = field(default_factory=tuple)
    specificity_score: int = 0


@dataclass(frozen=True)
class SymbolicRefResolution:
    """Outcome of chasing symbolic ref pointers with cycle detection."""

    start_ref: str
    target_ref: str | None
    chain: tuple[str, ...]
    has_cycle: bool
    cycle_path: tuple[str, ...] = field(default_factory=tuple)
    exceeded_max_depth: bool = False


@dataclass(frozen=True)
class SemVerInfo:
    """Parsed Semantic Versioning metadata extracted from a Git tag ref."""

    raw_tag: str
    major: int
    minor: int
    patch: int
    prerelease: str | None
    build: str | None
    has_v_prefix: bool
    is_stable: bool


@dataclass(frozen=True)
class RefClassification:
    """Category and optional SemVer details for a Git ref."""

    ref: str
    category: str
    short_name: str
    remote_name: str | None = None
    semver: SemVerInfo | None = None


@dataclass(frozen=True)
class RefLeaseExpectation:
    """Compare-and-swap lease check for atomic ref updates."""

    ref: str
    expected_old_oid: str | None
    new_oid: str
    allow_create: bool = False
    allow_delete: bool = False


@dataclass(frozen=True)
class RefLeaseVerdict:
    """Outcome of evaluating one ref lease expectation against current ref state."""

    ref: str
    allowed: bool
    action: str
    code: str
    message: str


@dataclass(frozen=True)
class NamespacePolicy:
    """Policy governing allowed Git ref namespaces, depth, and tenant prefixes."""

    allowed_categories: frozenset[str] = frozenset({"heads", "tags", "notes", "pull_requests"})
    required_head_prefix: str | None = None
    immutable_tag_prefixes: tuple[str, ...] = ("v",)
    reserved_prefixes: tuple[str, ...] = ("refs/internal/", "refs/anvilgit-system/")
    max_slashes: int = 8
    block_pseudorefs: bool = True


def is_pseudo_ref(ref: str) -> bool:
    """Return True if name is a well-known root pseudo-ref such as HEAD."""
    return ref in PSEUDO_REFS


def validate_ref_name(
    ref: str,
    *,
    allow_onelevel: bool = False,
    refspec_pattern: bool = False,
) -> RefValidationResult:
    """Validate a Git reference name strictly per git-check-ref-format specification."""
    if not isinstance(ref, str) or not ref:
        return RefValidationResult(str(ref), False, ("empty_ref_name",))
    if is_pseudo_ref(ref):
        return RefValidationResult(ref, True, (), ref, is_pseudoref=True)

    violations: list[str] = []
    if ref == "@":
        violations.append("lone_at_sign")
    if ref.startswith("/") or ref.endswith("/"):
        violations.append("leading_or_trailing_slash")
    if "//" in ref:
        violations.append("consecutive_slashes")
    if ".." in ref:
        violations.append("double_dot_sequence")
    if "@{" in ref:
        violations.append("reflog_sequence")
    if ref.endswith("."):
        violations.append("trailing_dot")

    star_count = 0
    for ch in ref:
        code = ord(ch)
        if code < 0x20 or code == 0x7F:
            violations.append("ascii_control_char")
            break
        if ch == "*":
            star_count += 1
            if not refspec_pattern:
                violations.append("forbidden_asterisk")
        elif ch in _FORBIDDEN_CHARS:
            violations.append(f"forbidden_char:{ch}")

    if refspec_pattern and star_count > 1:
        violations.append("multiple_refspec_wildcards")

    parts = ref.split("/")
    if not allow_onelevel and len(parts) < 2:
        violations.append("single_level_disallowed")
    for part in parts:
        if not part:
            continue
        if part.startswith("."):
            violations.append("component_starts_with_dot")
        if part.endswith(".lock"):
            violations.append("component_ends_with_lock")
        if refspec_pattern and "*" in part and part != "*" and star_count == 1:
            if part.count("*") > 1:
                violations.append("invalid_wildcard_component")

    deduped = tuple(sorted(set(violations)))
    normalized = ref.lstrip("/") if not deduped else None
    return RefValidationResult(ref, not deduped, deduped, normalized, is_pseudoref=False)


def parse_refspec(raw: str) -> ParsedRefspec:
    """Parse fetch/push Git refspec supporting force (+), delete (:dst), and single wildcard (*)."""
    if not isinstance(raw, str) or not raw.strip():
        return ParsedRefspec(str(raw), False, None, None, False, False, False, "Refspec must be non-empty")
    spec = raw.strip()
    force = spec.startswith("+")
    body = spec[1:] if force else spec
    if not body:
        return ParsedRefspec(raw, force, None, None, False, False, False, "Refspec body is empty")
    if body.count(":") > 1:
        return ParsedRefspec(raw, force, None, None, False, False, False, "Refspec contains multiple colons")

    if ":" in body:
        src_raw, dst_raw = body.split(":", 1)
        src = src_raw or None
        dst = dst_raw or None
    else:
        src = body
        dst = None

    is_delete = src is None and dst is not None
    if src is None and dst is None:
        return ParsedRefspec(raw, force, None, None, False, False, False, "Refspec missing both source and destination")

    src_wild = "*" in (src or "")
    dst_wild = "*" in (dst or "")
    if src_wild != dst_wild and not is_delete:
        return ParsedRefspec(raw, force, src, dst, is_delete, True, False, "Wildcard '*' must appear on both sides of refspec")
    if (src or "").count("*") > 1 or (dst or "").count("*") > 1:
        return ParsedRefspec(raw, force, src, dst, is_delete, True, False, "At most one '*' wildcard allowed per refspec side")

    is_wild = src_wild or dst_wild
    if src is not None:
        res_src = validate_ref_name(src, allow_onelevel=True, refspec_pattern=is_wild)
        if not res_src.valid:
            return ParsedRefspec(raw, force, src, dst, is_delete, is_wild, False, f"Invalid source ref: {','.join(res_src.violations)}")
    if dst is not None:
        res_dst = validate_ref_name(dst, allow_onelevel=True, refspec_pattern=is_wild)
        if not res_dst.valid:
            return ParsedRefspec(raw, force, src, dst, is_delete, is_wild, False, f"Invalid destination ref: {','.join(res_dst.violations)}")
    return ParsedRefspec(raw, force, src, dst, is_delete, is_wild, True, None)


def expand_refspec_destination(refspec: ParsedRefspec, source_ref: str) -> str | None:
    """Resolve destination ref name when source_ref matches a parsed refspec."""
    if not refspec.valid or refspec.is_delete or refspec.source is None or refspec.destination is None:
        return None
    if not refspec.is_wildcard:
        return refspec.destination if source_ref == refspec.source else None
    pre, post = refspec.source.split("*", 1)
    if not (source_ref.startswith(pre) and source_ref.endswith(post)):
        return None
    if len(source_ref) < len(pre) + len(post):
        return None
    end_idx = len(source_ref) - len(post) if post else len(source_ref)
    captured = source_ref[len(pre) : end_idx]
    return refspec.destination.replace("*", captured, 1)


def _specificity_of_pattern(pattern: str) -> int:
    """Score glob specificity so exact refs outrank narrow globs outrank broad globs."""
    if "*" not in pattern and "?" not in pattern and "[" not in pattern:
        return 10_000 + len(pattern)
    literal_chars = sum(1 for ch in pattern if ch not in ("*", "?", "[", "]"))
    double_star_penalty = pattern.count("**") * 50
    single_star_penalty = (pattern.count("*") - pattern.count("**") * 2) * 15
    q_penalty = pattern.count("?") * 5
    return max(1, 5_000 + literal_chars * 10 - double_star_penalty - single_star_penalty - q_penalty)


def match_protection_pattern(ref: str, pattern: str) -> bool:
    """Match a full or short branch ref against a protection pattern supporting * and **."""
    norm_ref = ref.strip()
    norm_pat = pattern.strip()
    if not norm_ref or not norm_pat:
        return False
    if norm_ref.startswith("refs/heads/") and not norm_pat.startswith("refs/"):
        short_ref = norm_ref[len("refs/heads/") :]
    else:
        short_ref = norm_ref
    if "**" not in norm_pat:
        if "*" in norm_pat:
            regex_parts = []
            for ch in norm_pat:
                if ch == "*":
                    regex_parts.append("[^/]*")
                elif ch == "?":
                    regex_parts.append("[^/]")
                else:
                    regex_parts.append(re.escape(ch))
            return bool(re.fullmatch("".join(regex_parts), short_ref))
        return fnmatch.fnmatchcase(short_ref, norm_pat)
    escaped = re.escape(norm_pat)
    regex = escaped.replace(r"\*\*", ".*").replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
    return bool(re.fullmatch(regex, short_ref))


def resolve_branch_protection(ref: str, rules: Sequence[BranchProtectionRule]) -> ProtectionMatch:
    """Select the highest-precedence matching branch protection rule (priority, then specificity)."""
    matched: list[tuple[int, int, str, BranchProtectionRule]] = []
    for rule in rules:
        if match_protection_pattern(ref, rule.pattern):
            spec = _specificity_of_pattern(rule.pattern)
            matched.append((rule.priority, spec, rule.rule_id, rule))
    if not matched:
        return ProtectionMatch(ref, False, None, (), 0)
    matched.sort(key=lambda item: (-item[0], -item[1], item[2]))
    winner = matched[0]
    return ProtectionMatch(
        ref=ref,
        matched=True,
        rule=winner[3],
        all_matching_ids=tuple(item[2] for item in matched),
        specificity_score=winner[1],
    )


def resolve_symbolic_ref(
    start_ref: str,
    symrefs: Mapping[str, str],
    *,
    max_depth: int = 16,
) -> SymbolicRefResolution:
    """Follow symbolic ref pointers detecting cycles and excessive indirection depth."""
    chain: list[str] = [start_ref]
    seen_index: dict[str, int] = {start_ref: 0}
    current = start_ref
    for _ in range(max_depth):
        raw_target = symrefs.get(current)
        if raw_target is None:
            return SymbolicRefResolution(start_ref, current, tuple(chain), False)
        target = raw_target[5:].strip() if raw_target.startswith("ref: ") else raw_target.strip()
        if target in seen_index:
            cycle_start = seen_index[target]
            cycle = tuple(chain[cycle_start:] + [target])
            return SymbolicRefResolution(start_ref, None, tuple(chain + [target]), True, cycle)
        chain.append(target)
        seen_index[target] = len(chain) - 1
        current = target
    if current in symrefs:
        return SymbolicRefResolution(start_ref, None, tuple(chain), False, (), exceeded_max_depth=True)
    return SymbolicRefResolution(start_ref, current, tuple(chain), False)


def detect_symbolic_ref_cycles(symrefs: Mapping[str, str], *, max_depth: int = 16) -> list[tuple[str, ...]]:
    """Return all unique symbolic ref cycle loops found across a repository ref table."""
    found: set[tuple[str, ...]] = set()
    for ref_name in sorted(symrefs):
        res = resolve_symbolic_ref(ref_name, symrefs, max_depth=max_depth)
        if res.has_cycle and res.cycle_path:
            ring = res.cycle_path[:-1]
            min_idx = ring.index(min(ring))
            canonical = ring[min_idx:] + ring[:min_idx] + (ring[min_idx],)
            found.add(canonical)
    return sorted(found)


def parse_semver_tag(tag_name: str) -> SemVerInfo | None:
    """Parse strict SemVer 2.0.0 tag string with optional leading 'v'."""
    short = tag_name[len("refs/tags/") :] if tag_name.startswith("refs/tags/") else tag_name
    match = _SEMVER_RE.match(short)
    if not match:
        return None
    prerelease = match.group("prerelease")
    return SemVerInfo(
        raw_tag=short,
        major=int(match.group("major")),
        minor=int(match.group("minor")),
        patch=int(match.group("patch")),
        prerelease=prerelease,
        build=match.group("build"),
        has_v_prefix=bool(match.group("prefix")),
        is_stable=prerelease is None and int(match.group("major")) >= 1,
    )


def classify_ref(ref: str) -> RefClassification:
    """Classify a Git ref into heads/tags/remotes/notes/pull_requests/pseudoref/custom."""
    if is_pseudo_ref(ref):
        return RefClassification(ref, "pseudoref", ref)
    if ref.startswith("refs/heads/"):
        return RefClassification(ref, "heads", ref[len("refs/heads/") :])
    if ref.startswith("refs/tags/"):
        short = ref[len("refs/tags/") :]
        return RefClassification(ref, "tags", short, semver=parse_semver_tag(short))
    if ref.startswith("refs/remotes/"):
        rest = ref[len("refs/remotes/") :]
        remote, _, branch = rest.partition("/")
        return RefClassification(ref, "remotes", branch or rest, remote_name=remote)
    if ref.startswith("refs/notes/"):
        return RefClassification(ref, "notes", ref[len("refs/notes/") :])
    if ref.startswith("refs/pull/"):
        return RefClassification(ref, "pull_requests", ref[len("refs/pull/") :])
    if ref.startswith("refs/replace/"):
        return RefClassification(ref, "replace", ref[len("refs/replace/") :])
    if ref == "refs/stash":
        return RefClassification(ref, "stash", "stash")
    if ref.startswith("refs/bisect/"):
        return RefClassification(ref, "bisect", ref[len("refs/bisect/") :])
    return RefClassification(ref, "custom", ref)


def _is_zero_oid(oid: str | None) -> bool:
    return oid in (None, "", ZERO_OID_SHA1, ZERO_OID_SHA256)


def evaluate_ref_leases(
    expectations: Sequence[RefLeaseExpectation],
    current_refs: Mapping[str, str],
) -> tuple[bool, list[RefLeaseVerdict]]:
    """Evaluate force-with-lease compare-and-swap assertions across a batch of ref updates."""
    verdicts: list[RefLeaseVerdict] = []
    for exp in expectations:
        ref_check = validate_ref_name(exp.ref, allow_onelevel=False)
        if not ref_check.valid:
            verdicts.append(RefLeaseVerdict(exp.ref, False, "reject", "INVALID_REF", f"Invalid ref: {','.join(ref_check.violations)}"))
            continue
        actual_oid = current_refs.get(exp.ref)
        creating = _is_zero_oid(actual_oid)
        deleting = _is_zero_oid(exp.new_oid)
        if not deleting and not _OID_RE.match(exp.new_oid):
            verdicts.append(RefLeaseVerdict(exp.ref, False, "reject", "INVALID_NEW_OID", f"Malformed target OID {exp.new_oid!r}"))
            continue
        if creating:
            if not _is_zero_oid(exp.expected_old_oid):
                verdicts.append(RefLeaseVerdict(exp.ref, False, "create", "LEASE_MISSING_REF", "Expected existing ref OID, but ref does not exist"))
            elif deleting:
                verdicts.append(RefLeaseVerdict(exp.ref, False, "delete", "DELETE_ABSENT_REF", "Cannot delete non-existent ref"))
            elif not exp.allow_create:
                verdicts.append(RefLeaseVerdict(exp.ref, False, "create", "CREATE_DISALLOWED", "Lease expectation forbids creating a new ref"))
            else:
                verdicts.append(RefLeaseVerdict(exp.ref, True, "create", "OK", "Create lease satisfied"))
            continue
        if exp.expected_old_oid is None:
            verdicts.append(RefLeaseVerdict(exp.ref, False, "update", "MISSING_EXPECTED_OID", "Updating existing ref requires expected_old_oid"))
        elif _is_zero_oid(exp.expected_old_oid):
            verdicts.append(RefLeaseVerdict(exp.ref, False, "create", "REF_ALREADY_EXISTS", f"Expected absent ref, found {actual_oid}"))
        elif actual_oid != exp.expected_old_oid:
            verdicts.append(RefLeaseVerdict(exp.ref, False, "update", "LEASE_MISMATCH", f"Stale lease: expected {exp.expected_old_oid}, current is {actual_oid}"))
        elif deleting and not exp.allow_delete:
            verdicts.append(RefLeaseVerdict(exp.ref, False, "delete", "DELETE_DISALLOWED", "Lease expectation forbids deleting ref"))
        else:
            action = "delete" if deleting else "update"
            verdicts.append(RefLeaseVerdict(exp.ref, True, action, "OK", f"{action.title()} lease satisfied"))
    return all(v.allowed for v in verdicts), verdicts


def check_namespace_policy(
    ref: str,
    policy: NamespacePolicy,
    *,
    existing_tags: Sequence[str] = (),
) -> tuple[bool, list[str]]:
    """Enforce namespace allowlists, reserved prefixes, tenant prefix, depth, and tag immutability."""
    reasons: list[str] = []
    syntax = validate_ref_name(ref, allow_onelevel=False)
    if not syntax.valid:
        return False, [f"syntax:{v}" for v in syntax.violations]
    if syntax.is_pseudoref and policy.block_pseudorefs:
        reasons.append("pseudoref_blocked")
    for pfx in policy.reserved_prefixes:
        if ref.startswith(pfx):
            reasons.append(f"reserved_namespace:{pfx}")
    if ref.count("/") > policy.max_slashes:
        reasons.append(f"exceeds_max_slashes:{policy.max_slashes}")
    info = classify_ref(ref)
    if info.category not in policy.allowed_categories:
        reasons.append(f"category_disallowed:{info.category}")
    if info.category == "heads" and policy.required_head_prefix:
        if not info.short_name.startswith(policy.required_head_prefix):
            reasons.append(f"missing_head_prefix:{policy.required_head_prefix}")
    if info.category == "tags" and ref in existing_tags:
        if any(info.short_name.startswith(p) for p in policy.immutable_tag_prefixes):
            reasons.append("immutable_tag_overwrite")
    return not reasons, reasons


def _compare_prerelease(left: str | None, right: str | None) -> int:
    """Compare SemVer 2.0.0 prerelease identifiers where absence outranks any prerelease."""
    if left == right:
        return 0
    if left is None:
        return 1
    if right is None:
        return -1
    left_parts = left.split(".")
    right_parts = right.split(".")
    for lp, rp in zip(left_parts, right_parts):
        if lp == rp:
            continue
        l_num = lp.isdigit()
        r_num = rp.isdigit()
        if l_num and r_num:
            return -1 if int(lp) < int(rp) else 1
        if l_num != r_num:
            return -1 if l_num else 1
        return -1 if lp < rp else 1
    if len(left_parts) == len(right_parts):
        return 0
    return -1 if len(left_parts) < len(right_parts) else 1


def compare_semver(left: SemVerInfo, right: SemVerInfo) -> int:
    """Compare two SemVerInfo instances per SemVer 2.0.0 precedence (-1, 0, +1)."""
    lt = (left.major, left.minor, left.patch)
    rt = (right.major, right.minor, right.patch)
    if lt != rt:
        return -1 if lt < rt else 1
    return _compare_prerelease(left.prerelease, right.prerelease)


def sort_semver_tags(
    tags: Sequence[str],
    *,
    stable_only: bool = False,
    descending: bool = True,
) -> list[str]:
    """Filter and sort Git tag refs by SemVer 2.0.0 precedence (ignoring non-SemVer tags)."""
    from functools import cmp_to_key

    parsed: list[tuple[str, SemVerInfo]] = []
    for tag in tags:
        info = parse_semver_tag(tag)
        if info is None:
            continue
        if stable_only and not info.is_stable:
            continue
        parsed.append((tag, info))
    parsed.sort(key=cmp_to_key(lambda a, b: compare_semver(a[1], b[1])), reverse=descending)
    return [tag for tag, _ in parsed]


def check_ref_case_collisions(refs: Sequence[str]) -> list[tuple[str, ...]]:
    """Detect groups of refs colliding on case-insensitive filesystems (macOS/Windows)."""
    buckets: dict[str, list[str]] = {}
    for ref in refs:
        key = ref.lower()
        buckets.setdefault(key, []).append(ref)
    collisions: list[tuple[str, ...]] = []
    for group in buckets.values():
        unique = tuple(sorted(set(group)))
        if len(unique) > 1:
            collisions.append(unique)
    return sorted(collisions)


def check_ref_directory_conflicts(refs: Sequence[str]) -> list[tuple[str, str]]:
    """Detect Git D/F hierarchy conflicts where one ref is a path prefix of another."""
    unique_refs = sorted(set(refs))
    conflicts: list[tuple[str, str]] = []
    for idx, parent in enumerate(unique_refs):
        prefix = parent + "/"
        for child in unique_refs[idx + 1 :]:
            if child.startswith(prefix):
                conflicts.append((parent, child))
            elif not child.startswith(parent):
                break
    return conflicts


def normalize_branch_shorthand(
    name: str,
    *,
    default_namespace: str = "refs/heads/",
    known_remotes: Sequence[str] = ("origin",),
) -> str:
    """Expand shorthand branch/remote refs into canonical refs/ namespace paths and validate."""
    raw = name.strip()
    if not raw:
        raise ValueError("Ref name must not be empty")
    if is_pseudo_ref(raw) or raw.startswith("refs/"):
        res = validate_ref_name(raw, allow_onelevel=is_pseudo_ref(raw))
        if not res.valid:
            raise ValueError(f"Invalid ref '{raw}': {','.join(res.violations)}")
        return raw
    first_seg, sep, _ = raw.partition("/")
    if sep and first_seg in known_remotes:
        expanded = f"refs/remotes/{raw}"
    else:
        ns = default_namespace if default_namespace.endswith("/") else default_namespace + "/"
        expanded = f"{ns}{raw}"
    check = validate_ref_name(expanded, allow_onelevel=False)
    if not check.valid:
        raise ValueError(f"Invalid expanded ref '{expanded}': {','.join(check.violations)}")
    return expanded

