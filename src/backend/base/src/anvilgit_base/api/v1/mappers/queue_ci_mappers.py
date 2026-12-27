"""Domain mappers, optimistic lock tokens, bors-ng batch simulation, bisection math, and CSV projectors for queue/CI/registry."""

from __future__ import annotations

import hashlib
import math
import secrets
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import (
    generate_batch_code,
    generate_code,
    generate_pipeline_code,
)
from anvilgit_base.api.v1.mappers.git_mappers import ensure_org_or_404, ensure_repo_or_404
from anvilgit_base.api.v1.schemas.queue_ci import (
    MAX_STACK_DEPTH,
    classify_trigger_profile,
    compute_bisect_midpoint,
    compute_runner_headroom,
    parse_semver_key,
)
from anvilgit_base.db.models import (
    ArtifactRecord,
    BisectRun,
    ChangeIdRecord,
    CiRunner,
    ConflictResolution,
    DiffStack,
    MergeBatch,
    MergeQueueItem,
    PackageRecord,
    PackageVersion,
    PipelineJob,
    PipelineRun,
    PipelineStage,
    StackLayer,
)


def _ts(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    aware = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return aware.isoformat()


def compute_queue_lock_token(item: MergeQueueItem) -> str:
    """Compute deterministic optimistic-concurrency lock token for a MergeQueueItem."""
    fingerprint = "|".join(
        [
            item.id,
            item.status,
            str(item.position),
            str(item.priority),
            item.batch_id or "",
            "1" if item.is_culprit else "0",
            _ts(item.resolved_at) or "",
        ]
    )
    return hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:24]


def ensure_stack_or_404(db: Session, stack_id: str | None) -> DiffStack:
    """Resolve explicit stack_id (404 when missing) or bootstrap a default DiffStack."""
    if stack_id:
        row = db.execute(select(DiffStack).where(DiffStack.id == stack_id)).scalars().first()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"DiffStack '{stack_id}' not found")
        return row
    existing = db.execute(select(DiffStack).order_by(DiffStack.created_at.asc())).scalars().first()
    if existing is not None:
        return existing
    repo = ensure_repo_or_404(db, None)
    code = generate_code("STK", seed=secrets.token_hex(4))
    stack = DiffStack(
        repo_id=repo.id,
        stack_code=code,
        title=f"Bootstrap Stack {code}",
        base_branch=repo.default_branch,
        depth=1,
        max_depth=MAX_STACK_DEPTH,
        status="draft",
    )
    db.add(stack)
    db.flush()
    return stack


def ensure_batch_or_404(db: Session, batch_id: str | None) -> MergeBatch:
    """Resolve explicit batch_id (404 when missing) or bootstrap a default MergeBatch."""
    if batch_id:
        row = db.execute(select(MergeBatch).where(MergeBatch.id == batch_id)).scalars().first()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MergeBatch '{batch_id}' not found")
        return row
    existing = db.execute(select(MergeBatch).order_by(MergeBatch.created_at.asc())).scalars().first()
    if existing is not None:
        return existing
    repo = ensure_repo_or_404(db, None)
    code = generate_batch_code(seed=secrets.token_hex(4))
    batch = MergeBatch(repo_id=repo.id, batch_code=code, target_branch=repo.default_branch, status="queued")
    db.add(batch)
    db.flush()
    return batch


def ensure_pipeline_run_or_404(db: Session, run_id: str | None) -> PipelineRun:
    """Resolve explicit pipeline_run_id (404 when missing) or bootstrap a default PipelineRun."""
    if run_id:
        row = db.execute(select(PipelineRun).where(PipelineRun.id == run_id)).scalars().first()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"PipelineRun '{run_id}' not found")
        return row
    existing = db.execute(select(PipelineRun).order_by(PipelineRun.created_at.asc())).scalars().first()
    if existing is not None:
        return existing
    repo = ensure_repo_or_404(db, None)
    code = generate_pipeline_code(seed=secrets.token_hex(4))
    run = PipelineRun(repo_id=repo.id, run_code=code, trigger_mode="stack-fast", branch_name=repo.default_branch, status="queued")
    db.add(run)
    db.flush()
    return run


def ensure_stage_or_404(db: Session, stage_id: str | None) -> PipelineStage:
    """Resolve explicit stage_id (404 when missing) or bootstrap a default PipelineStage."""
    if stage_id:
        row = db.execute(select(PipelineStage).where(PipelineStage.id == stage_id)).scalars().first()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"PipelineStage '{stage_id}' not found")
        return row
    existing = db.execute(select(PipelineStage).order_by(PipelineStage.created_at.asc())).scalars().first()
    if existing is not None:
        return existing
    run = ensure_pipeline_run_or_404(db, None)
    stage = PipelineStage(pipeline_run_id=run.id, name="lint-and-check", stage_order=1, status="queued")
    db.add(stage)
    db.flush()
    return stage


def ensure_package_or_404(db: Session, package_id: str | None) -> PackageRecord:
    """Resolve explicit package_id (404 when missing) or bootstrap a default PackageRecord."""
    if package_id:
        row = db.execute(select(PackageRecord).where(PackageRecord.id == package_id)).scalars().first()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"PackageRecord '{package_id}' not found")
        return row
    existing = db.execute(select(PackageRecord).order_by(PackageRecord.created_at.asc())).scalars().first()
    if existing is not None:
        return existing
    org = ensure_org_or_404(db, None)
    pkg = PackageRecord(
        org_id=org.id,
        ecosystem="pypi",
        name=f"anvil-pkg-{secrets.token_hex(3)}",
        latest_version="0.1.0",
    )
    db.add(pkg)
    db.flush()
    return pkg


def map_diff_stack(row: DiffStack, *, layer_count: int | None = None) -> dict[str, Any]:
    """Serialize DiffStack with remaining layer headroom against MAX_STACK_DEPTH."""
    effective_max = min(row.max_depth, MAX_STACK_DEPTH)
    current = row.depth if layer_count is None else layer_count
    return {
        "id": row.id,
        "repo_id": row.repo_id,
        "stack_code": row.stack_code,
        "title": row.title,
        "base_branch": row.base_branch,
        "depth": row.depth,
        "max_depth": row.max_depth,
        "hard_max_depth": MAX_STACK_DEPTH,
        "remaining_slots": max(0, effective_max - current),
        "status": row.status,
        "auto_rebase": row.auto_rebase,
        "owner_id": row.owner_id,
        "created_at": _ts(row.created_at),
        "updated_at": _ts(row.updated_at),
    }


def map_stack_layer(row: StackLayer) -> dict[str, Any]:
    """Serialize StackLayer ORM object."""
    return {
        "id": row.id,
        "stack_id": row.stack_id,
        "trail_id": row.trail_id,
        "layer_order": row.layer_order,
        "branch_name": row.branch_name,
        "commit_sha": row.commit_sha,
        "change_id": row.change_id,
        "title": row.title,
        "ci_status": row.ci_status,
        "gate_status": row.gate_status,
        "ready_to_land": row.ci_status in {"passed", "ok"} and row.gate_status in {"pass", "waived"},
        "created_at": _ts(row.created_at),
    }


def map_change_id(row: ChangeIdRecord) -> dict[str, Any]:
    """Serialize Jujutsu-style ChangeIdRecord with evolution history length."""
    prev = list(row.previous_shas_json or [])
    return {
        "id": row.id,
        "repo_id": row.repo_id,
        "change_id": row.change_id,
        "current_sha": row.current_sha,
        "previous_shas_json": prev,
        "history_length": len(prev) + 1,
        "parent_change_id": row.parent_change_id,
        "description": row.description,
        "rewrite_count": row.rewrite_count,
        "is_divergent": row.is_divergent,
        "created_at": _ts(row.created_at),
        "updated_at": _ts(row.updated_at),
    }


def map_merge_batch(row: MergeBatch) -> dict[str, Any]:
    """Serialize MergeBatch with theoretical binary-bisect upper bound."""
    max_steps = math.ceil(math.log2(max(row.item_count, 2))) if row.item_count > 1 else 0
    return {
        "id": row.id,
        "repo_id": row.repo_id,
        "batch_code": row.batch_code,
        "target_branch": row.target_branch,
        "base_sha": row.base_sha,
        "speculative_sha": row.speculative_sha,
        "status": row.status,
        "item_count": row.item_count,
        "bisect_depth": row.bisect_depth,
        "theoretical_bisect_steps": max_steps,
        "failure_summary": row.failure_summary,
        "started_at": _ts(row.started_at),
        "completed_at": _ts(row.completed_at),
        "created_at": _ts(row.created_at),
    }


def map_merge_queue_item(row: MergeQueueItem) -> dict[str, Any]:
    """Serialize MergeQueueItem including optimistic concurrency lock_token."""
    return {
        "id": row.id,
        "repo_id": row.repo_id,
        "trail_id": row.trail_id,
        "stack_id": row.stack_id,
        "batch_id": row.batch_id,
        "target_branch": row.target_branch,
        "priority": row.priority,
        "position": row.position,
        "status": row.status,
        "is_culprit": row.is_culprit,
        "enqueued_by": row.enqueued_by,
        "enqueued_at": _ts(row.enqueued_at),
        "resolved_at": _ts(row.resolved_at),
        "lock_token": compute_queue_lock_token(row),
    }


def map_bisect_run(row: BisectRun) -> dict[str, Any]:
    """Serialize BisectRun with current interval state extracted from steps_json."""
    steps = list(row.steps_json or [])
    return {
        "id": row.id,
        "batch_id": row.batch_id,
        "bisect_code": row.bisect_code,
        "status": row.status,
        "steps_json": steps,
        "step_count": len(steps),
        "culprit_item_id": row.culprit_item_id,
        "left_branch_passed": row.left_branch_passed,
        "right_branch_passed": row.right_branch_passed,
        "iterations": row.iterations,
        "summary": row.summary,
        "created_at": _ts(row.created_at),
        "completed_at": _ts(row.completed_at),
    }


def map_conflict_resolution(row: ConflictResolution) -> dict[str, Any]:
    """Serialize ConflictResolution with byte size comparison."""
    return {
        "id": row.id,
        "repo_id": row.repo_id,
        "trail_id": row.trail_id,
        "stack_layer_id": row.stack_layer_id,
        "file_path": row.file_path,
        "strategy": row.strategy,
        "status": row.status,
        "base_content": row.base_content,
        "ours_content": row.ours_content,
        "theirs_content": row.theirs_content,
        "resolved_content": row.resolved_content,
        "has_resolution": bool(row.resolved_content.strip()),
        "resolved_by": row.resolved_by,
        "created_at": _ts(row.created_at),
        "resolved_at": _ts(row.resolved_at),
    }


def map_ci_runner(row: CiRunner) -> dict[str, Any]:
    """Serialize CiRunner with derived slot headroom."""
    return {
        "id": row.id,
        "org_id": row.org_id,
        "name": row.name,
        "runner_kind": row.runner_kind,
        "labels_json": list(row.labels_json or []),
        "status": row.status,
        "cpu_cores": row.cpu_cores,
        "memory_mb": row.memory_mb,
        "active_jobs": row.active_jobs,
        "headroom": compute_runner_headroom(row.cpu_cores, row.memory_mb, row.active_jobs),
        "last_heartbeat_at": _ts(row.last_heartbeat_at),
        "created_at": _ts(row.created_at),
    }


def map_pipeline_run(row: PipelineRun) -> dict[str, Any]:
    """Serialize PipelineRun including execution class (stack-fast vs merge-queue)."""
    return {
        "id": row.id,
        "repo_id": row.repo_id,
        "trail_id": row.trail_id,
        "batch_id": row.batch_id,
        "run_code": row.run_code,
        "trigger_mode": row.trigger_mode,
        "execution_profile": classify_trigger_profile(row.trigger_mode),
        "branch_name": row.branch_name,
        "commit_sha": row.commit_sha,
        "status": row.status,
        "dag_spec_json": dict(row.dag_spec_json or {}),
        "duration_seconds": row.duration_seconds,
        "started_at": _ts(row.started_at),
        "completed_at": _ts(row.completed_at),
        "created_at": _ts(row.created_at),
    }


def map_pipeline_stage(row: PipelineStage) -> dict[str, Any]:
    """Serialize PipelineStage with dependency fan-in count."""
    deps = list(row.depends_on_json or [])
    return {
        "id": row.id,
        "pipeline_run_id": row.pipeline_run_id,
        "name": row.name,
        "stage_order": row.stage_order,
        "depends_on_json": deps,
        "fan_in": len(deps),
        "status": row.status,
        "is_skipped": row.is_skipped,
        "duration_seconds": row.duration_seconds,
        "created_at": _ts(row.created_at),
    }


def map_pipeline_job(row: PipelineJob) -> dict[str, Any]:
    """Serialize PipelineJob ORM row."""
    return {
        "id": row.id,
        "stage_id": row.stage_id,
        "runner_id": row.runner_id,
        "name": row.name,
        "command": row.command,
        "status": row.status,
        "exit_code": row.exit_code,
        "log_excerpt": row.log_excerpt,
        "duration_seconds": row.duration_seconds,
        "started_at": _ts(row.started_at),
        "completed_at": _ts(row.completed_at),
    }


def map_artifact_record(row: ArtifactRecord) -> dict[str, Any]:
    """Serialize ArtifactRecord with expiration indicator."""
    expired = False
    if row.expires_at is not None:
        exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
        expired = exp < datetime.now(timezone.utc)
    return {
        "id": row.id,
        "pipeline_run_id": row.pipeline_run_id,
        "name": row.name,
        "artifact_type": row.artifact_type,
        "digest_sha256": row.digest_sha256,
        "size_bytes": row.size_bytes,
        "size_kb": round(row.size_bytes / 1024.0, 2),
        "storage_uri": row.storage_uri,
        "expires_at": _ts(row.expires_at),
        "is_expired": expired,
        "created_at": _ts(row.created_at),
    }


def map_package_record(row: PackageRecord) -> dict[str, Any]:
    """Serialize PackageRecord with registry coordinate."""
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "ecosystem": row.ecosystem,
        "name": row.name,
        "coordinate": f"{row.ecosystem}:{row.name}@{row.latest_version}",
        "description": row.description,
        "latest_version": row.latest_version,
        "download_count": row.download_count,
        "is_public": row.is_public,
        "created_at": _ts(row.created_at),
    }


def map_package_version(row: PackageVersion) -> dict[str, Any]:
    """Serialize PackageVersion with semver sort tuple."""
    return {
        "id": row.id,
        "package_id": row.package_id,
        "version": row.version,
        "semver_tuple": list(parse_semver_key(row.version)),
        "digest_sha256": row.digest_sha256,
        "size_bytes": row.size_bytes,
        "commit_sha": row.commit_sha,
        "is_yanked": row.is_yanked,
        "metadata_json": dict(row.metadata_json or {}),
        "published_at": _ts(row.published_at),
    }


def compute_binary_bisect_trace(item_ids: list[str], failing_index: int | None = None) -> dict[str, Any]:
    """Simulate binary bisection over [left, right] batch slices to isolate a culprit item."""
    if not item_ids:
        return {"steps": [], "culprit_item_id": None, "iterations": 0, "status": "inconclusive"}
    left = 0
    right = len(item_ids) - 1
    steps: list[dict[str, Any]] = []
    iteration = 0
    while left < right:
        iteration += 1
        mid = compute_bisect_midpoint(left, right)
        left_slice = item_ids[left : mid + 1]
        right_slice = item_ids[mid + 1 : right + 1]
        if failing_index is None:
            left_passed = True
            right_passed = False
        else:
            left_passed = failing_index > mid
            right_passed = failing_index <= mid
        steps.append(
            {
                "iteration": iteration,
                "left": left,
                "mid": mid,
                "right": right,
                "left_count": len(left_slice),
                "right_count": len(right_slice),
                "left_passed": left_passed,
                "right_passed": right_passed,
            }
        )
        if not left_passed:
            right = mid
        elif not right_passed:
            left = mid + 1
        else:
            return {"steps": steps, "culprit_item_id": None, "iterations": iteration, "status": "inconclusive"}
    return {
        "steps": steps,
        "culprit_item_id": item_ids[left],
        "culprit_index": left,
        "iterations": iteration,
        "status": "culprit_found",
    }


def simulate_merge_conflict_strategy(ours: str, theirs: str, strategy: str) -> str:
    """Resolve text conflict deterministically according to requested strategy."""
    if strategy == "ours":
        return ours
    if strategy == "theirs":
        return theirs
    if strategy == "union":
        seen: set[str] = set()
        merged: list[str] = []
        for line in ours.splitlines() + theirs.splitlines():
            if line not in seen:
                seen.add(line)
                merged.append(line)
        return "\n".join(merged)
    if strategy == "auto_ast":
        if ours.strip() == theirs.strip():
            return ours
        return "\n".join([ours.rstrip(), theirs.lstrip()]).strip()
    return f"<<<<<<< ours\n{ours}\n=======\n{theirs}\n>>>>>>> theirs"


def build_change_id_lineage(records: list[ChangeIdRecord], root_change_id: str) -> list[dict[str, Any]]:
    """Trace parent_change_id links upward from a change_id without infinite loops."""
    index = {r.change_id: r for r in records}
    lineage: list[dict[str, Any]] = []
    seen: set[str] = set()
    cursor: str | None = root_change_id
    while cursor and cursor not in seen and cursor in index:
        seen.add(cursor)
        node = index[cursor]
        lineage.append(map_change_id(node))
        cursor = node.parent_change_id
    return lineage


def pick_optimal_runner(runners: list[CiRunner], required_labels: list[str]) -> CiRunner | None:
    """Select online runner matching required labels with highest remaining job headroom."""
    req = {lbl.lower() for lbl in required_labels if lbl.strip()}
    candidates: list[tuple[int, CiRunner]] = []
    for runner in runners:
        if runner.status not in {"online", "busy"}:
            continue
        labels = {lbl.lower() for lbl in (runner.labels_json or [])}
        if not req.issubset(labels):
            continue
        headroom = compute_runner_headroom(runner.cpu_cores, runner.memory_mb, runner.active_jobs)
        if headroom["available_slots"] > 0:
            candidates.append((headroom["available_slots"], runner))
    if not candidates:
        return None
    candidates.sort(key=lambda pair: (-pair[0], pair[1].active_jobs, pair[1].name))
    return candidates[0][1]


def sort_package_versions_desc(versions: list[PackageVersion]) -> list[PackageVersion]:
    """Sort package versions descending by parsed semver tuple."""
    return sorted(versions, key=lambda v: parse_semver_key(v.version), reverse=True)


def project_queue_items_csv(items: list[MergeQueueItem]) -> list[dict[str, Any]]:
    """Project MergeQueueItem rows for CSV export."""
    return [
        {
            "id": i.id,
            "repo_id": i.repo_id,
            "trail_id": i.trail_id or "",
            "stack_id": i.stack_id or "",
            "batch_id": i.batch_id or "",
            "target_branch": i.target_branch,
            "priority": i.priority,
            "position": i.position,
            "status": i.status,
            "is_culprit": i.is_culprit,
        }
        for i in items
    ]


def project_pipelines_csv(runs: list[PipelineRun]) -> list[dict[str, Any]]:
    """Project PipelineRun rows for CSV export."""
    return [
        {
            "id": r.id,
            "run_code": r.run_code,
            "repo_id": r.repo_id,
            "trigger_mode": r.trigger_mode,
            "branch_name": r.branch_name,
            "status": r.status,
            "duration_seconds": r.duration_seconds,
        }
        for r in runs
    ]


def project_packages_csv(pkgs: list[PackageRecord]) -> list[dict[str, Any]]:
    """Project PackageRecord rows for CSV export."""
    return [
        {
            "id": p.id,
            "org_id": p.org_id,
            "ecosystem": p.ecosystem,
            "name": p.name,
            "latest_version": p.latest_version,
            "download_count": p.download_count,
            "is_public": p.is_public,
        }
        for p in pkgs
    ]


__all__ = [
    "build_change_id_lineage",
    "compute_binary_bisect_trace",
    "compute_queue_lock_token",
    "ensure_batch_or_404",
    "ensure_package_or_404",
    "ensure_pipeline_run_or_404",
    "ensure_stack_or_404",
    "ensure_stage_or_404",
    "map_artifact_record",
    "map_bisect_run",
    "map_change_id",
    "map_ci_runner",
    "map_conflict_resolution",
    "map_diff_stack",
    "map_merge_batch",
    "map_merge_queue_item",
    "map_package_record",
    "map_package_version",
    "map_pipeline_job",
    "map_pipeline_run",
    "map_pipeline_stage",
    "map_stack_layer",
    "pick_optimal_runner",
    "project_packages_csv",
    "project_pipelines_csv",
    "project_queue_items_csv",
    "simulate_merge_conflict_strategy",
    "sort_package_versions_desc",
]
