"""Typed synchronous SDK resource for AnvilGit /api/v1/packages multi-ecosystem registry endpoints."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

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
    parse_semver_tuple,
)

EcosystemName = Literal["pypi", "oci", "npm", "cargo", "generic"]
PackageVisibility = Literal["private", "internal", "public"]

_SUPPORTED_ECOSYSTEMS: frozenset[str] = frozenset({"pypi", "oci", "npm", "cargo", "generic"})
_PEP503_SEP_RE = re.compile(r"[-_.]+")
_NPM_NAME_RE = re.compile(r"^(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]{0,213}$")
_OCI_NAME_RE = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)*$")
_CARGO_NAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{0,63}$")
_SHA256_RE = re.compile(r"^(?:sha256:)?([0-9a-fA-F]{64})$")
_CONSTRAINT_RE = re.compile(r"^(>=|<=|==|!=|>|<|\^|~)?\s*(.+)$")


def normalize_pep503_name(name: str) -> str:
    return _PEP503_SEP_RE.sub("-", str(name).strip().lower()).strip("-")


def validate_package_coordinate(ecosystem: str, name: str, version: str | None = None) -> tuple[bool, list[str]]:
    eco = str(ecosystem).strip().lower()
    raw_name = str(name).strip()
    errs: list[str] = []
    if eco not in _SUPPORTED_ECOSYSTEMS:
        errs.append(f"Unsupported ecosystem: {ecosystem!r}")
        return False, errs
    if not raw_name or ".." in raw_name:
        errs.append("Package name must be non-empty and free of traversal sequences")
        return False, errs
    if eco == "pypi":
        norm = normalize_pep503_name(raw_name)
        if not norm or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", norm):
            errs.append(f"Invalid PyPI distribution name: {raw_name!r}")
    elif eco == "npm":
        if not _NPM_NAME_RE.fullmatch(raw_name.lower()):
            errs.append(f"Invalid npm package name: {raw_name!r}")
    elif eco == "oci":
        if not _OCI_NAME_RE.fullmatch(raw_name.lower()):
            errs.append(f"Invalid OCI repository path: {raw_name!r}")
    elif eco == "cargo":
        if not _CARGO_NAME_RE.fullmatch(raw_name):
            errs.append(f"Invalid Cargo crate name: {raw_name!r}")
    if version is not None and version.strip() and parse_semver_tuple(version) is None:
        errs.append(f"Version {version!r} is not valid SemVer")
    return (not errs, errs)


def parse_sha256_digest(raw_digest: str) -> str | None:
    match = _SHA256_RE.fullmatch(str(raw_digest or "").strip())
    return match.group(1).lower() if match else None


def version_satisfies_constraint(version: str, constraint: str) -> bool:
    v_tuple = parse_semver_tuple(version)
    if v_tuple is None:
        return False
    for raw_clause in str(constraint or "").split(","):
        clause = raw_clause.strip()
        if not clause or clause == "*":
            continue
        match = _CONSTRAINT_RE.match(clause)
        if not match:
            return False
        op = match.group(1) or "=="
        target = parse_semver_tuple(match.group(2).strip())
        if target is None:
            return False
        v_core = v_tuple[:3]
        t_core = target[:3]
        if op == "==" and v_core != t_core:
            return False
        elif op == "!=" and v_core == t_core:
            return False
        elif op == ">=" and v_tuple < target:
            return False
        elif op == "<=" and v_tuple > target:
            return False
        elif op == ">" and v_tuple <= target:
            return False
        elif op == "<" and v_tuple >= target:
            return False
        elif op == "^":
            if v_tuple < target:
                return False
            if target[0] > 0 and v_tuple[0] != target[0]:
                return False
            if target[0] == 0 and target[1] > 0 and v_tuple[:2] != target[:2]:
                return False
            if target[0] == 0 and target[1] == 0 and v_tuple[:3] != target[:3]:
                return False
        elif op == "~":
            if v_tuple < target or v_tuple[:2] != target[:2]:
                return False
    return True


def select_latest_compatible_version(
    versions: Sequence[str],
    constraint: str = "*",
    *,
    include_prerelease: bool = False,
) -> str | None:
    eligible: list[tuple[tuple[int, int, int, int, str], str]] = []
    for raw in versions:
        parsed = parse_semver_tuple(raw)
        if parsed is None:
            continue
        if not include_prerelease and parsed[3] == 0:
            continue
        if version_satisfies_constraint(raw, constraint):
            eligible.append((parsed, raw))
    if not eligible:
        return None
    eligible.sort(key=lambda pair: pair[0], reverse=True)
    return eligible[0][1]


@dataclass(slots=True)
class DependencyRequirement:
    ecosystem: str
    name: str
    constraint: str = "*"
    optional: bool = False

    @property
    def coordinate_key(self) -> str:
        norm_name = normalize_pep503_name(self.name) if self.ecosystem.lower() == "pypi" else self.name.lower()
        return f"{self.ecosystem.lower()}:{norm_name}"


@dataclass(slots=True)
class PackageRecordModel:
    id: str
    org_id: str = ""
    repo_id: str = ""
    ecosystem: str = "pypi"
    name: str = ""
    latest_version: str = ""
    visibility: str = "private"
    downloads: int = 0
    description: str = ""
    license_spdx: str = ""
    yanked_count: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def canonical_name(self) -> str:
        return normalize_pep503_name(self.name) if self.ecosystem.lower() == "pypi" else self.name.lower()

    @property
    def coordinate(self) -> str:
        ver = f"@{self.latest_version}" if self.latest_version else ""
        return f"{self.ecosystem}:{self.canonical_name}{ver}"

    @property
    def is_public(self) -> bool:
        return self.visibility.lower() == "public"

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> PackageRecordModel:
        return cls(
            id=str(data.get("id") or ""),
            org_id=str(data.get("org_id") or ""),
            repo_id=str(data.get("repo_id") or ""),
            ecosystem=str(data.get("ecosystem") or "pypi").lower(),
            name=str(data.get("name") or ""),
            latest_version=str(data.get("latest_version") or data.get("version") or ""),
            visibility=str(data.get("visibility") or "private").lower(),
            downloads=coerce_int(data.get("downloads", data.get("download_count")), 0),
            description=str(data.get("description") or ""),
            license_spdx=str(data.get("license_spdx") or data.get("license") or ""),
            yanked_count=coerce_int(data.get("yanked_count"), 0),
            raw=dict(data),
        )


@dataclass(slots=True)
class PackageVersionEntry:
    id: str
    version: str
    sha256: str = ""
    size_bytes: int = 0
    yanked: bool = False
    is_latest: bool = False
    prerelease: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def semver_key(self) -> tuple[int, int, int, int, str]:
        return parse_semver_tuple(self.version) or (0, 0, 0, 0, self.version)

    @property
    def size_kib(self) -> float:
        return round(self.size_bytes / 1024.0, 2)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> PackageVersionEntry:
        ver = str(data.get("version") or "")
        parsed = parse_semver_tuple(ver)
        is_pre = coerce_bool(data.get("prerelease"), bool(parsed and parsed[3] == 0))
        return cls(
            id=str(data.get("id") or ""),
            version=ver,
            sha256=parse_sha256_digest(str(data.get("sha256") or data.get("digest") or "")) or "",
            size_bytes=coerce_int(data.get("size_bytes"), 0),
            yanked=coerce_bool(data.get("yanked", data.get("is_yanked")), False),
            is_latest=coerce_bool(data.get("is_latest"), False),
            prerelease=is_pre,
            raw=dict(data),
        )


def detect_dependency_conflicts(
    requirements: Sequence[DependencyRequirement],
    available_versions: Mapping[str, Sequence[str]],
) -> dict[str, Any]:
    grouped: dict[str, list[DependencyRequirement]] = {}
    for req in requirements:
        grouped.setdefault(req.coordinate_key, []).append(req)
    resolved: dict[str, str] = {}
    conflicts: list[dict[str, Any]] = []
    for coord, reqs in sorted(grouped.items()):
        candidates = list(available_versions.get(coord, []))
        matching = [
            ver for ver in candidates
            if parse_semver_tuple(ver) is not None and all(version_satisfies_constraint(ver, r.constraint) for r in reqs)
        ]
        if not matching:
            conflicts.append(
                {
                    "coordinate": coord,
                    "constraints": [r.constraint for r in reqs],
                    "available_count": len(candidates),
                }
            )
            continue
        matching.sort(key=lambda v: parse_semver_tuple(v) or (0, 0, 0, 0, ""), reverse=True)
        resolved[coord] = matching[0]
    return {
        "resolved": resolved,
        "conflicts": conflicts,
        "satisfiable": not conflicts,
    }


def summarize_ecosystem_portfolio(packages: Sequence[PackageRecordModel]) -> dict[str, Any]:
    by_eco: Counter[str] = Counter()
    by_vis: Counter[str] = Counter()
    downloads_by_eco: dict[str, int] = {}
    for pkg in packages:
        by_eco[pkg.ecosystem] += 1
        by_vis[pkg.visibility] += 1
        downloads_by_eco[pkg.ecosystem] = downloads_by_eco.get(pkg.ecosystem, 0) + pkg.downloads
    top = sorted(packages, key=lambda p: (-p.downloads, p.name))[:5]
    return {
        "total_packages": len(packages),
        "total_downloads": sum(p.downloads for p in packages),
        "by_ecosystem": dict(by_eco),
        "by_visibility": dict(by_vis),
        "downloads_by_ecosystem": downloads_by_eco,
        "top_packages": [{"coordinate": p.coordinate, "downloads": p.downloads} for p in top],
    }


def build_install_command(pkg: PackageRecordModel, *, registry_host: str = "127.0.0.1:8930", version: str | None = None) -> str:
    ver = (version or pkg.latest_version).strip()
    if pkg.ecosystem == "pypi":
        pin = f"=={ver}" if ver else ""
        return f"pip install --index-url http://{registry_host}/api/v1/packages/ecosystems/pypi/simple {pkg.canonical_name}{pin}"
    if pkg.ecosystem == "npm":
        pin = f"@{ver}" if ver else ""
        return f"npm install --registry=http://{registry_host}/api/v1/packages/ecosystems/npm {pkg.name}{pin}"
    if pkg.ecosystem == "oci":
        tag = f":{ver}" if ver else ":latest"
        return f"docker pull {registry_host}/{pkg.name}{tag}"
    if pkg.ecosystem == "cargo":
        return f"cargo add {pkg.name}" + (f"@{ver}" if ver else "")
    return f"curl -fsSL http://{registry_host}/api/v1/packages/{pkg.id}/install-info"


class PackagesResource(BaseSyncResource[PackageRecordModel]):
    """Typed client for AnvilGit PyPI/OCI/npm/Cargo/generic package registry operations."""

    resource_path = "/api/v1/packages"
    resource_name = "package"
    model_factory = staticmethod(PackageRecordModel.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        org_id: str | None = None,
        ecosystem: str | None = None,
        visibility: str | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        params = (
            FilterBuilder()
            .eq("org_id", org_id)
            .eq("ecosystem", ecosystem)
            .eq("visibility", visibility)
            .search(query)
            .build()
        )
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def list_typed(self, *, ecosystem: str | None = None) -> list[PackageRecordModel]:
        return [PackageRecordModel.from_payload(r) for r in self._iter_raw_all(page_size=100, params=compact_dict({"ecosystem": ecosystem}))]

    def get(self, package_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get_item(package_id))

    def get_typed(self, package_id: str) -> PackageRecordModel:
        return PackageRecordModel.from_payload(self.get(package_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        body = dict(payload or {})
        if body.get("ecosystem") and body.get("name"):
            ok, errs = validate_package_coordinate(str(body["ecosystem"]), str(body["name"]), body.get("latest_version"))
            if not ok:
                raise ValueError("; ".join(errs))
        return self._expect_dict(self._post("", body=body))

    def update(self, package_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        return self._expect_dict(self._patch_item(package_id, "", body=dict(changes)))

    def delete(self, package_id: str) -> dict[str, Any]:
        return self._expect_dict(self._delete_item(package_id))

    def ecosystem_packages(self, ecosystem: EcosystemName) -> list[dict[str, Any]]:
        return self._expect_list(self._get(f"ecosystems/{ecosystem}"))

    def ecosystem_simple_index(self, ecosystem: EcosystemName) -> Any:
        return self._get(f"ecosystems/{ecosystem}/simple")

    def enums(self) -> dict[str, Any]:
        return self._expect_dict(self._get("enums"))

    def stats(self) -> dict[str, Any]:
        return self._expect_dict(self._get("stats"))

    def top_downloads(self, *, limit: int = 10) -> list[dict[str, Any]]:
        return self._expect_list(self._get("top-downloads", params={"limit": max(1, min(100, limit))}))

    def version_matrix(self) -> dict[str, Any]:
        return self._expect_dict(self._get("version-matrix"))

    def validate_coordinate(self, ecosystem: str, name: str, *, version: str | None = None) -> ValidationReport:
        body = compact_dict({"ecosystem": ecosystem, "name": name, "version": version})
        return ValidationReport.from_payload(f"{ecosystem}:{name}", self._post("validate-coordinate", body=body))

    def resolve_dependencies(self, requirements: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        return self._expect_dict(self._post("resolve-dependencies", body={"dependencies": [dict(r) for r in requirements]}))

    def bulk_visibility(self, package_ids: Sequence[str], visibility: PackageVisibility) -> BulkOperationReport:
        body = {"package_ids": list(package_ids), "visibility": visibility}
        return self._bulk_post("bulk-visibility", "package_bulk_visibility", body, requested_count=len(package_ids))

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        return self._export_artifact("export.csv", fmt="csv")

    def record_download(self, package_id: str, *, version: str | None = None) -> dict[str, Any]:
        return self._expect_dict(self._post_item(package_id, "download", body=compact_dict({"version": version})))

    def install_info(self, package_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get_item(package_id, "install-info"))

    def npm_metadata(self, package_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get_item(package_id, "npm-metadata"))

    def oci_manifest(self, package_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get_item(package_id, "oci-manifest"))

    def pypi_simple(self, package_id: str) -> Any:
        return self._get_item(package_id, "pypi-simple")

    def sync_latest(self, package_id: str) -> dict[str, Any]:
        return self._expect_dict(self._post_item(package_id, "sync-latest", body={}))

    def versions(self, package_id: str) -> list[PackageVersionEntry]:
        raw = self._expect_list(self._get_item(package_id, "versions"))
        items = [PackageVersionEntry.from_payload(r) for r in raw]
        items.sort(key=lambda entry: entry.semver_key, reverse=True)
        return items

    def set_visibility(self, package_id: str, visibility: PackageVisibility) -> dict[str, Any]:
        return self._expect_dict(self._post_item(package_id, "visibility", body={"visibility": visibility}))

    def resolve_latest_version(
        self,
        package_id: str,
        constraint: str = "*",
        *,
        include_prerelease: bool = False,
    ) -> PackageVersionEntry | None:
        candidates = [v for v in self.versions(package_id) if not v.yanked]
        chosen = select_latest_compatible_version(
            [v.version for v in candidates],
            constraint,
            include_prerelease=include_prerelease,
        )
        if chosen is None:
            return None
        for entry in candidates:
            if entry.version == chosen:
                return entry
        return None

    def portfolio_summary(self) -> dict[str, Any]:
        return summarize_ecosystem_portfolio(self.list_typed())


_WHEEL_RE = re.compile(
    r"^(?P<dist>[A-Za-z0-9](?:[A-Za-z0-9._]*[A-Za-z0-9])?)-(?P<ver>[A-Za-z0-9_.!+]+)"
    r"(?:-(?P<build>[0-9][0-9A-Za-z.]*))?-(?P<py>[A-Za-z0-9_.]+)-(?P<abi>[A-Za-z0-9_.]+)-(?P<plat>[A-Za-z0-9_.]+)\.whl$"
)
_OCI_REF_RE = re.compile(
    r"^(?:(?P<registry>[a-zA-Z0-9.-]+(?::[0-9]+)?)/)?(?P<repo>[a-z0-9]+(?:[._-][a-z0-9]+)*(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)*)"
    r"(?::(?P<tag>[A-Za-z0-9_][A-Za-z0-9._-]{0,127}))?(?:@(?P<digest>sha256:[0-9a-fA-F]{64}))?$"
)


@dataclass(slots=True)
class PypiWheelInfo:
    filename: str
    distribution: str
    normalized_name: str
    version: str
    build_tag: str | None
    python_tag: str
    abi_tag: str
    platform_tag: str

    @property
    def is_pure_python(self) -> bool:
        return "none" in self.abi_tag and "any" in self.platform_tag


def parse_wheel_filename(filename: str) -> PypiWheelInfo | None:
    base = str(filename or "").rsplit("/", 1)[-1].strip()
    match = _WHEEL_RE.fullmatch(base)
    if not match:
        return None
    dist = match.group("dist")
    return PypiWheelInfo(
        filename=base,
        distribution=dist,
        normalized_name=normalize_pep503_name(dist),
        version=match.group("ver"),
        build_tag=match.group("build"),
        python_tag=match.group("py"),
        abi_tag=match.group("abi"),
        platform_tag=match.group("plat"),
    )


def parse_oci_reference(reference: str) -> dict[str, str | None] | None:
    text = str(reference or "").strip()
    match = _OCI_REF_RE.fullmatch(text)
    if not match:
        return None
    return {
        "registry": match.group("registry"),
        "repository": match.group("repo"),
        "tag": match.group("tag") or ("latest" if not match.group("digest") else None),
        "digest": match.group("digest").lower() if match.group("digest") else None,
    }


def parse_npm_package_name(name: str) -> tuple[str | None, str] | None:
    text = str(name or "").strip().lower()
    if not _NPM_NAME_RE.fullmatch(text):
        return None
    if text.startswith("@"):
        scope, pkg = text.split("/", 1)
        return scope, pkg
    return None, text


def build_pep503_simple_html(package_name: str, entries: Sequence[PackageVersionEntry], *, base_url: str = "") -> str:
    norm = normalize_pep503_name(package_name)
    lines = ["<!DOCTYPE html>", "<html><head><title>Links for " + norm + "</title></head><body>", f"<h1>Links for {norm}</h1>"]
    prefix = base_url.rstrip("/")
    for entry in entries:
        if entry.yanked:
            continue
        ver_file = f"{norm.replace('-', '_')}-{entry.version}-py3-none-any.whl"
        frag = f"#sha256={entry.sha256}" if entry.sha256 else ""
        href = f"{prefix}/files/{norm}/{ver_file}{frag}" if prefix else f"{ver_file}{frag}"
        lines.append(f'<a href="{href}">{ver_file}</a><br/>')
    lines.append("</body></html>")
    return "\n".join(lines)


def plan_topological_install_order(
    graph: Mapping[str, Sequence[str]],
) -> tuple[bool, list[str]]:
    indegree: dict[str, int] = {}
    dependents: dict[str, list[str]] = {}
    for pkg, deps in graph.items():
        indegree.setdefault(pkg, 0)
        dependents.setdefault(pkg, [])
        for dep in deps:
            indegree.setdefault(dep, 0)
            dependents.setdefault(dep, []).append(pkg)
            indegree[pkg] += 1
    ready = sorted(node for node, deg in indegree.items() if deg == 0)
    order: list[str] = []
    while ready:
        current = ready.pop(0)
        order.append(current)
        for nxt in sorted(dependents.get(current, [])):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                ready.append(nxt)
        ready.sort()
    return (len(order) == len(indegree), order if len(order) == len(indegree) else [])


def audit_version_hygiene(entries: Sequence[PackageVersionEntry]) -> dict[str, Any]:
    yanked = [e.version for e in entries if e.yanked]
    missing_digest = [e.version for e in entries if not e.sha256]
    prereleases = [e.version for e in entries if e.prerelease]
    latest_flags = [e.version for e in entries if e.is_latest]
    return {
        "total_versions": len(entries),
        "yanked_versions": yanked,
        "missing_sha256_versions": missing_digest,
        "prerelease_versions": prereleases,
        "latest_marked_versions": latest_flags,
        "latest_is_yanked": any(e.is_latest and e.yanked for e in entries),
        "integrity_ratio": round((len(entries) - len(missing_digest)) / len(entries), 4) if entries else 1.0,
    }


def diff_version_metadata(left: PackageVersionEntry, right: PackageVersionEntry) -> dict[str, Any]:
    return {
        "from_version": left.version,
        "to_version": right.version,
        "semver_upgrade": right.semver_key > left.semver_key,
        "size_delta_bytes": right.size_bytes - left.size_bytes,
        "digest_changed": left.sha256 != right.sha256,
        "yank_changed": left.yanked != right.yanked,
        "prerelease_changed": left.prerelease != right.prerelease,
    }


def classify_license_compatibility(spdx_expression: str) -> dict[str, Any]:
    expr = str(spdx_expression or "").strip()
    upper = expr.upper()
    strong_copyleft = ("AGPL", "GPL-3", "GPL-2", "SSPL")
    permissive = ("APACHE-2.0", "MIT", "BSD-2-CLAUSE", "BSD-3-CLAUSE", "ISC", "MPL-2.0")
    if any(tok in upper for tok in strong_copyleft):
        tier = "restricted_copyleft"
    elif any(tok in upper for tok in permissive):
        tier = "permissive"
    elif not expr:
        tier = "missing"
    else:
        tier = "review_required"
    return {"expression": expr, "tier": tier, "requires_legal_review": tier in {"restricted_copyleft", "missing", "review_required"}}
