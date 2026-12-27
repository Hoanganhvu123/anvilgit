"""Typed synchronous SDK resource for AnvilGit /api/v1/worktrees endpoints."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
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
    parse_iso_timestamp,
)

WorktreeState = Literal["active", "locked", "stale", "pruned", "released"]


@dataclass(slots=True)
class WorktreeLease:
    """Typed model representing an isolated agent Git worktree lease."""

    id: str
    repo_id: str = ""
    agent_id: str = ""
    branch_name: str = ""
    path: str = ""
    status: str = "active"
    is_locked: bool = False
    head_sha: str = ""
    expires_at: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        return self.expires_at <= datetime.now(timezone.utc)

    @property
    def remaining_seconds(self) -> int:
        if self.expires_at is None:
            return 0
        delta = (self.expires_at - datetime.now(timezone.utc)).total_seconds()
        return max(0, int(delta))

    @property
    def needs_renewal(self) -> bool:
        return self.status == "active" and self.expires_at is not None and self.remaining_seconds < 300

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> WorktreeLease:
        return cls(
            id=str(data.get("id") or ""),
            repo_id=str(data.get("repo_id") or ""),
            agent_id=str(data.get("agent_id") or data.get("owner_agent") or ""),
            branch_name=str(data.get("branch_name") or data.get("branch") or ""),
            path=str(data.get("path") or data.get("worktree_path") or ""),
            status=str(data.get("status") or "active"),
            is_locked=coerce_bool(data.get("is_locked"), False),
            head_sha=str(data.get("head_sha") or ""),
            expires_at=parse_iso_timestamp(data.get("expires_at") or data.get("lease_expires_at")),
            raw=dict(data),
        )


@dataclass(slots=True)
class ConflictCheckReport:
    """Result of checking worktree path/branch contention before agent checkout."""

    has_conflict: bool
    conflicting_worktree_ids: list[str] = field(default_factory=list)
    conflicting_branches: list[str] = field(default_factory=list)
    recommendation: str = "safe_to_allocate"
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> ConflictCheckReport:
        ids = [str(x) for x in (data.get("conflicting_worktree_ids") or data.get("conflicts") or [])]
        branches = [str(x) for x in (data.get("conflicting_branches") or [])]
        conflict = coerce_bool(data.get("has_conflict", data.get("conflict")), bool(ids or branches))
        rec = str(data.get("recommendation") or ("isolate_new_branch" if conflict else "safe_to_allocate"))
        return cls(
            has_conflict=conflict,
            conflicting_worktree_ids=ids,
            conflicting_branches=branches,
            recommendation=rec,
            raw=dict(data),
        )


def parse_local_porcelain(porcelain_output: str) -> list[dict[str, str]]:
    """Parse `git worktree list --porcelain` blocks into normalized dicts."""
    blocks: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for raw_line in str(porcelain_output or "").splitlines():
        line = raw_line.strip()
        if not line:
            if current:
                blocks.append(current)
                current = {}
            continue
        if " " in line:
            key, val = line.split(" ", 1)
            current[key.lower()] = val.strip()
        else:
            current[line.lower()] = "true"
    if current:
        blocks.append(current)
    return blocks


def summarize_agent_utilization(leases: Sequence[WorktreeLease]) -> dict[str, Any]:
    """Compute per-agent lease counts and expiring-soon warnings."""
    by_agent: Counter[str] = Counter()
    by_status: Counter[str] = Counter()
    expiring: list[str] = []
    locked = 0
    for lease in leases:
        by_agent[lease.agent_id or "unassigned"] += 1
        by_status[lease.status] += 1
        if lease.is_locked:
            locked += 1
        if lease.needs_renewal:
            expiring.append(lease.id)
    return {
        "total": len(leases),
        "locked_count": locked,
        "by_status": dict(by_status),
        "by_agent": dict(by_agent.most_common()),
        "expiring_soon_ids": expiring,
    }


def detect_duplicate_branch_leases(leases: Sequence[WorktreeLease]) -> dict[str, list[str]]:
    """Identify branches held simultaneously by more than one active/locked worktree."""
    seen: dict[str, list[str]] = {}
    for lease in leases:
        if lease.status in {"pruned", "released"} or not lease.branch_name:
            continue
        seen.setdefault(lease.branch_name, []).append(lease.id)
    return {branch: ids for branch, ids in seen.items() if len(ids) > 1}


class WorktreesResource(BaseSyncResource[WorktreeLease]):
    """Typed client for isolated Git worktree leases, locks, conflict checks, and pruning."""

    resource_path = "/api/v1/worktrees"
    resource_name = "worktree"
    model_factory = staticmethod(WorktreeLease.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        status: str | None = None,
        agent_id: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List worktree leases with optional repo/status/agent filters."""
        params = FilterBuilder().eq("repo_id", repo_id).eq("status", status).eq("agent_id", agent_id).build()
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def get(self, worktree_id: str) -> dict[str, Any]:
        """Fetch raw worktree lease by UUID."""
        return self._expect_dict(self._get_item(worktree_id))

    def get_typed(self, worktree_id: str) -> WorktreeLease:
        """Fetch typed WorktreeLease by UUID."""
        return WorktreeLease.from_payload(self.get(worktree_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Provision a tracked worktree lease (DB-only unless create_on_disk=True)."""
        body = dict(payload or {})
        if "ttl_seconds" in body:
            body["ttl_seconds"] = max(60, coerce_int(body["ttl_seconds"], 3600))
        return self._expect_dict(self._post("", body=body))

    def update(self, worktree_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch worktree lease metadata."""
        return self._expect_dict(self._patch_item(worktree_id, "", body=dict(changes)))

    def delete(self, worktree_id: str) -> dict[str, Any]:
        """Release and delete a worktree lease record."""
        return self._expect_dict(self._delete_item(worktree_id))

    def stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Retrieve aggregate worktree counts and lock metrics."""
        return self._expect_dict(self._get("stats", params=compact_dict({"repo_id": repo_id})))

    def enums(self) -> dict[str, Any]:
        """Retrieve canonical worktree status enums."""
        return self._expect_dict(self._get("enums"))

    def utilization(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Retrieve server-side agent worktree utilization report."""
        return self._expect_dict(self._get("utilization", params=compact_dict({"repo_id": repo_id})))

    def conflict_check(
        self,
        *,
        repo_id: str | None = None,
        branch_name: str | None = None,
        path: str | None = None,
    ) -> ConflictCheckReport:
        """Check whether a branch/path collides with an existing active worktree."""
        body = compact_dict({"repo_id": repo_id, "branch_name": branch_name, "path": path})
        return ConflictCheckReport.from_payload(self._expect_dict(self._post("conflict-check", body=body)))

    def parse_porcelain(self, porcelain_text: str) -> dict[str, Any]:
        """Submit `git worktree list --porcelain` text to server parser."""
        return self._expect_dict(self._post("parse-porcelain", body={"porcelain": porcelain_text}))

    def prune(self, *, dry_run: bool = True, repo_id: str | None = None) -> dict[str, Any]:
        """Dry-run or execute pruning of stale worktree leases."""
        body = compact_dict({"dry_run": dry_run, "repo_id": repo_id})
        return self._expect_dict(self._post("prune", body=body))

    def reconcile(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Reconcile database lease rows with on-disk worktrees."""
        return self._expect_dict(self._post("reconcile", body=compact_dict({"repo_id": repo_id})))

    def renew(self, worktree_id: str, *, ttl_seconds: int = 3600) -> dict[str, Any]:
        """Extend lease expiration window for an active worktree."""
        return self._expect_dict(self._post_item(worktree_id, "renew", body={"ttl_seconds": max(60, ttl_seconds)}))

    def lock(self, worktree_id: str, *, reason: str = "agent_active") -> dict[str, Any]:
        """Lock a worktree against concurrent pruning or reassignment."""
        return self._expect_dict(self._post_item(worktree_id, "lock", body={"reason": reason}))

    def unlock(self, worktree_id: str) -> dict[str, Any]:
        """Unlock a previously locked worktree lease."""
        return self._expect_dict(self._post_item(worktree_id, "unlock", body={}))

    def merge_base(self, worktree_id: str, *, target_ref: str = "main") -> dict[str, Any]:
        """Compute merge-base between a worktree HEAD and target ref."""
        return self._expect_dict(self._get_item(worktree_id, "merge-base", params={"target_ref": target_ref}))

    def sync_disk(self, worktree_id: str, *, create_if_missing: bool = False) -> dict[str, Any]:
        """Synchronize tracked worktree metadata with on-disk Git checkout."""
        return self._expect_dict(
            self._post_item(worktree_id, "sync-disk", body={"create_if_missing": create_if_missing})
        )

    def bulk_renew(self, worktree_ids: Sequence[str], *, ttl_seconds: int = 3600) -> BulkOperationReport:
        """Renew multiple worktree leases in a single request."""
        payload = {"worktree_ids": list(worktree_ids), "ttl_seconds": max(60, ttl_seconds)}
        return self._bulk_post("bulk-renew", "worktree_bulk_renew", payload, requested_count=len(worktree_ids))

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        """Export worktree leases via /api/v1/worktrees/export."""
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        """Download OWASP-safe CSV worktree lease export."""
        return self._export_artifact("export/csv", fmt="csv")

    def export_json(self) -> ExportArtifact:
        """Download JSON worktree lease export."""
        return self._export_artifact("export/json", fmt="json")

    def renew_expiring_leases(self, *, repo_id: str | None = None, ttl_seconds: int = 3600) -> dict[str, Any]:
        """Find leases close to expiry and bulk-renew them automatically."""
        leases = [WorktreeLease.from_payload(r) for r in self._iter_raw_all(page_size=100, params=compact_dict({"repo_id": repo_id}))]
        targets = [wt.id for wt in leases if wt.needs_renewal]
        if not targets:
            return {"renewed": 0, "target_ids": [], "summary": summarize_agent_utilization(leases)}
        report = self.bulk_renew(targets, ttl_seconds=ttl_seconds)
        return {"renewed": report.succeeded_count, "target_ids": targets, "ok": report.ok}

    def audit_contention(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Report utilization and duplicate branch allocations across active leases."""
        leases = [WorktreeLease.from_payload(r) for r in self._iter_raw_all(page_size=100, params=compact_dict({"repo_id": repo_id}))]
        dups = detect_duplicate_branch_leases(leases)
        return {
            "duplicate_branch_leases": dups,
            "has_contention": bool(dups),
            "utilization": summarize_agent_utilization(leases),
        }


def validate_worktree_path_safety(path: str, *, base_dir: str = "") -> tuple[bool, str]:
    raw = str(path or "").strip()
    if not raw:
        return False, "Worktree path must be non-empty"
    if "\x00" in raw or "\r" in raw or "\n" in raw:
        return False, "Worktree path contains control characters"
    norm = raw.replace("\\", "/")
    parts = [p for p in norm.split("/") if p]
    if ".." in parts:
        return False, "Path traversal '..' is forbidden in worktree path"
    if base_dir:
        base_norm = base_dir.replace("\\", "/").rstrip("/")
        if not norm.startswith(f"{base_norm}/") and norm != base_norm:
            return False, f"Worktree path escapes allowed root {base_norm!r}"
    return True, "ok"


def classify_lease_health(lease: WorktreeLease, *, renew_window_seconds: int = 300) -> str:
    if lease.status in {"pruned", "released"}:
        return "inactive"
    if lease.is_locked:
        return "locked"
    if lease.expires_at is None:
        return "unbounded"
    if lease.is_expired:
        return "expired"
    if lease.remaining_seconds <= renew_window_seconds:
        return "expiring_soon"
    return "healthy"


def select_prunable_leases(
    leases: Sequence[WorktreeLease],
    *,
    include_stale_status: bool = True,
) -> list[WorktreeLease]:
    prunable: list[WorktreeLease] = []
    for lease in leases:
        if lease.is_locked:
            continue
        if lease.status == "stale" and include_stale_status:
            prunable.append(lease)
        elif lease.status == "active" and lease.is_expired:
            prunable.append(lease)
    return prunable


def compute_lease_reconciliation_diff(
    db_leases: Sequence[WorktreeLease],
    porcelain_blocks: Sequence[Mapping[str, str]],
) -> dict[str, Any]:
    db_paths = {lease.path.replace("\\", "/").rstrip("/"): lease for lease in db_leases if lease.path}
    disk_paths = {str(blk.get("worktree", "")).replace("\\", "/").rstrip("/"): blk for blk in porcelain_blocks if blk.get("worktree")}
    only_in_db = sorted(set(db_paths.keys()) - set(disk_paths.keys()))
    only_on_disk = sorted(set(disk_paths.keys()) - set(db_paths.keys()))
    matched = sorted(set(db_paths.keys()) & set(disk_paths.keys()))
    sha_mismatches: list[dict[str, str]] = []
    for path in matched:
        db_sha = db_paths[path].head_sha
        disk_sha = str(disk_paths[path].get("head", ""))
        if db_sha and disk_sha and not disk_sha.startswith(db_sha) and not db_sha.startswith(disk_sha):
            sha_mismatches.append({"path": path, "db_sha": db_sha, "disk_sha": disk_sha})
    return {
        "matched_count": len(matched),
        "only_in_db": only_in_db,
        "only_on_disk": only_on_disk,
        "sha_mismatches": sha_mismatches,
        "in_sync": not only_in_db and not only_on_disk and not sha_mismatches,
    }


def allocate_worktree_slug(agent_id: str, branch_name: str, *, suffix: str = "") -> str:
    clean_agent = "".join(ch if ch.isalnum() else "-" for ch in str(agent_id or "agent").lower()).strip("-")[:20] or "agent"
    clean_branch = "".join(ch if ch.isalnum() else "-" for ch in str(branch_name or "main").lower()).strip("-")[:32] or "main"
    tail = f"-{suffix.strip('-')}" if suffix.strip() else ""
    return f"wt-{clean_agent}-{clean_branch}{tail}"[:64]


def group_leases_by_health(leases: Sequence[WorktreeLease]) -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = {}
    for lease in leases:
        state = classify_lease_health(lease)
        buckets.setdefault(state, []).append(lease.id)
    return buckets


def compute_recommended_ttl_seconds(task_complexity: Literal["small", "medium", "large", "migration"]) -> int:
    mapping = {
        "small": 900,
        "medium": 1800,
        "large": 3600,
        "migration": 7200,
    }
    return mapping.get(task_complexity, 1800)


def filter_leases_for_agent(
    leases: Sequence[WorktreeLease],
    agent_id: str,
    *,
    active_only: bool = True,
) -> list[WorktreeLease]:
    target = str(agent_id or "").strip().lower()
    out: list[WorktreeLease] = []
    for lease in leases:
        if lease.agent_id.lower() != target:
            continue
        if active_only and lease.status in {"pruned", "released"}:
            continue
        out.append(lease)
    return out


def build_porcelain_snapshot(leases: Sequence[WorktreeLease]) -> str:
    blocks: list[str] = []
    for lease in leases:
        lines = [f"worktree {lease.path or '/tmp/' + lease.id}"]
        if lease.head_sha:
            lines.append(f"HEAD {lease.head_sha}")
        if lease.branch_name:
            lines.append(f"branch refs/heads/{lease.branch_name}")
        if lease.is_locked:
            lines.append("locked")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def find_lock_conflicts_by_path(leases: Sequence[WorktreeLease], candidate_path: str) -> list[WorktreeLease]:
    norm = candidate_path.replace("\\", "/").rstrip("/").lower()
    hits: list[WorktreeLease] = []
    for lease in leases:
        if lease.status in {"pruned", "released"}:
            continue
        existing = lease.path.replace("\\", "/").rstrip("/").lower()
        if existing == norm or existing.startswith(norm + "/") or norm.startswith(existing + "/"):
            hits.append(lease)
    return hits


def compute_lease_fairness_score(leases: Sequence[WorktreeLease]) -> float:
    util = summarize_agent_utilization(leases)
    counts = list(util["by_agent"].values())
    if not counts:
        return 1.0
    total = sum(counts)
    sq = sum(c * c for c in counts)
    n = len(counts)
    return round((total * total) / (n * sq), 4) if sq else 1.0


def build_cleanup_report(leases: Sequence[WorktreeLease]) -> dict[str, Any]:
    prunable = select_prunable_leases(leases)
    dups = detect_duplicate_branch_leases(leases)
    return {
        "total_leases": len(leases),
        "prunable_count": len(prunable),
        "prunable_ids": [p.id for p in prunable],
        "duplicate_branches": dups,
        "health_buckets": group_leases_by_health(leases),
        "fairness_index": compute_lease_fairness_score(leases),
    }


def plan_worktree_evictions(
    leases: Sequence[WorktreeLease],
    *,
    max_active_per_agent: int = 3,
    preserve_locked: bool = True,
) -> list[dict[str, str]]:
    by_agent: dict[str, list[WorktreeLease]] = {}
    for lease in leases:
        if lease.status in {"pruned", "released"}:
            continue
        by_agent.setdefault(lease.agent_id or "unassigned", []).append(lease)
    evictions: list[dict[str, str]] = []
    for agent, agent_leases in sorted(by_agent.items()):
        if len(agent_leases) <= max_active_per_agent:
            continue
        ranked = sorted(
            agent_leases,
            key=lambda wt: (1 if wt.is_locked else 0, wt.remaining_seconds, wt.id),
        )
        excess = len(ranked) - max_active_per_agent
        for candidate in ranked:
            if excess <= 0:
                break
            if preserve_locked and candidate.is_locked:
                continue
            evictions.append({"worktree_id": candidate.id, "agent_id": agent, "branch": candidate.branch_name, "reason": "over_agent_quota"})
            excess -= 1
    return evictions


def build_worktree_create_spec(
    *,
    repo_id: str,
    agent_id: str,
    branch_name: str,
    base_dir: str = "./data/worktrees",
    ttl_seconds: int = 3600,
    create_on_disk: bool = False,
) -> dict[str, Any]:
    slug = allocate_worktree_slug(agent_id, branch_name)
    full_path = f"{base_dir.rstrip('/')}/{slug}"
    ok, reason = validate_worktree_path_safety(full_path, base_dir=base_dir)
    if not ok:
        raise ValueError(reason)
    return {
        "repo_id": repo_id,
        "agent_id": agent_id,
        "branch_name": branch_name,
        "path": full_path,
        "ttl_seconds": max(60, int(ttl_seconds)),
        "create_on_disk": bool(create_on_disk),
    }


def summarize_lease_age_buckets(leases: Sequence[WorktreeLease]) -> dict[str, int]:
    buckets = {"expired": 0, "under_5m": 0, "under_1h": 0, "over_1h": 0, "no_expiry": 0}
    for lease in leases:
        if lease.expires_at is None:
            buckets["no_expiry"] += 1
        elif lease.is_expired:
            buckets["expired"] += 1
        elif lease.remaining_seconds < 300:
            buckets["under_5m"] += 1
        elif lease.remaining_seconds < 3600:
            buckets["under_1h"] += 1
        else:
            buckets["over_1h"] += 1
    return buckets


def merge_porcelain_and_db_records(
    db_leases: Sequence[WorktreeLease],
    porcelain_text: str,
) -> list[dict[str, Any]]:
    blocks = parse_local_porcelain(porcelain_text)
    disk_map = {blk.get("worktree", "").replace("\\", "/").rstrip("/"): blk for blk in blocks if blk.get("worktree")}
    merged: list[dict[str, Any]] = []
    for lease in db_leases:
        norm = lease.path.replace("\\", "/").rstrip("/")
        disk = disk_map.get(norm)
        merged.append(
            {
                "worktree_id": lease.id,
                "branch_name": lease.branch_name,
                "status": lease.status,
                "present_on_disk": disk is not None,
                "disk_head": disk.get("head") if disk else None,
                "disk_locked": (disk.get("locked") == "true") if disk else False,
            }
        )
    return merged


def detect_orphaned_locked_leases(leases: Sequence[WorktreeLease]) -> list[str]:
    orphans: list[str] = []
    for lease in leases:
        if lease.is_locked and (lease.is_expired or lease.status == "stale"):
            orphans.append(lease.id)
    return orphans


def compute_worktree_disk_estimate(leases: Sequence[WorktreeLease], *, avg_mb_per_worktree: float = 128.0) -> dict[str, float]:
    active = sum(1 for wt in leases if wt.status not in {"pruned", "released"})
    return {
        "active_worktrees": float(active),
        "estimated_total_mb": round(active * avg_mb_per_worktree, 2),
        "estimated_total_gb": round((active * avg_mb_per_worktree) / 1024.0, 3),
    }
