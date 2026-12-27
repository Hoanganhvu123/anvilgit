"""Typed synchronous SDK resource for AnvilGit /api/v1/branches endpoints."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from ..pagination import Page
from .base import (
    BaseSyncResource,
    BulkOperationReport,
    ExportArtifact,
    FilterBuilder,
    coerce_bool,
    coerce_int,
    compact_dict,
    is_valid_hex_sha,
)

_FORBIDDEN_REF_TOKENS: tuple[str, ...] = ("..", "@{", "\\", " ", "~", "^", ":", "?", "*", "[")
_BRANCH_PREFIX_RE = re.compile(r"^(feat|fix|chore|refactor|docs|release|hotfix|agent)/")


@dataclass(slots=True)
class BranchRecord:
    """Typed model representing a Git branch stored in AnvilGit."""

    id: str
    repo_id: str = ""
    name: str = ""
    head_sha: str = ""
    is_default: bool = False
    is_protected: bool = False
    ahead_count: int = 0
    behind_count: int = 0
    last_author: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def short_sha(self) -> str:
        return self.head_sha[:10] if self.head_sha else ""

    @property
    def is_diverged(self) -> bool:
        return self.ahead_count > 0 and self.behind_count > 0

    @property
    def category(self) -> str:
        if self.is_default:
            return "default"
        match = _BRANCH_PREFIX_RE.match(self.name)
        return match.group(1) if match else "general"

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> BranchRecord:
        return cls(
            id=str(data.get("id") or ""),
            repo_id=str(data.get("repo_id") or ""),
            name=str(data.get("name") or ""),
            head_sha=str(data.get("head_sha") or data.get("commit_sha") or ""),
            is_default=coerce_bool(data.get("is_default"), False),
            is_protected=coerce_bool(data.get("is_protected"), False),
            ahead_count=coerce_int(data.get("ahead_count"), 0),
            behind_count=coerce_int(data.get("behind_count"), 0),
            last_author=str(data.get("last_author") or ""),
            raw=dict(data),
        )


@dataclass(slots=True)
class BranchComparison:
    """Comparison summary between two branches (ahead/behind/merge-base)."""

    base_ref: str
    head_ref: str
    ahead_by: int = 0
    behind_by: int = 0
    can_fast_forward: bool = False
    merge_base_sha: str = ""
    changed_files: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def relation(self) -> str:
        if self.ahead_by == 0 and self.behind_by == 0:
            return "identical"
        if self.behind_by == 0 and self.ahead_by > 0:
            return "ahead"
        if self.ahead_by == 0 and self.behind_by > 0:
            return "behind"
        return "diverged"

    @classmethod
    def from_payload(cls, base_ref: str, head_ref: str, data: Mapping[str, Any]) -> BranchComparison:
        files_raw = data.get("changed_files") or []
        files = [str(f) for f in files_raw] if isinstance(files_raw, list) else []
        behind = coerce_int(data.get("behind_by", data.get("behind")), 0)
        ahead = coerce_int(data.get("ahead_by", data.get("ahead")), 0)
        return cls(
            base_ref=str(data.get("base") or base_ref),
            head_ref=str(data.get("head") or head_ref),
            ahead_by=ahead,
            behind_by=behind,
            can_fast_forward=coerce_bool(data.get("can_fast_forward"), behind == 0),
            merge_base_sha=str(data.get("merge_base_sha") or data.get("merge_base") or ""),
            changed_files=files,
            raw=dict(data),
        )


@dataclass(slots=True)
class FastForwardPlan:
    """Simulation output for fast-forwarding target branch onto source branch."""

    allowed: bool
    source_branch: str
    target_branch: str
    commits_to_advance: int = 0
    blocking_reason: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> FastForwardPlan:
        return cls(
            allowed=coerce_bool(data.get("can_fast_forward", data.get("allowed")), False),
            source_branch=str(data.get("source_branch") or data.get("head") or ""),
            target_branch=str(data.get("target_branch") or data.get("base") or ""),
            commits_to_advance=coerce_int(data.get("commits_to_advance", data.get("ahead_by")), 0),
            blocking_reason=str(data.get("reason") or data.get("blocking_reason") or ""),
            raw=dict(data),
        )


def validate_branch_name(name: str) -> tuple[bool, str]:
    """Check Git branch name syntax locally before creating or renaming."""
    cleaned = str(name).strip()
    if not cleaned:
        return False, "Branch name cannot be empty"
    if cleaned.startswith(("/", ".")) or cleaned.endswith(("/", ".", ".lock")):
        return False, "Branch name cannot start/end with '/' or '.' or end with '.lock'"
    if "//" in cleaned:
        return False, "Branch name cannot contain consecutive slashes"
    for token in _FORBIDDEN_REF_TOKENS:
        if token in cleaned:
            return False, f"Branch name contains forbidden Git ref sequence {token!r}"
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        return False, "Branch name contains control characters"
    return True, "ok"


def group_branches_by_category(branches: Sequence[BranchRecord]) -> dict[str, list[BranchRecord]]:
    """Bucket BranchRecord objects by conventional prefix category."""
    buckets: dict[str, list[BranchRecord]] = {}
    for branch in branches:
        buckets.setdefault(branch.category, []).append(branch)
    for key in buckets:
        buckets[key].sort(key=lambda b: b.name)
    return buckets


class BranchesResource(BaseSyncResource[BranchRecord]):
    """Typed client for branch management, comparison, protection sync, and cleanup."""

    resource_path = "/api/v1/branches"
    resource_name = "branch"
    model_factory = staticmethod(BranchRecord.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        protected: bool | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List branches with optional repository, protection, and search filters."""
        params = FilterBuilder().eq("repo_id", repo_id).flag("is_protected", protected).search(query).build()
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def list_for_repo(self, repo_id: str, *, include_protected: bool = True) -> list[BranchRecord]:
        """Collect all branches belonging to a repository."""
        out: list[BranchRecord] = []
        for row in self._iter_raw_all(page_size=100, params={"repo_id": repo_id}):
            rec = BranchRecord.from_payload(row)
            if include_protected or not rec.is_protected:
                out.append(rec)
        return out

    def get(self, branch_id: str) -> dict[str, Any]:
        """Fetch raw branch payload by UUID."""
        return self._expect_dict(self._get_item(branch_id))

    def get_typed(self, branch_id: str) -> BranchRecord:
        """Fetch typed BranchRecord by UUID."""
        return BranchRecord.from_payload(self.get(branch_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Create a branch record, validating name and SHA syntax when supplied."""
        body = dict(payload or {})
        if "name" in body and body["name"]:
            ok, reason = validate_branch_name(str(body["name"]))
            if not ok:
                raise ValueError(reason)
        if "head_sha" in body and body["head_sha"] and not is_valid_hex_sha(str(body["head_sha"])):
            raise ValueError(f"Invalid Git SHA: {body['head_sha']!r}")
        return self._expect_dict(self._post("", body=body))

    def update(self, branch_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch branch attributes."""
        return self._expect_dict(self._patch_item(branch_id, "", body=dict(changes)))

    def delete(self, branch_id: str) -> dict[str, Any]:
        """Delete a branch record."""
        return self._expect_dict(self._delete_item(branch_id))

    def stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Retrieve branch aggregate metrics."""
        return self._expect_dict(self._get("stats", params=compact_dict({"repo_id": repo_id})))

    def summary(self) -> dict[str, Any]:
        """Retrieve branch health summary."""
        return self._expect_dict(self._get("summary"))

    def enums(self) -> dict[str, Any]:
        """Retrieve branch status and rule enums."""
        return self._expect_dict(self._get("enums"))

    def compare(
        self,
        base: str,
        head: str,
        *,
        repo_id: str | None = None,
    ) -> BranchComparison:
        """Compare base and head branches via GET /api/v1/branches/compare."""
        query = compact_dict({"base": base, "head": head, "repo_id": repo_id})
        data = self._expect_dict(self._get("compare", params=query))
        return BranchComparison.from_payload(base, head, data)

    def simulate_fast_forward(
        self,
        source_branch_id: str,
        target_branch_id: str,
    ) -> FastForwardPlan:
        """Dry-run fast-forward advancement between two branches."""
        payload = {"source_branch_id": source_branch_id, "target_branch_id": target_branch_id}
        data = self._expect_dict(self._post("simulate-ff", body=payload))
        return FastForwardPlan.from_payload(data)

    def fast_forward_check(self, branch_id: str, *, target_sha: str | None = None) -> FastForwardPlan:
        """Check whether a specific branch can fast-forward cleanly."""
        body = compact_dict({"target_sha": target_sha})
        return FastForwardPlan.from_payload(self._expect_dict(self._post_item(branch_id, "fast-forward-check", body=body)))

    def protect(
        self,
        branch_id: str,
        *,
        required_approvals: int = 1,
        block_force_push: bool = True,
    ) -> dict[str, Any]:
        """Enable protection policy on a branch."""
        body = {"required_approvals": max(0, required_approvals), "block_force_push": block_force_push}
        return self._expect_dict(self._post_item(branch_id, "protect", body=body))

    def unprotect(self, branch_id: str, *, reason: str = "") -> dict[str, Any]:
        """Disable protection policy on a branch."""
        return self._expect_dict(self._post_item(branch_id, "unprotect", body=compact_dict({"reason": reason or None})))

    def rename(self, branch_id: str, new_name: str) -> dict[str, Any]:
        """Rename a branch after validating Git ref format."""
        ok, reason = validate_branch_name(new_name)
        if not ok:
            raise ValueError(reason)
        return self._expect_dict(self._post_item(branch_id, "rename", body={"new_name": new_name.strip()}))

    def set_default(self, branch_id: str) -> dict[str, Any]:
        """Promote a branch to repository default branch."""
        return self._expect_dict(self._post_item(branch_id, "set-default", body={}))

    def bulk_create(self, items: Sequence[Mapping[str, Any]]) -> BulkOperationReport:
        """Batch-create multiple branches."""
        return self._bulk_post("bulk-create", "branch_bulk_create", {"items": [dict(i) for i in items]}, requested_count=len(items))

    def bulk_protect(self, branch_ids: Sequence[str], *, protected: bool = True) -> BulkOperationReport:
        """Toggle protection across multiple branch UUIDs."""
        payload = {"branch_ids": list(branch_ids), "is_protected": protected}
        return self._bulk_post("bulk-protect", "branch_bulk_protect", payload, requested_count=len(branch_ids))

    def bulk_cleanup(
        self,
        *,
        repo_id: str | None = None,
        stale_days: int = 30,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Plan or execute stale unprotected branch cleanup."""
        body = compact_dict({"repo_id": repo_id, "stale_days": max(1, stale_days), "dry_run": dry_run})
        return self._expect_dict(self._post("bulk-cleanup", body=body))

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        """Export branches via /api/v1/branches/export."""
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        """Download OWASP-safe CSV branch export."""
        return self._export_artifact("export/csv", fmt="csv")

    def export_json(self) -> ExportArtifact:
        """Download JSON branch export."""
        return self._export_artifact("export/json", fmt="json")

    def protection_audit(self, repo_id: str) -> dict[str, Any]:
        """Compute protection coverage breakdown for a repository's branches."""
        records = self.list_for_repo(repo_id, include_protected=True)
        protected = [b.name for b in records if b.is_protected]
        defaults = [b.name for b in records if b.is_default]
        unprotected_defaults = [name for name in defaults if name not in protected]
        ratio = round(len(protected) / len(records), 4) if records else 0.0
        return {
            "repo_id": repo_id,
            "total_branches": len(records),
            "protected_count": len(protected),
            "protection_ratio": ratio,
            "unprotected_default_branches": unprotected_defaults,
            "categories": {cat: len(items) for cat, items in group_branches_by_category(records).items()},
        }

    def ensure_protected_default(self, repo_id: str) -> list[str]:
        """Protect any default branch lacking active protection and return updated IDs."""
        updated: list[str] = []
        for branch in self.list_for_repo(repo_id, include_protected=True):
            if branch.is_default and not branch.is_protected:
                self.protect(branch.id, required_approvals=1, block_force_push=True)
                updated.append(branch.id)
        return updated

    def compare_many_against_default(self, repo_id: str, default_name: str = "main") -> list[BranchComparison]:
        """Compare every non-default branch against the repository's default branch."""
        comparisons: list[BranchComparison] = []
        for branch in self.list_for_repo(repo_id, include_protected=True):
            if branch.name == default_name:
                continue
            comparisons.append(self.compare(default_name, branch.name, repo_id=repo_id))
        return comparisons

    def rank_diverged(self, repo_id: str, *, default_name: str = "main") -> list[dict[str, Any]]:
        """Rank branches furthest behind the default ref for rebase prioritization."""
        rows: list[dict[str, Any]] = []
        for comp in self.compare_many_against_default(repo_id, default_name=default_name):
            if comp.behind_by > 0:
                rows.append(
                    {
                        "branch": comp.head_ref,
                        "ahead_by": comp.ahead_by,
                        "behind_by": comp.behind_by,
                        "relation": comp.relation,
                    }
                )
        rows.sort(key=lambda item: (-item["behind_by"], -item["ahead_by"], item["branch"]))
        return rows


def classify_branch_staleness(branch: BranchRecord, *, behind_warn: int = 10, behind_stale: int = 50) -> str:
    if branch.is_default or branch.is_protected:
        return "pinned"
    if branch.behind_count >= behind_stale:
        return "stale"
    if branch.behind_count >= behind_warn:
        return "drifting"
    if branch.is_diverged:
        return "diverged"
    return "fresh"


def compute_branch_cleanup_plan(
    branches: Sequence[BranchRecord],
    *,
    behind_stale: int = 50,
    keep_prefixes: Sequence[str] = ("release/", "hotfix/"),
) -> dict[str, Any]:
    protected_names: list[str] = []
    preserved_prefixes: list[str] = []
    cleanup_candidates: list[dict[str, Any]] = []
    for branch in branches:
        if branch.is_default or branch.is_protected:
            protected_names.append(branch.name)
            continue
        if any(branch.name.startswith(pfx) for pfx in keep_prefixes):
            preserved_prefixes.append(branch.name)
            continue
        status = classify_branch_staleness(branch, behind_stale=behind_stale)
        if status == "stale":
            cleanup_candidates.append(
                {
                    "id": branch.id,
                    "name": branch.name,
                    "behind_count": branch.behind_count,
                    "ahead_count": branch.ahead_count,
                    "category": branch.category,
                }
            )
    cleanup_candidates.sort(key=lambda row: (-row["behind_count"], row["name"]))
    return {
        "total_scanned": len(branches),
        "protected_skipped": len(protected_names),
        "prefix_preserved": len(preserved_prefixes),
        "candidate_count": len(cleanup_candidates),
        "candidates": cleanup_candidates,
    }


def normalize_ref_to_branch_name(raw_ref: str) -> str:
    text = str(raw_ref or "").strip()
    for prefix in ("refs/heads/", "refs/remotes/origin/", "origin/"):
        if text.startswith(prefix):
            return text[len(prefix) :]
    return text


def detect_naming_violations(branches: Sequence[BranchRecord], *, allowed_prefixes: Sequence[str] = ()) -> list[dict[str, str]]:
    violations: list[dict[str, str]] = []
    prefixes = tuple(allowed_prefixes) if allowed_prefixes else ("feat/", "fix/", "chore/", "refactor/", "docs/", "release/", "hotfix/", "agent/")
    for branch in branches:
        ok, reason = validate_branch_name(branch.name)
        if not ok:
            violations.append({"branch": branch.name, "kind": "invalid_git_ref", "detail": reason})
            continue
        if not branch.is_default and not branch.name.startswith(prefixes):
            violations.append({"branch": branch.name, "kind": "non_conventional_prefix", "detail": f"Expected prefix in {prefixes}"})
    return violations


def build_branch_diff_matrix(comparisons: Sequence[BranchComparison]) -> dict[str, Any]:
    identical = 0
    ahead_only = 0
    behind_only = 0
    diverged = 0
    ff_ready: list[str] = []
    for comp in comparisons:
        rel = comp.relation
        if rel == "identical":
            identical += 1
        elif rel == "ahead":
            ahead_only += 1
        elif rel == "behind":
            behind_only += 1
        else:
            diverged += 1
        if comp.can_fast_forward and comp.ahead_by > 0:
            ff_ready.append(comp.head_ref)
    return {
        "total_compared": len(comparisons),
        "identical": identical,
        "ahead_only": ahead_only,
        "behind_only": behind_only,
        "diverged": diverged,
        "fast_forward_ready": sorted(ff_ready),
    }


def generate_unique_branch_name(base_slug: str, existing_names: Sequence[str], *, prefix: str = "agent") -> str:
    taken = {n.strip().lower() for n in existing_names}
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", str(base_slug or "work").strip().lower()).strip("-._") or "work"
    candidate = f"{prefix.strip('/')}/{cleaned}" if prefix.strip("/") else cleaned
    if candidate.lower() not in taken:
        return candidate
    for idx in range(2, 500):
        numbered = f"{candidate}-{idx}"
        if numbered.lower() not in taken:
            return numbered
    return f"{candidate}-overflow"


def filter_branches_by_owner(branches: Sequence[BranchRecord], author_substring: str) -> list[BranchRecord]:
    needle = str(author_substring or "").strip().lower()
    if not needle:
        return list(branches)
    return [b for b in branches if needle in b.last_author.lower()]


def compute_protection_gap_report(branches: Sequence[BranchRecord]) -> dict[str, Any]:
    critical_patterns = ("main", "master", "develop", "release/", "hotfix/")
    gaps: list[dict[str, str]] = []
    for branch in branches:
        if branch.is_protected:
            continue
        if branch.is_default or branch.name in critical_patterns or branch.name.startswith(("release/", "hotfix/")):
            gaps.append(
                {
                    "branch_id": branch.id,
                    "name": branch.name,
                    "risk": "critical" if branch.is_default else "high",
                }
            )
    return {
        "total_branches": len(branches),
        "gap_count": len(gaps),
        "gaps": gaps,
        "fully_protected_critical": not gaps,
    }


def sort_branches_for_ui(branches: Sequence[BranchRecord]) -> list[BranchRecord]:
    return sorted(
        branches,
        key=lambda b: (0 if b.is_default else 1, 0 if b.is_protected else 1, b.category, b.name.lower()),
    )


def format_branch_summary_lines(branches: Sequence[BranchRecord]) -> list[str]:
    lines: list[str] = []
    for branch in sort_branches_for_ui(branches):
        flags: list[str] = []
        if branch.is_default:
            flags.append("default")
        if branch.is_protected:
            flags.append("protected")
        if branch.is_diverged:
            flags.append(f"+{branch.ahead_count}/-{branch.behind_count}")
        badge = f" [{', '.join(flags)}]" if flags else ""
        lines.append(f"{branch.name} ({branch.short_sha or 'unborn'}){badge}")
    return lines


def find_stale_agent_branches(branches: Sequence[BranchRecord], *, behind_threshold: int = 20) -> list[BranchRecord]:
    return [
        b
        for b in branches
        if b.category == "agent" and not b.is_protected and b.behind_count >= max(1, behind_threshold)
    ]
