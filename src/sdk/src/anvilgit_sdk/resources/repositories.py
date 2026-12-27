"""Typed synchronous SDK resource for AnvilGit /api/v1/repositories endpoints."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from ..pagination import Page, SyncPaginator
from .base import (
    BaseSyncResource,
    BulkOperationReport,
    ExportArtifact,
    FilterBuilder,
    ValidationReport,
    coerce_bool,
    coerce_int,
    compact_dict,
    deterministic_idempotency_key,
    iter_chunked,
    validate_slug_value,
)

RepoVisibility = Literal["private", "internal", "public"]
HashAlgorithm = Literal["sha1", "sha256"]

_RESERVED_REPO_SLUGS: frozenset[str] = frozenset(
    {
        "admin",
        "api",
        "assets",
        "git",
        "health",
        "metrics",
        "new",
        "organizations",
        "ready",
        "settings",
        "static",
        "system",
    }
)
_GIT_SSH_RE = re.compile(r"^git@[^:]+:([^/]+)/([^/]+?)(?:\.git)?$")


@dataclass(slots=True)
class RepositoryRecord:
    """Typed representation of an AnvilGit repository record."""

    id: str
    org_id: str = ""
    org_slug: str = "anvil-labs"
    slug: str = ""
    name: str = ""
    description: str = ""
    default_branch: str = "main"
    visibility: str = "private"
    hash_algorithm: str = "sha1"
    is_archived: bool = False
    is_bare_initialized: bool = False
    clone_url: str = ""
    disk_bytes: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def full_name(self) -> str:
        return f"{self.org_slug}/{self.slug}" if self.slug else self.id

    @property
    def bare_git_path(self) -> str:
        return f"/git/{self.org_slug}/{self.slug}.git"

    @property
    def is_private(self) -> bool:
        return self.visibility.lower() == "private"

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> RepositoryRecord:
        slug = str(data.get("slug") or "")
        org_slug = str(data.get("org_slug") or "anvil-labs")
        return cls(
            id=str(data.get("id") or ""),
            org_id=str(data.get("org_id") or ""),
            org_slug=org_slug,
            slug=slug,
            name=str(data.get("name") or slug),
            description=str(data.get("description") or ""),
            default_branch=str(data.get("default_branch") or "main"),
            visibility=str(data.get("visibility") or "private"),
            hash_algorithm=str(data.get("hash_algorithm") or "sha1"),
            is_archived=coerce_bool(data.get("is_archived"), False),
            is_bare_initialized=coerce_bool(data.get("is_bare_initialized", data.get("bare_initialized")), False),
            clone_url=str(data.get("clone_url") or f"/git/{org_slug}/{slug}.git"),
            disk_bytes=coerce_int(data.get("disk_bytes", data.get("size_bytes")), 0),
            raw=dict(data),
        )


@dataclass(slots=True)
class CloneDescriptor:
    """Smart HTTP and CLI clone metadata for a repository."""

    repo_id: str
    http_url: str
    default_branch: str = "main"
    smart_http_enabled: bool = True
    lfs_enabled: bool = False
    protocols: list[str] = field(default_factory=lambda: ["http", "smart-http"])

    def git_clone_command(self, *, destination: str | None = None, shallow_depth: int | None = None) -> str:
        parts = ["git", "clone"]
        if shallow_depth is not None and shallow_depth >= 1:
            parts.extend(["--depth", str(int(shallow_depth))])
        if self.default_branch:
            parts.extend(["--branch", self.default_branch])
        parts.append(self.http_url)
        if destination and destination.strip():
            parts.append(destination.strip())
        return " ".join(parts)

    @classmethod
    def from_payload(cls, repo_id: str, data: Mapping[str, Any]) -> CloneDescriptor:
        url = str(data.get("clone_url") or data.get("http_url") or data.get("url") or "")
        protos = data.get("protocols")
        proto_list = [str(p) for p in protos] if isinstance(protos, list) else ["http", "smart-http"]
        return cls(
            repo_id=repo_id,
            http_url=url,
            default_branch=str(data.get("default_branch") or "main"),
            smart_http_enabled=coerce_bool(data.get("smart_http_enabled"), True),
            lfs_enabled=coerce_bool(data.get("lfs_enabled"), False),
            protocols=proto_list,
        )


@dataclass(slots=True)
class DiskUsageReport:
    """Bare repository storage footprint and object counts."""

    repo_id: str
    total_bytes: int = 0
    loose_objects: int = 0
    pack_count: int = 0
    ref_count: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def total_mib(self) -> float:
        return round(self.total_bytes / (1024 * 1024), 4)

    @property
    def needs_repack(self) -> bool:
        return self.loose_objects >= 500 or self.pack_count >= 10

    @classmethod
    def from_payload(cls, repo_id: str, data: Mapping[str, Any]) -> DiskUsageReport:
        return cls(
            repo_id=repo_id,
            total_bytes=coerce_int(data.get("total_bytes", data.get("disk_bytes", data.get("size_bytes"))), 0),
            loose_objects=coerce_int(data.get("loose_objects", data.get("object_count")), 0),
            pack_count=coerce_int(data.get("pack_count"), 0),
            ref_count=coerce_int(data.get("ref_count"), 0),
            raw=dict(data),
        )


@dataclass(slots=True)
class ObjectVerificationResult:
    """Outcome of POST /api/v1/repositories/{repo_id}/verify-objects."""

    repo_id: str
    ok: bool
    checked_objects: int = 0
    corrupt_objects: list[str] = field(default_factory=list)
    missing_objects: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, repo_id: str, data: Mapping[str, Any]) -> ObjectVerificationResult:
        corrupt = [str(x) for x in (data.get("corrupt_objects") or [])]
        missing = [str(x) for x in (data.get("missing_objects") or [])]
        ok = coerce_bool(data.get("ok", data.get("valid")), not corrupt and not missing)
        return cls(
            repo_id=repo_id,
            ok=ok,
            checked_objects=coerce_int(data.get("checked_objects", data.get("checked")), 0),
            corrupt_objects=corrupt,
            missing_objects=missing,
            raw=dict(data),
        )


@dataclass(slots=True)
class RepoCreateSpec:
    """Typed creation payload builder with local slug and branch validation."""

    slug: str
    name: str | None = None
    org_id: str | None = None
    description: str = ""
    visibility: RepoVisibility = "private"
    default_branch: str = "main"
    hash_algorithm: HashAlgorithm = "sha1"
    init_bare: bool = True

    def to_payload(self) -> dict[str, Any]:
        safe_slug = validate_slug_value(self.slug, label="repository slug")
        if safe_slug.lower() in _RESERVED_REPO_SLUGS:
            raise ValueError(f"Repository slug {safe_slug!r} is reserved by AnvilGit")
        if self.visibility not in {"private", "internal", "public"}:
            raise ValueError(f"Unsupported visibility: {self.visibility!r}")
        if self.hash_algorithm not in {"sha1", "sha256"}:
            raise ValueError(f"Unsupported hash algorithm: {self.hash_algorithm!r}")
        return compact_dict(
            {
                "slug": safe_slug,
                "name": (self.name or safe_slug).strip(),
                "org_id": self.org_id,
                "description": self.description.strip(),
                "visibility": self.visibility,
                "default_branch": self.default_branch.strip() or "main",
                "hash_algorithm": self.hash_algorithm,
                "init_bare": self.init_bare,
            }
        )


def parse_repo_remote(remote_url: str) -> tuple[str, str] | None:
    """Extract (org_slug, repo_slug) from an AnvilGit HTTP or SSH remote URL."""
    cleaned = str(remote_url).strip()
    ssh_match = _GIT_SSH_RE.match(cleaned)
    if ssh_match:
        return ssh_match.group(1), ssh_match.group(2)
    marker = "/git/"
    if marker in cleaned:
        tail = cleaned.split(marker, 1)[1].split("?", 1)[0].strip("/")
        parts = tail.split("/")
        if len(parts) >= 2:
            repo_part = parts[1][:-4] if parts[1].endswith(".git") else parts[1]
            return parts[0], repo_part
    return None


def suggest_safe_repo_slug(display_name: str) -> str:
    """Convert an arbitrary display name into a valid AnvilGit repository slug."""
    lowered = str(display_name).strip().lower()
    normalized = re.sub(r"[^a-z0-9._-]+", "-", lowered).strip("-._")
    if not normalized:
        normalized = "repo"
    if normalized in _RESERVED_REPO_SLUGS:
        normalized = f"{normalized}-repo"
    return normalized[:64]


class RepositoriesResource(BaseSyncResource[RepositoryRecord]):
    """Typed client for AnvilGit repository lifecycle, bare storage, refs, and tree browsing."""

    resource_path = "/api/v1/repositories"
    resource_name = "repository"
    model_factory = staticmethod(RepositoryRecord.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        org_id: str | None = None,
        visibility: str | None = None,
        archived: bool | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List repositories using offset pagination and domain filters."""
        params = (
            FilterBuilder()
            .eq("org_id", org_id)
            .eq("visibility", visibility)
            .flag("is_archived", archived)
            .search(query)
            .build()
        )
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def list_typed(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        org_id: str | None = None,
        visibility: str | None = None,
    ) -> list[RepositoryRecord]:
        """Return repositories decoded as typed RepositoryRecord objects."""
        page_obj = self.list(page=page, page_size=page_size, org_id=org_id, visibility=visibility)
        return [RepositoryRecord.from_payload(row) for row in page_obj.items]

    def iter_all(
        self,
        *,
        page_size: int = 50,
        org_id: str | None = None,
        visibility: str | None = None,
    ) -> SyncPaginator[dict[str, Any]]:
        """Stream every repository record across all pages."""
        params = FilterBuilder().eq("org_id", org_id).eq("visibility", visibility).build()
        return self._iter_raw_all(page_size=page_size, params=params)

    def get(self, repo_id: str) -> dict[str, Any]:
        """Fetch raw repository metadata by UUID."""
        return self._expect_dict(self._get_item(repo_id))

    def get_typed(self, repo_id: str) -> RepositoryRecord:
        """Fetch repository metadata decoded into RepositoryRecord."""
        return RepositoryRecord.from_payload(self.get(repo_id))

    def create(
        self,
        payload: Mapping[str, Any] | RepoCreateSpec | None = None,
        *,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Create a repository from a raw mapping or RepoCreateSpec."""
        body = payload.to_payload() if isinstance(payload, RepoCreateSpec) else dict(payload or {})
        idem = idempotency_key or (deterministic_idempotency_key("repo-create", body) if body.get("slug") else None)
        return self._expect_dict(self._post("", body=body, idempotency_key=idem))

    def update(self, repo_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable repository properties."""
        return self._expect_dict(self._patch_item(repo_id, "", body=dict(changes)))

    def delete(self, repo_id: str) -> dict[str, Any]:
        """Delete a repository record."""
        return self._expect_dict(self._delete_item(repo_id))

    def stats(self, *, org_id: str | None = None) -> dict[str, Any]:
        """Fetch repository aggregate statistics."""
        return self._expect_dict(self._get("stats", params=compact_dict({"org_id": org_id})))

    def summary(self) -> dict[str, Any]:
        """Fetch repository operational summary."""
        return self._expect_dict(self._get("summary"))

    def enums(self) -> dict[str, Any]:
        """Fetch canonical repository visibility/status enums."""
        return self._expect_dict(self._get("enums"))

    def validate_slug(self, slug: str, *, org_id: str | None = None) -> ValidationReport:
        """Validate repository slug availability and syntax on the server."""
        body = compact_dict({"slug": slug.strip(), "org_id": org_id})
        return ValidationReport.from_payload(slug, self._post("validate-slug", body=body))

    def validate_slug_locally(self, slug: str) -> ValidationReport:
        """Run offline slug checks without making an HTTP call."""
        reasons: list[str] = []
        raw = str(slug).strip()
        try:
            validate_slug_value(raw, label="repository slug")
        except ValueError as exc:
            reasons.append(str(exc))
        if raw.lower() in _RESERVED_REPO_SLUGS:
            reasons.append(f"Slug {raw!r} collides with a reserved route segment")
        if raw.lower().endswith(".git"):
            reasons.append("Slug should omit trailing '.git' suffix")
        return ValidationReport(valid=not reasons, subject=raw, reasons=reasons)

    def archive(self, repo_id: str, *, reason: str = "") -> dict[str, Any]:
        """Archive a repository into read-only retention mode."""
        return self._expect_dict(self._post_item(repo_id, "archive", body=compact_dict({"reason": reason or None})))

    def clone_info(self, repo_id: str) -> CloneDescriptor:
        """Retrieve Smart HTTP clone metadata for a repository."""
        data = self._expect_dict(self._get_item(repo_id, "clone-info"))
        return CloneDescriptor.from_payload(repo_id, data)

    def disk_stats(self, repo_id: str) -> DiskUsageReport:
        """Retrieve bare-repository disk usage and loose object counts."""
        data = self._expect_dict(self._get_item(repo_id, "disk-stats"))
        return DiskUsageReport.from_payload(repo_id, data)

    def init_bare(self, repo_id: str, *, hash_algorithm: HashAlgorithm | None = None) -> dict[str, Any]:
        """Initialize the on-disk bare Git repository layout via git_core/object_store."""
        body = compact_dict({"hash_algorithm": hash_algorithm})
        return self._expect_dict(self._post_item(repo_id, "init-bare", body=body))

    def list_refs(self, repo_id: str, *, prefix: str | None = None) -> list[dict[str, Any]]:
        """List Git refs advertised by the bare repository."""
        return self._expect_list(self._get_item(repo_id, "refs", params=compact_dict({"prefix": prefix})))

    def browse_tree(
        self,
        repo_id: str,
        *,
        ref: str = "HEAD",
        path: str = "",
        recursive: bool = False,
    ) -> dict[str, Any]:
        """Walk repository tree entries at a given ref and subdirectory."""
        query = FilterBuilder().eq("ref", ref).eq("path", path).flag("recursive", recursive).build()
        return self._expect_dict(self._get_item(repo_id, "tree", params=query))

    def verify_objects(self, repo_id: str, *, deep_check: bool = True) -> ObjectVerificationResult:
        """Verify SHA-1/SHA-256 object integrity across the repository store."""
        payload = self._expect_dict(
            self._post_item(repo_id, "verify-objects", body={"deep_check": deep_check})
        )
        return ObjectVerificationResult.from_payload(repo_id, payload)

    def bulk_create(self, specs: Sequence[Mapping[str, Any] | RepoCreateSpec]) -> BulkOperationReport:
        """Create multiple repositories in one batch call."""
        items = [s.to_payload() if isinstance(s, RepoCreateSpec) else dict(s) for s in specs]
        return self._bulk_post("bulk-create", "repo_bulk_create", {"items": items}, requested_count=len(items))

    def bulk_archive(self, repo_ids: Sequence[str], *, batch_size: int = 50) -> list[BulkOperationReport]:
        """Archive repositories in bounded chunks."""
        reports: list[BulkOperationReport] = []
        for chunk in iter_chunked(list(repo_ids), size=batch_size):
            reports.append(
                self._bulk_post("bulk-archive", "repo_bulk_archive", {"repo_ids": chunk}, requested_count=len(chunk))
            )
        return reports

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        """Export repositories through the canonical /export endpoint."""
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        """Download OWASP-safe CSV export of repositories."""
        return self._export_artifact("export/csv", fmt="csv")

    def export_json(self) -> ExportArtifact:
        """Download JSON export of repositories."""
        return self._export_artifact("export/json", fmt="json")

    def find_by_slug(self, slug: str, *, org_slug: str | None = None) -> RepositoryRecord | None:
        """Scan paginated repositories to locate a matching slug (and optional org)."""
        target = slug.strip().lower()
        target_org = org_slug.strip().lower() if org_slug else None
        for row in self.iter_all(page_size=100):
            rec = RepositoryRecord.from_payload(row)
            if rec.slug.lower() == target and (target_org is None or rec.org_slug.lower() == target_org):
                return rec
        return None

    def summarize_footprint(self, repo_ids: Iterable[str]) -> dict[str, Any]:
        """Aggregate disk usage across multiple repositories and flag repack candidates."""
        total_bytes = 0
        repack_needed: list[str] = []
        per_repo: list[dict[str, Any]] = []
        for rid in repo_ids:
            usage = self.disk_stats(rid)
            total_bytes += usage.total_bytes
            if usage.needs_repack:
                repack_needed.append(rid)
            per_repo.append(
                {
                    "repo_id": rid,
                    "total_bytes": usage.total_bytes,
                    "loose_objects": usage.loose_objects,
                    "pack_count": usage.pack_count,
                }
            )
        return {
            "repo_count": len(per_repo),
            "total_bytes": total_bytes,
            "total_mib": round(total_bytes / (1024 * 1024), 4),
            "repack_candidates": repack_needed,
            "repositories": per_repo,
        }

    def provision_and_verify(
        self,
        spec: RepoCreateSpec,
        *,
        verify_store: bool = True,
    ) -> tuple[RepositoryRecord, ObjectVerificationResult | None]:
        """Create a repository, ensure bare init, and optionally verify stored objects."""
        created = RepositoryRecord.from_payload(self.create(spec))
        if not created.is_bare_initialized and spec.init_bare:
            self.init_bare(created.id, hash_algorithm=spec.hash_algorithm)
        verification = self.verify_objects(created.id) if verify_store else None
        return created, verification


def build_git_remote_configs(
    repo: RepositoryRecord,
    *,
    base_url: str = "http://127.0.0.1:8930",
    remote_name: str = "origin",
) -> dict[str, Any]:
    clean_base = base_url.rstrip("/")
    http_url = f"{clean_base}{repo.bare_git_path}"
    return {
        "remote_name": remote_name,
        "http_url": http_url,
        "commands": {
            "add": f"git remote add {remote_name} {http_url}",
            "fetch": f"git fetch --prune {remote_name}",
            "push_default": f"git push -u {remote_name} {repo.default_branch}",
            "mirror_clone": f"git clone --mirror {http_url}",
        },
        "hash_algorithm": repo.hash_algorithm,
    }


def classify_repo_storage_tier(disk_bytes: int) -> str:
    mib = disk_bytes / (1024 * 1024)
    if mib >= 2048:
        return "xl_monorepo"
    if mib >= 512:
        return "large"
    if mib >= 64:
        return "medium"
    return "compact"


def check_repo_policy_compliance(repo: RepositoryRecord) -> dict[str, Any]:
    issues: list[str] = []
    if not repo.slug:
        issues.append("missing_slug")
    if repo.is_archived and repo.default_branch == "":
        issues.append("archived_without_default_branch")
    if repo.visibility == "public" and not repo.description.strip():
        issues.append("public_repo_missing_description")
    if repo.hash_algorithm not in {"sha1", "sha256"}:
        issues.append(f"invalid_hash_algorithm:{repo.hash_algorithm}")
    return {
        "repo_id": repo.id,
        "full_name": repo.full_name,
        "compliant": not issues,
        "issues": issues,
        "storage_tier": classify_repo_storage_tier(repo.disk_bytes),
    }


def filter_repositories(
    repos: Sequence[RepositoryRecord],
    *,
    visibility: str | None = None,
    include_archived: bool = False,
    hash_algorithm: str | None = None,
    name_contains: str | None = None,
) -> list[RepositoryRecord]:
    needle = name_contains.strip().lower() if name_contains else None
    matched: list[RepositoryRecord] = []
    for repo in repos:
        if not include_archived and repo.is_archived:
            continue
        if visibility and repo.visibility.lower() != visibility.lower():
            continue
        if hash_algorithm and repo.hash_algorithm.lower() != hash_algorithm.lower():
            continue
        if needle and needle not in repo.full_name.lower() and needle not in repo.description.lower():
            continue
        matched.append(repo)
    return matched


def compute_org_repo_matrix(repos: Sequence[RepositoryRecord]) -> dict[str, Any]:
    by_vis: dict[str, int] = {}
    by_algo: dict[str, int] = {}
    archived = 0
    initialized = 0
    total_bytes = 0
    for repo in repos:
        by_vis[repo.visibility] = by_vis.get(repo.visibility, 0) + 1
        by_algo[repo.hash_algorithm] = by_algo.get(repo.hash_algorithm, 0) + 1
        if repo.is_archived:
            archived += 1
        if repo.is_bare_initialized:
            initialized += 1
        total_bytes += repo.disk_bytes
    return {
        "total_repos": len(repos),
        "archived_count": archived,
        "bare_initialized_count": initialized,
        "total_disk_bytes": total_bytes,
        "by_visibility": by_vis,
        "by_hash_algorithm": by_algo,
    }
