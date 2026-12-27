"""API v2 Exports Hub: OWASP formula-neutralized CSV, NDJSON, JSON, and SARIF 2.1.0 streaming exports."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse, Response
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines import audit_chain_engine as audit_eng
from anvilgit_base.api.utils.engines import tamper_detector_engine as tamper_eng
from anvilgit_base.api.utils.exports import (
    neutralize_csv_cell,
    rows_to_csv_bytes,
    rows_to_jsonl_bytes,
    sanitize_export_filename,
)
from anvilgit_base.api.v2.schemas import BatchExportManifestRequest, ExportJobRequest
from anvilgit_base.api.v2.trails_hub import _fetch_repo_or_404
from anvilgit_base.db.models import (
    AgentTrail,
    AuditLog,
    CommitRecord,
    MemoryEdge,
    MergeQueueItem,
    Organization,
    PackageRecord,
    PipelineRun,
    RepoMirror,
    Repository,
    SecretScanFinding,
    TamperFinding,
    WebhookEndpoint,
)
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/exports", tags=["v2-exports"])

DATASET_COLUMNS: dict[str, tuple[str, ...]] = {
    "trails": ("id", "repo_id", "trail_code", "title", "source_branch", "target_branch", "status", "gate_decision", "eval_score", "slop_score", "tamper_count", "radius_tier", "change_id"),
    "tamper_findings": ("id", "trail_id", "rule_id", "severity", "file_path", "lineno", "line_kind", "snippet", "rationale", "status"),
    "audit_logs": ("sequence", "id", "org_id", "actor_label", "action", "resource_type", "resource_id", "ip_address", "prev_hash", "entry_hash", "created_at"),
    "repositories": ("id", "org_id", "slug", "name", "description", "visibility", "default_branch", "object_format", "language", "size_kb", "is_archived"),
    "commits": ("id", "repo_id", "sha", "change_id", "author_name", "author_email", "subject", "additions", "deletions", "files_changed", "is_signed"),
    "merge_queue": ("id", "repo_id", "trail_id", "stack_id", "batch_id", "target_branch", "priority", "position", "status", "is_culprit"),
    "pipelines": ("id", "repo_id", "run_code", "trigger_mode", "branch_name", "commit_sha", "status", "duration_seconds"),
    "packages": ("id", "org_id", "ecosystem", "name", "description", "latest_version", "download_count", "is_public"),
    "secret_findings": ("id", "repo_id", "commit_sha", "rule_id", "severity", "file_path", "lineno", "preview", "entropy_bits", "status"),
    "webhooks": ("id", "org_id", "repo_id", "name", "target_url", "events_json", "is_active", "failure_count"),
    "mirrors": ("id", "repo_id", "provider", "direction", "remote_url", "branch_filter", "status", "sync_interval_minutes", "last_synced_sha"),
    "memory_edges": ("id", "repo_id", "session_id", "source_type", "source_id", "relation", "target_type", "target_id", "weight"),
}


def _check_filters(db: Session, org_id: str | None, repo_id: str | None) -> None:
    if org_id and db.get(Organization, org_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization '{org_id}' not found")
    if repo_id:
        _fetch_repo_or_404(db, repo_id)


def _load_trails(db: Session, _org: str | None, repo: str | None, lim: int) -> list[dict[str, Any]]:
    stmt = select(AgentTrail).where(AgentTrail.repo_id == repo) if repo else select(AgentTrail)
    rows = db.execute(stmt.order_by(desc(AgentTrail.updated_at)).limit(lim)).scalars().all()
    return [
        {
            "id": r.id,
            "repo_id": r.repo_id,
            "trail_code": r.trail_code,
            "title": r.title,
            "source_branch": r.source_branch,
            "target_branch": r.target_branch,
            "status": r.status,
            "gate_decision": r.gate_decision,
            "eval_score": r.eval_score,
            "slop_score": r.slop_score,
            "tamper_count": r.tamper_count,
            "radius_tier": r.radius_tier,
            "change_id": r.change_id or "",
        }
        for r in rows
    ]


def _load_tampers(db: Session, _org: str | None, repo: str | None, lim: int) -> list[dict[str, Any]]:
    stmt = select(TamperFinding)
    if repo:
        tids = [t.id for t in db.execute(select(AgentTrail).where(AgentTrail.repo_id == repo)).scalars().all()]
        if not tids:
            return []
        stmt = stmt.where(TamperFinding.trail_id.in_(tids))
    rows = db.execute(stmt.limit(lim)).scalars().all()
    return [
        {
            "id": r.id,
            "trail_id": r.trail_id,
            "rule_id": r.rule_id,
            "severity": r.severity,
            "file_path": r.file_path,
            "lineno": r.lineno,
            "line_kind": r.line_kind,
            "snippet": r.snippet,
            "rationale": r.rationale,
            "status": r.status,
        }
        for r in rows
    ]


def _load_audit_logs(db: Session, org: str | None, _repo: str | None, lim: int) -> list[dict[str, Any]]:
    stmt = select(AuditLog).where(AuditLog.org_id == org) if org else select(AuditLog)
    rows = db.execute(stmt.order_by(AuditLog.sequence.asc()).limit(lim)).scalars().all()
    return audit_eng.serialize_audit_rows_for_export(rows)


def _load_repositories(db: Session, org: str | None, repo: str | None, lim: int) -> list[dict[str, Any]]:
    stmt = select(Repository)
    if org:
        stmt = stmt.where(Repository.org_id == org)
    if repo:
        stmt = stmt.where(Repository.id == repo)
    rows = db.execute(stmt.limit(lim)).scalars().all()
    return [
        {
            "id": r.id,
            "org_id": r.org_id,
            "slug": r.slug,
            "name": r.name,
            "description": r.description,
            "visibility": r.visibility,
            "default_branch": r.default_branch,
            "object_format": r.object_format,
            "language": r.language,
            "size_kb": r.size_kb,
            "is_archived": r.is_archived,
        }
        for r in rows
    ]


def _load_commits(db: Session, _org: str | None, repo: str | None, lim: int) -> list[dict[str, Any]]:
    stmt = select(CommitRecord).where(CommitRecord.repo_id == repo) if repo else select(CommitRecord)
    rows = db.execute(stmt.order_by(desc(CommitRecord.authored_at)).limit(lim)).scalars().all()
    return [
        {
            "id": r.id,
            "repo_id": r.repo_id,
            "sha": r.sha,
            "change_id": r.change_id or "",
            "author_name": r.author_name,
            "author_email": r.author_email,
            "subject": r.subject,
            "additions": r.additions,
            "deletions": r.deletions,
            "files_changed": r.files_changed,
            "is_signed": r.is_signed,
        }
        for r in rows
    ]


def _load_merge_queue(db: Session, _org: str | None, repo: str | None, lim: int) -> list[dict[str, Any]]:
    stmt = select(MergeQueueItem).where(MergeQueueItem.repo_id == repo) if repo else select(MergeQueueItem)
    rows = db.execute(stmt.order_by(MergeQueueItem.position.asc()).limit(lim)).scalars().all()
    return [
        {
            "id": r.id,
            "repo_id": r.repo_id,
            "trail_id": r.trail_id or "",
            "stack_id": r.stack_id or "",
            "batch_id": r.batch_id or "",
            "target_branch": r.target_branch,
            "priority": r.priority,
            "position": r.position,
            "status": r.status,
            "is_culprit": r.is_culprit,
        }
        for r in rows
    ]


def _load_pipelines(db: Session, _org: str | None, repo: str | None, lim: int) -> list[dict[str, Any]]:
    stmt = select(PipelineRun).where(PipelineRun.repo_id == repo) if repo else select(PipelineRun)
    rows = db.execute(stmt.order_by(desc(PipelineRun.created_at)).limit(lim)).scalars().all()
    return [
        {
            "id": r.id,
            "repo_id": r.repo_id,
            "run_code": r.run_code,
            "trigger_mode": r.trigger_mode,
            "branch_name": r.branch_name,
            "commit_sha": r.commit_sha,
            "status": r.status,
            "duration_seconds": r.duration_seconds,
        }
        for r in rows
    ]


def _load_packages(db: Session, org: str | None, _repo: str | None, lim: int) -> list[dict[str, Any]]:
    stmt = select(PackageRecord).where(PackageRecord.org_id == org) if org else select(PackageRecord)
    rows = db.execute(stmt.order_by(desc(PackageRecord.download_count)).limit(lim)).scalars().all()
    return [
        {
            "id": r.id,
            "org_id": r.org_id,
            "ecosystem": r.ecosystem,
            "name": r.name,
            "description": r.description,
            "latest_version": r.latest_version,
            "download_count": r.download_count,
            "is_public": r.is_public,
        }
        for r in rows
    ]


def _load_secrets(db: Session, _org: str | None, repo: str | None, lim: int) -> list[dict[str, Any]]:
    stmt = select(SecretScanFinding).where(SecretScanFinding.repo_id == repo) if repo else select(SecretScanFinding)
    rows = db.execute(stmt.limit(lim)).scalars().all()
    return [
        {
            "id": r.id,
            "repo_id": r.repo_id,
            "commit_sha": r.commit_sha,
            "rule_id": r.rule_id,
            "severity": r.severity,
            "file_path": r.file_path,
            "lineno": r.lineno,
            "preview": r.preview,
            "entropy_bits": r.entropy_bits,
            "status": r.status,
        }
        for r in rows
    ]


def _load_webhooks(db: Session, org: str | None, repo: str | None, lim: int) -> list[dict[str, Any]]:
    stmt = select(WebhookEndpoint)
    if org:
        stmt = stmt.where(WebhookEndpoint.org_id == org)
    if repo:
        stmt = stmt.where(WebhookEndpoint.repo_id == repo)
    rows = db.execute(stmt.limit(lim)).scalars().all()
    return [
        {
            "id": r.id,
            "org_id": r.org_id,
            "repo_id": r.repo_id or "",
            "name": r.name,
            "target_url": r.target_url,
            "events_json": list(r.events_json or []),
            "is_active": r.is_active,
            "failure_count": r.failure_count,
        }
        for r in rows
    ]


def _load_mirrors(db: Session, _org: str | None, repo: str | None, lim: int) -> list[dict[str, Any]]:
    stmt = select(RepoMirror).where(RepoMirror.repo_id == repo) if repo else select(RepoMirror)
    rows = db.execute(stmt.limit(lim)).scalars().all()
    return [
        {
            "id": r.id,
            "repo_id": r.repo_id,
            "provider": r.provider,
            "direction": r.direction,
            "remote_url": r.remote_url,
            "branch_filter": r.branch_filter,
            "status": r.status,
            "sync_interval_minutes": r.sync_interval_minutes,
            "last_synced_sha": r.last_synced_sha,
        }
        for r in rows
    ]


def _load_memory_edges(db: Session, _org: str | None, repo: str | None, lim: int) -> list[dict[str, Any]]:
    stmt = select(MemoryEdge).where(MemoryEdge.repo_id == repo) if repo else select(MemoryEdge)
    rows = db.execute(stmt.limit(lim)).scalars().all()
    return [
        {
            "id": r.id,
            "repo_id": r.repo_id,
            "session_id": r.session_id or "",
            "source_type": r.source_type,
            "source_id": r.source_id,
            "relation": r.relation,
            "target_type": r.target_type,
            "target_id": r.target_id,
            "weight": r.weight,
        }
        for r in rows
    ]


DATASET_LOADERS: dict[str, Callable[[Session, str | None, str | None, int], list[dict[str, Any]]]] = {
    "trails": _load_trails,
    "tamper_findings": _load_tampers,
    "audit_logs": _load_audit_logs,
    "repositories": _load_repositories,
    "commits": _load_commits,
    "merge_queue": _load_merge_queue,
    "pipelines": _load_pipelines,
    "packages": _load_packages,
    "secret_findings": _load_secrets,
    "webhooks": _load_webhooks,
    "mirrors": _load_mirrors,
    "memory_edges": _load_memory_edges,
}


def _render_export_response(
    dataset: str,
    rows: list[dict[str, Any]],
    *,
    fmt: str,
    custom_filename: str | None = None,
) -> Response:
    norm_fmt = (fmt or "csv").strip().lower()
    columns = DATASET_COLUMNS[dataset]
    extra_headers: dict[str, str] = {
        "X-AnvilGit-Export-Dataset": dataset,
        "X-AnvilGit-Row-Count": str(len(rows)),
        "X-Content-Type-Options": "nosniff",
    }
    if dataset == "audit_logs":
        merkle = audit_eng.compute_merkle_root([str(r.get("entry_hash", "")) for r in rows])
        extra_headers["X-AnvilGit-Merkle-Root"] = merkle

    if norm_fmt in ("jsonl", "ndjson"):
        body = rows_to_jsonl_bytes(rows)
        fname = sanitize_export_filename(custom_filename or f"anvilgit_{dataset}.jsonl", default_ext=".jsonl")
        extra_headers["Content-Disposition"] = f'attachment; filename="{fname}"'
        extra_headers["X-AnvilGit-SHA256"] = hashlib.sha256(body).hexdigest()
        return Response(content=body, media_type="application/x-ndjson", headers=extra_headers)

    if norm_fmt == "json":
        payload = json.dumps({"dataset": dataset, "count": len(rows), "items": rows}, ensure_ascii=False, default=str).encode("utf-8")
        fname = sanitize_export_filename(custom_filename or f"anvilgit_{dataset}.json", default_ext=".json")
        extra_headers["Content-Disposition"] = f'attachment; filename="{fname}"'
        extra_headers["X-AnvilGit-SHA256"] = hashlib.sha256(payload).hexdigest()
        return Response(content=payload, media_type="application/json", headers=extra_headers)

    if norm_fmt == "sarif":
        sarif_doc = {
            "version": "2.1.0",
            "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
            "runs": [
                {
                    "tool": {"driver": {"name": "AnvilGit Export", "version": "1.0.0", "rules": []}},
                    "results": [
                        {
                            "ruleId": str(r.get("rule_id") or dataset),
                            "level": "error" if str(r.get("severity", "")).lower() in ("critical", "high") else "note",
                            "message": {"text": str(r.get("title") or r.get("rationale") or r.get("action") or r.get("id"))},
                        }
                        for r in rows
                    ],
                }
            ],
        }
        return JSONResponse(content=sarif_doc, headers=extra_headers)

    csv_bytes = rows_to_csv_bytes(rows, fieldnames=columns)
    fname = sanitize_export_filename(custom_filename or f"anvilgit_{dataset}.csv", default_ext=".csv")
    extra_headers["Content-Disposition"] = f'attachment; filename="{fname}"'
    extra_headers["X-AnvilGit-OWASP-Neutralized"] = "true"
    extra_headers["X-AnvilGit-SHA256"] = hashlib.sha256(csv_bytes).hexdigest()
    return Response(content=csv_bytes, media_type="text/csv; charset=utf-8", headers=extra_headers)


@router.get("/datasets")
def list_export_datasets() -> dict[str, Any]:
    """List exportable datasets, column schemas, and OWASP formula protection guarantees."""
    return {
        "owasp_csv_neutralization": True,
        "formats": ["csv", "jsonl", "ndjson", "json", "sarif"],
        "datasets": [
            {"name": name, "columns": list(cols), "column_count": len(cols)}
            for name, cols in sorted(DATASET_COLUMNS.items())
        ],
    }


@router.get("/csv/{dataset}")
def export_dataset_csv(
    dataset: str,
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    columns: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    """Download OWASP formula-neutralized CSV export with optional column subsetting."""
    key = dataset.strip().lower()
    if key not in DATASET_LOADERS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Export dataset '{dataset}' not found")
    _check_filters(db, org_id, repo_id)
    rows = DATASET_LOADERS[key](db, org_id, repo_id, limit)
    if columns:
        allowed = set(DATASET_COLUMNS[key])
        picked = [c.strip() for c in columns.split(",") if c.strip() in allowed]
        if picked:
            csv_bytes = rows_to_csv_bytes(rows, fieldnames=picked)
            fname = sanitize_export_filename(f"anvilgit_{key}_subset.csv", default_ext=".csv")
            return Response(
                content=csv_bytes,
                media_type="text/csv; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="{fname}"',
                    "X-AnvilGit-OWASP-Neutralized": "true",
                    "X-AnvilGit-Row-Count": str(len(rows)),
                    "X-AnvilGit-Columns": ",".join(picked),
                    "X-Content-Type-Options": "nosniff",
                },
            )
    return _render_export_response(key, rows, fmt="csv")


@router.get("/jsonl/{dataset}")
def export_dataset_jsonl(
    dataset: str,
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    include_dataset_tag: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    """Download NDJSON/JSONL export optionally stamping each line with _dataset."""
    key = dataset.strip().lower()
    if key not in DATASET_LOADERS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Export dataset '{dataset}' not found")
    _check_filters(db, org_id, repo_id)
    rows = DATASET_LOADERS[key](db, org_id, repo_id, limit)
    if include_dataset_tag:
        rows = [{"_dataset": key, **item} for item in rows]
    resp = _render_export_response(key, rows, fmt="jsonl")
    resp.headers["X-AnvilGit-Tagged"] = "true" if include_dataset_tag else "false"
    return resp


@router.get("/audit-chain/csv")
def export_audit_chain_csv(
    org_id: str | None = Query(default=None),
    limit: int = Query(default=500, ge=1, le=2000),
    db: Session = Depends(get_db),
) -> Response:
    """Export immutable audit chain as OWASP-safe CSV with X-AnvilGit-Merkle-Root header."""
    _check_filters(db, org_id, None)
    stmt = select(AuditLog).where(AuditLog.org_id == org_id) if org_id else select(AuditLog)
    rows = list(db.execute(stmt.order_by(AuditLog.sequence.asc()).limit(limit)).scalars().all())
    csv_bytes, media, merkle = audit_eng.export_audit_bundle(rows, fmt="csv")
    return Response(
        content=csv_bytes,
        media_type=media,
        headers={
            "Content-Disposition": 'attachment; filename="anvilgit_audit_chain.csv"',
            "X-AnvilGit-Merkle-Root": merkle,
            "X-AnvilGit-OWASP-Neutralized": "true",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/tamper-findings/sarif")
def export_all_tampers_sarif(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Emit combined SARIF 2.1.0 report across stored AgentTrail diffs."""
    stmt = select(AgentTrail)
    if repo_id:
        _fetch_repo_or_404(db, repo_id)
        stmt = stmt.where(AgentTrail.repo_id == repo_id)
    trails = list(db.execute(stmt.limit(50)).scalars().all())
    merged_diff = "\n".join(t.diff_text or "" for t in trails)
    report = tamper_eng.scan_diff_for_tampers(merged_diff)
    return tamper_eng.export_findings_sarif(report, tool_name="AnvilGit Fleet Tamper Audit")


@router.post("/jobs")
def run_export_job(payload: ExportJobRequest, db: Session = Depends(get_db)) -> Response:
    """Execute structured export request returning downloadable CSV/JSONL/JSON/SARIF."""
    _check_filters(db, payload.org_id, payload.repo_id)
    rows = DATASET_LOADERS[payload.dataset](db, payload.org_id, payload.repo_id, payload.limit)
    return _render_export_response(payload.dataset, rows, fmt=payload.format, custom_filename=payload.filename)


@router.post("/manifest")
def build_batch_export_manifest(payload: BatchExportManifestRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Generate row-count, column schema, and checksum manifest across multiple datasets."""
    _check_filters(db, payload.org_id, payload.repo_id)
    entries = []
    total_rows = 0
    for ds in payload.datasets:
        key = ds.strip().lower()
        if key not in DATASET_LOADERS:
            continue
        rows = DATASET_LOADERS[key](db, payload.org_id, payload.repo_id, 500)
        digest = hashlib.sha256(rows_to_jsonl_bytes(rows)).hexdigest()
        total_rows += len(rows)
        entries.append(
            {
                "dataset": key,
                "row_count": len(rows),
                "format": payload.format,
                "columns": list(DATASET_COLUMNS[key]),
                "content_sha256": digest,
                "download_path": f"/api/v2/exports/{'jsonl' if payload.format in ('jsonl', 'ndjson') else 'csv'}/{key}",
            }
        )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_count": len(entries),
        "total_rows": total_rows,
        "owasp_neutralized": True,
        "datasets": entries,
    }


@router.get("/formula-check")
def check_csv_formula_neutralization(sample: str = Query(default="=CMD|' /C calc'!A0")) -> dict[str, Any]:
    """Demonstrate OWASP CSV formula injection neutralization on a sample cell."""
    neutralized = neutralize_csv_cell(sample)
    return {
        "raw": sample,
        "neutralized": neutralized,
        "was_neutralized": neutralized != sample,
        "filename_example": sanitize_export_filename(sample),
    }


@router.get("/preview/{dataset}")
def preview_dataset_rows(
    dataset: str,
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Preview sanitized export rows as JSON without triggering file download."""
    key = dataset.strip().lower()
    if key not in DATASET_LOADERS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Export dataset '{dataset}' not found")
    _check_filters(db, org_id, repo_id)
    rows = DATASET_LOADERS[key](db, org_id, repo_id, limit)
    sanitized = [{col: neutralize_csv_cell(r.get(col)) for col in DATASET_COLUMNS[key]} for r in rows]
    return {"dataset": key, "count": len(sanitized), "columns": list(DATASET_COLUMNS[key]), "rows": sanitized}
