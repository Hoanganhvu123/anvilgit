"""FastAPI router for CI pipeline jobs with optimal runner dispatch, exit-code FSM, log masking/search, and flake heuristics."""

from __future__ import annotations

import re
import secrets
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.ci_dag_engine import compute_retry_backoff
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import (
    ensure_stage_or_404,
    map_pipeline_job,
    pick_optimal_runner,
    record_chain_audit_entry,
)
from anvilgit_base.api.v1.schemas import (
    PIPELINE_TRANSITIONS,
    PipelineJobCreate,
    PipelineJobUpdate,
    PipelineStatus,
    compute_runner_headroom,
)
from anvilgit_base.db.models import CiRunner, PipelineJob, PipelineRun, PipelineStage, Repository
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/pipeline-jobs", tags=["pipeline-jobs"])
_MAX_LOG_CHARS = 16000
_NON_RETRYABLE_EXIT_CODES = frozenset({2, 126, 127})
_EXIT_CODE_GLOSSARY: dict[int, str] = {
    0: "success",
    1: "general_or_assertion_failure",
    2: "cli_usage_or_syntax_error",
    124: "command_timeout",
    126: "permission_denied_not_executable",
    127: "command_not_found",
    130: "interrupted_sigint",
    137: "killed_oom_or_sigkill",
    143: "terminated_sigterm",
}
_SECRET_LOG_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aws_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("github_pat", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("slack_token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{16,}")),
    ("bearer_jwt", re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{16,}", re.IGNORECASE)),
    ("anvilgit_key", re.compile(r"ag_live_[A-Za-z0-9_\-]{12,}")),
    ("pem_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    ("kv_secret", re.compile(r"((?:password|passwd|api[_-]?key|secret|token)\s*[:=]\s*)['\"]?[^\s'\"]{8,}['\"]?", re.IGNORECASE)),
)
_JOB_CSV_COLUMNS = ("id", "stage_id", "runner_id", "name", "status", "exit_code", "duration_seconds", "started_at", "completed_at")


class JobDispatchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    runner_id: str | None = None
    required_labels: list[str] = Field(default_factory=list)
    auto_start: bool = True


class JobCompleteRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    exit_code: int | None = 0
    duration_seconds: float | None = Field(default=None, ge=0.0)
    log_excerpt: str | None = Field(default=None, max_length=_MAX_LOG_CHARS)


class JobFailRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    exit_code: int = 1
    duration_seconds: float | None = Field(default=None, ge=0.0)
    log_excerpt: str | None = Field(default=None, max_length=_MAX_LOG_CHARS)
    reason: str = Field(default="job_failed", max_length=240)


class JobRetryRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    attempt: int = Field(default=1, ge=1, le=10)
    clear_runner: bool = True
    force: bool = False


class LogAnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    text: str = ""
    search: str | None = None
    tail_lines: int = Field(default=40, ge=1, le=500)


class LogAppendRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    chunk: str = ""
    mask_secrets: bool = True


class BulkRetryJobsRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    job_ids: list[str] = Field(default_factory=list)
    stage_id: str | None = None
    force: bool = False


class BulkDispatchJobsRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    job_ids: list[str] = Field(default_factory=list)
    required_labels: list[str] = Field(default_factory=list)
    auto_start: bool = True
    limit: int = Field(default=25, ge=1, le=200)


class BulkCancelJobsRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    job_ids: list[str] = Field(default_factory=list)


def _scrub_log_secrets(raw_text: str) -> tuple[str, list[str]]:
    scrubbed = raw_text or ""
    redacted_kinds: list[str] = []
    for label, regex in _SECRET_LOG_PATTERNS:
        if regex.search(scrubbed):
            redacted_kinds.append(label)
            scrubbed = regex.sub(lambda m, tag=label: f"{m.group(1)}[REDACTED:{tag}]", scrubbed) if label in {"bearer_jwt", "kv_secret"} else regex.sub(f"[REDACTED:{label}]", scrubbed)
    return scrubbed[:_MAX_LOG_CHARS], redacted_kinds


def _classify_log_failure(log_text: str, exit_code: int | None) -> str:
    low = (log_text or "").lower()
    if exit_code == 137 or "out of memory" in low or "oomkilled" in low:
        return "oom"
    if exit_code == 124 or "timed out" in low or "timeout" in low:
        return "timeout"
    if exit_code in {126, 127} or "command not found" in low:
        return "environment_exec"
    if "syntaxerror" in low or exit_code == 2:
        return "syntax_or_usage"
    if any(tok in low for tok in ("assertionerror", "assert ", "expected ", "pytest")):
        return "test_assertion"
    if any(tok in low for tok in ("connection reset", "econnrefused", "502", "503", "dns")):
        return "transient_network"
    return "unknown"


def _compute_flake_metrics(history: list[PipelineJob]) -> dict[str, Any]:
    ordered = sorted(history, key=lambda j: (j.started_at or datetime.min.replace(tzinfo=timezone.utc), j.id))
    outcomes = [j.status for j in ordered if j.status in {"passed", "failed"}]
    flips = sum(1 for idx in range(1, len(outcomes)) if outcomes[idx] != outcomes[idx - 1])
    fails = outcomes.count("failed")
    total_decided = len(outcomes)
    fail_rate = round(fails / total_decided, 4) if total_decided else 0.0
    flake_score = round(min(1.0, (flips / max(total_decided - 1, 1)) * (1.0 - abs(0.5 - fail_rate))), 4) if total_decided >= 2 else 0.0
    backoff = compute_retry_backoff(1, flake_rate=fail_rate)
    return {
        "run_count": len(history),
        "decided_runs": total_decided,
        "failed_runs": fails,
        "status_flips": flips,
        "failure_rate": fail_rate,
        "flake_score": flake_score,
        "is_flaky": flips >= 2 or (total_decided >= 2 and 0.15 <= fail_rate <= 0.85 and flips >= 1),
        "quarantine_candidate": flake_score >= 0.45 or backoff["quarantine_candidate"],
        "retry_policy": backoff,
    }


def _resolve_runner_or_404(db: Session, runner_id: str | None) -> CiRunner | None:
    clean_id = (runner_id or "").strip()
    if not clean_id:
        return None
    runner = db.execute(select(CiRunner).where(CiRunner.id == clean_id)).scalars().first()
    if runner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"resource": "ci_runner", "id": clean_id, "message": f"CiRunner '{clean_id}' does not exist"})
    return runner


def _release_runner_slot(db: Session, runner_id: str | None) -> None:
    if not runner_id:
        return
    runner = db.execute(select(CiRunner).where(CiRunner.id == runner_id)).scalars().first()
    if runner is None:
        return
    if runner.active_jobs > 0:
        runner.active_jobs -= 1
    if runner.status == "busy" and not compute_runner_headroom(runner.cpu_cores, runner.memory_mb, runner.active_jobs)["saturated"]:
        runner.status = "online"


def _claim_runner_slot(runner: CiRunner) -> None:
    runner.active_jobs += 1
    if runner.status == "online" and compute_runner_headroom(runner.cpu_cores, runner.memory_mb, runner.active_jobs)["saturated"]:
        runner.status = "busy"


def _lookup_job_org(db: Session, stage_id: str) -> str | None:
    stmt = (
        select(Repository.org_id)
        .join(PipelineRun, PipelineRun.repo_id == Repository.id)
        .join(PipelineStage, PipelineStage.pipeline_run_id == PipelineRun.id)
        .where(PipelineStage.id == stage_id)
    )
    return db.execute(stmt).scalars().first()


def _get_job_or_404(db: Session, job_id: str) -> PipelineJob:
    row = db.execute(select(PipelineJob).where(PipelineJob.id == job_id)).scalars().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"PipelineJob '{job_id}' not found")
    return row


def _export_job_rows(rows: list[PipelineJob]) -> list[dict[str, Any]]:
    return [
        {"id": j.id, "stage_id": j.stage_id, "runner_id": j.runner_id or "", "name": j.name, "status": j.status, "exit_code": "" if j.exit_code is None else j.exit_code, "duration_seconds": round(float(j.duration_seconds or 0.0), 3), "started_at": j.started_at.isoformat() if j.started_at else "", "completed_at": j.completed_at.isoformat() if j.completed_at else ""}
        for j in rows
    ]


@router.get("")
@router.get("/")
def list_pipeline_jobs(
    stage_id: str | None = Query(default=None),
    runner_id: str | None = Query(default=None),
    job_status: str | None = Query(default=None, alias="status"),
    exit_code: int | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List pipeline jobs with runner, stage, exit-code, and text search filtering."""
    stmt = select(PipelineJob)
    if stage_id:
        stmt = stmt.where(PipelineJob.stage_id == stage_id)
    if runner_id:
        stmt = stmt.where(PipelineJob.runner_id == runner_id)
    if job_status:
        stmt = stmt.where(PipelineJob.status == job_status.strip().lower())
    if exit_code is not None:
        stmt = stmt.where(PipelineJob.exit_code == exit_code)
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(PipelineJob.name.ilike(needle) | PipelineJob.command.ilike(needle))
    page = paginate_query(db, stmt.order_by(desc(PipelineJob.started_at), asc(PipelineJob.name)), limit=limit, offset=offset)
    data = page.to_dict(map_pipeline_job)
    data["unassigned_count"] = sum(1 for j in page.items if j.runner_id is None)
    return data


@router.post("", status_code=status.HTTP_201_CREATED)
@router.post("/", status_code=status.HTTP_201_CREATED)
def create_pipeline_job(payload: PipelineJobCreate = Body(default_factory=PipelineJobCreate), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Create a pipeline job, validating stage & optional runner FKs and scrubbing log secrets."""
    stage = ensure_stage_or_404(db, payload.stage_id)
    runner = _resolve_runner_or_404(db, payload.runner_id)
    if payload.status == PipelineStatus.PASSED and payload.exit_code not in (None, 0):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Passed job cannot record a non-zero exit_code")
    scrubbed_log, redacted = _scrub_log_secrets(payload.log_excerpt)
    now = datetime.now(timezone.utc)
    job = PipelineJob(
        stage_id=stage.id,
        runner_id=runner.id if runner is not None else None,
        name=(payload.name or "").strip() or f"job-{secrets.token_hex(3)}",
        command=payload.command or "pytest -q",
        status=payload.status.value,
        exit_code=payload.exit_code,
        log_excerpt=scrubbed_log,
        duration_seconds=payload.duration_seconds,
        started_at=now if payload.status == PipelineStatus.RUNNING else None,
        completed_at=now if payload.status in {PipelineStatus.PASSED, PipelineStatus.FAILED, PipelineStatus.CANCELLED} else None,
    )
    if runner is not None and payload.status == PipelineStatus.RUNNING:
        _claim_runner_slot(runner)
    db.add(job)
    db.flush()
    record_chain_audit_entry(db, org_id=_lookup_job_org(db, stage.id), action="pipeline_job.create", resource_type="pipeline_job", resource_id=job.id, payload={"stage_id": stage.id, "runner_id": job.runner_id, "redacted_secret_kinds": redacted})
    db.commit()
    db.refresh(job)
    return {**map_pipeline_job(job), "redacted_secret_kinds": redacted}


@router.get("/stats")
def get_pipeline_job_stats(stage_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Summarize job execution statuses, exit codes, runner distribution, and duration metrics."""
    stmt = select(PipelineJob).where(PipelineJob.stage_id == stage_id) if stage_id else select(PipelineJob)
    rows = list(db.execute(stmt).scalars().all())
    by_status: Counter[str] = Counter()
    exit_codes: Counter[str] = Counter()
    runner_load: Counter[str] = Counter()
    durations: list[float] = []
    unassigned_queued = 0
    for item in rows:
        by_status[item.status] += 1
        exit_codes["none" if item.exit_code is None else str(item.exit_code)] += 1
        if item.runner_id:
            runner_load[item.runner_id] += 1
        elif item.status == "queued":
            unassigned_queued += 1
        if item.duration_seconds:
            durations.append(float(item.duration_seconds))
    durations.sort()
    passed, failed = by_status.get("passed", 0), by_status.get("failed", 0)
    p95_idx = int((len(durations) - 1) * 0.95) if durations else 0
    return {
        "total_jobs": len(rows),
        "by_status": dict(by_status),
        "pass_rate_pct": round((passed / (passed + failed)) * 100.0, 2) if (passed + failed) else 0.0,
        "exit_code_distribution": dict(exit_codes),
        "unassigned_queued": unassigned_queued,
        "duration_avg_seconds": round(sum(durations) / len(durations), 2) if durations else 0.0,
        "duration_p95_seconds": round(durations[p95_idx], 2) if durations else 0.0,
        "top_runners": runner_load.most_common(10),
    }


@router.get("/export", response_model=None)
def export_pipeline_jobs(fmt: str = Query(default="json", pattern="^(json|jsonl|csv)$"), stage_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> Response | dict[str, Any]:
    """Export pipeline jobs in JSON, JSONL, or OWASP-safe CSV format."""
    stmt = select(PipelineJob).order_by(asc(PipelineJob.stage_id), asc(PipelineJob.name))
    if stage_id:
        stmt = stmt.where(PipelineJob.stage_id == stage_id)
    rows = list(db.execute(stmt).scalars().all())
    if fmt == "csv":
        fname = sanitize_export_filename("pipeline_jobs_export", default_ext=".csv")
        return Response(content=rows_to_csv_bytes(_export_job_rows(rows), fieldnames=_JOB_CSV_COLUMNS), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    if fmt == "jsonl":
        fname = sanitize_export_filename("pipeline_jobs_export", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes(_export_job_rows(rows)), media_type="application/x-ndjson; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    safe_items = []
    for item in rows:
        mapped = map_pipeline_job(item)
        mapped["log_excerpt"], _ = _scrub_log_secrets(mapped["log_excerpt"])
        safe_items.append(mapped)
    return {"count": len(safe_items), "items": safe_items}


@router.get("/export.csv", response_model=None)
def download_pipeline_jobs_csv(
    stage_id: str | None = Query(default=None),
    job_status: str | None = Query(default=None, alias="status"),
    exit_code: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    """Download pipeline jobs as formula-safe CSV filtered by stage, status, or exit code."""
    stmt = select(PipelineJob).order_by(asc(PipelineJob.stage_id), asc(PipelineJob.name))
    if stage_id:
        stmt = stmt.where(PipelineJob.stage_id == stage_id)
    if job_status:
        stmt = stmt.where(PipelineJob.status == job_status.strip().lower())
    if exit_code is not None:
        stmt = stmt.where(PipelineJob.exit_code == exit_code)
    rows = list(db.execute(stmt).scalars().all())
    fname = sanitize_export_filename("anvilgit_pipeline_jobs", default_ext=".csv")
    return Response(content=rows_to_csv_bytes(_export_job_rows(rows), fieldnames=_JOB_CSV_COLUMNS), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"', "X-Job-Count": str(len(rows))})


@router.get("/flaky")
def detect_flaky_jobs(min_runs: int = Query(default=2, ge=1, le=20), min_flake_score: float = Query(default=0.0, ge=0.0, le=1.0), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Group historical jobs by (name, command) and score flaky pass/fail oscillation."""
    rows = list(db.execute(select(PipelineJob)).scalars().all())
    groups: dict[tuple[str, str], list[PipelineJob]] = defaultdict(list)
    for row in rows:
        groups[(row.name, row.command)].append(row)
    findings = []
    for (name, cmd), history in groups.items():
        if len(history) < min_runs:
            continue
        metrics = _compute_flake_metrics(history)
        if metrics["flake_score"] >= min_flake_score:
            findings.append({"name": name, "command": cmd, **metrics})
    findings.sort(key=lambda item: (-item["flake_score"], -item["failure_rate"], item["name"]))
    return {"groups_evaluated": len(groups), "flaky_count": sum(1 for f in findings if f["is_flaky"]), "items": findings}


@router.get("/exit-codes")
def get_exit_code_report(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Classify persisted job exit codes against POSIX CI exit semantics."""
    grouped: dict[int, int] = defaultdict(int)
    for row in db.execute(select(PipelineJob)).scalars().all():
        if row.exit_code is not None:
            grouped[int(row.exit_code)] += 1
    breakdown = [{"exit_code": c, "count": cnt, "meaning": _EXIT_CODE_GLOSSARY.get(c, "custom_application_exit"), "retryable": c not in _NON_RETRYABLE_EXIT_CODES and c != 0} for c, cnt in sorted(grouped.items())]
    return {"total_with_exit_code": sum(grouped.values()), "breakdown": breakdown}


@router.get("/queued")
def get_queued_job_backlog(required_labels: str = Query(default=""), limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Show unassigned or queued jobs alongside recommended online runner candidate."""
    labels = [lbl.strip() for lbl in required_labels.split(",") if lbl.strip()]
    jobs = list(db.execute(select(PipelineJob).where(PipelineJob.status == "queued").limit(limit)).scalars().all())
    best = pick_optimal_runner(list(db.execute(select(CiRunner)).scalars().all()), labels)
    return {"queued_count": len(jobs), "required_labels": labels, "recommended_runner": ({"id": best.id, "name": best.name, "status": best.status, "labels": list(best.labels_json or [])} if best is not None else None), "jobs": [map_pipeline_job(j) for j in jobs]}


@router.post("/bulk-retry")
def bulk_retry_jobs(payload: BulkRetryJobsRequest = Body(default_factory=BulkRetryJobsRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Retry failed or cancelled jobs in batch while respecting non-retryable exit codes."""
    stmt = select(PipelineJob)
    if payload.job_ids:
        stmt = stmt.where(PipelineJob.id.in_(payload.job_ids))
    elif payload.stage_id:
        ensure_stage_or_404(db, payload.stage_id)
        stmt = stmt.where(PipelineJob.stage_id == payload.stage_id)
    else:
        stmt = stmt.where(PipelineJob.status.in_(["failed", "cancelled"]))
    retried: list[str] = []
    skipped: list[dict[str, Any]] = []
    for job in db.execute(stmt).scalars().all():
        if job.status not in {"failed", "cancelled", "skipped"}:
            skipped.append({"id": job.id, "reason": f"status_{job.status}_not_retryable"})
            continue
        if job.exit_code in _NON_RETRYABLE_EXIT_CODES and not payload.force:
            skipped.append({"id": job.id, "reason": f"exit_code_{job.exit_code}_requires_force"})
            continue
        _release_runner_slot(db, job.runner_id)
        job.status, job.exit_code, job.started_at, job.completed_at, job.runner_id = "queued", None, None, None, None
        retried.append(job.id)
    db.commit()
    return {"retried_ids": retried, "skipped": skipped}


@router.post("/bulk-dispatch")
def bulk_dispatch_jobs(payload: BulkDispatchJobsRequest = Body(default_factory=BulkDispatchJobsRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Auto-dispatch queued jobs onto optimal online runners respecting slot headroom."""
    stmt = select(PipelineJob).where(PipelineJob.status == "queued")
    if payload.job_ids:
        stmt = stmt.where(PipelineJob.id.in_(payload.job_ids))
    jobs = list(db.execute(stmt.limit(payload.limit)).scalars().all())
    runners = list(db.execute(select(CiRunner)).scalars().all())
    dispatched: list[dict[str, str]] = []
    unmatched: list[str] = []
    now = datetime.now(timezone.utc)
    for job in jobs:
        chosen = pick_optimal_runner(runners, payload.required_labels)
        if chosen is None:
            unmatched.append(job.id)
            continue
        job.runner_id = chosen.id
        if payload.auto_start:
            job.status = "running"
            job.started_at = now
            _claim_runner_slot(chosen)
        dispatched.append({"job_id": job.id, "runner_id": chosen.id, "runner_name": chosen.name})
    db.commit()
    return {"dispatched": dispatched, "unmatched_job_ids": unmatched}


@router.post("/bulk-cancel")
def bulk_cancel_jobs(payload: BulkCancelJobsRequest = Body(default_factory=BulkCancelJobsRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Cancel queued or running jobs in batch and reclaim runner execution slots."""
    if not payload.job_ids:
        return {"cancelled_ids": [], "ignored_ids": []}
    cancelled: list[str] = []
    ignored: list[str] = []
    now = datetime.now(timezone.utc)
    for job in db.execute(select(PipelineJob).where(PipelineJob.id.in_(payload.job_ids))).scalars().all():
        if job.status in {"queued", "running"}:
            if job.status == "running":
                _release_runner_slot(db, job.runner_id)
            job.status = "cancelled"
            job.completed_at = now
            cancelled.append(job.id)
        else:
            ignored.append(job.id)
    db.commit()
    return {"cancelled_ids": cancelled, "ignored_ids": ignored}


@router.post("/analyze-log")
def analyze_job_log_snippet(payload: LogAnalyzeRequest = Body(default_factory=LogAnalyzeRequest)) -> dict[str, Any]:
    """Scrub secrets, tail lines, search matches, and classify CI failure signatures."""
    masked, redacted = _scrub_log_secrets(payload.text)
    lines = masked.splitlines()
    matches = [{"line": idx, "text": ln} for idx, ln in enumerate(lines, start=1) if payload.search and payload.search.lower() in ln.lower()]
    return {"line_count": len(lines), "tail": lines[-payload.tail_lines :] if lines else [], "redacted_secret_kinds": redacted, "failure_category": _classify_log_failure(masked, None), "matches": matches[:100]}


@router.get("/enums")
def get_pipeline_job_enums() -> dict[str, Any]:
    """Return allowed job statuses, transitions, and exit code meanings."""
    return {"statuses": [item.value for item in PipelineStatus], "transitions": {k: sorted(v) for k, v in PIPELINE_TRANSITIONS.items()}, "exit_code_glossary": _EXIT_CODE_GLOSSARY, "non_retryable_exit_codes": sorted(_NON_RETRYABLE_EXIT_CODES)}


@router.get("/{job_id}")
def get_pipeline_job_detail(job_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch job detail with masked log excerpt, exit code meaning, and flake risk."""
    job = _get_job_or_404(db, job_id)
    masked, redacted = _scrub_log_secrets(job.log_excerpt)
    history = list(db.execute(select(PipelineJob).where(PipelineJob.name == job.name, PipelineJob.command == job.command)).scalars().all())
    data = map_pipeline_job(job)
    data["log_excerpt"] = masked
    data["redacted_secret_kinds"] = redacted
    data["exit_meaning"] = _EXIT_CODE_GLOSSARY.get(job.exit_code, "unset") if job.exit_code is not None else "unset"
    data["failure_category"] = _classify_log_failure(masked, job.exit_code) if job.status == "failed" else None
    data["flake_summary"] = _compute_flake_metrics(history)
    return data


@router.patch("/{job_id}")
def update_pipeline_job(job_id: str, payload: PipelineJobUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Update runner assignment, status FSM, exit code, duration, or secret-masked log excerpt."""
    job = _get_job_or_404(db, job_id)
    fields = payload.model_fields_set
    if "runner_id" in fields:
        if payload.runner_id is not None:
            _resolve_runner_or_404(db, payload.runner_id)
        job.runner_id = payload.runner_id
    next_status = payload.status.value if ("status" in fields and payload.status is not None) else job.status
    next_exit = payload.exit_code if "exit_code" in fields else job.exit_code
    if next_status == "passed" and next_exit not in (None, 0):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="passed status conflicts with non-zero exit_code")
    if next_status != job.status:
        allowed = PIPELINE_TRANSITIONS.get(job.status, frozenset())
        if job.status in PIPELINE_TRANSITIONS and next_status not in allowed:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Cannot transition job from '{job.status}' to '{next_status}'")
        job.status = next_status
    job.exit_code = next_exit
    if "log_excerpt" in fields and payload.log_excerpt is not None:
        job.log_excerpt, _ = _scrub_log_secrets(payload.log_excerpt)
    if "duration_seconds" in fields and payload.duration_seconds is not None:
        job.duration_seconds = payload.duration_seconds
    db.commit()
    db.refresh(job)
    return map_pipeline_job(job)


@router.delete("/{job_id}")
def delete_pipeline_job(job_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a job record and release its runner slot when deleted mid-execution."""
    job = _get_job_or_404(db, job_id)
    if job.status == "running":
        _release_runner_slot(db, job.runner_id)
    org_id, stage_id, job_name = _lookup_job_org(db, job.stage_id), job.stage_id, job.name
    db.delete(job)
    record_chain_audit_entry(db, org_id=org_id, action="pipeline_job.delete", resource_type="pipeline_job", resource_id=job_id, payload={"stage_id": stage_id, "name": job_name})
    db.commit()
    return {"deleted": True, "id": job_id, "name": job_name}


@router.post("/{job_id}/dispatch")
def dispatch_single_job(job_id: str, payload: JobDispatchRequest = Body(default_factory=JobDispatchRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Assign a job to an explicit runner (404 if missing) or the best online runner."""
    job = _get_job_or_404(db, job_id)
    if job.status not in {"queued", "failed", "cancelled"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Job in status '{job.status}' cannot be dispatched")
    if payload.runner_id:
        chosen = _resolve_runner_or_404(db, payload.runner_id)
    else:
        chosen = pick_optimal_runner(list(db.execute(select(CiRunner)).scalars().all()), payload.required_labels)
        if chosen is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No online runner with available capacity matches required labels")
    assert chosen is not None
    job.runner_id = chosen.id
    if payload.auto_start:
        job.status, job.started_at, job.completed_at, job.exit_code = "running", datetime.now(timezone.utc), None, None
        _claim_runner_slot(chosen)
    db.commit()
    db.refresh(job)
    return {"job": map_pipeline_job(job), "runner": {"id": chosen.id, "name": chosen.name, "status": chosen.status, "active_jobs": chosen.active_jobs}}


@router.post("/{job_id}/start")
def start_pipeline_job(job_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Transition a queued job into running state and reserve runner headroom."""
    job = _get_job_or_404(db, job_id)
    if job.status != "queued":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Job must be queued to start (got '{job.status}')")
    job.status, job.started_at, job.completed_at = "running", datetime.now(timezone.utc), None
    if job.runner_id:
        runner = _resolve_runner_or_404(db, job.runner_id)
        if runner is not None:
            _claim_runner_slot(runner)
    db.commit()
    db.refresh(job)
    return map_pipeline_job(job)


@router.post("/{job_id}/complete")
def complete_pipeline_job(job_id: str, payload: JobCompleteRequest = Body(default_factory=JobCompleteRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Complete a running job as passed, enforcing exit_code 0 and releasing runner slots."""
    job = _get_job_or_404(db, job_id)
    if job.status != "running":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Only running jobs can complete (got '{job.status}')")
    if payload.exit_code not in (None, 0):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot mark job passed with non-zero exit_code={payload.exit_code}; use /fail")
    now = datetime.now(timezone.utc)
    job.status, job.exit_code, job.completed_at = "passed", 0, now
    if payload.duration_seconds is not None:
        job.duration_seconds = payload.duration_seconds
    elif job.started_at is not None:
        start = job.started_at if job.started_at.tzinfo else job.started_at.replace(tzinfo=timezone.utc)
        job.duration_seconds = round(max(0.0, (now - start).total_seconds()), 2)
    if payload.log_excerpt is not None:
        job.log_excerpt, _ = _scrub_log_secrets(payload.log_excerpt)
    _release_runner_slot(db, job.runner_id)
    db.commit()
    db.refresh(job)
    return map_pipeline_job(job)


@router.post("/{job_id}/fail")
def fail_pipeline_job(job_id: str, payload: JobFailRequest = Body(default_factory=JobFailRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fail a queued/running job with mandatory non-zero exit code and masked diagnostics."""
    job = _get_job_or_404(db, job_id)
    if job.status not in {"running", "queued"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Job in status '{job.status}' cannot transition to failed")
    if payload.exit_code == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Failed job requires a non-zero exit_code")
    was_running = job.status == "running"
    job.status, job.exit_code, job.completed_at = "failed", payload.exit_code, datetime.now(timezone.utc)
    if payload.duration_seconds is not None:
        job.duration_seconds = payload.duration_seconds
    if payload.log_excerpt is not None:
        job.log_excerpt, _ = _scrub_log_secrets(payload.log_excerpt)
    if was_running:
        _release_runner_slot(db, job.runner_id)
    db.commit()
    db.refresh(job)
    return {"job": map_pipeline_job(job), "failure_category": _classify_log_failure(job.log_excerpt, job.exit_code), "exit_meaning": _EXIT_CODE_GLOSSARY.get(job.exit_code, "custom_application_exit"), "reason": payload.reason}


@router.post("/{job_id}/retry")
def retry_pipeline_job(job_id: str, payload: JobRetryRequest = Body(default_factory=JobRetryRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Re-queue a failed/cancelled/skipped job and return exponential retry backoff advice."""
    job = _get_job_or_404(db, job_id)
    if job.status not in {"failed", "cancelled", "skipped"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Job status '{job.status}' is not eligible for retry")
    if job.exit_code in _NON_RETRYABLE_EXIT_CODES and not payload.force:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Exit code {job.exit_code} is non-retryable without force=true")
    history = list(db.execute(select(PipelineJob).where(PipelineJob.name == job.name, PipelineJob.command == job.command)).scalars().all())
    backoff = compute_retry_backoff(payload.attempt, flake_rate=_compute_flake_metrics(history)["failure_rate"])
    job.status, job.exit_code, job.started_at, job.completed_at = "queued", None, None, None
    if payload.clear_runner:
        job.runner_id = None
    db.commit()
    db.refresh(job)
    return {"job": map_pipeline_job(job), "backoff": backoff}


@router.post("/{job_id}/cancel")
def cancel_pipeline_job(job_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Cancel a queued or running job and free any reserved runner slot."""
    job = _get_job_or_404(db, job_id)
    if job.status not in {"queued", "running"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Cannot cancel job in status '{job.status}'")
    if job.status == "running":
        _release_runner_slot(db, job.runner_id)
    job.status, job.completed_at = "cancelled", datetime.now(timezone.utc)
    db.commit()
    db.refresh(job)
    return map_pipeline_job(job)


@router.get("/{job_id}/logs")
def read_job_logs(job_id: str, tail_lines: int = Query(default=100, ge=1, le=1000), query: str | None = Query(default=None), case_sensitive: bool = Query(default=False), mask: bool = Query(default=True), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Tail, search, line-number, and mask secrets inside a job's log excerpt."""
    job = _get_job_or_404(db, job_id)
    content = job.log_excerpt or ""
    redacted: list[str] = []
    if mask:
        content, redacted = _scrub_log_secrets(content)
    lines = content.splitlines()
    numbered = [{"line": idx, "text": text} for idx, text in enumerate(lines, start=1)]
    if query:
        needle = query if case_sensitive else query.lower()
        numbered = [e for e in numbered if (needle in e["text"] if case_sensitive else needle in e["text"].lower())]
    sliced = numbered[-tail_lines:]
    return {"job_id": job.id, "total_lines": len(lines), "matched_lines": len(numbered), "returned_lines": len(sliced), "masked": mask, "redacted_secret_kinds": redacted, "lines": sliced}


@router.post("/{job_id}/logs/append")
def append_job_log_chunk(job_id: str, payload: LogAppendRequest = Body(default_factory=LogAppendRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Append log output to a job with automatic secret redaction and rolling 16KB retention."""
    job = _get_job_or_404(db, job_id)
    chunk = payload.chunk or ""
    redacted: list[str] = []
    if payload.mask_secrets:
        chunk, redacted = _scrub_log_secrets(chunk)
    combined = (job.log_excerpt or "") + ("\n" if job.log_excerpt and chunk else "") + chunk
    job.log_excerpt = combined[-_MAX_LOG_CHARS:] if len(combined) > _MAX_LOG_CHARS else combined
    db.commit()
    return {"job_id": job.id, "log_length": len(job.log_excerpt), "redacted_secret_kinds": redacted}


@router.get("/{job_id}/flaky-score")
def get_single_job_flaky_score(job_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Evaluate flake probability for one job across historical runs with matching command."""
    job = _get_job_or_404(db, job_id)
    history = list(db.execute(select(PipelineJob).where(PipelineJob.name == job.name, PipelineJob.command == job.command)).scalars().all())
    return {"job_id": job.id, "name": job.name, "command": job.command, **_compute_flake_metrics(history)}
