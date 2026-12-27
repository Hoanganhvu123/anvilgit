"""API v1 router for GitLab .gitlab-ci.yml configs, DAG compilation, dry-run simulation, and SSRF-safe include checks."""

from __future__ import annotations

import json
import secrets
from collections import Counter
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines import gitlab_ci_parser_engine as ci_eng
from anvilgit_base.api.utils.engines import webhooks_ssrf_engine as ssrf_eng
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.git_mappers import ensure_org_or_404, ensure_repo_or_404
from anvilgit_base.api.v1.mappers.gitlab_mappers import (
    ensure_ci_config_or_404,
    generate_gitlab_entity_code,
    map_ci_config,
    project_gitlab_csv_rows,
    verify_optional_fk_row,
)
from anvilgit_base.api.v1.schemas.gitlab_parity import (
    GitLabCiConfigCreate,
    GitLabCiConfigUpdate,
    GitLabCiIncludeCheckRequest,
    GitLabCiLintRequest,
)
from anvilgit_base.db.models import GitLabCiConfig, PipelineRun, User
from anvilgit_base.db.models_gitlab import compute_content_digest
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/gitlab-ci", tags=["gitlab-ci"])

CI_EXPORT_COLUMNS: tuple[str, ...] = (
    "id",
    "org_id",
    "repo_id",
    "config_code",
    "ref_name",
    "file_path",
    "validation_status",
    "include_count",
    "job_count",
    "version_number",
    "is_active",
    "content_sha256",
)


def _extract_remote_include_urls(raw_yaml: str) -> list[str]:
    """Parse raw YAML best-effort and collect any remote include URL candidates."""
    if not raw_yaml or not raw_yaml.strip():
        return []
    try:
        parsed = ci_eng.parse_gitlab_ci_yaml(raw_yaml)
    except ci_eng.GitLabCiParseError:
        return []
    directives = ci_eng.normalize_includes(parsed.get("include"))
    return [item.location for item in directives if item.kind == "remote" and item.location]


def _guard_include_urls_or_400(raw_yaml: str) -> list[str]:
    """Enforce SSRF HTTP 400 validation across every remote include directive in YAML."""
    checked: list[str] = []
    for candidate in _extract_remote_include_urls(raw_yaml):
        safe_url = ssrf_eng.enforce_safe_url(candidate, allow_http=True)
        ci_eng.validate_remote_include_url(safe_url)
        checked.append(safe_url)
    return checked


def _safe_compile_or_400(
    raw_yaml: str,
    *,
    ref_name: str = "main",
    changed_files: list[str] | None = None,
    existing_files: list[str] | None = None,
    local_files: dict[str, str] | None = None,
) -> ci_eng.CompiledCiPipeline:
    """Compile .gitlab-ci.yml translating parse, cycle, or SSRF errors into HTTP 400."""
    _guard_include_urls_or_400(raw_yaml)
    try:
        return ci_eng.compile_gitlab_ci(
            raw_yaml,
            context_vars={"CI_COMMIT_BRANCH": ref_name, "CI_COMMIT_REF_SLUG": ref_name.replace("/", "-").lower()},
            changed_files=tuple(changed_files or ()),
            existing_files=tuple(existing_files or ()),
            local_files=local_files or None,
        )
    except HTTPException:
        raise
    except (ci_eng.GitLabCiParseError, ci_eng.GitLabCiCycleError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _build_dag_mermaid(compiled_dag: dict[str, Any]) -> str:
    """Render a Mermaid flowchart LR diagram summarizing compiled CI jobs and needs edges."""
    lines: list[str] = ["flowchart LR"]
    jobs = list(compiled_dag.get("jobs") or [])
    if not jobs:
        lines.append('  empty["No active jobs"]')
        return "\n".join(lines)
    for job in jobs:
        name = str(job.get("name", "job"))
        stage = str(job.get("stage", "test"))
        node_id = "".join(ch if ch.isalnum() else "_" for ch in name)
        lines.append(f'  {node_id}["{name} ({stage})"]')
    for job in jobs:
        dst = "".join(ch if ch.isalnum() else "_" for ch in str(job.get("name", "job")))
        for dep in job.get("needs") or []:
            src = "".join(ch if ch.isalnum() else "_" for ch in str(dep))
            lines.append(f"  {src} --> {dst}")
    return "\n".join(lines)


@router.get("")
def list_ci_configs(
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
    """List persisted .gitlab-ci.yml configurations with stage and validation filters."""
    stmt = select(GitLabCiConfig).order_by(desc(GitLabCiConfig.updated_at))
    if org_id:
        stmt = stmt.where(GitLabCiConfig.org_id == org_id)
    if repo_id:
        stmt = stmt.where(GitLabCiConfig.repo_id == repo_id)
    if ref_name:
        stmt = stmt.where(GitLabCiConfig.ref_name == ref_name)
    if validation_status:
        stmt = stmt.where(GitLabCiConfig.validation_status == validation_status)
    if is_active is not None:
        stmt = stmt.where(GitLabCiConfig.is_active.is_(is_active))
    if search:
        pat = f"%{search.strip()}%"
        stmt = stmt.where(
            GitLabCiConfig.config_code.ilike(pat)
            | GitLabCiConfig.file_path.ilike(pat)
            | GitLabCiConfig.ref_name.ilike(pat)
        )
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "items": [map_ci_config(row, include_yaml=include_yaml) for row in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_ci_config(
    payload: GitLabCiConfigCreate = Body(default_factory=GitLabCiConfigCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Persist and optionally compile a .gitlab-ci.yml config with strict SSRF include validation."""
    org = ensure_org_or_404(db, payload.org_id)
    repo = ensure_repo_or_404(db, payload.repo_id)
    pipeline_run_id = verify_optional_fk_row(db, PipelineRun, payload.pipeline_run_id, "PipelineRun")
    created_by = verify_optional_fk_row(db, User, payload.created_by, "User")
    code = (payload.config_code or generate_gitlab_entity_code("CI", seed=secrets.token_hex(4))).strip().upper()
    _guard_include_urls_or_400(payload.raw_yaml)

    stages: list[str] = []
    variables: dict[str, str] = {}
    includes: list[dict[str, Any]] = []
    dag: dict[str, Any] = {}
    val_status = payload.validation_status
    errors: list[str] = []
    warnings: list[str] = []
    job_count = 0
    include_count = 0
    digest = compute_content_digest(payload.raw_yaml)

    if payload.compile_now:
        compiled = _safe_compile_or_400(payload.raw_yaml, ref_name=payload.ref_name)
        stages = compiled.stages
        variables = compiled.variables
        includes = compiled.includes
        dag = compiled.to_dict()
        val_status = compiled.validation_status
        errors = compiled.errors
        warnings = compiled.warnings
        job_count = len(compiled.jobs)
        include_count = len(compiled.includes)
        digest = compiled.content_sha256

    row = GitLabCiConfig(
        org_id=org.id,
        repo_id=repo.id,
        pipeline_run_id=pipeline_run_id,
        created_by=created_by,
        config_code=code,
        ref_name=payload.ref_name,
        file_path=payload.file_path,
        raw_yaml=payload.raw_yaml,
        content_sha256=digest,
        stages_json=stages,
        variables_json=variables,
        includes_json=includes,
        compiled_dag_json=dag,
        validation_status=val_status,
        validation_errors_json=errors,
        validation_warnings_json=warnings,
        include_count=include_count,
        job_count=job_count,
        version_number=1,
        is_active=payload.is_active,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"GitLabCiConfig '{code}' already exists in repo '{repo.id}'",
        ) from exc
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="gitlab_ci.created",
        resource_type="gitlab_ci_config",
        resource_id=row.id,
        payload={"config_code": row.config_code, "ref_name": row.ref_name, "validation_status": row.validation_status},
    )
    db.commit()
    db.refresh(row)
    return map_ci_config(row)


@router.get("/stats")
def get_ci_config_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize stored CI configs by validation status, active counts, jobs, and include usage."""
    stmt = select(GitLabCiConfig)
    if org_id:
        stmt = stmt.where(GitLabCiConfig.org_id == org_id)
    if repo_id:
        stmt = stmt.where(GitLabCiConfig.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    by_status = Counter(r.validation_status for r in rows)
    stage_hist: Counter[str] = Counter()
    for r in rows:
        for st in r.stages_json or []:
            stage_hist[st] += 1
    return {
        "total_configs": len(rows),
        "active_configs": sum(1 for r in rows if r.is_active),
        "total_jobs": sum(r.job_count for r in rows),
        "total_includes": sum(r.include_count for r in rows),
        "avg_jobs_per_config": round(sum(r.job_count for r in rows) / len(rows), 2) if rows else 0.0,
        "by_validation_status": dict(by_status),
        "top_stages": dict(stage_hist.most_common(12)),
    }


@router.get("/export", response_model=None)
def export_ci_configs(
    fmt: str = Query(default="csv", alias="format"),
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export stored .gitlab-ci.yml metadata as OWASP-neutralized CSV, JSONL, or JSON."""
    stmt = select(GitLabCiConfig).order_by(desc(GitLabCiConfig.updated_at)).limit(limit)
    if repo_id:
        stmt = stmt.where(GitLabCiConfig.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    projected = project_gitlab_csv_rows(rows, lambda r: map_ci_config(r, include_yaml=False), CI_EXPORT_COLUMNS)
    fmt_low = fmt.strip().lower()
    if fmt_low == "csv":
        fname = sanitize_export_filename("gitlab_ci_configs.csv", default_ext=".csv")
        return Response(
            content=rows_to_csv_bytes(projected, fieldnames=CI_EXPORT_COLUMNS),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    if fmt_low in {"jsonl", "ndjson"}:
        fname = sanitize_export_filename("gitlab_ci_configs.jsonl", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(projected),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"count": len(projected), "items": projected}


@router.get("/templates")
def list_builtin_ci_templates() -> dict[str, Any]:
    """Expose curated built-in GitLab CI template definitions available for local includes."""
    items = [
        {"template": name, "stages": list(defn.get("stages") or []), "jobs": sorted(k for k in defn if k != "stages")}
        for name, defn in sorted(ci_eng.BUILTIN_CI_TEMPLATES.items())
    ]
    return {"count": len(items), "templates": items}


@router.post("/lint")
def lint_gitlab_ci_yaml(
    payload: GitLabCiLintRequest = Body(default_factory=GitLabCiLintRequest),
) -> dict[str, Any]:
    """Validate, expand, and compile raw .gitlab-ci.yml with strict SSRF include enforcement."""
    compiled = _safe_compile_or_400(
        payload.raw_yaml,
        ref_name=payload.ref_name,
        changed_files=payload.changed_files,
        existing_files=payload.existing_files,
        local_files=payload.local_files,
    )
    out = compiled.to_dict()
    out["mermaid"] = _build_dag_mermaid(out)
    return out


@router.post("/dry-run")
def dry_run_gitlab_ci(
    payload: GitLabCiLintRequest = Body(default_factory=GitLabCiLintRequest),
) -> dict[str, Any]:
    """Simulate matrix and rule evaluation across multiple branch contexts."""
    _guard_include_urls_or_400(payload.raw_yaml)
    try:
        return ci_eng.simulate_ci_dry_run(
            payload.raw_yaml,
            branches=tuple(payload.branches or ("main", "feat/demo")),
            changed_files=tuple(payload.changed_files or ("src/app.py",)),
            local_files=payload.local_files or None,
        )
    except HTTPException:
        raise
    except (ci_eng.GitLabCiParseError, ci_eng.GitLabCiCycleError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/validate-include")
def validate_ci_include_url(
    payload: GitLabCiIncludeCheckRequest = Body(default_factory=GitLabCiIncludeCheckRequest),
) -> dict[str, Any]:
    """Strictly validate remote CI include URL(s) and return HTTP 400 on any SSRF vector."""
    checked_urls: list[str] = []
    if payload.url and payload.url.strip():
        safe = ssrf_eng.enforce_safe_url(payload.url.strip(), allow_http=True)
        ci_eng.validate_remote_include_url(safe)
        checked_urls.append(safe)
    if payload.raw_yaml and payload.raw_yaml.strip():
        checked_urls.extend(_guard_include_urls_or_400(payload.raw_yaml))
    if not checked_urls:
        sample = "https://gitlab.example.com/templates/python.gitlab-ci.yml"
        safe = ssrf_eng.enforce_safe_url(sample, allow_http=True)
        return {"allowed": True, "checked_urls": [safe], "default_sample": True}
    return {"allowed": True, "checked_urls": checked_urls, "count": len(checked_urls)}


@router.get("/active")
def list_active_ci_configs(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return active .gitlab-ci.yml configurations across repositories."""
    stmt = select(GitLabCiConfig).where(GitLabCiConfig.is_active.is_(True))
    if repo_id:
        stmt = stmt.where(GitLabCiConfig.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(GitLabCiConfig.updated_at))).scalars().all())
    return {"count": len(rows), "items": [map_ci_config(r, include_yaml=False) for r in rows]}


@router.get("/invalid")
def list_invalid_ci_configs(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return CI configurations failing lint or SSRF checks."""
    stmt = select(GitLabCiConfig).where(GitLabCiConfig.validation_status.in_(("invalid", "blocked_ssrf")))
    if repo_id:
        stmt = stmt.where(GitLabCiConfig.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "items": [map_ci_config(r, include_yaml=False) for r in rows]}


@router.get("/stages-catalog")
def get_ci_stages_catalog(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Aggregate all distinct stage names declared across CI configs."""
    stmt = select(GitLabCiConfig.stages_json)
    if repo_id:
        stmt = stmt.where(GitLabCiConfig.repo_id == repo_id)
    counts: Counter[str] = Counter()
    for stage_list in db.execute(stmt).scalars().all():
        for st in stage_list or []:
            counts[str(st)] += 1
    return {"default_stages": list(ci_eng.DEFAULT_STAGES), "observed_stages": dict(counts.most_common())}


@router.get("/reserved-keys")
def get_ci_reserved_keywords() -> dict[str, Any]:
    """Expose reserved top-level GitLab CI YAML keywords and allowed when values."""
    return {
        "reserved_top_keys": sorted(ci_eng.RESERVED_TOP_KEYS),
        "allowed_when_values": sorted(ci_eng.ALLOWED_WHEN_VALUES),
        "max_yaml_bytes": ci_eng.MAX_YAML_BYTES,
        "max_include_depth": ci_eng.MAX_INCLUDE_DEPTH,
    }


@router.get("/limits")
def get_ci_parser_limits() -> dict[str, Any]:
    """Return parser safety ceilings guarding against YAML alias bombs and deep recursion."""
    return {
        "max_yaml_depth": ci_eng.MAX_YAML_DEPTH,
        "max_alias_expansions": ci_eng.MAX_ALIAS_EXPANSIONS,
        "max_matrix_jobs": ci_eng.MAX_MATRIX_JOBS,
        "max_include_depth": ci_eng.MAX_INCLUDE_DEPTH,
    }


@router.post("/expand-matrix")
def expand_ci_matrix_preview(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Expand a parallel:matrix job spec into concrete variant names."""
    job_name = str(payload.get("job_name") or "test_matrix")
    job_def = dict(payload.get("job_def") or {"parallel": {"matrix": [{"PY": ["3.11", "3.12"]}]}})
    try:
        variants = ci_eng.expand_parallel_matrix(job_name, job_def)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"job_name": job_name, "variant_count": len(variants), "variants": [{"name": n, "vars": v} for n, v in variants]}


@router.post("/evaluate-rules")
def evaluate_ci_rules_preview(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Evaluate GitLab CI rules against synthetic branch variables and changed files."""
    rules = list(payload.get("rules") or [])
    variables = {str(k): str(v) for k, v in (payload.get("variables") or {"CI_COMMIT_BRANCH": "main"}).items()}
    changed = [str(p) for p in (payload.get("changed_files") or [])]
    enabled, when_val, allow_fail, extra_vars = ci_eng.evaluate_job_rules(
        rules, variables=variables, changed_files=changed, existing_files=list(payload.get("existing_files") or []), default_when="on_success"
    )
    return {"enabled": enabled, "when": when_val, "allow_failure": allow_fail, "rule_variables": extra_vars}


@router.get("/refs")
def list_ci_config_refs(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List distinct Git ref names carrying persisted .gitlab-ci.yml configs."""
    stmt = select(GitLabCiConfig.ref_name).distinct()
    if repo_id:
        stmt = stmt.where(GitLabCiConfig.repo_id == repo_id)
    refs = sorted(set(db.execute(stmt).scalars().all()))
    return {"count": len(refs), "refs": refs}


@router.get("/{config_id}")
def get_ci_config(
    config_id: str,
    include_yaml: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Fetch a stored GitLabCiConfig record by UUID."""
    row = ensure_ci_config_or_404(db, config_id)
    return map_ci_config(row, include_yaml=include_yaml)


@router.patch("/{config_id}")
def update_ci_config(
    config_id: str,
    payload: GitLabCiConfigUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update YAML or ref settings, bumping version_number and recompiling with SSRF guard."""
    row = ensure_ci_config_or_404(db, config_id)
    fields = payload.model_fields_set
    if "ref_name" in fields and payload.ref_name is not None:
        row.ref_name = payload.ref_name
    if "file_path" in fields and payload.file_path is not None:
        row.file_path = payload.file_path
    if "is_active" in fields and payload.is_active is not None:
        row.is_active = payload.is_active
    if "raw_yaml" in fields and payload.raw_yaml is not None:
        _guard_include_urls_or_400(payload.raw_yaml)
        row.raw_yaml = payload.raw_yaml
        row.version_number += 1
    if payload.recompile and ("raw_yaml" in fields or "ref_name" in fields):
        compiled = _safe_compile_or_400(row.raw_yaml, ref_name=row.ref_name)
        row.content_sha256 = compiled.content_sha256
        row.stages_json = compiled.stages
        row.variables_json = compiled.variables
        row.includes_json = compiled.includes
        row.compiled_dag_json = compiled.to_dict()
        row.validation_status = compiled.validation_status
        row.validation_errors_json = compiled.errors
        row.validation_warnings_json = compiled.warnings
        row.include_count = len(compiled.includes)
        row.job_count = len(compiled.jobs)
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="gitlab_ci.updated",
        resource_type="gitlab_ci_config",
        resource_id=row.id,
        payload={"version_number": row.version_number, "validation_status": row.validation_status},
    )
    db.commit()
    db.refresh(row)
    return map_ci_config(row)


@router.delete("/{config_id}")
def delete_ci_config(config_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a stored GitLabCiConfig row and emit an audit trail entry."""
    row = ensure_ci_config_or_404(db, config_id)
    org_id = row.org_id
    code = row.config_code
    db.delete(row)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="gitlab_ci.deleted",
        resource_type="gitlab_ci_config",
        resource_id=config_id,
        payload={"config_code": code},
    )
    db.commit()
    return {"deleted": True, "id": config_id, "config_code": code}


@router.post("/{config_id}/compile")
def recompile_stored_ci_config(
    config_id: str,
    local_files: dict[str, str] | None = Body(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Force recompile of a persisted .gitlab-ci.yml config and update stored DAG snapshot."""
    row = ensure_ci_config_or_404(db, config_id)
    compiled = _safe_compile_or_400(row.raw_yaml, ref_name=row.ref_name, local_files=local_files)
    row.content_sha256 = compiled.content_sha256
    row.stages_json = compiled.stages
    row.variables_json = compiled.variables
    row.includes_json = compiled.includes
    row.compiled_dag_json = compiled.to_dict()
    row.validation_status = compiled.validation_status
    row.validation_errors_json = compiled.errors
    row.validation_warnings_json = compiled.warnings
    row.include_count = len(compiled.includes)
    row.job_count = len(compiled.jobs)
    db.commit()
    db.refresh(row)
    return {"config": map_ci_config(row, include_yaml=False), "mermaid": _build_dag_mermaid(row.compiled_dag_json)}


@router.get("/{config_id}/dag")
def get_stored_ci_dag(config_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return compiled DAG layers, critical path, and Mermaid diagram for a stored CI config."""
    row = ensure_ci_config_or_404(db, config_id)
    dag = dict(row.compiled_dag_json or {})
    return {
        "config_id": row.id,
        "config_code": row.config_code,
        "validation_status": row.validation_status,
        "dag_layers": dag.get("dag_layers", []),
        "topological_order": dag.get("topological_order", []),
        "critical_path": dag.get("critical_path", []),
        "speedup_factor": dag.get("speedup_factor", 1.0),
        "jobs": dag.get("jobs", []),
        "mermaid": _build_dag_mermaid(dag),
    }


@router.post("/{config_id}/dry-run")
def dry_run_stored_ci_config(
    config_id: str,
    payload: GitLabCiLintRequest = Body(default_factory=GitLabCiLintRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run branch matrix dry-run simulation against a stored CI config's YAML."""
    row = ensure_ci_config_or_404(db, config_id)
    _guard_include_urls_or_400(row.raw_yaml)
    res = ci_eng.simulate_ci_dry_run(
        row.raw_yaml,
        branches=tuple(payload.branches or (row.ref_name, "feat/preview")),
        changed_files=tuple(payload.changed_files or ("src/app.py",)),
        local_files=payload.local_files or None,
    )
    return {"config_id": row.id, "config_code": row.config_code, **res}


@router.post("/{config_id}/activate")
def activate_ci_config(config_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Promote this config to active and deactivate sibling configs for the same repo+ref."""
    row = ensure_ci_config_or_404(db, config_id)
    siblings = list(
        db.execute(
            select(GitLabCiConfig).where(
                GitLabCiConfig.repo_id == row.repo_id,
                GitLabCiConfig.ref_name == row.ref_name,
                GitLabCiConfig.id != row.id,
            )
        ).scalars().all()
    )
    for sib in siblings:
        sib.is_active = False
    row.is_active = True
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="gitlab_ci.activated",
        resource_type="gitlab_ci_config",
        resource_id=row.id,
        payload={"deactivated_siblings": len(siblings), "ref_name": row.ref_name},
    )
    db.commit()
    db.refresh(row)
    return {"activated": map_ci_config(row, include_yaml=False), "deactivated_count": len(siblings), "manifest_size": len(json.dumps(row.compiled_dag_json or {}))}


@router.get("/{config_id}/jobs")
def list_ci_config_jobs(config_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """List compiled jobs and stage assignments for a stored CI config."""
    row = ensure_ci_config_or_404(db, config_id)
    jobs = list((row.compiled_dag_json or {}).get("jobs") or [])
    return {"config_id": row.id, "job_count": len(jobs), "jobs": jobs}


@router.get("/{config_id}/variables")
def get_ci_config_variables(config_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return global variables defined in a stored CI config with secret keys masked."""
    row = ensure_ci_config_or_404(db, config_id)
    out = {k: ("***MASKED***" if ci_eng.SECRET_VAR_NAME_RE.search(k) else v) for k, v in (row.variables_json or {}).items()}
    return {"config_id": row.id, "variables": out}


@router.get("/{config_id}/includes")
def get_ci_config_includes(config_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """List resolved include directives recorded for a stored CI config."""
    row = ensure_ci_config_or_404(db, config_id)
    incs = list(row.includes_json or [])
    return {"config_id": row.id, "include_count": len(incs), "includes": incs}


@router.get("/{config_id}/yaml")
def download_ci_config_yaml(config_id: str, db: Session = Depends(get_db)) -> Response:
    """Download raw .gitlab-ci.yml text with safe Content-Disposition filename."""
    row = ensure_ci_config_or_404(db, config_id)
    fname = sanitize_export_filename(row.file_path, default_ext=".yml")
    return Response(content=row.raw_yaml.encode("utf-8"), media_type="text/plain; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
