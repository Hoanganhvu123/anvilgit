"""Typed synchronous SDK resource for AnvilGit /api/v1/merge-trains endpoints."""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from ..pagination import Page
from .base import (
    BaseSyncResource,
    ExportArtifact,
    FilterBuilder,
    ValidationReport,
    coerce_bool,
    coerce_float,
    coerce_int,
    coerce_str_list,
    compact_dict,
    is_valid_hex_sha,
)

MergeTrainStatus = Literal["waiting", "rebasing", "running", "merged", "ejected", "cancelled"]

TERMINAL_CAR_STATUSES: frozenset[str] = frozenset({"merged", "ejected", "cancelled"})
ACTIVE_CAR_STATUSES: frozenset[str] = frozenset({"waiting", "rebasing", "running"})

TRAIN_CAR_TRANSITIONS: dict[str, frozenset[str]] = {
    "waiting": frozenset({"rebasing", "running", "ejected", "cancelled"}),
    "rebasing": frozenset({"waiting", "running", "ejected", "cancelled"}),
    "running": frozenset({"merged", "rebasing", "ejected", "cancelled"}),
    "merged": frozenset(),
    "ejected": frozenset({"waiting"}),
    "cancelled": frozenset({"waiting"}),
}

_SAFE_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,180}$")


@dataclass(slots=True)
class MergeTrainCarRecord:
    """Typed speculative Merge Train car matching map_merge_train_car DTO."""

    id: str
    car_code: str = ""
    repo_id: str = ""
    trail_id: str = ""
    batch_id: str = ""
    pipeline_run_id: str = ""
    worktree_id: str = ""
    target_branch: str = "main"
    source_branch: str = ""
    source_sha: str = ""
    target_sha: str = ""
    speculative_sha: str = ""
    merged_ref: str = ""
    position: int = 0
    status: str = "waiting"
    changed_files: list[str] = field(default_factory=list)
    auto_merge_enabled: bool = True
    rebase_required: bool = False
    conflict_detected: bool = False
    eject_reason: str = ""
    duration_seconds: float = 0.0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_CAR_STATUSES

    @property
    def is_head_of_train(self) -> bool:
        return self.position == 1 and self.status in ACTIVE_CAR_STATUSES

    @property
    def allowed_transitions(self) -> tuple[str, ...]:
        return tuple(sorted(TRAIN_CAR_TRANSITIONS.get(self.status, frozenset())))

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> MergeTrainCarRecord:
        files = coerce_str_list(data.get("changed_files_json"))
        return cls(
            id=str(data.get("id") or ""),
            car_code=str(data.get("car_code") or ""),
            repo_id=str(data.get("repo_id") or ""),
            trail_id=str(data.get("trail_id") or ""),
            batch_id=str(data.get("batch_id") or ""),
            pipeline_run_id=str(data.get("pipeline_run_id") or ""),
            worktree_id=str(data.get("worktree_id") or ""),
            target_branch=str(data.get("target_branch") or "main"),
            source_branch=str(data.get("source_branch") or ""),
            source_sha=str(data.get("source_sha") or ""),
            target_sha=str(data.get("target_sha") or ""),
            speculative_sha=str(data.get("speculative_sha") or ""),
            merged_ref=str(data.get("merged_ref") or ""),
            position=coerce_int(data.get("position"), 0),
            status=str(data.get("status") or "waiting"),
            changed_files=files,
            auto_merge_enabled=coerce_bool(data.get("auto_merge_enabled"), True),
            rebase_required=coerce_bool(data.get("rebase_required"), False),
            conflict_detected=coerce_bool(data.get("conflict_detected"), False),
            eject_reason=str(data.get("eject_reason") or ""),
            duration_seconds=coerce_float(data.get("duration_seconds"), 0.0),
            raw=dict(data),
        )


@dataclass(slots=True)
class TrainChainSnapshot:
    """Ordered speculative chain state returned by /api/v1/merge-trains/chain."""

    target_branch: str
    base_sha: str
    cars: list[MergeTrainCarRecord] = field(default_factory=list)
    overlap_pairs: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def active_depth(self) -> int:
        return sum(1 for car in self.cars if not car.is_terminal)

    @property
    def conflict_count(self) -> int:
        return sum(1 for car in self.cars if car.conflict_detected)

    @classmethod
    def from_payload(cls, target_branch: str, data: Mapping[str, Any]) -> TrainChainSnapshot:
        raw_cars = data.get("cars") or data.get("chain") or data.get("items") or []
        cars = [MergeTrainCarRecord.from_payload(c) for c in raw_cars if isinstance(c, Mapping)]
        raw_overlaps = data.get("overlaps") or data.get("overlap_pairs") or []
        overlaps = [dict(o) for o in raw_overlaps if isinstance(o, Mapping)]
        return cls(
            target_branch=str(data.get("target_branch") or target_branch),
            base_sha=str(data.get("base_sha") or ""),
            cars=cars,
            overlap_pairs=overlaps,
            raw=dict(data),
        )


@dataclass(slots=True)
class TrainCascadePlan:
    """Simulated downstream rebase cascade produced after ejecting a train car."""

    ejected_car_id: str
    affected_car_ids: list[str] = field(default_factory=list)
    recomputed_shas: dict[str, str] = field(default_factory=dict)
    reassigned_positions: dict[str, int] = field(default_factory=dict)
    reason: str = ""

    @property
    def cascade_size(self) -> int:
        return len(self.affected_car_ids)


def can_transition_train_car(current_status: str, target_status: str) -> bool:
    """Verify strict MergeTrainCar FSM transitions locally."""
    return current_status == target_status or target_status in TRAIN_CAR_TRANSITIONS.get(current_status, frozenset())


def build_train_ref_name(mr_iid: int | str, position: int) -> str:
    """Synthesize canonical GitLab-style speculative train ref path."""
    safe_pos = max(1, int(position))
    safe_id = str(mr_iid).strip().lstrip("#") or "0"
    return f"refs/merge-requests/{safe_id}/train-{safe_pos}"


def compute_speculative_chain_digest(parent_sha: str, source_sha: str, position: int) -> str:
    """Derive deterministic speculative commit digest for local chain previews."""
    seed = f"{parent_sha.strip()}:{source_sha.strip()}:pos={max(1, int(position))}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:40]


def find_overlapping_car_files(cars: Sequence[MergeTrainCarRecord]) -> list[dict[str, Any]]:
    """Identify pairs of active cars modifying identical repository file paths."""
    file_owners: dict[str, list[MergeTrainCarRecord]] = defaultdict(list)
    for car in cars:
        if car.is_terminal:
            continue
        for path in sorted(set(car.changed_files)):
            if path.strip():
                file_owners[path.strip()].append(car)
    pair_hits: dict[tuple[str, str], set[str]] = defaultdict(set)
    for path, owners in file_owners.items():
        if len(owners) < 2:
            continue
        for idx, left in enumerate(owners):
            for right in owners[idx + 1 :]:
                pair_key = tuple(sorted((left.id or left.car_code, right.id or right.car_code)))
                pair_hits[(pair_key[0], pair_key[1])].add(path)
    return [
        {"car_a": pair[0], "car_b": pair[1], "shared_files": sorted(paths), "overlap_count": len(paths)}
        for pair, paths in sorted(pair_hits.items())
    ]


def simulate_local_ejection_cascade(
    cars: Sequence[MergeTrainCarRecord],
    eject_car_id: str,
    *,
    base_sha: str = "",
    reason: str = "Speculative CI failed",
) -> TrainCascadePlan:
    """Simulate ejecting one car and recomputing speculative SHAs for downstream cars."""
    ordered = sorted((c for c in cars if not c.is_terminal), key=lambda c: (c.position, c.car_code or c.id))
    survivors = [c for c in ordered if c.id != eject_car_id]
    affected: list[str] = []
    shas: dict[str, str] = {}
    positions: dict[str, int] = {}
    ejected_pos = next((c.position for c in ordered if c.id == eject_car_id), 0)
    parent_sha = base_sha.strip() or (ordered[0].target_sha if ordered else "0" * 40)
    for new_pos, car in enumerate(survivors, start=1):
        positions[car.id] = new_pos
        spec_sha = compute_speculative_chain_digest(parent_sha, car.source_sha or car.id, new_pos)
        shas[car.id] = spec_sha
        if ejected_pos > 0 and car.position > ejected_pos:
            affected.append(car.id)
        parent_sha = spec_sha
    return TrainCascadePlan(
        ejected_car_id=eject_car_id,
        affected_car_ids=affected,
        recomputed_shas=shas,
        reassigned_positions=positions,
        reason=reason,
    )


def compute_train_throughput_metrics(cars: Sequence[MergeTrainCarRecord]) -> dict[str, Any]:
    """Summarize merge train success ratio, ejection rate, and mean cycle duration."""
    counts: Counter[str] = Counter(car.status for car in cars)
    merged = counts.get("merged", 0)
    ejected = counts.get("ejected", 0)
    completed = merged + ejected + counts.get("cancelled", 0)
    durations = [car.duration_seconds for car in cars if car.duration_seconds > 0]
    avg_dur = round(sum(durations) / len(durations), 2) if durations else 0.0
    p95_dur = 0.0
    if durations:
        ranked = sorted(durations)
        idx = min(len(ranked) - 1, int(round(0.95 * (len(ranked) - 1))))
        p95_dur = round(ranked[idx], 2)
    return {
        "total_cars": len(cars),
        "active_cars": sum(counts.get(s, 0) for s in ACTIVE_CAR_STATUSES),
        "merged": merged,
        "ejected": ejected,
        "success_rate": round(merged / completed, 4) if completed > 0 else 0.0,
        "ejection_rate": round(ejected / completed, 4) if completed > 0 else 0.0,
        "avg_duration_seconds": avg_dur,
        "p95_duration_seconds": p95_dur,
        "by_status": dict(counts),
    }


def plan_fast_forward_window(
    cars: Sequence[MergeTrainCarRecord],
    *,
    max_batch: int = 5,
) -> dict[str, Any]:
    """Select the longest conflict-free contiguous prefix eligible for fast-forward merge."""
    ordered = sorted((c for c in cars if not c.is_terminal), key=lambda c: (c.position, c.car_code))
    eligible: list[str] = []
    seen_files: set[str] = set()
    stop_reason = ""
    cap = max(1, int(max_batch))
    for car in ordered:
        if len(eligible) >= cap:
            stop_reason = "batch_cap_reached"
            break
        if car.conflict_detected:
            stop_reason = f"conflict_at:{car.car_code or car.id}"
            break
        if car.rebase_required:
            stop_reason = f"rebase_required_at:{car.car_code or car.id}"
            break
        if not car.auto_merge_enabled:
            stop_reason = f"auto_merge_disabled:{car.car_code or car.id}"
            break
        overlaps = seen_files & set(car.changed_files)
        if overlaps:
            stop_reason = f"file_overlap:{sorted(overlaps)[0]}"
            break
        eligible.append(car.id)
        seen_files.update(car.changed_files)
    return {
        "promote_car_ids": eligible,
        "count": len(eligible),
        "touched_file_count": len(seen_files),
        "stop_reason": stop_reason or "queue_drained",
    }


def validate_car_admission_spec(payload: Mapping[str, Any]) -> list[str]:
    """Pre-check merge train admission payload for branch traversal or malformed SHAs."""
    errors: list[str] = []
    for key in ("target_branch", "source_branch"):
        raw = payload.get(key)
        if raw is not None:
            text = str(raw).strip()
            if not text or ".." in text or not _SAFE_BRANCH_RE.fullmatch(text):
                errors.append(f"Invalid {key}: {raw!r}")
    for sha_key in ("source_sha", "target_sha"):
        sha_val = str(payload.get(sha_key) or "").strip()
        if sha_val and not is_valid_hex_sha(sha_val):
            errors.append(f"{sha_key} must be a 7-64 character hex SHA")
    if "min_eval_score" in payload:
        score = coerce_float(payload["min_eval_score"], -1.0)
        if score < 0.0 or score > 100.0:
            errors.append("min_eval_score must be between 0 and 100")
    return errors


def diff_train_car_snapshots(before: MergeTrainCarRecord, after: MergeTrainCarRecord) -> dict[str, Any]:
    """Compare two observations of the same merge train car to surface re-sequencing or rebases."""
    deltas: dict[str, dict[str, Any]] = {}
    for attr in ("position", "status", "speculative_sha", "merged_ref", "rebase_required", "conflict_detected", "eject_reason"):
        prev = getattr(before, attr)
        curr = getattr(after, attr)
        if prev != curr:
            deltas[attr] = {"before": prev, "after": curr}
    return {
        "car_id": after.id or before.id,
        "position_shift": after.position - before.position,
        "changed_keys": sorted(deltas.keys()),
        "deltas": deltas,
    }


def format_train_chain_markdown(cars: Sequence[MergeTrainCarRecord]) -> str:
    """Render an ordered Markdown table summarizing active merge train positions."""
    lines = ["| Pos | Car | Branch | Status | Ref | Rebase | Conflict |", "| ---: | --- | --- | --- | --- | --- | --- |"]
    for car in sorted(cars, key=lambda c: (c.position, c.car_code)):
        lines.append(
            f"| {car.position} | `{car.car_code or car.id[:8]}` | `{car.source_branch}` | "
            f"`{car.status}` | `{car.merged_ref or '-'}` | {'yes' if car.rebase_required else 'no'} | "
            f"{'yes' if car.conflict_detected else 'no'} |"
        )
    return "\n".join(lines)


def _train_list_query(
    page: int,
    page_size: int,
    *,
    repo_id: str | None = None,
    target_branch: str | None = None,
    status: str | None = None,
    trail_id: str | None = None,
    query: str | None = None,
) -> dict[str, Any]:
    size = max(1, min(200, int(page_size)))
    current = max(1, int(page))
    params = (
        FilterBuilder()
        .eq("repo_id", repo_id)
        .eq("target_branch", target_branch)
        .eq("status", status)
        .eq("trail_id", trail_id)
        .eq("limit", size)
        .eq("offset", (current - 1) * size)
        .search(query)
        .build()
    )
    return params


class MergeTrainsResource(BaseSyncResource[MergeTrainCarRecord]):
    """Synchronous client for /api/v1/merge-trains speculative CI queue endpoints."""

    resource_path = "/api/v1/merge-trains"
    resource_name = "merge_train_car"
    model_factory = staticmethod(MergeTrainCarRecord.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        target_branch: str | None = None,
        status: str | None = None,
        trail_id: str | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List merge train cars ordered by queue position."""
        params = _train_list_query(
            page,
            page_size,
            repo_id=repo_id,
            target_branch=target_branch,
            status=status,
            trail_id=trail_id,
            query=query,
        )
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def iter_all(self, *, page_size: int = 100, repo_id: str | None = None, target_branch: str | None = None) -> list[MergeTrainCarRecord]:
        """Collect all merge train cars matching optional repository and branch filters."""
        query = compact_dict({"repo_id": repo_id, "target_branch": target_branch})
        return [MergeTrainCarRecord.from_payload(item) for item in self._iter_raw_all(page_size=page_size, params=query)]

    def get(self, car_id: str) -> dict[str, Any]:
        """Fetch a single merge train car payload by UUID."""
        return self._expect_dict(self._get_item(car_id))

    def get_typed(self, car_id: str) -> MergeTrainCarRecord:
        """Fetch a merge train car decoded into MergeTrainCarRecord."""
        return MergeTrainCarRecord.from_payload(self.get(car_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Create a merge train car (empty payload {} allowed)."""
        return self._expect_dict(self._post("", body=dict(payload or {})))

    def update(self, car_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable metadata on a merge train car."""
        return self._expect_dict(self._patch_item(car_id, "", body=dict(changes)))

    def delete(self, car_id: str) -> dict[str, Any]:
        """Remove a merge train car by UUID."""
        return self._expect_dict(self._delete_item(car_id))

    def stats(self, *, repo_id: str | None = None, target_branch: str | None = None) -> dict[str, Any]:
        """Retrieve aggregate train car counts and duration KPIs."""
        return self._expect_dict(self._get("stats", params=compact_dict({"repo_id": repo_id, "target_branch": target_branch})))

    def export(self, *, fmt: Literal["csv", "json", "jsonl"] = "csv", repo_id: str | None = None) -> ExportArtifact:
        """Download OWASP-safe CSV or JSON export of merge train cars."""
        return self._export_artifact("export", fmt=fmt, params=compact_dict({"format": fmt, "repo_id": repo_id}))

    def admit(
        self,
        payload: Mapping[str, Any],
        *,
        prevalidate: bool = True,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Admit a verified trail/branch onto the speculative merge train."""
        if prevalidate:
            problems = validate_car_admission_spec(payload)
            if problems:
                raise ValueError("; ".join(problems))
        return self._expect_dict(self._post("admit", body=dict(payload), idempotency_key=idempotency_key))

    def chain(self, *, repo_id: str | None = None, target_branch: str = "main") -> TrainChainSnapshot:
        """Retrieve the ordered speculative commit chain for a target branch."""
        raw = self._expect_dict(self._get("chain", params=compact_dict({"repo_id": repo_id, "target_branch": target_branch})))
        return TrainChainSnapshot.from_payload(target_branch, raw)

    def advance(
        self,
        *,
        repo_id: str | None = None,
        target_branch: str = "main",
        base_sha: str = "",
    ) -> dict[str, Any]:
        """Advance head-of-train cars and merge passing speculative commits."""
        body = compact_dict({"repo_id": repo_id, "target_branch": target_branch, "base_sha": base_sha or None})
        return self._expect_dict(self._post("advance", body=body))

    def telemetry(self, *, repo_id: str | None = None, target_branch: str | None = None) -> dict[str, Any]:
        """Fetch server-computed merge train throughput and ejection telemetry."""
        return self._expect_dict(self._get("telemetry", params=compact_dict({"repo_id": repo_id, "target_branch": target_branch})))

    def fast_forward_plan(self, *, repo_id: str | None = None, target_branch: str = "main") -> dict[str, Any]:
        """Request the server-side fast-forward promotion plan for waiting cars."""
        return self._expect_dict(self._get("fast-forward-plan", params=compact_dict({"repo_id": repo_id, "target_branch": target_branch})))

    def eject(
        self,
        car_id: str,
        *,
        reason: str = "Speculative CI check failed",
        base_sha: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Eject a failing car and trigger cascading downstream rebase."""
        body = compact_dict({"reason": reason, "base_sha": base_sha or None, "dry_run": dry_run})
        return self._expect_dict(self._post_item(car_id, "eject", body=body))

    def transition(
        self,
        car_id: str,
        target_status: MergeTrainStatus,
        *,
        current_status: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """Transition a merge train car across waiting/rebasing/running/merged/ejected/cancelled."""
        if current_status and not force and not can_transition_train_car(current_status, target_status):
            raise ValueError(f"Illegal merge train transition: {current_status!r} -> {target_status!r}")
        return self._expect_dict(self._post_item(car_id, "transition", body={"status": target_status, "target_status": target_status, "force": force}))

    def rebase_preview(self, car_id: str, *, base_sha: str = "") -> dict[str, Any]:
        """Preview downstream SHA recomputation and file overlap impact for a car."""
        return self._expect_dict(self._get_item(car_id, "rebase-preview", params=compact_dict({"base_sha": base_sha or None})))

    def admit_and_inspect(self, payload: Mapping[str, Any], *, target_branch: str = "main") -> dict[str, Any]:
        """Admit a car and immediately fetch the updated speculative chain snapshot."""
        admitted = self.admit(payload)
        branch = str(admitted.get("target_branch") or target_branch)
        repo = admitted.get("repo_id") or payload.get("repo_id")
        snapshot = self.chain(repo_id=str(repo) if repo else None, target_branch=branch)
        return {"admitted": admitted, "active_depth": snapshot.active_depth, "conflict_count": snapshot.conflict_count, "chain": snapshot.raw}

    def dry_run_queue_health(self, *, repo_id: str | None = None, target_branch: str = "main") -> ValidationReport:
        """Evaluate chain overlap and conflict health locally from the live train snapshot."""
        snap = self.chain(repo_id=repo_id, target_branch=target_branch)
        overlaps = find_overlapping_car_files(snap.cars)
        reasons = [f"conflict_detected:{c.car_code or c.id}" for c in snap.cars if c.conflict_detected]
        warnings = [f"overlap:{o['car_a']}<>{o['car_b']}:{o['overlap_count']}" for o in overlaps]
        details = {"active_depth": snap.active_depth, "overlaps": overlaps, "throughput": compute_train_throughput_metrics(snap.cars)}
        return ValidationReport(valid=not reasons, subject="merge_train_chain", reasons=reasons, warnings=warnings, raw=details)


__all__ = [
    "ACTIVE_CAR_STATUSES",
    "TERMINAL_CAR_STATUSES",
    "TRAIN_CAR_TRANSITIONS",
    "MergeTrainCarRecord",
    "MergeTrainStatus",
    "MergeTrainsResource",
    "TrainCascadePlan",
    "TrainChainSnapshot",
    "build_train_ref_name",
    "can_transition_train_car",
    "compute_speculative_chain_digest",
    "compute_train_throughput_metrics",
    "diff_train_car_snapshots",
    "find_overlapping_car_files",
    "format_train_chain_markdown",
    "plan_fast_forward_window",
    "simulate_local_ejection_cascade",
    "validate_car_admission_spec",
]
