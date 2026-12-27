"""Package registry (PyPI/npm/OCI/Cargo/generic), SemVer resolver, SRI verifier, and SSRF-safe mirror sync planner."""

from __future__ import annotations

import base64
import fnmatch
import hashlib
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from anvilgit_base.api.utils.engines.webhooks_ssrf_engine import enforce_safe_url
from anvilgit_base.db.models import PackageRecord, PackageVersion, RepoMirror

SUPPORTED_ECOSYSTEMS = frozenset({"pypi", "npm", "oci", "cargo", "generic"})

_SEMVER_RE = re.compile(
    r"^(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<pre>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+(?P<build>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
_PEP503_RE = re.compile(r"[-_.]+")
_NPM_SCOPED_RE = re.compile(r"^(?:@[a-z0-9-~][a-z0-9-._~]*/)?[a-z0-9-~][a-z0-9-._~]*$")
_OCI_NAME_RE = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)*$")
_CARGO_NAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{0,63}$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, order=False)
class SemVer:
    """Parsed SemVer 2.0.0 version triple with optional pre-release and build metadata."""

    major: int
    minor: int
    patch: int
    prerelease: tuple[str, ...] = ()
    build: tuple[str, ...] = ()

    @property
    def is_prerelease(self) -> bool:
        return bool(self.prerelease)

    @property
    def stability(self) -> str:
        if not self.prerelease:
            return "stable"
        head = self.prerelease[0].lower()
        if "alpha" in head or head == "a":
            return "alpha"
        if "beta" in head or head == "b":
            return "beta"
        if "rc" in head:
            return "release_candidate"
        return "prerelease"

    def __str__(self) -> str:
        base = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            base += "-" + ".".join(self.prerelease)
        if self.build:
            base += "+" + ".".join(self.build)
        return base


def parse_semver(raw: str) -> SemVer:
    """Parse strict SemVer 2.0.0 string (strips optional leading 'v')."""
    text = (raw or "").strip()
    if text.startswith("v") and len(text) > 1 and text[1].isdigit():
        text = text[1:]
    match = _SEMVER_RE.match(text)
    if not match:
        raise ValueError(f"Invalid SemVer string: {raw!r}")
    pre = tuple(match.group("pre").split(".")) if match.group("pre") else ()
    bld = tuple(match.group("build").split(".")) if match.group("build") else ()
    return SemVer(
        major=int(match.group("major")),
        minor=int(match.group("minor")),
        patch=int(match.group("patch")),
        prerelease=pre,
        build=bld,
    )


def _compare_pre_id(left: str, right: str) -> int:
    left_num = left.isdigit()
    right_num = right.isdigit()
    if left_num and right_num:
        return (int(left) > int(right)) - (int(left) < int(right))
    if left_num != right_num:
        return -1 if left_num else 1
    return (left > right) - (left < right)


def compare_semver(left: SemVer, right: SemVer) -> int:
    """Return -1, 0, or 1 following SemVer 2.0.0 precedence rules."""
    triple_l = (left.major, left.minor, left.patch)
    triple_r = (right.major, right.minor, right.patch)
    if triple_l != triple_r:
        return 1 if triple_l > triple_r else -1
    if not left.prerelease and not right.prerelease:
        return 0
    if not left.prerelease:
        return 1
    if not right.prerelease:
        return -1
    for a, b in zip(left.prerelease, right.prerelease):
        cmp = _compare_pre_id(a, b)
        if cmp != 0:
            return cmp
    return (len(left.prerelease) > len(right.prerelease)) - (len(left.prerelease) < len(right.prerelease))


def matches_semver_constraint(version_str: str, constraint: str) -> bool:
    """Check whether a SemVer version satisfies ^, ~, >=, >, <=, <, ==, !=, or * constraint."""
    try:
        ver = parse_semver(version_str)
    except ValueError:
        return False
    raw = (constraint or "*").strip()
    if raw in ("*", "latest", ""):
        return True
    clauses = [c.strip() for c in raw.split(",") if c.strip()]
    for clause in clauses:
        if clause.startswith("^"):
            target = parse_semver(clause[1:])
            if compare_semver(ver, target) < 0:
                return False
            if target.major > 0 and ver.major != target.major:
                return False
            if target.major == 0 and target.minor > 0 and (ver.major != 0 or ver.minor != target.minor):
                return False
            if target.major == 0 and target.minor == 0 and (ver.major, ver.minor, ver.patch) != (0, 0, target.patch):
                return False
        elif clause.startswith("~"):
            target = parse_semver(clause[1:])
            if compare_semver(ver, target) < 0 or ver.major != target.major or ver.minor != target.minor:
                return False
        elif clause.startswith(">="):
            if compare_semver(ver, parse_semver(clause[2:])) < 0:
                return False
        elif clause.startswith("<="):
            if compare_semver(ver, parse_semver(clause[2:])) > 0:
                return False
        elif clause.startswith("!="):
            if compare_semver(ver, parse_semver(clause[2:])) == 0:
                return False
        elif clause.startswith("=="):
            if compare_semver(ver, parse_semver(clause[2:])) != 0:
                return False
        elif clause.startswith(">"):
            if compare_semver(ver, parse_semver(clause[1:])) <= 0:
                return False
        elif clause.startswith("<"):
            if compare_semver(ver, parse_semver(clause[1:])) >= 0:
                return False
        else:
            if compare_semver(ver, parse_semver(clause)) != 0:
                return False
    return True


def select_best_version(
    versions: Sequence[PackageVersion],
    *,
    constraint: str = "*",
    allow_yanked: bool = False,
    allow_prerelease: bool = False,
) -> dict[str, Any] | None:
    """Select the highest SemVer PackageVersion satisfying constraint and yank policy."""
    candidates: list[tuple[SemVer, PackageVersion]] = []
    for ver in versions:
        if ver.is_yanked and not allow_yanked:
            continue
        if not matches_semver_constraint(ver.version, constraint):
            continue
        try:
            parsed = parse_semver(ver.version)
        except ValueError:
            continue
        if parsed.is_prerelease and not allow_prerelease:
            continue
        candidates.append((parsed, ver))
    if not candidates:
        return None
    best_parsed, best_row = candidates[0]
    for parsed, row in candidates[1:]:
        if compare_semver(parsed, best_parsed) > 0:
            best_parsed, best_row = parsed, row
    return {
        "id": best_row.id,
        "package_id": best_row.package_id,
        "version": best_row.version,
        "stability": best_parsed.stability,
        "digest_sha256": best_row.digest_sha256,
        "size_bytes": best_row.size_bytes,
        "commit_sha": best_row.commit_sha,
        "is_yanked": best_row.is_yanked,
    }


def normalize_package_name(ecosystem: str, name: str) -> tuple[str, bool, str]:
    """Validate and canonicalize package coordinate for PyPI/npm/OCI/Cargo/generic."""
    eco = (ecosystem or "generic").strip().lower()
    raw = (name or "").strip()
    if eco not in SUPPORTED_ECOSYSTEMS:
        return raw, False, f"Unsupported ecosystem '{eco}'"
    if not raw:
        return "", False, "Package name must be non-empty"
    if eco == "pypi":
        norm = _PEP503_RE.sub("-", raw).lower()
        return norm, bool(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", norm)), "ok"
    if eco == "npm":
        low = raw.lower()
        ok = bool(_NPM_SCOPED_RE.match(low)) and len(low) <= 214
        return low, ok, "ok" if ok else "Invalid npm package name"
    if eco == "oci":
        low = raw.lower()
        ok = bool(_OCI_NAME_RE.match(low)) and ".." not in low
        return low, ok, "ok" if ok else "Invalid OCI repository path"
    if eco == "cargo":
        ok = bool(_CARGO_NAME_RE.match(raw))
        return raw.lower(), ok, "ok" if ok else "Invalid Cargo crate name"
    safe = re.sub(r"[^A-Za-z0-9._:/-]+", "-", raw).strip("-")
    return safe, bool(safe), "ok" if safe else "Invalid generic package name"


def compute_sri_sha256(digest_hex: str) -> str:
    """Convert a 64-char SHA-256 hex digest into W3C SRI sha256-<base64> integrity format."""
    clean = (digest_hex or "").strip().lower()
    if not _SHA256_HEX_RE.match(clean):
        raise ValueError("Digest must be a 64-character lowercase hexadecimal SHA-256 string")
    raw_bytes = bytes.fromhex(clean)
    encoded = base64.b64encode(raw_bytes).decode("ascii")
    return f"sha256-{encoded}"


def verify_artifact_integrity(payload: bytes, expected_digest_hex: str) -> dict[str, Any]:
    """Verify binary payload bytes against expected SHA-256 digest."""
    actual = hashlib.sha256(payload).hexdigest()
    expected = (expected_digest_hex or "").strip().lower()
    matched = bool(_SHA256_HEX_RE.match(expected)) and actual == expected
    return {
        "valid": matched,
        "actual_sha256": actual,
        "expected_sha256": expected,
        "sri_sha256": compute_sri_sha256(actual),
        "size_bytes": len(payload),
    }


def build_registry_coordinate(pkg: PackageRecord, version: str | None = None) -> dict[str, Any]:
    """Render ecosystem-specific install commands and provenance URLs."""
    eco = pkg.ecosystem.lower()
    ver = version or pkg.latest_version
    norm_name, valid, reason = normalize_package_name(eco, pkg.name)
    if eco == "pypi":
        install_cmd = f"pip install --index-url https://registry.anvilgit.local/pypi/simple {norm_name}=={ver}"
    elif eco == "npm":
        install_cmd = f"npm install {norm_name}@{ver} --registry=https://registry.anvilgit.local/npm/"
    elif eco == "oci":
        install_cmd = f"docker pull registry.anvilgit.local/{norm_name}:{ver}"
    elif eco == "cargo":
        install_cmd = f"cargo add {norm_name}@{ver} --registry anvilgit"
    else:
        install_cmd = f"anvilgit pkg download {norm_name}@{ver}"
    return {
        "package_id": pkg.id,
        "ecosystem": eco,
        "name": pkg.name,
        "normalized_name": norm_name,
        "name_valid": valid,
        "validation_note": reason,
        "version": ver,
        "install_command": install_cmd,
        "downloads": pkg.download_count,
    }


def evaluate_mirror_sla(mirror: RepoMirror, *, now: datetime | None = None) -> dict[str, Any]:
    """Compute sync lag, staleness SLA breach, and recommended sync action."""
    current = now or datetime.now(timezone.utc)
    interval_min = max(1, mirror.sync_interval_minutes)
    last_ts = mirror.last_synced_at
    if last_ts is None:
        return {
            "mirror_id": mirror.id,
            "provider": mirror.provider,
            "direction": mirror.direction,
            "status": mirror.status,
            "never_synced": True,
            "lag_minutes": None,
            "sla_breached": True,
            "health_band": "critical",
            "next_sync_due": current.isoformat(),
        }
    if last_ts.tzinfo is None:
        last_ts = last_ts.replace(tzinfo=timezone.utc)
    lag_minutes = round(max(0.0, (current - last_ts).total_seconds() / 60.0), 2)
    sla_limit = interval_min * 2.5
    breached = lag_minutes > sla_limit or mirror.status == "error"
    if mirror.status == "error":
        band = "critical"
    elif lag_minutes > sla_limit:
        band = "degraded"
    elif lag_minutes > interval_min:
        band = "lagging"
    else:
        band = "healthy"
    next_due = last_ts + timedelta(minutes=interval_min)
    return {
        "mirror_id": mirror.id,
        "provider": mirror.provider,
        "direction": mirror.direction,
        "status": mirror.status,
        "never_synced": False,
        "lag_minutes": lag_minutes,
        "sla_limit_minutes": sla_limit,
        "sla_breached": breached,
        "health_band": band,
        "next_sync_due": next_due.isoformat(),
    }


def match_branch_filter(branch_name: str, pattern: str) -> bool:
    """Match a Git branch name against comma-separated mirror ref filter globs."""
    clean = branch_name[len("refs/heads/") :] if branch_name.startswith("refs/heads/") else branch_name
    raw_pat = (pattern or "*").strip()
    if raw_pat == "*":
        return True
    for glob_pat in raw_pat.split(","):
        cand = glob_pat.strip()
        if cand and fnmatch.fnmatch(clean, cand):
            return True
    return False


@dataclass(frozen=True)
class MirrorSyncPlan:
    """Dry-run bidirectional synchronization plan for a validated repository mirror."""

    mirror_id: str
    remote_url: str
    direction: str
    provider: str
    ssrf_verified: bool
    refs_to_pull: list[str]
    refs_to_push: list[str]
    conflicts: list[dict[str, str]]
    skipped_refs: list[str]
    dry_run: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def plan_mirror_sync(
    mirror: RepoMirror,
    *,
    local_refs: dict[str, str],
    remote_refs: dict[str, str],
    dry_run: bool = True,
) -> MirrorSyncPlan:
    """Validate mirror URL via SSRF guard and compute pull/push/conflict ref sets."""
    safe_url = enforce_safe_url(mirror.remote_url, allow_http=False if mirror.provider == "github" else True)
    all_refs = sorted(set(local_refs.keys()) | set(remote_refs.keys()))
    refs_to_pull: list[str] = []
    refs_to_push: list[str] = []
    conflicts: list[dict[str, str]] = []
    skipped: list[str] = []

    for ref in all_refs:
        if not match_branch_filter(ref, mirror.branch_filter):
            skipped.append(ref)
            continue
        loc = local_refs.get(ref)
        rem = remote_refs.get(ref)
        if loc == rem:
            continue
        if mirror.direction == "pull":
            if rem is not None:
                refs_to_pull.append(ref)
        elif mirror.direction == "push":
            if loc is not None:
                refs_to_push.append(ref)
        else:
            if loc is None and rem is not None:
                refs_to_pull.append(ref)
            elif rem is None and loc is not None:
                refs_to_push.append(ref)
            else:
                conflicts.append({"ref": ref, "local_sha": loc or "", "remote_sha": rem or "", "action": "manual_reconcile"})

    return MirrorSyncPlan(
        mirror_id=mirror.id,
        remote_url=safe_url,
        direction=mirror.direction,
        provider=mirror.provider,
        ssrf_verified=True,
        refs_to_pull=refs_to_pull,
        refs_to_push=refs_to_push,
        conflicts=conflicts,
        skipped_refs=skipped,
        dry_run=dry_run,
    )


def summarize_registry_health(packages: Sequence[PackageRecord], versions: Sequence[PackageVersion]) -> dict[str, Any]:
    """Summarize ecosystem counts, yanked version ratio, and download totals."""
    eco_counts: dict[str, int] = {}
    total_downloads = 0
    for pkg in packages:
        eco_counts[pkg.ecosystem] = eco_counts.get(pkg.ecosystem, 0) + 1
        total_downloads += pkg.download_count
    yanked = sum(1 for v in versions if v.is_yanked)
    total_bytes = sum(v.size_bytes for v in versions)
    return {
        "package_count": len(packages),
        "version_count": len(versions),
        "yanked_count": yanked,
        "yanked_ratio_pct": round((yanked / len(versions)) * 100.0, 2) if versions else 0.0,
        "total_downloads": total_downloads,
        "total_storage_bytes": total_bytes,
        "by_ecosystem": eco_counts,
    }


def classify_mirror_error(message: str) -> dict[str, Any]:
    """Map raw mirror failure strings to retryable category and backoff hint."""
    low = (message or "").lower()
    if any(k in low for k in ("ssrf", "blocked unsafe url", "forbidden", "credentials")):
        return {"category": "security_blocked", "retryable": False, "backoff_minutes": 0, "action": "update_remote_url"}
    if any(k in low for k in ("401", "403", "unauthorized", "auth", "token")):
        return {"category": "auth_failure", "retryable": False, "backoff_minutes": 0, "action": "rotate_credentials"}
    if any(k in low for k in ("429", "rate limit", "too many")):
        return {"category": "rate_limited", "retryable": True, "backoff_minutes": 30, "action": "throttle_interval"}
    if any(k in low for k in ("timeout", "connection reset", "502", "503", "504")):
        return {"category": "transient_network", "retryable": True, "backoff_minutes": 5, "action": "retry_with_backoff"}
    if any(k in low for k in ("non-fast-forward", "conflict", "rejected")):
        return {"category": "ref_conflict", "retryable": False, "backoff_minutes": 0, "action": "reconcile_refs"}
    return {"category": "unknown", "retryable": True, "backoff_minutes": 15, "action": "inspect_logs"}


def build_pypi_simple_index(package: PackageRecord, versions: Sequence[PackageVersion]) -> dict[str, Any]:
    """Render PEP 503/691 JSON simple repository metadata for a Python package."""
    norm, _, _ = normalize_package_name("pypi", package.name)
    files = []
    for ver in sorted(versions, key=lambda v: v.version):
        if ver.is_yanked:
            yanked_val: bool | str = "yanked by registry policy"
        else:
            yanked_val = False
        files.append(
            {
                "filename": f"{norm.replace('-', '_')}-{ver.version}-py3-none-any.whl",
                "url": f"https://registry.anvilgit.local/pypi/packages/{norm}/{ver.version}/wheel.whl",
                "hashes": {"sha256": ver.digest_sha256 or ("0" * 64)},
                "size": ver.size_bytes,
                "yanked": yanked_val,
                "requires-python": ">=3.10",
            }
        )
    return {"meta": {"api-version": "1.1"}, "name": norm, "files": files}


def build_npm_packument(package: PackageRecord, versions: Sequence[PackageVersion]) -> dict[str, Any]:
    """Render npm registry packument metadata covering dist-tags and integrity hashes."""
    norm, _, _ = normalize_package_name("npm", package.name)
    ver_map: dict[str, Any] = {}
    for ver in versions:
        integrity = ""
        if _SHA256_HEX_RE.match((ver.digest_sha256 or "").lower()):
            integrity = compute_sri_sha256(ver.digest_sha256.lower())
        ver_map[ver.version] = {
            "name": norm,
            "version": ver.version,
            "dist": {
                "tarball": f"https://registry.anvilgit.local/npm/{norm}/-/{ver.version}.tgz",
                "integrity": integrity,
                "unpackedSize": ver.size_bytes,
            },
            "deprecated": "Version yanked" if ver.is_yanked else None,
        }
    return {
        "name": norm,
        "description": package.description,
        "dist-tags": {"latest": package.latest_version},
        "versions": ver_map,
    }


def build_oci_manifest_stub(package: PackageRecord, version: PackageVersion) -> dict[str, Any]:
    """Render OCI v1.1 image manifest descriptor for container packages."""
    digest = version.digest_sha256 if _SHA256_HEX_RE.match((version.digest_sha256 or "").lower()) else hashlib.sha256(f"{package.name}:{version.version}".encode("utf-8")).hexdigest()
    return {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": {
            "mediaType": "application/vnd.oci.image.config.v1+json",
            "digest": f"sha256:{digest}",
            "size": max(512, version.size_bytes // 10),
        },
        "layers": [
            {
                "mediaType": "application/vnd.oci.image.layer.v1.tar+gzip",
                "digest": f"sha256:{digest}",
                "size": version.size_bytes,
            }
        ],
        "annotations": {
            "org.opencontainers.image.title": package.name,
            "org.opencontainers.image.version": version.version,
            "org.opencontainers.image.revision": version.commit_sha,
        },
    }


def evaluate_mirror_compliance(mirrors: Sequence[RepoMirror]) -> dict[str, Any]:
    """Batch-validate mirror URLs against SSRF rules and SLA freshness thresholds."""
    safe_count = 0
    blocked_urls: list[dict[str, str]] = []
    sla_breaches: list[str] = []
    for mir in mirrors:
        sla = evaluate_mirror_sla(mir)
        if sla["sla_breached"]:
            sla_breaches.append(mir.id)
        try:
            enforce_safe_url(mir.remote_url, allow_http=False if mir.provider == "github" else True)
            safe_count += 1
        except Exception as exc:
            blocked_urls.append({"mirror_id": mir.id, "provider": mir.provider, "error": str(exc)})
    return {
        "total_mirrors": len(mirrors),
        "ssrf_safe_count": safe_count,
        "ssrf_blocked_mirrors": blocked_urls,
        "sla_breach_ids": sla_breaches,
        "compliant": not blocked_urls and not sla_breaches,
    }


def simulate_mirror_backoff_schedule(base_interval_minutes: int = 15, *, max_attempts: int = 6) -> list[dict[str, Any]]:
    """Compute exponential backoff intervals for repeated mirror sync failures."""
    base = max(1, base_interval_minutes)
    schedule: list[dict[str, Any]] = []
    cumulative = 0
    for attempt in range(1, max(1, min(max_attempts, 10)) + 1):
        delay = min(1440, base * (2 ** (attempt - 1)))
        cumulative += delay
        schedule.append(
            {
                "attempt": attempt,
                "delay_minutes": delay,
                "cumulative_minutes": cumulative,
                "pause_mirror": attempt >= 6,
            }
        )
    return schedule
