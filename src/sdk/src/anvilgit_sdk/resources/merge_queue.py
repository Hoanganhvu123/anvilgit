"""Typed synchronous SDK resource for AnvilGit /api/v1/merge-queue endpoints."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from ..exceptions import AnvilGitConflictError
from ..pagination import Page
from .base import (
    BaseSyncResource,
    BulkOperationReport,
    ExportArtifact,
    FilterBuilder,
    coerce_bool,
    coerce_int,
    compact_dict,
)

QueueItemState = Literal["waiting", "batched", "testing", "merged", "ejected", "cancelled", "culprit"]


@dataclass(slots=True)
class QueueItemRecord:
    """Typed speculative merge queue item with optimistic lock_token tracking."""

    id: str
    repo_id: str = ""
    trail_id: str = ""
    stack_id: str = ""
    branch_name: str = ""
    lane: str = "default"
    status: str = "waiting"
    priority: int = 0
    position: int = 0
    lock_token: str = ""
    is_culprit: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_active(self) -> bool:
        return self.status in {"waiting", "batched", "testing"}

    @property
    def requires_lock_token(self) -> bool:
        return bool(self.lock_token)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> QueueItemRecord:
        return cls(
            id=str(data.get("id") or ""),
            repo_id=str(data.get("repo_id") or ""),
            trail_id=str(data.get("trail_id") or ""),
            stack_id=str(data.get("stack_id") or ""),
            branch_name=str(data.get("branch_name") or data.get("target_branch") or ""),
            lane=str(data.get("lane") or "default"),
            status=str(data.get("status") or "waiting"),
            priority=coerce_int(data.get("priority"), 0),
            position=coerce_int(data.get("position"), 0),
            lock_token=str(data.get("lock_token") or data.get("version_token") or ""),
            is_culprit=coerce_bool(data.get("is_culprit"), data.get("status") == "culprit"),
            raw=dict(data),
        )


@dataclass(slots=True)
class PositionEtaReport:
    """Estimated queue wait duration and ahead-item count."""

    item_id: str
    position: int = 0
    items_ahead: int = 0
    eta_seconds: int = 0
    lane: str = "default"
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def eta_minutes(self) -> float:
        return round(self.eta_seconds / 60.0, 2)

    @classmethod
    def from_payload(cls, item_id: str, data: Mapping[str, Any]) -> PositionEtaReport:
        return cls(
            item_id=item_id,
            position=coerce_int(data.get("position"), 0),
            items_ahead=coerce_int(data.get("items_ahead", data.get("ahead")), 0),
            eta_seconds=coerce_int(data.get("eta_seconds", data.get("estimated_seconds")), 0),
            lane=str(data.get("lane") or "default"),
            raw=dict(data),
        )


def compute_lane_distribution(items: Sequence[QueueItemRecord]) -> dict[str, dict[str, int]]:
    """Summarize queue counts grouped by lane and status."""
    lanes: dict[str, Counter[str]] = {}
    for item in items:
        lanes.setdefault(item.lane or "default", Counter())[item.status] += 1
    return {lane: dict(counter) for lane, counter in sorted(lanes.items())}


def estimate_batch_wait_seconds(
    items: Sequence[QueueItemRecord],
    *,
    avg_ci_seconds: int = 180,
    batch_size: int = 4,
) -> list[dict[str, Any]]:
    """Compute speculative batch-wave ETA estimates locally for queue previews."""
    active = [i for i in items if i.status == "waiting"]
    active.sort(key=lambda i: (-i.priority, i.position, i.id))
    safe_batch = max(1, int(batch_size))
    plan: list[dict[str, Any]] = []
    for idx, item in enumerate(active):
        wave = (idx // safe_batch) + 1
        plan.append(
            {
                "item_id": item.id,
                "branch_name": item.branch_name,
                "priority": item.priority,
                "wave": wave,
                "eta_seconds": wave * max(1, avg_ci_seconds),
            }
        )
    return plan


def select_culprit_ids(items: Sequence[QueueItemRecord]) -> list[str]:
    """Return IDs of queue entries flagged as culprits."""
    return [i.id for i in items if i.is_culprit]


class MergeQueueResource(BaseSyncResource[QueueItemRecord]):
    """Typed client for speculative merge queue management, optimistic locking, and reordering."""

    resource_path = "/api/v1/merge-queue"
    resource_name = "merge_queue_item"
    model_factory = staticmethod(QueueItemRecord.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        status: str | None = None,
        lane: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List merge queue items with repo, status, and lane filters."""
        params = FilterBuilder().eq("repo_id", repo_id).eq("status", status).eq("lane", lane).build()
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def waiting(self) -> list[dict[str, Any]]:
        """Fetch queue items currently in 'waiting' status."""
        return self._expect_list(self._get("waiting"))

    def batched(self) -> list[dict[str, Any]]:
        """Fetch queue items assigned to an active speculative batch."""
        return self._expect_list(self._get("batched"))

    def branches(self) -> list[dict[str, Any]]:
        """List distinct target branches present in the queue."""
        return self._expect_list(self._get("branches"))

    def culprits(self) -> list[dict[str, Any]]:
        """List items identified as speculative batch culprits."""
        return self._expect_list(self._get("culprits"))

    def next_batch_preview(self, *, batch_size: int = 4, lane: str | None = None) -> dict[str, Any]:
        """Preview the next candidate batch without mutating queue state."""
        params = compact_dict({"batch_size": max(1, batch_size), "lane": lane})
        return self._expect_dict(self._get("next-batch-preview", params=params))

    def get(self, item_id: str) -> dict[str, Any]:
        """Fetch raw merge queue item by UUID."""
        return self._expect_dict(self._get_item(item_id))

    def get_typed(self, item_id: str) -> QueueItemRecord:
        """Fetch typed QueueItemRecord by UUID."""
        return QueueItemRecord.from_payload(self.get(item_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Enqueue a new merge queue entry."""
        return self._expect_dict(self._post("", body=dict(payload or {})))

    def update(
        self,
        item_id: str,
        changes: Mapping[str, Any],
        *,
        lock_token: str | None = None,
    ) -> dict[str, Any]:
        """Patch a queue item, supplying optimistic lock_token to prevent stale writes (409)."""
        body = dict(changes)
        if lock_token is not None:
            body["lock_token"] = lock_token
        return self._expect_dict(self._patch_item(item_id, "", body=body))

    def delete(self, item_id: str) -> dict[str, Any]:
        """Delete a merge queue entry."""
        return self._expect_dict(self._delete_item(item_id))

    def stats(self) -> dict[str, Any]:
        """Retrieve aggregate queue throughput and status counts."""
        return self._expect_dict(self._get("stats"))

    def lock_token(self, item_id: str) -> str:
        """Fetch the latest optimistic concurrency lock token for an item."""
        data = self._expect_dict(self._get_item(item_id, "lock-token"))
        return str(data.get("lock_token") or data.get("token") or "")

    def position_eta(self, item_id: str) -> PositionEtaReport:
        """Query server-estimated position and wait ETA for a queued item."""
        return PositionEtaReport.from_payload(item_id, self._expect_dict(self._get_item(item_id, "position-eta")))

    def promote(self, item_id: str, *, reason: str = "") -> dict[str, Any]:
        """Promote an item closer to the front of the queue."""
        return self._expect_dict(self._post_item(item_id, "promote", body=compact_dict({"reason": reason or None})))

    def reorder(
        self,
        item_id: str,
        *,
        new_position: int,
        lock_token: str | None = None,
    ) -> dict[str, Any]:
        """Move a queue item to a new position, optionally guarded by lock_token."""
        body = compact_dict({"position": max(0, new_position), "new_position": max(0, new_position), "lock_token": lock_token})
        return self._expect_dict(self._post_item(item_id, "reorder", body=body))

    def requeue(self, item_id: str, *, lane: str | None = None) -> dict[str, Any]:
        """Return an ejected/cancelled item to the waiting pool."""
        return self._expect_dict(self._post_item(item_id, "requeue", body=compact_dict({"lane": lane})))

    def cancel(self, item_id: str, *, reason: str = "") -> dict[str, Any]:
        """Cancel a waiting or batched queue entry."""
        return self._expect_dict(self._post_item(item_id, "cancel", body=compact_dict({"reason": reason or None})))

    def eject(self, item_id: str, *, reason: str = "ci_failure") -> dict[str, Any]:
        """Eject a failing item from the speculative queue."""
        return self._expect_dict(self._post_item(item_id, "eject", body={"reason": reason}))

    def mark_culprit(self, item_id: str, *, bisect_run_id: str | None = None) -> dict[str, Any]:
        """Flag an item as the isolated culprit of a failed speculative batch."""
        body = compact_dict({"bisect_run_id": bisect_run_id})
        return self._expect_dict(self._post_item(item_id, "mark-culprit", body=body))

    def rebalance(self, *, lane: str | None = None) -> dict[str, Any]:
        """Compact queue positions and rebalance priority ordering."""
        return self._expect_dict(self._post("rebalance", body=compact_dict({"lane": lane})))

    def simulate_order(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Simulate speculative batch ordering under custom weights."""
        return self._expect_dict(self._post("simulate-order", body=dict(payload)))

    def bulk_cancel(self, item_ids: Sequence[str], *, reason: str = "bulk_cancel") -> BulkOperationReport:
        """Cancel multiple queue items in one batch request."""
        body = {"item_ids": list(item_ids), "reason": reason}
        return self._bulk_post("bulk-cancel", "queue_bulk_cancel", body, requested_count=len(item_ids))

    def bulk_eject(self, item_ids: Sequence[str], *, reason: str = "batch_culprit") -> BulkOperationReport:
        """Eject multiple queue items in one batch request."""
        body = {"item_ids": list(item_ids), "reason": reason}
        return self._bulk_post("bulk-eject", "queue_bulk_eject", body, requested_count=len(item_ids))

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        """Export merge queue entries via /api/v1/merge-queue/export."""
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        """Download OWASP-safe CSV export of merge queue items."""
        return self._export_artifact("export.csv", fmt="csv")

    def update_with_retry_lock(
        self,
        item_id: str,
        changes: Mapping[str, Any],
        *,
        max_attempts: int = 3,
    ) -> dict[str, Any]:
        """Refresh lock_token automatically and retry on HTTP 409 optimistic lock conflict."""
        last_err: AnvilGitConflictError | None = None
        for _ in range(max(1, max_attempts)):
            token = self.lock_token(item_id)
            try:
                return self.update(item_id, changes, lock_token=token)
            except AnvilGitConflictError as exc:
                last_err = exc
        if last_err is not None:
            raise last_err
        raise RuntimeError("Optimistic lock retry exhausted")

    def queue_dashboard_summary(self, *, batch_size: int = 4) -> dict[str, Any]:
        """Gather local lane distributions, culprit IDs, and wave ETAs in one call."""
        items = [QueueItemRecord.from_payload(r) for r in self._iter_raw_all(page_size=100)]
        return {
            "total": len(items),
            "lanes": compute_lane_distribution(items),
            "culprit_ids": select_culprit_ids(items),
            "wave_plan": estimate_batch_wait_seconds(items, batch_size=batch_size),
        }


_QUEUE_FSM: dict[str, frozenset[str]] = {
    "waiting": frozenset({"batched", "cancelled", "ejected"}),
    "batched": frozenset({"testing", "waiting", "cancelled", "ejected", "culprit"}),
    "testing": frozenset({"merged", "waiting", "ejected", "culprit", "cancelled"}),
    "merged": frozenset(),
    "ejected": frozenset({"waiting", "cancelled"}),
    "cancelled": frozenset({"waiting"}),
    "culprit": frozenset({"waiting", "ejected", "cancelled"}),
}


def can_transition_queue_item(current_status: str, target_status: str) -> bool:
    return target_status in _QUEUE_FSM.get(current_status, frozenset())


def partition_queue_by_lane(items: Sequence[QueueItemRecord]) -> dict[str, list[QueueItemRecord]]:
    lanes: dict[str, list[QueueItemRecord]] = {}
    for item in items:
        lanes.setdefault(item.lane or "default", []).append(item)
    for lane_items in lanes.values():
        lane_items.sort(key=lambda row: (-row.priority, row.position, row.id))
    return lanes


def select_speculative_batch(
    items: Sequence[QueueItemRecord],
    *,
    lane: str = "default",
    max_batch_size: int = 4,
    avoid_duplicate_branches: bool = True,
) -> list[QueueItemRecord]:
    candidates = [i for i in items if i.status == "waiting" and (i.lane or "default") == lane]
    candidates.sort(key=lambda row: (-row.priority, row.position, row.id))
    selected: list[QueueItemRecord] = []
    seen_branches: set[str] = set()
    for item in candidates:
        if avoid_duplicate_branches and item.branch_name and item.branch_name in seen_branches:
            continue
        selected.append(item)
        if item.branch_name:
            seen_branches.add(item.branch_name)
        if len(selected) >= max(1, int(max_batch_size)):
            break
    return selected


def compute_rebalanced_positions(items: Sequence[QueueItemRecord], *, lane: str | None = None) -> list[dict[str, Any]]:
    subset = [i for i in items if i.status == "waiting" and (lane is None or i.lane == lane)]
    subset.sort(key=lambda row: (-row.priority, row.position, row.id))
    updates: list[dict[str, Any]] = []
    for new_pos, item in enumerate(subset, start=1):
        if item.position != new_pos:
            updates.append(
                {
                    "item_id": item.id,
                    "old_position": item.position,
                    "new_position": new_pos,
                    "priority": item.priority,
                    "lock_token": item.lock_token,
                }
            )
    return updates


def detect_position_collisions(items: Sequence[QueueItemRecord]) -> dict[str, list[int]]:
    per_lane_pos: dict[str, dict[int, int]] = {}
    for item in items:
        if item.status != "waiting":
            continue
        lane = item.lane or "default"
        counts = per_lane_pos.setdefault(lane, {})
        counts[item.position] = counts.get(item.position, 0) + 1
    return {lane: sorted(pos for pos, cnt in pos_map.items() if cnt > 1) for lane, pos_map in per_lane_pos.items() if any(cnt > 1 for cnt in pos_map.values())}


def compute_starvation_candidates(
    items: Sequence[QueueItemRecord],
    *,
    position_threshold: int = 8,
    max_priority: int = 2,
) -> list[QueueItemRecord]:
    flagged: list[QueueItemRecord] = []
    for item in items:
        if item.status == "waiting" and item.position >= position_threshold and item.priority <= max_priority:
            flagged.append(item)
    flagged.sort(key=lambda row: (-row.position, row.priority))
    return flagged


def simulate_throughput_per_hour(
    *,
    batch_size: int = 4,
    avg_ci_seconds: float = 240.0,
    failure_rate: float = 0.1,
) -> dict[str, float]:
    clamped_fail = max(0.0, min(0.9, float(failure_rate)))
    safe_ci = max(30.0, float(avg_ci_seconds))
    batches_per_hour = 3600.0 / safe_ci
    expected_clean = batches_per_hour * max(1, int(batch_size)) * (1.0 - clamped_fail)
    bisect_overhead = batches_per_hour * clamped_fail * 2.0
    return {
        "batches_per_hour": round(batches_per_hour, 2),
        "expected_merges_per_hour": round(expected_clean, 2),
        "bisect_runs_per_hour": round(bisect_overhead, 2),
    }


def validate_lock_token_match(expected: str, supplied: str) -> bool:
    if not expected:
        return True
    return bool(supplied) and expected.strip() == supplied.strip()


def summarize_queue_bottlenecks(items: Sequence[QueueItemRecord]) -> dict[str, Any]:
    waiting_count = sum(1 for i in items if i.status == "waiting")
    testing_count = sum(1 for i in items if i.status == "testing")
    ejected_count = sum(1 for i in items if i.status == "ejected")
    collisions = detect_position_collisions(items)
    starving = compute_starvation_candidates(items)
    return {
        "waiting": waiting_count,
        "testing": testing_count,
        "ejected": ejected_count,
        "culprit_count": len(select_culprit_ids(items)),
        "position_collisions": collisions,
        "starvation_candidate_ids": [s.id for s in starving],
        "recommended_batch_size": 2 if ejected_count >= 3 else (6 if waiting_count >= 12 else 4),
    }


def build_batch_dispatch_payload(
    items: Sequence[QueueItemRecord],
    *,
    lane: str = "default",
    batch_size: int = 4,
) -> dict[str, Any]:
    chosen = select_speculative_batch(items, lane=lane, max_batch_size=batch_size)
    return {
        "lane": lane,
        "size": len(chosen),
        "item_ids": [c.id for c in chosen],
        "branches": [c.branch_name for c in chosen],
        "lock_tokens": {c.id: c.lock_token for c in chosen if c.lock_token},
    }


def rank_items_for_fast_lane(items: Sequence[QueueItemRecord], *, min_priority: int = 5) -> list[str]:
    eligible = [i for i in items if i.status == "waiting" and i.priority >= min_priority and not i.is_culprit]
    eligible.sort(key=lambda row: (-row.priority, row.position))
    return [row.id for row in eligible]


def build_queue_aging_report(
    items: Sequence[QueueItemRecord],
    *,
    avg_ci_seconds: int = 180,
    batch_size: int = 4,
) -> dict[str, Any]:
    plan = estimate_batch_wait_seconds(items, avg_ci_seconds=avg_ci_seconds, batch_size=batch_size)
    max_eta = max((row["eta_seconds"] for row in plan), default=0)
    waves = max((row["wave"] for row in plan), default=0)
    return {
        "waiting_count": len(plan),
        "wave_count": waves,
        "max_eta_seconds": max_eta,
        "max_eta_minutes": round(max_eta / 60.0, 2),
        "plan": plan,
    }


def compute_priority_boost_plan(
    items: Sequence[QueueItemRecord],
    *,
    boost_delta: int = 2,
    max_priority: int = 10,
) -> list[dict[str, Any]]:
    starving = compute_starvation_candidates(items)
    actions: list[dict[str, Any]] = []
    for item in starving:
        target = min(max_priority, item.priority + max(1, boost_delta))
        actions.append(
            {
                "item_id": item.id,
                "branch_name": item.branch_name,
                "old_priority": item.priority,
                "new_priority": target,
                "lock_token": item.lock_token,
            }
        )
    return actions


def check_stack_integrity_in_queue(items: Sequence[QueueItemRecord]) -> dict[str, Any]:
    by_stack: dict[str, list[QueueItemRecord]] = {}
    for item in items:
        if item.stack_id and item.status in {"waiting", "batched", "testing"}:
            by_stack.setdefault(item.stack_id, []).append(item)
    mixed_lanes: dict[str, list[str]] = {}
    for stack_id, group in by_stack.items():
        lanes = sorted({g.lane or "default" for g in group})
        if len(lanes) > 1:
            mixed_lanes[stack_id] = lanes
    return {
        "tracked_stacks": len(by_stack),
        "mixed_lane_stacks": mixed_lanes,
        "consistent": not mixed_lanes,
    }


def compute_lane_sla_health(items: Sequence[QueueItemRecord], *, max_ejected_ratio: float = 0.25) -> dict[str, dict[str, Any]]:
    grouped = partition_queue_by_lane(items)
    report: dict[str, dict[str, Any]] = {}
    for lane, lane_items in grouped.items():
        total = len(lane_items)
        ejected = sum(1 for i in lane_items if i.status in {"ejected", "culprit"})
        ratio = round(ejected / total, 4) if total else 0.0
        report[lane] = {
            "total": total,
            "ejected_or_culprit": ejected,
            "failure_ratio": ratio,
            "healthy": ratio <= max_ejected_ratio,
        }
    return report


def format_queue_table_rows(items: Sequence[QueueItemRecord]) -> list[str]:
    ordered = sorted(items, key=lambda i: (i.lane, i.position, -i.priority))
    lines = ["POS | LANE | STATUS | PRIO | BRANCH | ID"]
    for item in ordered:
        lines.append(
            f"{item.position:03d} | {item.lane} | {item.status} | {item.priority} | {item.branch_name} | {item.id[:8]}"
        )
    return lines


def detect_duplicate_trail_enqueues(items: Sequence[QueueItemRecord]) -> dict[str, list[str]]:
    by_trail: dict[str, list[str]] = {}
    for item in items:
        if item.trail_id and item.status in {"waiting", "batched", "testing"}:
            by_trail.setdefault(item.trail_id, []).append(item.id)
    return {tid: ids for tid, ids in by_trail.items() if len(ids) > 1}


def recommend_requeue_candidates(items: Sequence[QueueItemRecord]) -> list[str]:
    return [i.id for i in items if i.status == "ejected" and not i.is_culprit]
