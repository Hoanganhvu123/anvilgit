"""API v1 router for GitHub Actions .github/workflows YAML compilation, matrix expansion, dry-runs, and SSRF 400 guards."""

from __future__ import annotations

import hashlib
import secrets
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines import webhooks_ssrf_engine as ssrf_eng
from anvilgit_base.api.utils.engines.github_actions_engine import (
    ALLOWED_PERMISSION_SCOPES,
    MAX_GHA_MATRIX_JOBS,
    SUPPORTED_EVENTS,
    WorkflowValidationError,
    compile_workflow_yaml,
    evaluate_expression,
    expand_strategy_matrix,
    simulate_workflow_dry_run,
)
from anvilgit_base.api.utils.engines.gitlab_ci_parser_engine import (
    GitLabCiCycleError,
    GitLabCiParseError,
)
from anvilgit_base.api.utils.exports import sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.github_ai_mappers import (
    build_gh_export_response,
    delete_gh_row_with_audit,
    make_gh_code,
    map_github_action,
    map_github_action_run,
    next_action_run_number,
    resolve_gh_record_404,
    resolve_scope_pair,
    verify_gh_fk,
)
from anvilgit_base.api.v1.schemas.github_ai import (
    GitHubActionCreate,
    GitHubActionLintRequest,
    GitHubActionUpdate,
)
from anvilgit_base.db.models import GitHubActionRun, GitHubActionWorkflow, User
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/github-actions", tags=["github-actions"])

_WF_EXPORT_COLS: tuple[str, ...] = (
    "id",
    "repo_id",
    "workflow_code",
    "name",
    "file_path",
    "ref_name",
    "validation_status",
    "job_count",
    "error_count",
    "warning_count",
    "is_active",
    "version_number",
    "content_sha256",
)

_BUILTIN_TEMPLATES: dict[str, str] = {
    "python-matrix": (
        "name: Python Matrix CI\n"
        "on:\n  push:\n    branches: [main]\n  pull_request:\n"
        "permissions:\n  contents: read\n"
        "jobs:\n  test:\n    runs-on: ubuntu-latest\n"
        "    strategy:\n      matrix:\n        python: ['3.11', '3.12']\n"
        "    steps:\n      - name: Checkout\n        uses: actions/checkout@v4\n"
        "      - name: Test\n        run: pytest -q\n"
    ),
    "node-vite-build": (
        "name: Frontend Vite Build\n"
        "on:\n  push:\n    branches: [main]\n"
        "permissions:\n  contents: read\n"
        "jobs:\n  build:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - name: Typecheck\n        run: npx tsc --noEmit\n"
        "      - name: Build\n        run: npx vite build\n"
    ),
    "security-ssrf-audit": (
        "name: Security & Trail Audit\n"
        "on:\n  workflow_dispatch:\n"
        "permissions:\n  contents: read\n  security-events: write\n"
        "jobs:\n  audit:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - name: Ruff\n        run: ruff check src\n"
    ),
}


def _wf_filter_stmt(
    *,
    org_id: str | None = None,
    repo_id: str | None = None,
    ref_name: str | None = None,
    validation_status: str | None = None,
    is_active: bool | None = None,
    search: str | None = None,
) -> Any:
    stmt = select(GitHubActionWorkflow)
    if org_id:
        stmt = stmt.where(GitHubActionWorkflow.org_id == org_id)
    if repo_id:
        stmt = stmt.where(GitHubActionWorkflow.repo_id == repo_id)
    if ref_name:
        stmt = stmt.where(GitHubActionWorkflow.ref_name == ref_name.strip())
    if validation_status:
        stmt = stmt.where(GitHubActionWorkflow.validation_status == validation_status.strip().lower())
    if is_active is not None:
        stmt = stmt.where(GitHubActionWorkflow.is_active.is_(is_active))
    if search and search.strip():
        pat = f"%{search.strip()}%"
        stmt = stmt.where(
            GitHubActionWorkflow.name.ilike(pat)
            | GitHubActionWorkflow.file_path.ilike(pat)
            | GitHubActionWorkflow.workflow_code.ilike(pat)
        )
    return stmt


def _compile_wf_or_400(raw_yaml: str) -> Any:
    try:
        return compile_workflow_yaml(raw_yaml)
    except HTTPException:
        raise
    except (WorkflowValidationError, GitLabCiParseError, GitLabCiCycleError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("")
def list_github_actions(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    ref_name: str | None = Query(default=None),
    validation_status: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    include_yaml: bool = Query(default=True),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List persisted .github/workflows definitions with validation and ref filters."""
    stmt = _wf_filter_stmt(
        org_id=org_id,
        repo_id=repo_id,
        ref_name=ref_name,
        validation_status=validation_status,
        is_active=is_active,
        search=search,
    ).order_by(desc(GitHubActionWorkflow.updated_at))
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "items": [map_github_action(r, include_yaml=include_yaml) for r in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_github_action(
    payload: GitHubActionCreate = Body(default_factory=GitHubActionCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Persist and compile a .github/workflows YAML file with SSRF HTTP 400 validation."""
    org, repo = resolve_scope_pair(db, payload.org_id, payload.repo_id)
    creator = verify_gh_fk(db, User, payload.created_by_id, "User")
    code = (payload.workflow_code or make_gh_code("GHA")).strip().upper()
    file_path = payload.file_path or f".github/workflows/{code.lower()}.yml"
    dup = db.execute(
        select(GitHubActionWorkflow).where(
            GitHubActionWorkflow.repo_id == repo.id,
            GitHubActionWorkflow.file_path == file_path,
        )
    ).scalars().first()
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Workflow file '{file_path}' already exists in repo '{repo.id}'",
        )
    triggers: list[str] = []
    permissions: dict[str, str] = {}
    env_map: dict[str, str] = {}
    jobs: list[dict[str, Any]] = []
    matrix_sum: dict[str, Any] = {}
    compiled_dag: dict[str, Any] = {}
    val_status = payload.validation_status
    errors: list[str] = []
    warnings: list[str] = []
    name = payload.name
    digest = hashlib.sha256(payload.raw_yaml.encode("utf-8")).hexdigest()
    if payload.compile_now:
        compiled = _compile_wf_or_400(payload.raw_yaml)
        name = payload.name if "name" in payload.model_fields_set else compiled.name
        digest = compiled.content_sha256
        triggers = compiled.triggers
        permissions = compiled.permissions
        env_map = compiled.env
        jobs = compiled.jobs
        matrix_sum = compiled.matrix_summary
        compiled_dag = compiled.to_dict()
        val_status = compiled.validation_status
        errors = compiled.errors
        warnings = compiled.warnings
    row = GitHubActionWorkflow(
        org_id=org.id,
        repo_id=repo.id,
        created_by_id=creator,
        workflow_code=code,
        name=name,
        file_path=file_path,
        ref_name=payload.ref_name,
        raw_yaml=payload.raw_yaml,
        content_sha256=digest,
        triggers_json=triggers,
        permissions_json=permissions,
        env_json=env_map,
        jobs_json=jobs,
        matrix_summary_json=matrix_sum,
        compiled_dag_json=compiled_dag,
        validation_status=val_status,
        validation_errors_json=errors,
        validation_warnings_json=warnings,
        job_count=len(jobs),
        is_active=payload.is_active,
        version_number=1,
    )
    db.add(row)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="github_action.create",
        resource_type="github_action_workflow",
        resource_id=row.id,
        payload={"workflow_code": row.workflow_code, "file_path": row.file_path, "validation_status": row.validation_status},
    )
    db.commit()
    db.refresh(row)
    return map_github_action(row)


@router.get("/stats")
def get_github_action_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize stored workflows across validation statuses, triggers, and expanded matrix jobs."""
    rows = list(db.execute(_wf_filter_stmt(org_id=org_id, repo_id=repo_id)).scalars().all())
    by_val = Counter(r.validation_status for r in rows)
    triggers: Counter[str] = Counter()
    for row in rows:
        for ev in row.triggers_json or []:
            triggers[str(ev)] += 1
    total_jobs = sum(int(r.job_count or 0) for r in rows)
    return {
        "total_workflows": len(rows),
        "active_workflows": sum(1 for r in rows if r.is_active),
        "total_jobs": total_jobs,
        "avg_jobs_per_workflow": round(total_jobs / len(rows), 2) if rows else 0.0,
        "warning_workflows": by_val.get("warning", 0),
        "blocked_ssrf_workflows": by_val.get("blocked_ssrf", 0),
        "by_validation_status": dict(by_val),
        "top_triggers": dict(triggers.most_common(10)),
    }


@router.get("/export", response_model=None)
def export_github_actions(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export workflow metadata as OWASP formula-neutralized CSV, JSONL, or JSON."""
    rows = list(db.execute(_wf_filter_stmt(org_id=org_id, repo_id=repo_id).order_by(desc(GitHubActionWorkflow.updated_at))).scalars().all())
    return build_gh_export_response(
        rows,
        lambda r: map_github_action(r, include_yaml=False),
        _WF_EXPORT_COLS,
        fmt=fmt,
        basename="github_actions_export",
    )


@router.post("/lint")
def lint_github_action_yaml(
    payload: GitHubActionLintRequest = Body(default_factory=GitHubActionLintRequest),
) -> dict[str, Any]:
    """Compile and lint a GitHub Actions workflow YAML with strict SSRF HTTP 400 validation."""
    return _compile_wf_or_400(payload.raw_yaml).to_dict()


@router.post("/dry-run")
def dry_run_github_action_yaml(
    payload: GitHubActionLintRequest = Body(default_factory=GitHubActionLintRequest),
) -> dict[str, Any]:
    """Simulate matrix execution, if: conditions, fail-fast cancellation, and secret masking."""
    try:
        return simulate_workflow_dry_run(
            payload.raw_yaml,
            event_name=payload.event_name,
            ref_name=payload.ref_name,
            actor=payload.actor,
            repository=payload.repository,
            inputs=payload.inputs,
            fail_job_ids=tuple(payload.fail_job_ids),
        )
    except HTTPException:
        raise
    except (WorkflowValidationError, GitLabCiParseError, GitLabCiCycleError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/expand-matrix")
def expand_github_action_matrix(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Preview expanded GitHub Actions strategy.matrix combinations."""
    job_id = str(body.get("job_id") or "test")
    strategy = dict(body.get("strategy") or {"matrix": {"os": ["ubuntu-latest"], "python": ["3.11", "3.12"]}})
    try:
        combos, fail_fast, max_parallel = expand_strategy_matrix(job_id, strategy)
    except WorkflowValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "job_id": job_id,
        "combo_count": len(combos),
        "fail_fast": fail_fast,
        "max_parallel": max_parallel,
        "combos": combos,
    }


@router.post("/evaluate-expr")
def evaluate_github_action_expression(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Evaluate a GitHub Actions conditional expression against a synthetic context."""
    expr = str(body.get("expression") or "github.event_name == 'push' && success()")
    context = dict(body.get("context") or {"github": {"event_name": "push", "ref": "refs/heads/main"}})
    default_status = str(body.get("default_status") or "success")
    try:
        result = evaluate_expression(expr, context, default_status=default_status)
    except WorkflowValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"expression": expr, "result": result}


@router.post("/validate-url")
def validate_action_external_url(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Strictly validate an external URL referenced by a workflow action (SSRF HTTP 400)."""
    candidate = str(body.get("url") or "https://github.com/actions/checkout")
    safe_url = ssrf_eng.enforce_safe_url(candidate, allow_http=True)
    return {"allowed": True, "url": safe_url}


@router.get("/templates")
def list_action_workflow_templates() -> dict[str, Any]:
    """Return built-in GitHub Actions YAML starter templates."""
    items = [{"id": key, "raw_yaml": yml} for key, yml in sorted(_BUILTIN_TEMPLATES.items())]
    return {"count": len(items), "templates": items}


@router.get("/events-catalog")
def get_action_events_catalog() -> dict[str, Any]:
    """Expose supported trigger events, permission scopes, and matrix safety cap."""
    return {
        "supported_events": sorted(SUPPORTED_EVENTS),
        "allowed_permission_scopes": sorted(ALLOWED_PERMISSION_SCOPES),
        "max_matrix_jobs": MAX_GHA_MATRIX_JOBS,
    }


@router.get("/{workflow_id}")
def get_github_action(
    workflow_id: str,
    include_yaml: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retrieve a stored GitHubActionWorkflow record by UUID."""
    row = resolve_gh_record_404(db, GitHubActionWorkflow, workflow_id, "GitHubActionWorkflow")
    return map_github_action(row, include_yaml=include_yaml)


@router.patch("/{workflow_id}")
def update_github_action(
    workflow_id: str,
    payload: GitHubActionUpdate = Body(default_factory=GitHubActionUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update workflow YAML/metadata, bumping version and recompiling with SSRF guard."""
    row = resolve_gh_record_404(db, GitHubActionWorkflow, workflow_id, "GitHubActionWorkflow")
    fields = payload.model_fields_set
    if "name" in fields and payload.name is not None:
        row.name = payload.name.strip() or row.name
    if "ref_name" in fields and payload.ref_name is not None:
        row.ref_name = payload.ref_name.strip() or row.ref_name
    if "is_active" in fields and payload.is_active is not None:
        row.is_active = payload.is_active
    if "raw_yaml" in fields and payload.raw_yaml is not None:
        compiled = _compile_wf_or_400(payload.raw_yaml) if payload.recompile else None
        row.raw_yaml = payload.raw_yaml
        row.version_number += 1
        if compiled is not None:
            row.content_sha256 = compiled.content_sha256
            row.triggers_json = compiled.triggers
            row.permissions_json = compiled.permissions
            row.env_json = compiled.env
            row.jobs_json = compiled.jobs
            row.matrix_summary_json = compiled.matrix_summary
            row.compiled_dag_json = compiled.to_dict()
            row.validation_status = compiled.validation_status
            row.validation_errors_json = compiled.errors
            row.validation_warnings_json = compiled.warnings
            row.job_count = len(compiled.jobs)
    db.commit()
    db.refresh(row)
    return map_github_action(row)


@router.delete("/{workflow_id}")
def delete_github_action(workflow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a workflow definition and append an immutable audit entry."""
    return delete_gh_row_with_audit(
        db,
        model=GitHubActionWorkflow,
        obj_id=workflow_id,
        label="GitHubActionWorkflow",
        action="github_action.delete",
        resource_type="github_action_workflow",
        code_attr="workflow_code",
    )


@router.post("/{workflow_id}/compile")
def recompile_github_action(workflow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Recompile a stored workflow definition against SSRF and matrix rules."""
    row = resolve_gh_record_404(db, GitHubActionWorkflow, workflow_id, "GitHubActionWorkflow")
    compiled = _compile_wf_or_400(row.raw_yaml)
    row.content_sha256 = compiled.content_sha256
    row.triggers_json = compiled.triggers
    row.permissions_json = compiled.permissions
    row.env_json = compiled.env
    row.jobs_json = compiled.jobs
    row.matrix_summary_json = compiled.matrix_summary
    row.compiled_dag_json = compiled.to_dict()
    row.validation_status = compiled.validation_status
    row.validation_errors_json = compiled.errors
    row.validation_warnings_json = compiled.warnings
    row.job_count = len(compiled.jobs)
    db.commit()
    db.refresh(row)
    return {"compiled": compiled.to_dict(), "workflow": map_github_action(row, include_yaml=False)}


@router.post("/{workflow_id}/dry-run")
def dry_run_stored_github_action(
    workflow_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Execute a dry-run simulation for a stored workflow YAML."""
    row = resolve_gh_record_404(db, GitHubActionWorkflow, workflow_id, "GitHubActionWorkflow")
    try:
        res = simulate_workflow_dry_run(
            row.raw_yaml,
            event_name=str(body.get("event_name") or "workflow_dispatch"),
            ref_name=str(body.get("ref_name") or f"refs/heads/{row.ref_name}"),
            actor=str(body.get("actor") or "anvil-agent"),
            inputs=dict(body.get("inputs") or {}),
            fail_job_ids=tuple(body.get("fail_job_ids") or ()),
        )
    except HTTPException:
        raise
    except (WorkflowValidationError, GitLabCiParseError, GitLabCiCycleError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"workflow_id": row.id, "workflow_code": row.workflow_code, **res}


@router.post("/{workflow_id}/dispatch", status_code=status.HTTP_201_CREATED)
def dispatch_github_action_run(
    workflow_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Trigger a dry-run execution of a stored workflow and persist a GitHubActionRun."""
    wf = resolve_gh_record_404(db, GitHubActionWorkflow, workflow_id, "GitHubActionWorkflow")
    event_name = str(body.get("event_name") or "workflow_dispatch")
    ref_branch = str(body.get("head_branch") or wf.ref_name)
    sim = simulate_workflow_dry_run(
        wf.raw_yaml,
        event_name=event_name,
        ref_name=f"refs/heads/{ref_branch}",
        inputs=dict(body.get("inputs") or {}),
        fail_job_ids=tuple(body.get("fail_job_ids") or ()),
    )
    run_num = next_action_run_number(db, wf.id)
    now = datetime.now(timezone.utc)
    run_row = GitHubActionRun(
        org_id=wf.org_id,
        repo_id=wf.repo_id,
        workflow_id=wf.id,
        run_number=run_num,
        run_code=make_gh_code("RUN", seed=secrets.token_hex(4)),
        event_name=event_name,
        head_branch=ref_branch,
        head_sha=str(body.get("head_sha") or hashlib.sha1(f"{wf.id}:{run_num}".encode("utf-8"), usedforsecurity=False).hexdigest()),
        status="completed",
        conclusion=sim["conclusion"],
        is_dry_run=True,
        inputs_json=dict(body.get("inputs") or {}),
        matrix_plan_json=sim["dag_layers"],
        job_results_json=sim["job_results"],
        logs_excerpt=f"Dispatched dry-run for {wf.name} ({len(sim['job_results'])} job(s)) -> {sim['conclusion']}",
        duration_seconds=float(sim.get("estimated_parallel_seconds") or 0.0),
        attempt_number=1,
        started_at=now,
        completed_at=now,
    )
    db.add(run_row)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=wf.org_id,
        action="github_action.dispatch",
        resource_type="github_action_run",
        resource_id=run_row.id,
        payload={"workflow_code": wf.workflow_code, "run_code": run_row.run_code, "conclusion": run_row.conclusion},
    )
    db.commit()
    db.refresh(run_row)
    return {"simulation": sim, "run": map_github_action_run(run_row)}


@router.get("/{workflow_id}/dag")
def get_github_action_dag(workflow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return compiled DAG layers, topological order, and critical path for a workflow."""
    row = resolve_gh_record_404(db, GitHubActionWorkflow, workflow_id, "GitHubActionWorkflow")
    dag = dict(row.compiled_dag_json or {})
    return {
        "workflow_id": row.id,
        "workflow_code": row.workflow_code,
        "validation_status": row.validation_status,
        "dag_layers": dag.get("dag_layers", []),
        "topological_order": dag.get("topological_order", []),
        "critical_path": dag.get("critical_path", []),
        "matrix_summary": dict(row.matrix_summary_json or {}),
        "jobs": dag.get("jobs", []),
    }


@router.get("/{workflow_id}/yaml")
def download_github_action_yaml(workflow_id: str, db: Session = Depends(get_db)) -> Response:
    """Download raw .github/workflows YAML file with sanitized Content-Disposition filename."""
    row = resolve_gh_record_404(db, GitHubActionWorkflow, workflow_id, "GitHubActionWorkflow")
    fname = sanitize_export_filename(row.file_path, default_ext=".yml")
    return Response(
        content=row.raw_yaml.encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
