"""GitLab Merge Train speculative car queue, pipeline-ref synthesis, ejection, and cascading rebase engine."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.db.models import AgentTrail, MergeTrainCar

MAX_TRAIN_LENGTH = 20
ACTIVE_TRAIN_STATUSES = frozenset({"waiting", "rebasing", "running"})
TERMINAL_TRAIN_STATUSES = frozenset({"merged", "ejected", "cancelled"})
DRAFT_TITLE_RE = re.compile(r"^\s*(?:draft|wip)\s*:", re.IGNORECASE)

TRAIN_CAR_FSM: dict[str, frozenset[str]] = {
    "waiting": frozenset({"running", "rebasing", "ejected", "cancelled"}),
    "rebasing": frozenset({"running", "waiting", "ejected", "cancelled"}),
    "running": frozenset({"merged", "ejected", "rebasing", "cancelled"}),
    "merged": frozenset(),
    "ejected": frozenset({"waiting", "cancelled"}),
    "cancelled": frozenset({"waiting"}),
}


class MergeTrainStateError(ValueError):
    """Raised on illegal MergeTrainCar state transitions or queue admission violations."""


@dataclass(frozen=True)
class TrainAdmissionResult:
    """Decision record emitted before adding a trail/branch car onto a merge train."""

    allowed: bool
    reasons: tuple[str, ...]
    warnings: tuple[str, ...]
    projected_position: int
    merged_ref: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "reasons": list(self.reasons),
            "warnings": list(self.warnings),
            "projected_position": self.projected_position,
            "merged_ref": self.merged_ref,
        }


@dataclass(frozen=True)
class SpeculativeCarNode:
    """Computed speculative merge state for one car in the ordered train queue."""

    car_id: str
    car_code: str
    position: int
    source_branch: str
    source_sha: str
    parent_target_sha: str
    speculative_sha: str
    merged_ref: str
    overlap_files: list[str]
    conflict_risk: str
    rebase_required: bool
    action: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CascadeEjectionPlan:
    """Outcome of ejecting one failing car and rebuilding downstream speculative cars."""

    target_branch: str
    base_sha: str
    ejected_car_code: str
    eject_reason: str
    preserved_cars: list[str]
    rebased_cars: list[SpeculativeCarNode]
    conflict_alerts: list[dict[str, Any]]
    estimated_saved_seconds: float
    cascade_summary: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_branch": self.target_branch,
            "base_sha": self.base_sha,
            "ejected_car_code": self.ejected_car_code,
            "eject_reason": self.eject_reason,
            "preserved_cars": self.preserved_cars,
            "rebased_cars": [node.to_dict() for node in self.rebased_cars],
            "conflict_alerts": self.conflict_alerts,
            "estimated_saved_seconds": self.estimated_saved_seconds,
            "cascade_summary": self.cascade_summary,
            "metadata": self.metadata,
        }


def assert_train_transition(current_status: str, target_status: str) -> None:
    """Enforce legal MergeTrainCar FSM state transition."""
    allowed = TRAIN_CAR_FSM.get(current_status)
    if allowed is None:
        raise MergeTrainStateError(f"Unknown merge train car status: {current_status!r}")
    if target_status not in allowed:
        raise MergeTrainStateError(f"Illegal merge train transition: {current_status!r} -> {target_status!r}")


def synthesize_train_ref(target_branch: str, car_code: str, position: int) -> str:
    """Synthesize GitLab-style speculative merge train pipeline ref path."""
    clean_branch = re.sub(r"[^a-zA-Z0-9._-]+", "-", (target_branch or "main").strip()).strip("-")
    digits = re.sub(r"[^0-9]", "", car_code or "") or str(position)
    return f"refs/merge-requests/{digits}/train-{clean_branch}-p{max(1, position)}"


def compute_speculative_sha(parent_sha: str, source_sha: str, target_branch: str, position: int) -> str:
    """Derive deterministic speculative merge commit SHA linking sequential train cars."""
    payload = f"anvil-train:{target_branch}:{position}:{parent_sha}:{source_sha}".encode("utf-8")
    return hashlib.sha1(payload, usedforsecurity=False).hexdigest()


def detect_file_overlaps(
    changed_files: Sequence[str],
    preceding_cars: Sequence[Sequence[str]],
) -> tuple[list[str], str]:
    """Identify overlapping modified paths between a car and preceding speculative cars."""
    current = {p.strip().replace("\\", "/") for p in changed_files if p and p.strip()}
    if not current:
        return [], "none"
    prior_union: set[str] = set()
    for prior in preceding_cars:
        prior_union.update(p.strip().replace("\\", "/") for p in prior if p and p.strip())
    overlaps = sorted(current & prior_union)
    if not overlaps:
        return [], "none"
    if any(p.endswith(("models.py", "0001_initial_schema.py", "0002_gitlab_parity_v2.py", "security.py")) for p in overlaps):
        return overlaps, "high"
    ratio = len(overlaps) / max(1, len(current))
    if ratio >= 0.5 or len(overlaps) >= 3:
        return overlaps, "high"
    return overlaps, "medium"


def evaluate_train_admission(
    *,
    source_branch: str,
    target_branch: str,
    car_code: str,
    active_cars: Sequence[MergeTrainCar],
    trail: AgentTrail | None = None,
    min_eval_score: float = 75.0,
    max_length: int = MAX_TRAIN_LENGTH,
    draft_title: str = "",
) -> TrainAdmissionResult:
    """Validate whether a branch/trail may board the target branch's speculative merge train."""
    reasons: list[str] = []
    warnings: list[str] = []
    cap = min(max(1, max_length), MAX_TRAIN_LENGTH)
    if len(active_cars) >= cap:
        reasons.append(f"Merge train for '{target_branch}' is full ({len(active_cars)}/{cap} cars)")
    if source_branch.strip() == target_branch.strip():
        reasons.append("Source branch cannot equal target branch")
    if draft_title and DRAFT_TITLE_RE.match(draft_title):
        reasons.append("Draft/WIP merge requests cannot enter merge train")
    if any(c.source_branch == source_branch for c in active_cars):
        reasons.append(f"Branch '{source_branch}' already has an active car on the train")
    if trail is not None:
        if any(c.trail_id == trail.id for c in active_cars):
            reasons.append(f"Trail '{trail.trail_code}' is already queued on the train")
        if trail.tamper_count > 0:
            reasons.append(f"Trail '{trail.trail_code}' has {trail.tamper_count} unresolved assertion tamper finding(s)")
        if trail.gate_decision == "fail":
            reasons.append(f"Trail '{trail.trail_code}' failed Trail Gate verification")
        if trail.gate_decision == "warn":
            warnings.append(f"Trail '{trail.trail_code}' carries a warn verdict; auto-merge monitor enabled")
        if trail.eval_score < min_eval_score and trail.gate_decision != "waived":
            reasons.append(f"Trail eval score {trail.eval_score:.1f} below train threshold {min_eval_score:.1f}")
        if DRAFT_TITLE_RE.match(trail.title or ""):
            reasons.append(f"Trail '{trail.trail_code}' is marked Draft/WIP")

    next_pos = len(active_cars) + 1
    merged_ref = synthesize_train_ref(target_branch, car_code, next_pos)
    return TrainAdmissionResult(
        allowed=not reasons,
        reasons=tuple(reasons),
        warnings=tuple(warnings),
        projected_position=next_pos,
        merged_ref=merged_ref,
    )


def build_speculative_chain(
    cars: Sequence[MergeTrainCar],
    *,
    target_branch: str,
    base_sha: str,
) -> list[SpeculativeCarNode]:
    """Compute chained speculative SHAs, refs, and conflict risk across ordered cars."""
    parent_sha = base_sha
    seen_files: list[Sequence[str]] = []
    nodes: list[SpeculativeCarNode] = []
    for idx, car in enumerate(cars, start=1):
        files = list(car.changed_files_json or [])
        overlaps, risk = detect_file_overlaps(files, seen_files)
        spec_sha = compute_speculative_sha(parent_sha, car.source_sha or car.car_code, target_branch, idx)
        merged_ref = synthesize_train_ref(target_branch, car.car_code, idx)
        changed = (spec_sha != car.speculative_sha) or (idx != car.position) or (merged_ref != car.merged_ref)
        nodes.append(
            SpeculativeCarNode(
                car_id=car.id,
                car_code=car.car_code,
                position=idx,
                source_branch=car.source_branch,
                source_sha=car.source_sha,
                parent_target_sha=parent_sha,
                speculative_sha=spec_sha,
                merged_ref=merged_ref,
                overlap_files=overlaps,
                conflict_risk=risk,
                rebase_required=changed,
                action="rebase_speculative" if changed else "keep_pipeline",
            )
        )
        parent_sha = spec_sha
        seen_files.append(files)
    return nodes


def simulate_car_ejection_cascade(
    cars: Sequence[MergeTrainCar],
    *,
    eject_car_id: str,
    target_branch: str,
    base_sha: str,
    reason: str,
    avg_job_seconds: float = 95.0,
) -> CascadeEjectionPlan:
    """Eject one failing car and simulate selective cascading rebase only for downstream cars."""
    ordered = sorted(cars, key=lambda c: (c.position, c.enqueued_at))
    target_idx: int | None = None
    for idx, car in enumerate(ordered):
        if car.id == eject_car_id or car.car_code == eject_car_id:
            target_idx = idx
            break
    if target_idx is None:
        raise MergeTrainStateError(f"Car {eject_car_id!r} not found in train for '{target_branch}'")

    ejected = ordered[target_idx]
    preserved_slice = ordered[:target_idx]
    downstream_slice = ordered[target_idx + 1 :]
    preserved_codes = [c.car_code for c in preserved_slice]

    running_parent = preserved_slice[-1].speculative_sha if preserved_slice else base_sha
    prior_files: list[Sequence[str]] = [list(c.changed_files_json or []) for c in preserved_slice]
    rebased: list[SpeculativeCarNode] = []
    alerts: list[dict[str, Any]] = []

    for offset, car in enumerate(downstream_slice, start=1):
        new_pos = len(preserved_slice) + offset
        files = list(car.changed_files_json or [])
        overlaps, risk = detect_file_overlaps(files, prior_files)
        new_spec = compute_speculative_sha(running_parent, car.source_sha or car.car_code, target_branch, new_pos)
        new_ref = synthesize_train_ref(target_branch, car.car_code, new_pos)
        node = SpeculativeCarNode(
            car_id=car.id,
            car_code=car.car_code,
            position=new_pos,
            source_branch=car.source_branch,
            source_sha=car.source_sha,
            parent_target_sha=running_parent,
            speculative_sha=new_spec,
            merged_ref=new_ref,
            overlap_files=overlaps,
            conflict_risk=risk,
            rebase_required=True,
            action="cascade_rebase",
        )
        rebased.append(node)
        if risk in ("medium", "high"):
            alerts.append({"car_code": car.car_code, "overlap_files": overlaps, "risk": risk})
        running_parent = new_spec
        prior_files.append(files)

    saved_seconds = round(len(preserved_slice) * max(10.0, avg_job_seconds), 2)
    summary = (
        f"Ejected {ejected.car_code} ({reason}); preserved {len(preserved_codes)} upstream car(s), "
        f"cascaded rebase across {len(rebased)} downstream car(s), saving ~{saved_seconds:.0f}s CI time."
    )
    return CascadeEjectionPlan(
        target_branch=target_branch,
        base_sha=base_sha,
        ejected_car_code=ejected.car_code,
        eject_reason=reason,
        preserved_cars=preserved_codes,
        rebased_cars=rebased,
        conflict_alerts=alerts,
        estimated_saved_seconds=saved_seconds,
        cascade_summary=summary,
        metadata={"ejected_position": ejected.position, "remaining_count": len(preserved_slice) + len(rebased)},
    )


def _load_active_cars(session: Session, repo_id: str, target_branch: str) -> list[MergeTrainCar]:
    stmt = (
        select(MergeTrainCar)
        .where(
            MergeTrainCar.repo_id == repo_id,
            MergeTrainCar.target_branch == target_branch,
            MergeTrainCar.status.in_(tuple(ACTIVE_TRAIN_STATUSES)),
        )
        .order_by(MergeTrainCar.position.asc(), MergeTrainCar.enqueued_at.asc())
    )
    return list(session.execute(stmt).scalars().all())


def enqueue_train_car(
    session: Session,
    *,
    org_id: str,
    repo_id: str,
    car_code: str,
    source_branch: str,
    source_sha: str,
    target_branch: str = "main",
    base_sha: str = "",
    changed_files: Sequence[str] = (),
    trail: AgentTrail | None = None,
    author_id: str | None = None,
    auto_merge_enabled: bool = True,
    min_eval_score: float = 75.0,
) -> tuple[MergeTrainCar, TrainAdmissionResult]:
    """Validate admission and append a speculative car onto the repo's merge train."""
    active_cars = _load_active_cars(session, repo_id, target_branch)
    admission = evaluate_train_admission(
        source_branch=source_branch,
        target_branch=target_branch,
        car_code=car_code,
        active_cars=active_cars,
        trail=trail,
        min_eval_score=min_eval_score,
    )
    if not admission.allowed:
        raise MergeTrainStateError("; ".join(admission.reasons))

    effective_base = active_cars[-1].speculative_sha if active_cars else (base_sha or "0" * 40)
    pos = admission.projected_position
    spec_sha = compute_speculative_sha(effective_base, source_sha or car_code, target_branch, pos)
    overlaps, risk = detect_file_overlaps(changed_files, [list(c.changed_files_json or []) for c in active_cars])
    now = datetime.now(timezone.utc)
    car = MergeTrainCar(
        org_id=org_id,
        repo_id=repo_id,
        trail_id=trail.id if trail is not None else None,
        author_id=author_id,
        car_code=car_code,
        target_branch=target_branch,
        source_branch=source_branch,
        source_sha=source_sha,
        target_sha=effective_base,
        speculative_sha=spec_sha,
        merged_ref=admission.merged_ref,
        position=pos,
        status="waiting",
        changed_files_json=list(changed_files),
        auto_merge_enabled=auto_merge_enabled,
        rebase_required=False,
        conflict_detected=(risk == "high" and bool(overlaps)),
        enqueued_at=now,
    )
    session.add(car)
    session.flush()
    return car, admission


def reconcile_train_positions(
    session: Session,
    *,
    repo_id: str,
    target_branch: str,
    base_sha: str,
) -> list[SpeculativeCarNode]:
    """Re-index positions, speculative SHAs, and pipeline refs after queue mutations."""
    active = _load_active_cars(session, repo_id, target_branch)
    chain = build_speculative_chain(active, target_branch=target_branch, base_sha=base_sha)
    car_map = {c.id: c for c in active}
    for node in chain:
        car = car_map[node.car_id]
        car.position = node.position
        car.target_sha = node.parent_target_sha
        car.speculative_sha = node.speculative_sha
        car.merged_ref = node.merged_ref
        car.rebase_required = node.rebase_required
        car.conflict_detected = node.conflict_risk == "high"
    session.flush()
    return chain


def eject_car_and_cascade(
    session: Session,
    *,
    repo_id: str,
    target_branch: str,
    eject_car_id: str,
    base_sha: str,
    reason: str,
) -> CascadeEjectionPlan:
    """Persist ejection of a failing car and apply cascading rebase updates downstream."""
    active = _load_active_cars(session, repo_id, target_branch)
    plan = simulate_car_ejection_cascade(
        active,
        eject_car_id=eject_car_id,
        target_branch=target_branch,
        base_sha=base_sha,
        reason=reason,
    )
    by_code = {c.car_code: c for c in active}
    ejected = by_code[plan.ejected_car_code]
    assert_train_transition(ejected.status, "ejected")
    ejected.status = "ejected"
    ejected.eject_reason = reason
    ejected.completed_at = datetime.now(timezone.utc)
    ejected.rebase_required = False

    for node in plan.rebased_cars:
        downstream = by_code[node.car_code]
        downstream.position = node.position
        downstream.target_sha = node.parent_target_sha
        downstream.speculative_sha = node.speculative_sha
        downstream.merged_ref = node.merged_ref
        downstream.rebase_required = True
        downstream.conflict_detected = node.conflict_risk == "high"
        if downstream.status == "running":
            downstream.status = "rebasing"
    session.flush()
    return plan


def advance_merge_train(
    session: Session,
    *,
    repo_id: str,
    target_branch: str,
    base_sha: str,
) -> dict[str, Any]:
    """Promote head running cars that passed, start next waiting car, and report train state."""
    active = _load_active_cars(session, repo_id, target_branch)
    now = datetime.now(timezone.utc)
    promoted: list[str] = []
    started: list[str] = []
    new_base = base_sha

    for car in active:
        if car.status == "rebasing":
            assert_train_transition(car.status, "running")
            car.status = "running"
            car.rebase_required = False
            started.append(car.car_code)
            break
        if car.status == "waiting":
            assert_train_transition(car.status, "running")
            car.status = "running"
            car.started_at = now
            started.append(car.car_code)
            break
        if car.status == "running" and not car.conflict_detected and car.auto_merge_enabled:
            assert_train_transition(car.status, "merged")
            car.status = "merged"
            car.completed_at = now
            if car.started_at is not None:
                car.duration_seconds = round(max(0.0, (now - car.started_at).total_seconds()), 2)
            new_base = car.speculative_sha or new_base
            promoted.append(car.car_code)
        else:
            break

    chain = reconcile_train_positions(session, repo_id=repo_id, target_branch=target_branch, base_sha=new_base)
    return {
        "target_branch": target_branch,
        "new_base_sha": new_base,
        "promoted_cars": promoted,
        "started_cars": started,
        "active_depth": len(chain),
        "speculative_chain": [node.to_dict() for node in chain],
    }


def plan_fast_forward_promotion(cars: Sequence[MergeTrainCar]) -> dict[str, Any]:
    """Identify contiguous conflict-free head prefix eligible for atomic fast-forward merge."""
    eligible: list[str] = []
    blocked_at: str | None = None
    for car in sorted(cars, key=lambda c: c.position):
        if car.status in ("merged", "running") and not car.conflict_detected and not car.rebase_required:
            eligible.append(car.car_code)
        else:
            blocked_at = car.car_code
            break
    return {
        "eligible_prefix": eligible,
        "eligible_count": len(eligible),
        "blocked_at": blocked_at,
        "atomic_head_sha": next((c.speculative_sha for c in cars if c.car_code == (eligible[-1] if eligible else "")), ""),
    }


def compute_train_telemetry(cars: Sequence[MergeTrainCar]) -> dict[str, Any]:
    """Compute throughput, ejection rate, conflict ratio, and p50/p95 runtime over train history."""
    if not cars:
        return {
            "total_cars": 0,
            "merged_count": 0,
            "ejected_count": 0,
            "active_count": 0,
            "merge_success_rate_pct": 100.0,
            "conflict_rate_pct": 0.0,
            "p50_duration_s": 0.0,
            "p95_duration_s": 0.0,
        }
    merged = sum(1 for c in cars if c.status == "merged")
    ejected = sum(1 for c in cars if c.status == "ejected")
    active = sum(1 for c in cars if c.status in ACTIVE_TRAIN_STATUSES)
    conflicts = sum(1 for c in cars if c.conflict_detected)
    terminal = merged + ejected
    durations = sorted(float(c.duration_seconds or 0.0) for c in cars if float(c.duration_seconds or 0.0) > 0.0)
    if durations:
        p50 = durations[int((len(durations) - 1) * 0.50)]
        p95 = durations[int((len(durations) - 1) * 0.95)]
    else:
        p50 = 0.0
        p95 = 0.0
    rate = float((Decimal(merged) * Decimal("100") / Decimal(terminal)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if terminal else 100.0
    conflict_pct = float((Decimal(conflicts) * Decimal("100") / Decimal(len(cars))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return {
        "total_cars": len(cars),
        "merged_count": merged,
        "ejected_count": ejected,
        "active_count": active,
        "merge_success_rate_pct": rate,
        "conflict_rate_pct": conflict_pct,
        "p50_duration_s": round(p50, 2),
        "p95_duration_s": round(p95, 2),
    }
