"""API v2 CI & Registry Hub: selective DAG planning, runner fleet capacity, SemVer resolution, and ecosystem indexes."""

from __future__ import annotations

from collections import Counter
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import generate_pipeline_code
from anvilgit_base.api.utils.engines import ci_dag_engine as ci_eng
from anvilgit_base.api.utils.engines import registry_mirror_engine as reg_eng
from anvilgit_base.api.v2.schemas import (
    ArtifactIntegrityRequest,
    CiDagPlanRequest,
    CiRetryPolicyRequest,
    PackageCoordinateCheckRequest,
    RegistryCoordinateBatchRequest,
    SemverResolveRequest,
)
from anvilgit_base.api.v2.trails_hub import _fetch_repo_or_404
from anvilgit_base.db.models import (
    ArtifactRecord,
    CiRunner,
    Organization,
    PackageRecord,
    PackageVersion,
    PipelineJob,
    PipelineRun,
    PipelineStage,
)
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/ci-registry", tags=["v2-ci-registry"])


def _fetch_org_or_404(db: Session, org_id: str | None) -> Organization | None:
    if not org_id:
        return db.execute(select(Organization).order_by(Organization.created_at.asc())).scalars().first()
    row = db.get(Organization, org_id)
    if row is None:
        row = db.execute(select(Organization).where(Organization.slug == org_id)).scalars().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization '{org_id}' not found")
    return row


def _fetch_package_or_404(db: Session, package_id: str) -> PackageRecord:
    pkg = db.get(PackageRecord, package_id)
    if pkg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"PackageRecord '{package_id}' not found")
    return pkg


@router.get("/overview")
def ci_registry_overview(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Combined CI pipeline, runner fleet, artifact, and package registry telemetry."""
    if org_id:
        _fetch_org_or_404(db, org_id)
    if repo_id:
        _fetch_repo_or_404(db, repo_id)
    run_stmt = select(PipelineRun).where(PipelineRun.repo_id == repo_id) if repo_id else select(PipelineRun)
    runner_stmt = select(CiRunner).where(CiRunner.org_id == org_id) if org_id else select(CiRunner)
    pkg_stmt = select(PackageRecord).where(PackageRecord.org_id == org_id) if org_id else select(PackageRecord)

    runs = list(db.execute(run_stmt).scalars().all())
    runners = list(db.execute(runner_stmt).scalars().all())
    packages = list(db.execute(pkg_stmt).scalars().all())
    versions = list(db.execute(select(PackageVersion)).scalars().all())
    artifacts = list(db.execute(select(ArtifactRecord)).scalars().all())

    return {
        "pipelines": {
            "total": len(runs),
            "by_status": dict(Counter(r.status for r in runs)),
            "by_trigger_mode": dict(Counter(r.trigger_mode for r in runs)),
            "avg_duration_seconds": round(sum(r.duration_seconds for r in runs) / len(runs), 2) if runs else 0.0,
        },
        "runners": ci_eng.compute_runner_fleet_capacity(runners),
        "artifacts": {
            "total": len(artifacts),
            "total_bytes": sum(a.size_bytes for a in artifacts),
            "by_type": dict(Counter(a.artifact_type for a in artifacts)),
        },
        "registry": reg_eng.summarize_registry_health(packages, versions),
    }


@router.get("/dag/defaults")
def get_default_dag_stages() -> dict[str, Any]:
    """Return built-in CI stage DAG specs, critical escalation prefixes, and trigger modes."""
    specs = ci_eng.normalize_stage_specs(None)
    topo = ci_eng.validate_dag_topology(specs)
    redundant = ci_eng.detect_redundant_dependencies(specs)
    return {
        "valid": topo["valid"],
        "trigger_modes": sorted(ci_eng.TRIGGER_MODES),
        "critical_prefixes": list(ci_eng.CRITICAL_ALWAYS_FULL_PREFIXES),
        "layers": topo["layers"],
        "redundant_dependencies": redundant,
        "stages": [
            {
                "name": s.name,
                "depends_on": list(s.depends_on),
                "estimated_seconds": s.estimated_seconds,
                "cpu_cores": s.cpu_cores,
                "memory_mb": s.memory_mb,
                "labels": list(s.labels),
                "path_globs": list(s.path_globs),
                "stack_fast_keep": s.stack_fast_keep,
            }
            for s in specs
        ],
    }


@router.get("/runners/fleet")
def get_runner_fleet_status(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Inspect CI runner capacity, labels, heartbeats, and slot utilization."""
    if org_id:
        _fetch_org_or_404(db, org_id)
    stmt = select(CiRunner).where(CiRunner.org_id == org_id) if org_id else select(CiRunner)
    runners = list(db.execute(stmt.order_by(CiRunner.name.asc())).scalars().all())
    summary = ci_eng.compute_runner_fleet_capacity(runners)
    summary["runners"] = [
        {
            "id": r.id,
            "name": r.name,
            "runner_kind": r.runner_kind,
            "status": r.status,
            "cpu_cores": r.cpu_cores,
            "memory_mb": r.memory_mb,
            "active_jobs": r.active_jobs,
            "labels": list(r.labels_json or []),
            "last_heartbeat_at": r.last_heartbeat_at.isoformat() if r.last_heartbeat_at else None,
        }
        for r in runners
    ]
    return summary


@router.get("/pipelines/recent")
def list_recent_pipelines(
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List recent PipelineRun rows with stage and failure counts."""
    stmt = select(PipelineRun)
    if repo_id:
        _fetch_repo_or_404(db, repo_id)
        stmt = stmt.where(PipelineRun.repo_id == repo_id)
    runs = list(db.execute(stmt.order_by(desc(PipelineRun.created_at)).limit(limit)).scalars().all())
    run_ids = [r.id for r in runs]
    stages = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id.in_(run_ids))).scalars().all()) if run_ids else []
    stage_count_map = Counter(s.pipeline_run_id for s in stages)
    skipped_map = Counter(s.pipeline_run_id for s in stages if s.is_skipped)
    return {
        "count": len(runs),
        "items": [
            {
                "id": r.id,
                "repo_id": r.repo_id,
                "run_code": r.run_code,
                "trigger_mode": r.trigger_mode,
                "branch_name": r.branch_name,
                "status": r.status,
                "duration_seconds": r.duration_seconds,
                "stage_count": stage_count_map.get(r.id, 0),
                "skipped_stages": skipped_map.get(r.id, 0),
            }
            for r in runs
        ],
    }


@router.get("/jobs/failures")
def list_failed_jobs(limit: int = Query(default=25, ge=1, le=100), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return latest failed CI jobs with log excerpts for rapid triage."""
    rows = list(db.execute(select(PipelineJob).where(PipelineJob.status == "failed").limit(limit)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": j.id,
                "stage_id": j.stage_id,
                "name": j.name,
                "command": j.command,
                "exit_code": j.exit_code,
                "duration_seconds": j.duration_seconds,
                "log_excerpt": j.log_excerpt[:500],
            }
            for j in rows
        ],
    }


@router.get("/registry/summary")
def registry_summary(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Summarize packages by ecosystem, download volume, storage footprint, and yanked ratio."""
    if org_id:
        _fetch_org_or_404(db, org_id)
    stmt = select(PackageRecord).where(PackageRecord.org_id == org_id) if org_id else select(PackageRecord)
    packages = list(db.execute(stmt).scalars().all())
    pkg_ids = [p.id for p in packages]
    versions = (
        list(db.execute(select(PackageVersion).where(PackageVersion.package_id.in_(pkg_ids))).scalars().all())
        if pkg_ids
        else []
    )
    summary = reg_eng.summarize_registry_health(packages, versions)
    summary["top_packages"] = [
        reg_eng.build_registry_coordinate(p)
        for p in sorted(packages, key=lambda x: x.download_count, reverse=True)[:10]
    ]
    return summary


@router.get("/registry/ecosystems")
def list_supported_ecosystems() -> dict[str, Any]:
    """List supported package registry ecosystems and naming specifications."""
    return {
        "ecosystems": [
            {"id": "pypi", "protocol": "PEP 503/691 Simple JSON", "install_prefix": "pip install"},
            {"id": "npm", "protocol": "npm packument v1", "install_prefix": "npm install"},
            {"id": "oci", "protocol": "OCI Distribution v1.1", "install_prefix": "docker pull"},
            {"id": "cargo", "protocol": "Cargo sparse index", "install_prefix": "cargo add"},
            {"id": "generic", "protocol": "Signed blob store", "install_prefix": "anvilgit pkg download"},
        ]
    }


@router.post("/dag/plan")
def plan_ci_dag_endpoint(payload: CiDagPlanRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Build selective, cycle-checked, critical-path CI DAG plan and optionally persist run."""
    repo = _fetch_repo_or_404(db, payload.repo_id) if payload.repo_id else None
    if payload.org_id:
        _fetch_org_or_404(db, payload.org_id)
    runner_stmt = select(CiRunner).where(CiRunner.org_id == payload.org_id) if payload.org_id else select(CiRunner)
    runners_db = list(db.execute(runner_stmt).scalars().all())
    runner_dicts = [
        {
            "id": r.id,
            "name": r.name,
            "status": r.status,
            "cpu_cores": r.cpu_cores,
            "memory_mb": r.memory_mb,
            "active_jobs": r.active_jobs,
            "labels": list(r.labels_json or []),
        }
        for r in runners_db
    ]
    custom_stages = [s.model_dump() for s in payload.stages] if payload.stages else None
    specs = ci_eng.normalize_stage_specs(custom_stages)
    plan = ci_eng.plan_pipeline_dag(
        stages=specs,
        changed_paths=payload.changed_paths,
        trigger_mode=payload.trigger_mode,
        commit_sha=payload.commit_sha,
        runners=runner_dicts,
        force_full_on_critical=payload.force_full_on_critical,
    )
    out = plan.to_dict()
    out["cost_estimate"] = ci_eng.estimate_ci_cost_usd(plan, specs=specs)
    out["redundant_dependencies"] = ci_eng.detect_redundant_dependencies(specs)
    out["pipeline_run_id"] = None

    if payload.persist_pipeline_run and plan.valid:
        target_repo = repo or db.execute(select(PipelineRun)).scalars().first()
        repo_id_for_run = repo.id if repo else (target_repo.repo_id if target_repo else None)
        if repo_id_for_run is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No repository found to persist pipeline run")
        run = PipelineRun(
            repo_id=repo_id_for_run,
            run_code=generate_pipeline_code(),
            trigger_mode=plan.trigger_mode,
            branch_name=payload.branch_name,
            commit_sha=payload.commit_sha,
            status="queued",
            duration_seconds=plan.estimated_parallel_seconds,
        )
        db.add(run)
        db.flush()
        ci_eng.persist_planned_pipeline(db, run, plan)
        out["pipeline_run_id"] = run.id
        out["run_code"] = run.run_code
    return out


@router.post("/dag/validate")
def validate_custom_dag_endpoint(payload: CiDagPlanRequest) -> dict[str, Any]:
    """Validate DAG stage topology for cycles, missing dependencies, and redundant edges."""
    specs = ci_eng.normalize_stage_specs([s.model_dump() for s in payload.stages] if payload.stages else None)
    topo = ci_eng.validate_dag_topology(specs)
    topo["redundant_dependencies"] = ci_eng.detect_redundant_dependencies(specs)
    topo["stage_count"] = len(specs)
    return topo


@router.post("/jobs/retry-policy")
def compute_retry_policy_endpoint(payload: CiRetryPolicyRequest) -> dict[str, Any]:
    """Calculate exponential retry backoff and flake quarantine guidance."""
    return ci_eng.compute_retry_backoff(
        payload.attempt,
        base_seconds=payload.base_seconds,
        cap_seconds=payload.cap_seconds,
        flake_rate=payload.flake_rate,
    )


@router.post("/registry/resolve-semver")
def resolve_semver_endpoint(payload: SemverResolveRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Resolve highest compatible PackageVersion matching a SemVer range constraint."""
    if payload.package_id:
        pkg = _fetch_package_or_404(db, payload.package_id)
    else:
        pkg = db.execute(select(PackageRecord).order_by(desc(PackageRecord.download_count))).scalars().first()
        if pkg is None:
            return {"matched": False, "reason": "no_packages_seeded", "selected": None}
    versions = list(db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all())
    best = reg_eng.select_best_version(
        versions,
        constraint=payload.constraint,
        allow_yanked=payload.allow_yanked,
        allow_prerelease=payload.allow_prerelease,
    )
    return {
        "package_id": pkg.id,
        "ecosystem": pkg.ecosystem,
        "name": pkg.name,
        "constraint": payload.constraint,
        "candidate_count": len(versions),
        "matched": best is not None,
        "selected": best,
    }


@router.post("/registry/check-coordinate")
def check_package_coordinate_endpoint(payload: PackageCoordinateCheckRequest) -> dict[str, Any]:
    """Validate and canonicalize a package name and SemVer version string."""
    norm_name, valid, reason = reg_eng.normalize_package_name(payload.ecosystem, payload.name)
    semver_ok = True
    semver_info: dict[str, Any] = {}
    try:
        parsed = reg_eng.parse_semver(payload.version)
        semver_info = {
            "normalized": str(parsed),
            "major": parsed.major,
            "minor": parsed.minor,
            "patch": parsed.patch,
            "stability": parsed.stability,
            "is_prerelease": parsed.is_prerelease,
        }
    except ValueError as exc:
        semver_ok = False
        semver_info = {"error": str(exc)}
    return {
        "ecosystem": payload.ecosystem,
        "input_name": payload.name,
        "normalized_name": norm_name,
        "name_valid": valid,
        "name_note": reason,
        "version_valid": semver_ok,
        "semver": semver_info,
    }


@router.post("/registry/check-coordinates/batch")
def batch_check_coordinates(payload: RegistryCoordinateBatchRequest) -> dict[str, Any]:
    """Batch-validate package names and SemVer triples."""
    results = []
    valid_count = 0
    for item in payload.items[:50]:
        norm, ok, note = reg_eng.normalize_package_name(item.ecosystem, item.name)
        try:
            ver_norm = str(reg_eng.parse_semver(item.version))
            ver_ok = True
        except ValueError:
            ver_norm = ""
            ver_ok = False
        if ok and ver_ok:
            valid_count += 1
        results.append({"ecosystem": item.ecosystem, "name": item.name, "normalized": norm, "name_valid": ok, "note": note, "version": item.version, "version_norm": ver_norm, "version_valid": ver_ok})
    return {"total": len(results), "valid_count": valid_count, "items": results}


@router.post("/artifacts/verify-integrity")
def verify_artifact_integrity_endpoint(payload: ArtifactIntegrityRequest) -> dict[str, Any]:
    """Verify UTF-8 payload content digest and emit W3C SRI sha256 hash."""
    raw = payload.payload_text.encode("utf-8")
    expected = payload.expected_sha256
    if not expected:
        import hashlib

        expected = hashlib.sha256(raw).hexdigest()
    return reg_eng.verify_artifact_integrity(raw, expected)


@router.get("/pipelines/{run_id}/telemetry")
def get_pipeline_telemetry(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return live DAG layer structure, skipped stages, and job counts for a PipelineRun."""
    run = db.get(PipelineRun, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"PipelineRun '{run_id}' not found")
    return ci_eng.build_pipeline_telemetry(db, run)


@router.get("/packages/{package_id}/index")
def get_package_ecosystem_index(package_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Render PEP 691 JSON (PyPI), npm packument, or OCI manifest descriptor for a package."""
    pkg = _fetch_package_or_404(db, package_id)
    versions = list(db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all())
    coord = reg_eng.build_registry_coordinate(pkg)
    if pkg.ecosystem == "pypi":
        index_doc = reg_eng.build_pypi_simple_index(pkg, versions)
    elif pkg.ecosystem == "npm":
        index_doc = reg_eng.build_npm_packument(pkg, versions)
    elif pkg.ecosystem == "oci" and versions:
        index_doc = reg_eng.build_oci_manifest_stub(pkg, versions[0])
    else:
        index_doc = {
            "ecosystem": pkg.ecosystem,
            "name": pkg.name,
            "versions": [{"version": v.version, "digest_sha256": v.digest_sha256, "size_bytes": v.size_bytes, "is_yanked": v.is_yanked} for v in versions],
        }
    return {"coordinate": coord, "index": index_doc}


@router.get("/artifacts/expiring")
def list_expiring_artifacts(limit: int = Query(default=25, ge=1, le=100), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List build artifacts ordered by earliest expiration timestamp."""
    rows = list(
        db.execute(
            select(ArtifactRecord).where(ArtifactRecord.expires_at.is_not(None)).order_by(ArtifactRecord.expires_at.asc()).limit(limit)
        ).scalars().all()
    )
    return {
        "count": len(rows),
        "items": [
            {
                "id": a.id,
                "pipeline_run_id": a.pipeline_run_id,
                "name": a.name,
                "artifact_type": a.artifact_type,
                "digest_sha256": a.digest_sha256,
                "size_bytes": a.size_bytes,
                "expires_at": a.expires_at.isoformat() if a.expires_at else None,
            }
            for a in rows
        ],
    }


@router.get("/dag/cost-compare")
def compare_ci_trigger_costs(
    changed_path: list[str] = Query(default=[]),
) -> dict[str, Any]:
    """Compare projected latency and USD compute cost across stack-fast, merge-queue, and hotfix modes."""
    specs = ci_eng.normalize_stage_specs(None)
    modes = ("stack-fast", "selective_stack", "hotfix", "merge-queue", "full")
    matrix = []
    for mode in modes:
        plan = ci_eng.plan_pipeline_dag(
            stages=specs,
            changed_paths=changed_path or ["src/frontend/src/App.tsx"],
            trigger_mode=mode,
        )
        cost = ci_eng.estimate_ci_cost_usd(plan, specs=specs)
        matrix.append(
            {
                "requested_mode": mode,
                "effective_mode": plan.trigger_mode,
                "escalated_to_full": plan.escalated_to_full,
                "active_stages": plan.active_stage_count,
                "skipped_stages": plan.skipped_stage_count,
                "parallel_seconds": plan.estimated_parallel_seconds,
                "serial_seconds": plan.estimated_serial_seconds,
                "speedup_factor": plan.speedup_factor,
                "cost_usd": cost["selective_pipeline_usd"],
                "savings_pct": cost["savings_pct"],
            }
        )
    return {"changed_paths": changed_path or ["src/frontend/src/App.tsx"], "comparisons": matrix}


@router.get("/runners/recommend")
def recommend_runner_for_stage(
    cpu_cores: int = Query(default=2, ge=1, le=64),
    memory_mb: int = Query(default=2048, ge=256, le=262144),
    label: list[str] = Query(default=[]),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Select optimal online CI runner satisfying resource and label constraints."""
    runners = list(db.execute(select(CiRunner)).scalars().all())
    wanted_labels = {lbl.strip().lower() for lbl in label if lbl.strip()}
    candidates = []
    for r in runners:
        if r.status not in ("online", "busy"):
            continue
        r_labels = {str(x).lower() for x in (r.labels_json or [])}
        if r.cpu_cores < cpu_cores or r.memory_mb < memory_mb:
            continue
        if wanted_labels and not wanted_labels.issubset(r_labels):
            continue
        candidates.append(
            {
                "runner_id": r.id,
                "name": r.name,
                "status": r.status,
                "cpu_cores": r.cpu_cores,
                "memory_mb": r.memory_mb,
                "active_jobs": r.active_jobs,
                "labels": sorted(r_labels),
                "headroom_score": (r.cpu_cores - cpu_cores) * 10 + (r.memory_mb - memory_mb) // 512 - r.active_jobs * 15,
            }
        )
    candidates.sort(key=lambda item: item["headroom_score"], reverse=True)
    return {
        "requirements": {"cpu_cores": cpu_cores, "memory_mb": memory_mb, "labels": sorted(wanted_labels)},
        "matched_count": len(candidates),
        "recommended": candidates[0] if candidates else None,
        "candidates": candidates[:10],
    }


@router.get("/registry/ecosystems/{ecosystem}/packages")
def list_packages_by_ecosystem(
    ecosystem: str,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List packages belonging to one supported ecosystem (pypi/npm/oci/cargo/generic)."""
    eco = ecosystem.strip().lower()
    if eco not in reg_eng.SUPPORTED_ECOSYSTEMS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unsupported ecosystem '{ecosystem}'")
    rows = list(
        db.execute(
            select(PackageRecord).where(PackageRecord.ecosystem == eco).order_by(desc(PackageRecord.download_count)).limit(limit)
        ).scalars().all()
    )
    return {
        "ecosystem": eco,
        "count": len(rows),
        "packages": [reg_eng.build_registry_coordinate(pkg) for pkg in rows],
    }


@router.get("/packages/{package_id}/yanked-audit")
def audit_yanked_package_versions(package_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Inspect version stability, pre-release share, and yanked releases for a package."""
    pkg = _fetch_package_or_404(db, package_id)
    versions = list(db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all())
    yanked = []
    prereleases = []
    malformed = []
    for ver in versions:
        try:
            sv = reg_eng.parse_semver(ver.version)
            if sv.is_prerelease:
                prereleases.append(ver.version)
        except ValueError:
            malformed.append(ver.version)
        if ver.is_yanked:
            yanked.append(ver.version)
    return {
        "package_id": pkg.id,
        "ecosystem": pkg.ecosystem,
        "name": pkg.name,
        "total_versions": len(versions),
        "yanked_versions": sorted(yanked),
        "prerelease_versions": sorted(prereleases),
        "non_semver_versions": sorted(malformed),
        "healthy": not malformed,
    }
