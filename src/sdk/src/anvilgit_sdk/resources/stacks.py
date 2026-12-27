"""Typed synchronous SDK resource for AnvilGit /api/v1/stacks endpoints."""

from __future__ import annotations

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
)

MAX_STACK_DEPTH = 5
StackState = Literal["draft", "active", "queued", "rebasing", "merged", "abandoned"]


@dataclass(slots=True)
class StackLayerSummary:
    """Lightweight representation of a single layer inside a diff stack."""

    position: int
    layer_id: str = ""
    branch_name: str = ""
    trail_id: str = ""
    status: str = "active"
    needs_rebase: bool = False

    @classmethod
    def from_payload(cls, idx: int, data: Mapping[str, Any]) -> StackLayerSummary:
        return cls(
            position=coerce_int(data.get("position", data.get("depth_index")), idx),
            layer_id=str(data.get("id") or data.get("layer_id") or ""),
            branch_name=str(data.get("branch_name") or ""),
            trail_id=str(data.get("trail_id") or ""),
            status=str(data.get("status") or "active"),
            needs_rebase=coerce_bool(data.get("needs_rebase"), False),
        )


@dataclass(slots=True)
class DiffStackRecord:
    """Typed model representing a stacked diff chain capped at MAX_STACK_DEPTH=5."""

    id: str
    repo_id: str = ""
    name: str = ""
    base_branch: str = "main"
    status: str = "active"
    depth: int = 0
    max_depth: int = MAX_STACK_DEPTH
    auto_rebase: bool = True
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def remaining_slots(self) -> int:
        cap = min(MAX_STACK_DEPTH, max(1, self.max_depth))
        return max(0, cap - self.depth)

    @property
    def is_full(self) -> bool:
        return self.remaining_slots == 0

    @property
    def is_terminal(self) -> bool:
        return self.status in {"merged", "abandoned"}

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> DiffStackRecord:
        return cls(
            id=str(data.get("id") or ""),
            repo_id=str(data.get("repo_id") or ""),
            name=str(data.get("name") or data.get("title") or ""),
            base_branch=str(data.get("base_branch") or "main"),
            status=str(data.get("status") or "active"),
            depth=coerce_int(data.get("depth", data.get("layer_count")), 0),
            max_depth=coerce_int(data.get("max_depth"), MAX_STACK_DEPTH),
            auto_rebase=coerce_bool(data.get("auto_rebase"), True),
            raw=dict(data),
        )


@dataclass(slots=True)
class StackHealthReport:
    """Aggregated structural and rebase health assessment for a diff stack."""

    stack_id: str
    healthy: bool
    depth: int = 0
    max_depth: int = MAX_STACK_DEPTH
    needs_rebase_layers: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, stack_id: str, data: Mapping[str, Any]) -> StackHealthReport:
        issues = [str(i) for i in (data.get("issues") or data.get("warnings") or [])]
        rebase_ids = [str(x) for x in (data.get("needs_rebase_layers") or [])]
        depth_val = coerce_int(data.get("depth", data.get("layer_count")), 0)
        return cls(
            stack_id=stack_id,
            healthy=coerce_bool(data.get("healthy", data.get("ok")), not issues and depth_val <= MAX_STACK_DEPTH),
            depth=depth_val,
            max_depth=coerce_int(data.get("max_depth"), MAX_STACK_DEPTH),
            needs_rebase_layers=rebase_ids,
            issues=issues,
            raw=dict(data),
        )


def validate_local_stack_depth(depth: int, *, max_depth: int = MAX_STACK_DEPTH) -> tuple[bool, str]:
    """Enforce AnvilGit's hard stack depth ceiling (<= 5 layers)."""
    limit = min(MAX_STACK_DEPTH, max(1, int(max_depth)))
    if depth < 0:
        return False, "Stack depth cannot be negative"
    if depth > limit:
        return False, f"Stack depth {depth} exceeds hard maximum {limit}"
    return True, "ok"


def compute_rebase_cascade(layers: Sequence[StackLayerSummary], modified_position: int) -> list[str]:
    """Return layer IDs strictly above modified_position requiring rebase."""
    ordered = sorted(layers, key=lambda lyr: lyr.position)
    return [lyr.layer_id or lyr.branch_name for lyr in ordered if lyr.position > modified_position]


def estimate_stack_landing_order(layers: Sequence[StackLayerSummary]) -> list[str]:
    """Sort stack layers bottom-to-top so base dependencies land first."""
    return [lyr.layer_id or lyr.branch_name for lyr in sorted(layers, key=lambda lyr: lyr.position)]


class StacksResource(BaseSyncResource[DiffStackRecord]):
    """Typed client for stacked diffs capped at 5 layers, rebase cascades, and queue enqueueing."""

    resource_path = "/api/v1/stacks"
    resource_name = "stack"
    model_factory = staticmethod(DiffStackRecord.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        status: str | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List diff stacks with repo/status/search filters."""
        params = FilterBuilder().eq("repo_id", repo_id).eq("status", status).search(query).build()
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def list_active(self) -> list[dict[str, Any]]:
        """Fetch currently active stacks."""
        return self._expect_list(self._get("active"))

    def list_queued(self) -> list[dict[str, Any]]:
        """Fetch stacks currently enqueued in the merge queue."""
        return self._expect_list(self._get("queued"))

    def list_merged(self) -> list[dict[str, Any]]:
        """Fetch successfully merged stacks."""
        return self._expect_list(self._get("merged"))

    def list_auto_rebase(self) -> list[dict[str, Any]]:
        """Fetch stacks with auto-rebase policy enabled."""
        return self._expect_list(self._get("auto-rebase"))

    def by_branch(self, branch_name: str, *, repo_id: str | None = None) -> list[dict[str, Any]]:
        """Find stacks containing a specified branch name."""
        return self._expect_list(self._get("by-branch", params=compact_dict({"branch": branch_name, "repo_id": repo_id})))

    def get(self, stack_id: str) -> dict[str, Any]:
        """Fetch raw diff stack payload by UUID."""
        return self._expect_dict(self._get_item(stack_id))

    def get_typed(self, stack_id: str) -> DiffStackRecord:
        """Fetch diff stack decoded as DiffStackRecord."""
        return DiffStackRecord.from_payload(self.get(stack_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Create a diff stack after enforcing local MAX_STACK_DEPTH=5 validation."""
        body = dict(payload or {})
        if "max_depth" in body:
            ok, reason = validate_local_stack_depth(coerce_int(body["max_depth"], MAX_STACK_DEPTH))
            if not ok:
                raise ValueError(reason)
        if "depth" in body:
            ok, reason = validate_local_stack_depth(coerce_int(body["depth"], 0))
            if not ok:
                raise ValueError(reason)
        return self._expect_dict(self._post("", body=body))

    def update(self, stack_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable stack attributes."""
        return self._expect_dict(self._patch_item(stack_id, "", body=dict(changes)))

    def delete(self, stack_id: str) -> dict[str, Any]:
        """Delete a diff stack record."""
        return self._expect_dict(self._delete_item(stack_id))

    def stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Fetch aggregate stack counts and average depths."""
        return self._expect_dict(self._get("stats", params=compact_dict({"repo_id": repo_id})))

    def policy(self) -> dict[str, Any]:
        """Fetch server-enforced stacking policy (including MAX_STACK_DEPTH=5)."""
        return self._expect_dict(self._get("policy"))

    def validate_depth(self, depth: int, *, stack_id: str | None = None) -> ValidationReport:
        """Validate a prospective layer count against server policy."""
        body = compact_dict({"depth": depth, "stack_id": stack_id})
        return ValidationReport.from_payload(f"depth:{depth}", self._post("validate-depth", body=body))

    def simulate_land(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Simulate bottom-to-top landing of a diff stack."""
        return self._expect_dict(self._post("simulate-land", body=dict(payload)))

    def layers(self, stack_id: str) -> list[StackLayerSummary]:
        """List ordered layers attached to a diff stack."""
        raw_layers = self._expect_list(self._get_item(stack_id, "layers"))
        return [StackLayerSummary.from_payload(idx + 1, row) for idx, row in enumerate(raw_layers)]

    def add_layer(
        self,
        stack_id: str,
        *,
        branch_name: str | None = None,
        trail_id: str | None = None,
        title: str | None = None,
        check_local_depth: bool = False,
        current_depth: int | None = None,
    ) -> dict[str, Any]:
        """Append a new layer to a stack, respecting the 5-layer depth cap."""
        if check_local_depth and current_depth is not None:
            ok, reason = validate_local_stack_depth(current_depth + 1)
            if not ok:
                raise ValueError(reason)
        body = compact_dict({"branch_name": branch_name, "trail_id": trail_id, "title": title})
        return self._expect_dict(self._post_item(stack_id, "add-layer", body=body))

    def rebase(self, stack_id: str, *, base_branch: str | None = None, dry_run: bool = False) -> dict[str, Any]:
        """Trigger a cascading rebase across layers of a stack."""
        body = compact_dict({"base_branch": base_branch, "dry_run": dry_run})
        return self._expect_dict(self._post_item(stack_id, "rebase", body=body))

    def enqueue(self, stack_id: str, *, lane: str = "default") -> dict[str, Any]:
        """Enqueue a verified stack into the speculative merge queue."""
        return self._expect_dict(self._post_item(stack_id, "enqueue", body={"lane": lane}))

    def abandon(self, stack_id: str, *, reason: str = "") -> dict[str, Any]:
        """Abandon an active stack without merging."""
        return self._expect_dict(self._post_item(stack_id, "abandon", body=compact_dict({"reason": reason or None})))

    def transition(self, stack_id: str, target_status: StackState, *, reason: str = "") -> dict[str, Any]:
        """Transition a stack through its lifecycle FSM."""
        body = compact_dict({"status": target_status, "target_status": target_status, "reason": reason or None})
        return self._expect_dict(self._post_item(stack_id, "transition", body=body))

    def health(self, stack_id: str) -> StackHealthReport:
        """Retrieve server-computed health diagnostics for a stack."""
        return StackHealthReport.from_payload(stack_id, self._expect_dict(self._get_item(stack_id, "health")))

    def audit_events(self, stack_id: str) -> list[dict[str, Any]]:
        """Retrieve SHA-256 audit events linked to a stack."""
        return self._expect_list(self._get_item(stack_id, "audit-events"))

    def bulk_status(self, stack_ids: Sequence[str], status: StackState) -> BulkOperationReport:
        """Apply bulk status transition across stack UUIDs."""
        body = {"stack_ids": list(stack_ids), "status": status}
        return self._bulk_post("bulk-status", "stack_bulk_status", body, requested_count=len(stack_ids))

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        """Export stacks via /api/v1/stacks/export."""
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        """Download OWASP-safe CSV export of diff stacks."""
        return self._export_artifact("export.csv", fmt="csv")

    def plan_safe_append(self, stack_id: str) -> dict[str, Any]:
        """Inspect a stack's current depth and landing order before adding a layer."""
        stack = self.get_typed(stack_id)
        layer_list = self.layers(stack_id)
        return {
            "stack_id": stack_id,
            "current_depth": len(layer_list) or stack.depth,
            "can_add_layer": (len(layer_list) or stack.depth) < MAX_STACK_DEPTH,
            "remaining_slots": max(0, MAX_STACK_DEPTH - (len(layer_list) or stack.depth)),
            "landing_order": estimate_stack_landing_order(layer_list),
            "rebase_cascade_from_base": compute_rebase_cascade(layer_list, 0),
        }


_STACK_FSM: dict[str, frozenset[str]] = {
    "draft": frozenset({"active", "abandoned"}),
    "active": frozenset({"queued", "rebasing", "abandoned"}),
    "rebasing": frozenset({"active", "queued", "abandoned"}),
    "queued": frozenset({"active", "merged", "abandoned"}),
    "merged": frozenset(),
    "abandoned": frozenset({"active"}),
}


def can_transition_stack(current_status: str, target_status: str) -> bool:
    return target_status in _STACK_FSM.get(current_status, frozenset())


def validate_layer_sequence(layers: Sequence[StackLayerSummary]) -> dict[str, Any]:
    issues: list[str] = []
    if len(layers) > MAX_STACK_DEPTH:
        issues.append(f"Layer count {len(layers)} exceeds MAX_STACK_DEPTH={MAX_STACK_DEPTH}")
    positions = [lyr.position for lyr in layers]
    if len(positions) != len(set(positions)):
        issues.append("Duplicate layer positions detected in stack")
    branches = [lyr.branch_name for lyr in layers if lyr.branch_name]
    if len(branches) != len(set(branches)):
        issues.append("Duplicate branch assigned to multiple stack layers")
    sorted_pos = sorted(positions)
    if sorted_pos and sorted_pos != list(range(1, len(sorted_pos) + 1)):
        issues.append(f"Non-contiguous layer positions: {sorted_pos}")
    return {"valid": not issues, "issues": issues, "layer_count": len(layers)}


def build_rebase_execution_plan(
    base_branch: str,
    layers: Sequence[StackLayerSummary],
    *,
    start_from_position: int = 1,
) -> list[dict[str, Any]]:
    ordered = sorted(layers, key=lambda lyr: lyr.position)
    steps: list[dict[str, Any]] = []
    parent_ref = base_branch
    for lyr in ordered:
        if lyr.position >= start_from_position:
            steps.append(
                {
                    "position": lyr.position,
                    "layer_id": lyr.layer_id,
                    "branch": lyr.branch_name,
                    "onto": parent_ref,
                    "command": f"git rebase --onto {parent_ref} HEAD~1 {lyr.branch_name}",
                }
            )
        parent_ref = lyr.branch_name or parent_ref
    return steps


def find_first_dirty_layer(layers: Sequence[StackLayerSummary]) -> StackLayerSummary | None:
    for lyr in sorted(layers, key=lambda item: item.position):
        if lyr.needs_rebase or lyr.status in {"conflict", "blocked"}:
            return lyr
    return None


def compute_stack_utilization(stacks: Sequence[DiffStackRecord]) -> dict[str, Any]:
    if not stacks:
        return {"total_stacks": 0, "avg_depth": 0.0, "full_stacks": 0, "by_status": {}, "auto_rebase_ratio": 0.0}
    by_status: dict[str, int] = {}
    depth_sum = 0
    full_count = 0
    auto_count = 0
    for stack in stacks:
        by_status[stack.status] = by_status.get(stack.status, 0) + 1
        depth_sum += stack.depth
        if stack.is_full:
            full_count += 1
        if stack.auto_rebase:
            auto_count += 1
    return {
        "total_stacks": len(stacks),
        "avg_depth": round(depth_sum / len(stacks), 2),
        "full_stacks": full_count,
        "by_status": by_status,
        "auto_rebase_ratio": round(auto_count / len(stacks), 4),
    }


def simulate_incremental_land(layers: Sequence[StackLayerSummary]) -> list[dict[str, Any]]:
    ordered = sorted(layers, key=lambda item: item.position)
    timeline: list[dict[str, Any]] = []
    remaining = [lyr.branch_name or lyr.layer_id for lyr in ordered]
    for idx, lyr in enumerate(ordered):
        landed = remaining.pop(0)
        timeline.append(
            {
                "step": idx + 1,
                "landed_layer": landed,
                "position": lyr.position,
                "auto_rebased_downstream": list(remaining),
            }
        )
    return timeline


def detect_cross_stack_branch_overlaps(stacks_layers: Mapping[str, Sequence[StackLayerSummary]]) -> dict[str, list[str]]:
    owners: dict[str, list[str]] = {}
    for stack_id, layer_seq in stacks_layers.items():
        for lyr in layer_seq:
            if lyr.branch_name:
                owners.setdefault(lyr.branch_name, []).append(stack_id)
    return {branch: sorted(set(sids)) for branch, sids in owners.items() if len(set(sids)) > 1}


def filter_ready_to_enqueue_stacks(stacks: Sequence[DiffStackRecord]) -> list[DiffStackRecord]:
    return [s for s in stacks if s.status == "active" and 1 <= s.depth <= MAX_STACK_DEPTH]


def split_oversized_layer_list(
    branch_names: Sequence[str],
    *,
    chunk_limit: int = MAX_STACK_DEPTH,
) -> list[list[str]]:
    cap = min(MAX_STACK_DEPTH, max(1, int(chunk_limit)))
    items = [b.strip() for b in branch_names if b.strip()]
    return [items[i : i + cap] for i in range(0, len(items), cap)]


def summarize_stack_health_batch(reports: Sequence[StackHealthReport]) -> dict[str, Any]:
    healthy_ids = [r.stack_id for r in reports if r.healthy]
    unhealthy_ids = [r.stack_id for r in reports if not r.healthy]
    rebase_needed = sum(len(r.needs_rebase_layers) for r in reports)
    issue_total = sum(len(r.issues) for r in reports)
    return {
        "total_checked": len(reports),
        "healthy_count": len(healthy_ids),
        "unhealthy_count": len(unhealthy_ids),
        "unhealthy_ids": unhealthy_ids,
        "layers_needing_rebase": rebase_needed,
        "total_issues": issue_total,
    }


def render_stack_ascii_tree(stack: DiffStackRecord, layers: Sequence[StackLayerSummary]) -> str:
    lines = [f"[{stack.base_branch}] (base) :: stack={stack.name or stack.id} depth={len(layers)}/{MAX_STACK_DEPTH}"]
    ordered = sorted(layers, key=lambda item: item.position)
    for idx, lyr in enumerate(ordered):
        connector = "└─" if idx == len(ordered) - 1 else "├─"
        flag = " [REBASE]" if lyr.needs_rebase else ""
        lines.append(f"  {connector} L{lyr.position}: {lyr.branch_name or lyr.layer_id} ({lyr.status}){flag}")
    return "\n".join(lines)


def build_stack_creation_plan(
    repo_id: str,
    name: str,
    branches: Sequence[str],
    *,
    base_branch: str = "main",
) -> dict[str, Any]:
    chunks = split_oversized_layer_list(branches, chunk_limit=MAX_STACK_DEPTH)
    return {
        "repo_id": repo_id,
        "base_branch": base_branch,
        "stack_count_needed": len(chunks),
        "exceeds_single_stack": len(branches) > MAX_STACK_DEPTH,
        "stacks": [
            {"name": name if len(chunks) == 1 else f"{name}-part-{idx + 1}", "branches": chunk, "depth": len(chunk)}
            for idx, chunk in enumerate(chunks)
        ],
    }


def build_stack_restack_commands(
    stack: DiffStackRecord,
    layers: Sequence[StackLayerSummary],
    *,
    remote: str = "origin",
) -> list[str]:
    ordered = sorted(layers, key=lambda lyr: lyr.position)
    commands = [f"git fetch {remote} {stack.base_branch}"]
    prev = f"{remote}/{stack.base_branch}"
    for lyr in ordered:
        branch = lyr.branch_name or lyr.layer_id
        commands.append(f"git checkout {branch}")
        commands.append(f"git rebase {prev}")
        prev = branch
    return commands


def compute_stack_review_bottleneck(layers: Sequence[StackLayerSummary]) -> dict[str, Any]:
    ordered = sorted(layers, key=lambda lyr: lyr.position)
    blocked = [lyr.position for lyr in ordered if lyr.status in {"blocked", "conflict"}]
    rebase_pending = [lyr.position for lyr in ordered if lyr.needs_rebase]
    first_blocker = min(blocked) if blocked else None
    downstream_impacted = sum(1 for lyr in ordered if first_blocker is not None and lyr.position > first_blocker)
    return {
        "layer_count": len(ordered),
        "blocked_positions": blocked,
        "rebase_pending_positions": rebase_pending,
        "first_blocker_position": first_blocker,
        "downstream_impacted": downstream_impacted,
        "can_land_bottom": bool(ordered) and ordered[0].status not in {"blocked", "conflict"} and not ordered[0].needs_rebase,
    }


def group_stacks_by_repo(stacks: Sequence[DiffStackRecord]) -> dict[str, list[DiffStackRecord]]:
    grouped: dict[str, list[DiffStackRecord]] = {}
    for stack in stacks:
        grouped.setdefault(stack.repo_id or "default", []).append(stack)
    return grouped


def identify_abandoned_candidates(stacks: Sequence[DiffStackRecord]) -> list[str]:
    return [s.id for s in stacks if s.depth == 0 and s.status in {"draft", "active"}]


def verify_bottom_up_merge_readiness(
    stack: DiffStackRecord,
    layers: Sequence[StackLayerSummary],
) -> dict[str, Any]:
    seq_check = validate_layer_sequence(layers)
    bottleneck = compute_stack_review_bottleneck(layers)
    reasons: list[str] = list(seq_check["issues"])
    if stack.status not in {"active", "queued"}:
        reasons.append(f"Stack status {stack.status!r} is not mergeable")
    if bottleneck["blocked_positions"]:
        reasons.append(f"Blocked layers at positions {bottleneck['blocked_positions']}")
    if not layers:
        reasons.append("Stack has zero layers")
    return {
        "stack_id": stack.id,
        "ready": not reasons,
        "reasons": reasons,
        "landing_order": estimate_stack_landing_order(layers),
        "can_land_bottom": bottleneck["can_land_bottom"],
    }


def compute_rebase_depth_cost(layers: Sequence[StackLayerSummary], *, seconds_per_layer: int = 45) -> dict[str, int]:
    dirty = find_first_dirty_layer(layers)
    if dirty is None:
        return {"layers_to_rebase": 0, "estimated_seconds": 0}
    affected = sum(1 for lyr in layers if lyr.position >= dirty.position)
    return {"layers_to_rebase": affected, "estimated_seconds": affected * max(1, seconds_per_layer)}
