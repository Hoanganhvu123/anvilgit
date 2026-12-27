"""API v1 router for GitHub Actions workflow runs, job telemetry, logs, rerun/cancel/complete FSM, and duration leaderboards."""

from __future__ import annotations

import hashlib
import secrets
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.github_actions_engine import (
    WorkflowValidationError,
    simulate_workflow_dry_run,
)
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.github_ai_mappers import (
    build_gh_export_response,
    delete_gh_row_with_audit,
    make_gh_code,
    map_github_action_run,
    next_action_run_number,
    resolve_default_workflow,
    resolve_gh_record_404,
    resolve_scope_pair,
    validate_action_run_fk_bundle,
)
from anvilgit_base.api.v1.schemas.github_ai import (
    GitHubActionRunCreate,
    GitHubActionRunUpdate,
)
from anvilgit_base.db.models import GitHubActionRun, GitHubActionWorkflow
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/github-action-runs", tags=["github-action-runs"])

_RUN_EXPORT_COLS: tuple[str, ...] = (
    "id",
    "repo_id",
    "workflow_id",
    "run_number",
    "run_code",
    "event_name",
    "head_branch",
    "status",
    "conclusion",
    "is_dry_run",
    "duration_seconds",
    "attempt_number",
    "job_count",
    "passed_job_count",
    "started_at",
    "completed_at",
)

_TERMINAL_RUN_STATUSES = frozenset({"completed", "cancelled"})


def _run_filter_stmt(
    *,
    org_id: str | None = None,
    repo_id: str | None = None,
    workflow_id: str | None = None,
    status_filter: str | None = None,
    conclusion: str | None = None,
    event_name: str | None = None,
    head_branch: str | None = None,
    is_dry_run: bool | None = None,
) -> Any:
    stmt = select(GitHubActionRun)
    if org_id:
        stmt = stmt.where(GitHubActionRun.org_id == org_id)
    if repo_id:
        stmt = stmt.where(GitHubActionRun.repo_id == repo_id)
    if workflow_id:
        stmt = stmt.where(GitHubActionRun.workflow_id == workflow_id)
    if status_filter:
        stmt = stmt.where(GitHubActionRun.status == status_filter.strip().lower())
    if conclusion:
        stmt = stmt.where(GitHubActionRun.conclusion == conclusion.strip().lower())
    if event_name:
        stmt = stmt.where(GitHubActionRun.event_name == event_name.strip().lower())
    if head_branch:
        stmt = stmt.where(GitHubActionRun.head_branch == head_branch.strip())
    if is_dry_run is not None:
        stmt = stmt.where(GitHubActionRun.is_dry_run.is_(is_dry_run))
    return stmt


def _build_run_percentiles(durations: list[float]) -> dict[str, float]:
    if not durations:
        return {"p50": 0.0, "p90": 0.0, "p95": 0.0, "max": 0.0}
    ordered = sorted(durations)
    def _pick(pct: float) -> float:
        idx = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * pct))))
        return round(float(ordered[idx]), 2)
    return {"p50": _pick(0.50), "p90": _pick(0.90), "p95": _pick(0.95), "max": round(float(ordered[-1]), 2)}


@router.get("")
def list_action_runs(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    workflow_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    conclusion: str | None = Query(default=None),
    event_name: str | None = Query(default=None),
    head_branch: str | None = Query(default=None),
    is_dry_run: bool | None = Query(default=None),
    sort_by: str = Query(default="created_desc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List GitHub Actions runs filtered by workflow, branch, event, status, or conclusion."""
    stmt = _run_filter_stmt(
        org_id=org_id,
        repo_id=repo_id,
        workflow_id=workflow_id,
        status_filter=status_filter,
        conclusion=conclusion,
        event_name=event_name,
        head_branch=head_branch,
        is_dry_run=is_dry_run,
    )
    if sort_by == "duration_desc":
        stmt = stmt.order_by(desc(GitHubActionRun.duration_seconds))
    elif sort_by == "run_number_asc":
        stmt = stmt.order_by(asc(GitHubActionRun.run_number))
    else:
        stmt = stmt.order_by(desc(GitHubActionRun.created_at), desc(GitHubActionRun.run_number))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_github_action_run)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_action_run(
    payload: GitHubActionRunCreate = Body(default_factory=GitHubActionRunCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a GitHubActionRun record (empty {} attaches to the first workflow)."""
    org, repo = resolve_scope_pair(db, payload.org_id, payload.repo_id)
    fks = validate_action_run_fk_bundle(
        db,
        workflow_id=payload.workflow_id,
        triggered_by_id=payload.triggered_by_id,
        linked_pr_id=payload.linked_pr_id,
        linked_pipeline_run_id=payload.linked_pipeline_run_id,
    )
    wf = resolve_default_workflow(db, repo.id, fks["workflow_id"])
    run_num = next_action_run_number(db, wf.id)
    code = (payload.run_code or make_gh_code("RUN")).strip().upper()
    head_sha = payload.head_sha or hashlib.sha1(f"{wf.id}:{run_num}:{code}".encode("utf-8"), usedforsecurity=False).hexdigest()
    now = datetime.now(timezone.utc)
    started = now if payload.status in ("in_progress", "completed", "cancelled") else None
    completed = now if payload.status in _TERMINAL_RUN_STATUSES else None
    row = GitHubActionRun(
        org_id=org.id,
        repo_id=repo.id,
        workflow_id=wf.id,
        triggered_by_id=fks["triggered_by_id"],
        linked_pr_id=fks["linked_pr_id"],
        linked_pipeline_run_id=fks["linked_pipeline_run_id"],
        run_number=run_num,
        run_code=code,
        event_name=payload.event_name.strip().lower() or "push",
        head_branch=payload.head_branch.strip() or wf.ref_name,
        head_sha=head_sha,
        status=payload.status,
        conclusion=payload.conclusion,
        is_dry_run=payload.is_dry_run,
        inputs_json=dict(payload.inputs_json or {}),
        logs_excerpt=f"Run #{run_num} initialized for workflow '{wf.name}'.",
        duration_seconds=payload.duration_seconds,
        attempt_number=1,
        started_at=started,
        completed_at=completed,
    )
    db.add(row)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="github_action_run.create",
        resource_type="github_action_run",
        resource_id=row.id,
        payload={"run_code": row.run_code, "workflow_id": wf.id, "status": row.status},
    )
    db.commit()
    db.refresh(row)
    return map_github_action_run(row)


@router.get("/stats")
def get_action_run_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    workflow_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute run pass rate, duration percentiles, event distribution, and active queue load."""
    rows = list(db.execute(_run_filter_stmt(org_id=org_id, repo_id=repo_id, workflow_id=workflow_id)).scalars().all())
    by_status = Counter(r.status for r in rows)
    by_conclusion = Counter(r.conclusion for r in rows)
    by_event = Counter(r.event_name for r in rows)
    durations = [float(r.duration_seconds or 0.0) for r in rows if r.duration_seconds and r.duration_seconds > 0]
    finished = by_conclusion.get("success", 0) + by_conclusion.get("failure", 0) + by_conclusion.get("timed_out", 0)
    success_rate = round((by_conclusion.get("success", 0) / finished) * 100.0, 2) if finished else 0.0
    total_jobs = sum(len(r.job_results_json or []) for r in rows)
    return {
        "total_runs": len(rows),
        "active_runs": by_status.get("queued", 0) + by_status.get("in_progress", 0) + by_status.get("waiting", 0),
        "success_count": by_conclusion.get("success", 0),
        "failure_count": by_conclusion.get("failure", 0),
        "success_rate_pct": success_rate,
        "dry_run_count": sum(1 for r in rows if r.is_dry_run),
        "total_jobs_executed": total_jobs,
        "duration_percentiles_sec": _build_run_percentiles(durations),
        "by_status": dict(by_status),
        "by_conclusion": dict(by_conclusion),
        "by_event": dict(by_event),
    }


@router.get("/export", response_model=None)
def export_action_runs(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    workflow_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export workflow run telemetry as OWASP formula-neutralized CSV, JSONL, or JSON."""
    stmt = _run_filter_stmt(org_id=org_id, repo_id=repo_id, workflow_id=workflow_id).order_by(desc(GitHubActionRun.created_at))
    rows = list(db.execute(stmt).scalars().all())
    return build_gh_export_response(rows, map_github_action_run, _RUN_EXPORT_COLS, fmt=fmt, basename="github_action_runs_export")


@router.get("/active")
def list_active_action_runs(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List queued, waiting, and in-progress GitHub Actions runs."""
    stmt = select(GitHubActionRun).where(GitHubActionRun.status.in_(("queued", "in_progress", "waiting")))
    if repo_id:
        stmt = stmt.where(GitHubActionRun.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(GitHubActionRun.created_at))).scalars().all())
    return {"count": len(rows), "items": [map_github_action_run(r) for r in rows]}


@router.get("/failures")
def list_failed_action_runs(
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List recent failed or timed-out workflow runs with failing job summaries."""
    stmt = select(GitHubActionRun).where(GitHubActionRun.conclusion.in_(("failure", "timed_out")))
    if repo_id:
        stmt = stmt.where(GitHubActionRun.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(GitHubActionRun.created_at)).limit(limit)).scalars().all())
    items: list[dict[str, Any]] = []
    for row in rows:
        failed_jobs = [j.get("job_id") for j in (row.job_results_json or []) if j.get("conclusion") == "failure"]
        items.append({**map_github_action_run(row), "failed_job_ids": failed_jobs})
    return {"count": len(items), "items": items}


@router.get("/leaderboard/duration")
def get_slowest_action_runs(
    limit: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Rank workflow runs by wall-clock duration to identify CI bottlenecks."""
    rows = list(db.execute(select(GitHubActionRun).order_by(desc(GitHubActionRun.duration_seconds)).limit(limit)).scalars().all())
    leaders = [
        {
            "rank": idx,
            "run_code": r.run_code,
            "workflow_id": r.workflow_id,
            "head_branch": r.head_branch,
            "conclusion": r.conclusion,
            "duration_seconds": round(float(r.duration_seconds or 0.0), 2),
        }
        for idx, r in enumerate(rows, start=1)
    ]
    return {"count": len(leaders), "items": leaders}


@router.get("/branches/health")
def get_action_branch_health(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compute latest CI conclusion per branch across repository runs."""
    stmt = _run_filter_stmt(repo_id=repo_id).order_by(desc(GitHubActionRun.created_at))
    latest_by_branch: dict[str, dict[str, Any]] = {}
    for row in db.execute(stmt).scalars().all():
        if row.head_branch not in latest_by_branch:
            latest_by_branch[row.head_branch] = {
                "branch": row.head_branch,
                "latest_run_code": row.run_code,
                "status": row.status,
                "conclusion": row.conclusion,
                "duration_seconds": round(float(row.duration_seconds or 0.0), 2),
            }
    return {"branch_count": len(latest_by_branch), "branches": list(latest_by_branch.values())}


@router.get("/dry-runs")
def list_dry_run_action_runs(limit: int = Query(default=30, ge=1, le=100), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return simulated dry-run workflow executions."""
    rows = list(db.execute(_run_filter_stmt(is_dry_run=True).order_by(desc(GitHubActionRun.created_at)).limit(limit)).scalars().all())
    return {"count": len(rows), "items": [map_github_action_run(r) for r in rows]}


@router.get("/reruns")
def list_rerun_action_runs(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return workflow runs that required one or more rerun attempts."""
    rows = list(db.execute(select(GitHubActionRun).where(GitHubActionRun.attempt_number > 1).order_by(desc(GitHubActionRun.attempt_number))).scalars().all())
    return {"count": len(rows), "items": [map_github_action_run(r) for r in rows]}


@router.get("/events/summary")
def summarize_action_run_events(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Count workflow triggers grouped by GitHub event_name."""
    counts = Counter(db.execute(select(GitHubActionRun.event_name)).scalars().all())
    return {"events": dict(counts.most_common())}


@router.get("/{run_id}")
def get_action_run(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Retrieve a single GitHubActionRun enriched with workflow metadata."""
    row = resolve_gh_record_404(db, GitHubActionRun, run_id, "GitHubActionRun")
    wf = db.execute(select(GitHubActionWorkflow).where(GitHubActionWorkflow.id == row.workflow_id)).scalars().first()
    data = map_github_action_run(row)
    data["workflow_name"] = wf.name if wf is not None else None
    data["workflow_path"] = wf.file_path if wf is not None else None
    return data


@router.patch("/{run_id}")
def update_action_run(
    run_id: str,
    payload: GitHubActionRunUpdate = Body(default_factory=GitHubActionRunUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update run status, conclusion, logs excerpt, duration, or artifacts."""
    row = resolve_gh_record_404(db, GitHubActionRun, run_id, "GitHubActionRun")
    fields = payload.model_fields_set
    for attr in ("status", "conclusion", "logs_excerpt", "duration_seconds"):
        if attr in fields and getattr(payload, attr) is not None:
            setattr(row, attr, getattr(payload, attr))
    if "artifacts_json" in fields and payload.artifacts_json is not None:
        row.artifacts_json = list(payload.artifacts_json)
    if row.status in _TERMINAL_RUN_STATUSES and row.completed_at is None:
        row.completed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return map_github_action_run(row)


@router.delete("/{run_id}")
def delete_action_run(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a workflow run record and append an immutable audit log entry."""
    return delete_gh_row_with_audit(
        db,
        model=GitHubActionRun,
        obj_id=run_id,
        label="GitHubActionRun",
        action="github_action_run.delete",
        resource_type="github_action_run",
        code_attr="run_code",
    )


@router.post("/{run_id}/rerun")
def rerun_action_run(
    run_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Re-execute a workflow run via dry-run simulation, incrementing attempt_number."""
    row = resolve_gh_record_404(db, GitHubActionRun, run_id, "GitHubActionRun")
    wf = resolve_gh_record_404(db, GitHubActionWorkflow, row.workflow_id, "GitHubActionWorkflow")
    try:
        sim = simulate_workflow_dry_run(
            wf.raw_yaml,
            event_name=row.event_name,
            ref_name=f"refs/heads/{row.head_branch}",
            inputs=dict(row.inputs_json or {}),
            fail_job_ids=tuple(body.get("fail_job_ids") or ()),
        )
    except WorkflowValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    now = datetime.now(timezone.utc)
    row.attempt_number = int(row.attempt_number or 1) + 1
    row.status = "completed"
    row.conclusion = sim["conclusion"]
    row.matrix_plan_json = sim["dag_layers"]
    row.job_results_json = sim["job_results"]
    row.duration_seconds = float(sim.get("estimated_parallel_seconds") or 0.0)
    row.logs_excerpt = f"Rerun attempt #{row.attempt_number} -> {sim['conclusion']} ({len(sim['job_results'])} job(s))."
    row.started_at = now
    row.completed_at = now
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="github_action_run.rerun",
        resource_type="github_action_run",
        resource_id=row.id,
        payload={"run_code": row.run_code, "attempt": row.attempt_number, "conclusion": row.conclusion},
    )
    db.commit()
    db.refresh(row)
    return {"attempt_number": row.attempt_number, "simulation": sim, "run": map_github_action_run(row)}


@router.post("/{run_id}/cancel")
def cancel_action_run(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Cancel a queued, waiting, or in-progress workflow run."""
    row = resolve_gh_record_404(db, GitHubActionRun, run_id, "GitHubActionRun")
    if row.status in _TERMINAL_RUN_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot cancel run in terminal status '{row.status}'",
        )
    row.status = "cancelled"
    row.conclusion = "cancelled"
    row.completed_at = datetime.now(timezone.utc)
    row.logs_excerpt = f"{row.logs_excerpt}\nRun cancelled by operator.".strip()
    db.commit()
    db.refresh(row)
    return {"cancelled": True, "run": map_github_action_run(row)}


@router.post("/{run_id}/complete")
def complete_action_run(
    run_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Finalize a run with explicit conclusion and optional duration."""
    row = resolve_gh_record_404(db, GitHubActionRun, run_id, "GitHubActionRun")
    conclusion = str(body.get("conclusion") or "success").strip().lower()
    if conclusion not in ("success", "failure", "cancelled", "skipped", "timed_out"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid conclusion: {conclusion!r}")
    row.status = "completed"
    row.conclusion = conclusion
    row.completed_at = datetime.now(timezone.utc)
    if body.get("duration_seconds") is not None:
        row.duration_seconds = max(0.0, float(body["duration_seconds"]))
    db.commit()
    db.refresh(row)
    return {"completed": True, "conclusion": row.conclusion, "run": map_github_action_run(row)}


@router.get("/{run_id}/jobs")
def get_action_run_jobs(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Inspect per-job matrix execution results and step logs for one run."""
    row = resolve_gh_record_404(db, GitHubActionRun, run_id, "GitHubActionRun")
    jobs = list(row.job_results_json or [])
    return {
        "run_id": row.id,
        "run_code": row.run_code,
        "conclusion": row.conclusion,
        "job_count": len(jobs),
        "matrix_plan": list(row.matrix_plan_json or []),
        "jobs": jobs,
    }


@router.get("/{run_id}/logs")
def get_action_run_logs(run_id: str, db: Session = Depends(get_db)) -> Response:
    """Emit raw text/plain log excerpt for a workflow run."""
    row = resolve_gh_record_404(db, GitHubActionRun, run_id, "GitHubActionRun")
    lines = [f"# Run {row.run_code} (#{row.run_number}) status={row.status} conclusion={row.conclusion}"]
    if row.logs_excerpt:
        lines.append(row.logs_excerpt)
    for job in row.job_results_json or []:
        lines.append(f"## Job {job.get('job_id')} -> {job.get('conclusion')}")
        for step in job.get("steps") or []:
            lines.append(f"  - [{step.get('conclusion')}] {step.get('name')} {step.get('command', '')}")
    return Response(content="\n".join(lines).encode("utf-8"), media_type="text/plain; charset=utf-8")


@router.post("/{run_id}/attach-artifact")
def attach_action_run_artifact(
    run_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Attach a build artifact metadata descriptor to a workflow run."""
    row = resolve_gh_record_404(db, GitHubActionRun, run_id, "GitHubActionRun")
    name = str(body.get("name") or f"bundle-{secrets.token_hex(3)}.tar.gz").strip()
    size_bytes = max(0, int(body.get("size_bytes", 2048)))
    sha = str(body.get("sha256") or hashlib.sha256(name.encode("utf-8")).hexdigest()).strip().lower()
    artifacts = list(row.artifacts_json or [])
    artifacts.append({"name": name, "size_bytes": size_bytes, "sha256": sha})
    row.artifacts_json = artifacts
    db.commit()
    db.refresh(row)
    return {"artifact_count": len(artifacts), "artifacts": artifacts}


@router.get("/compare/{left_id}/{right_id}")
def compare_two_action_runs(left_id: str, right_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compare duration, job counts, and conclusion delta across two workflow runs."""
    left = resolve_gh_record_404(db, GitHubActionRun, left_id, "GitHubActionRun")
    right = resolve_gh_record_404(db, GitHubActionRun, right_id, "GitHubActionRun")
    delta_sec = round(float(right.duration_seconds or 0.0) - float(left.duration_seconds or 0.0), 2)
    return {
        "left_code": left.run_code,
        "right_code": right.run_code,
        "left_conclusion": left.conclusion,
        "right_conclusion": right.conclusion,
        "duration_delta_seconds": delta_sec,
        "regressed": left.conclusion == "success" and right.conclusion == "failure",
        "recovered": left.conclusion == "failure" and right.conclusion == "success",
    }


@router.get("/workflow/{workflow_id}/flakiness")
def get_workflow_flakiness_report(workflow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Detect conclusion flapping across recent runs of a single GitHub Actions workflow."""
    wf = resolve_gh_record_404(db, GitHubActionWorkflow, workflow_id, "GitHubActionWorkflow")
    rows = list(
        db.execute(
            select(GitHubActionRun)
            .where(GitHubActionRun.workflow_id == wf.id)
            .order_by(desc(GitHubActionRun.run_number))
            .limit(40)
        ).scalars().all()
    )
    seq = [r.conclusion for r in rows if r.conclusion in ("success", "failure", "timed_out")]
    transitions = sum(1 for a, b in zip(seq, seq[1:], strict=False) if a != b)
    flake_ratio = round(transitions / max(1, len(seq) - 1), 3) if len(seq) >= 2 else 0.0
    rerun_count = sum(1 for r in rows if int(r.attempt_number or 1) > 1)
    return {
        "workflow_id": wf.id,
        "workflow_code": wf.workflow_code,
        "evaluated_runs": len(seq),
        "status_flips": transitions,
        "flakiness_score": flake_ratio,
        "rerun_runs": rerun_count,
        "assessment": "unstable" if flake_ratio >= 0.4 else ("watch" if flake_ratio >= 0.2 else "stable"),
    }


@router.get("/artifacts/catalog")
def list_action_run_artifacts_catalog(
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aggregate artifact descriptors emitted across recent GitHub Actions runs."""
    stmt = _run_filter_stmt(repo_id=repo_id).order_by(desc(GitHubActionRun.created_at)).limit(limit)
    catalog: list[dict[str, Any]] = []
    total_bytes = 0
    for row in db.execute(stmt).scalars().all():
        for art in row.artifacts_json or []:
            sz = int(art.get("size_bytes", 0))
            total_bytes += sz
            catalog.append({"run_code": row.run_code, "branch": row.head_branch, **art})
    return {"artifact_count": len(catalog), "total_bytes": total_bytes, "items": catalog}

