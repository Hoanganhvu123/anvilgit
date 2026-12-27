"""API v1 router for SecretScanFinding detection, entropy triage, fingerprinting, and CSV export."""

from __future__ import annotations

import hashlib
import secrets
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers.git_mappers import ensure_repo_or_404
from anvilgit_base.api.v1.mappers.security_mappers import (
    SECRET_SCAN_RULES,
    map_secret_finding,
    project_secret_findings_csv,
    record_chain_audit_entry,
    scan_content_for_secrets,
)
from anvilgit_base.api.v1.schemas.security_ops import (
    FindingSeverity,
    FindingStatus,
    SecretScanBatchTriageRequest,
    SecretScanFindingCreate,
    SecretScanFindingUpdate,
    SecretScanTriggerRequest,
    estimate_shannon_entropy,
    mask_secret_preview,
)
from anvilgit_base.api.v1.schemas.trails import FINDING_ALLOWED_TRANSITIONS, summarize_severity_counts
from anvilgit_base.db.models import SecretScanFinding
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/secret-scans", tags=["secret-scans"])


def _get_finding_or_404(db: Session, finding_id: str) -> SecretScanFinding:
    row = db.execute(select(SecretScanFinding).where(SecretScanFinding.id == finding_id)).scalars().first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"SecretScanFinding '{finding_id}' not found",
        )
    return row


def _apply_finding_transition(finding: SecretScanFinding, target_status: FindingStatus) -> None:
    if finding.status == target_status.value:
        return
    allowed = FINDING_ALLOWED_TRANSITIONS.get(finding.status, frozenset())
    if target_status.value not in allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot transition finding from '{finding.status}' to '{target_status.value}'",
        )
    finding.status = target_status.value


@router.get("")
def list_secret_findings(
    repo_id: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    rule_id: str | None = Query(default=None),
    commit_sha: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List secret scan findings filterable by repository, severity, rule, status, or commit SHA."""
    stmt = select(SecretScanFinding).order_by(desc(SecretScanFinding.created_at))
    if repo_id:
        stmt = stmt.where(SecretScanFinding.repo_id == repo_id)
    if severity:
        stmt = stmt.where(SecretScanFinding.severity == severity.strip().lower())
    if status_filter:
        stmt = stmt.where(SecretScanFinding.status == status_filter.strip().lower())
    if rule_id:
        stmt = stmt.where(SecretScanFinding.rule_id == rule_id.strip())
    if commit_sha:
        stmt = stmt.where(SecretScanFinding.commit_sha == commit_sha.strip())
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "items": [map_secret_finding(f) for f in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_secret_finding(
    payload: SecretScanFindingCreate = Body(default_factory=SecretScanFindingCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Record a secret scan finding with safe masked preview and deterministic fingerprint."""
    repo = ensure_repo_or_404(db, payload.repo_id)
    sha = payload.commit_sha or secrets.token_hex(20)
    rule = payload.rule_id or "generic_api_key"
    file_path = payload.file_path or "config/app.env"
    preview = mask_secret_preview(payload.preview) if payload.preview else "sk_***"
    fp = payload.fingerprint or hashlib.sha256(f"{repo.id}:{sha}:{rule}:{file_path}:{payload.lineno}".encode("utf-8")).hexdigest()
    finding = SecretScanFinding(
        repo_id=repo.id,
        commit_sha=sha,
        rule_id=rule,
        severity=payload.severity.value,
        file_path=file_path,
        lineno=payload.lineno,
        preview=preview[:64],
        entropy_bits=payload.entropy_bits,
        fingerprint=fp,
        status=payload.status.value,
    )
    db.add(finding)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=repo.org_id,
        action="secret_scan.finding_created",
        resource_type="secret_scan_finding",
        resource_id=finding.id,
        payload={"rule_id": rule, "severity": finding.severity, "file_path": file_path},
    )
    db.commit()
    db.refresh(finding)
    return map_secret_finding(finding)


@router.get("/stats")
def get_secret_scan_stats(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aggregate open/resolved findings, weighted severity risk index, and average entropy."""
    stmt = select(SecretScanFinding)
    if repo_id:
        stmt = stmt.where(SecretScanFinding.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    by_status: dict[str, int] = {}
    for row in rows:
        by_status[row.status] = by_status.get(row.status, 0) + 1
    avg_entropy = round(sum(r.entropy_bits for r in rows) / len(rows), 3) if rows else 0.0
    return {
        "total_findings": len(rows),
        "avg_entropy_bits": avg_entropy,
        "by_status": by_status,
        "severity_summary": summarize_severity_counts([r.severity for r in rows]),
    }


@router.get("/export", response_model=None)
def export_secret_findings(
    fmt: str = Query(default="json", alias="format"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export secret findings as JSON or OWASP-safe CSV (previews omitted from CSV)."""
    rows = list(db.execute(select(SecretScanFinding).order_by(desc(SecretScanFinding.created_at))).scalars().all())
    if fmt.lower() == "csv":
        payload = rows_to_csv_bytes(project_secret_findings_csv(rows))
        name = sanitize_export_filename("secret_findings.csv")
        return Response(
            content=payload,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )
    return {"format": "json", "count": len(rows), "items": [map_secret_finding(r) for r in rows]}


@router.get("/export.csv")
def export_secret_findings_csv(db: Session = Depends(get_db)) -> Response:
    """Download secret scan ledger as formula-neutralized CSV."""
    rows = list(db.execute(select(SecretScanFinding).order_by(SecretScanFinding.severity.asc())).scalars().all())
    content = rows_to_csv_bytes(project_secret_findings_csv(rows))
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="secret_scan_export.csv"'},
    )


@router.get("/rules")
def list_secret_detection_rules() -> dict[str, Any]:
    """Return built-in secret detection rule catalog and entropy thresholds."""
    catalog = [
        {
            "rule_id": r["rule_id"],
            "severity": r["severity"],
            "description": r["description"],
            "min_entropy": r["min_entropy"],
        }
        for r in SECRET_SCAN_RULES
    ]
    return {"rule_count": len(catalog), "rules": catalog}


@router.get("/open")
def list_open_findings(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return unresolved open secret scan findings sorted newest first."""
    rows = list(
        db.execute(
            select(SecretScanFinding)
            .where(SecretScanFinding.status == FindingStatus.OPEN.value)
            .order_by(desc(SecretScanFinding.created_at))
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return {"open_count": len(rows), "items": [map_secret_finding(r) for r in rows]}


@router.get("/critical")
def list_critical_findings(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return all critical severity secret leaks requiring immediate rotation."""
    rows = list(
        db.execute(
            select(SecretScanFinding)
            .where(SecretScanFinding.severity == FindingSeverity.CRITICAL.value)
            .order_by(desc(SecretScanFinding.created_at))
        )
        .scalars()
        .all()
    )
    return {"critical_count": len(rows), "items": [map_secret_finding(r) for r in rows]}


@router.get("/high-entropy")
def list_high_entropy_findings(
    threshold: float = Query(default=4.0, ge=0.0, le=8.0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return findings with Shannon entropy above the specified bits-per-character cutoff."""
    rows = list(
        db.execute(
            select(SecretScanFinding)
            .where(SecretScanFinding.entropy_bits >= threshold)
            .order_by(desc(SecretScanFinding.entropy_bits))
        )
        .scalars()
        .all()
    )
    return {"threshold": threshold, "count": len(rows), "items": [map_secret_finding(r) for r in rows]}


@router.get("/by-rule")
def aggregate_findings_by_rule(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Group findings by rule_id with open vs triaged counts."""
    rows = list(db.execute(select(SecretScanFinding)).scalars().all())
    buckets: dict[str, dict[str, int]] = {}
    for row in rows:
        item = buckets.setdefault(row.rule_id, {"total": 0, "open": 0, "resolved": 0})
        item["total"] += 1
        if row.status == "open":
            item["open"] += 1
        elif row.status == "resolved":
            item["resolved"] += 1
    return {"by_rule": buckets, "distinct_rules": len(buckets)}


@router.get("/by-commit")
def aggregate_findings_by_commit(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Group secret finding density across commit SHAs."""
    rows = list(db.execute(select(SecretScanFinding)).scalars().all())
    commits: dict[str, int] = {}
    for row in rows:
        commits[row.commit_sha] = commits.get(row.commit_sha, 0) + 1
    ranked = sorted(commits.items(), key=lambda kv: (-kv[1], kv[0]))
    return {"commits": [{"commit_sha": sha, "findings": cnt} for sha, cnt in ranked]}


@router.get("/severity-matrix")
def get_severity_status_matrix(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return 2D cross-tabulation of severity levels versus triage statuses."""
    rows = list(db.execute(select(SecretScanFinding)).scalars().all())
    matrix: dict[str, dict[str, int]] = {
        sev.value: {st.value: 0 for st in FindingStatus} for sev in FindingSeverity
    }
    for row in rows:
        if row.severity in matrix and row.status in matrix[row.severity]:
            matrix[row.severity][row.status] += 1
    return {"total": len(rows), "matrix": matrix}


@router.get("/suppressed")
def list_false_positive_findings(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List findings suppressed as false positives for periodic review."""
    rows = list(
        db.execute(
            select(SecretScanFinding).where(SecretScanFinding.status == FindingStatus.FALSE_POSITIVE.value)
        )
        .scalars()
        .all()
    )
    return {"suppressed_count": len(rows), "items": [map_secret_finding(r) for r in rows]}


@router.post("/scan-text")
def scan_raw_text_for_secrets(
    payload: SecretScanTriggerRequest = Body(default_factory=SecretScanTriggerRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Scan supplied text content against built-in regex and Shannon entropy rules."""
    hits = scan_content_for_secrets(payload.content_sample, file_path=payload.file_path)
    persisted: list[dict[str, Any]] = []
    if hits and payload.repo_id is not None:
        repo = ensure_repo_or_404(db, payload.repo_id)
        sha = payload.commit_sha or secrets.token_hex(20)
        for hit in hits:
            entity = SecretScanFinding(
                repo_id=repo.id,
                commit_sha=sha,
                rule_id=hit["rule_id"],
                severity=hit["severity"],
                file_path=hit["file_path"],
                lineno=hit["lineno"],
                preview=hit["preview"],
                entropy_bits=hit["entropy_bits"],
                fingerprint=hit["fingerprint"],
                status=FindingStatus.OPEN.value,
            )
            db.add(entity)
            db.flush()
            persisted.append(map_secret_finding(entity))
        db.commit()
    return {
        "file_path": payload.file_path,
        "hits_count": len(hits),
        "hits": hits,
        "persisted_count": len(persisted),
        "persisted": persisted,
    }


@router.post("/entropy-check")
def measure_sample_entropy(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Compute Shannon entropy and secret likelihood for a supplied string literal."""
    sample = str(body.get("sample", ""))
    bits = estimate_shannon_entropy(sample)
    risk = "high" if bits >= 4.2 and len(sample) >= 16 else ("medium" if bits >= 3.2 else "low")
    return {
        "length": len(sample),
        "entropy_bits": bits,
        "preview": mask_secret_preview(sample),
        "risk_estimate": risk,
    }


@router.post("/bulk-triage")
def bulk_triage_findings(
    payload: SecretScanBatchTriageRequest = Body(default_factory=SecretScanBatchTriageRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Apply status triage across a batch of secret scan findings."""
    if not payload.finding_ids:
        return {"updated_count": 0, "updated_ids": [], "status": payload.status.value}
    rows = list(
        db.execute(select(SecretScanFinding).where(SecretScanFinding.id.in_(payload.finding_ids))).scalars().all()
    )
    updated: list[str] = []
    for row in rows:
        row.status = payload.status.value
        updated.append(row.id)
    db.commit()
    return {"updated_count": len(updated), "updated_ids": updated, "status": payload.status.value}


@router.post("/dedupe-report")
def compute_duplicate_fingerprint_report(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Detect repeated secret finding fingerprints across commits or branches."""
    rows = list(db.execute(select(SecretScanFinding)).scalars().all())
    grouped: dict[str, list[str]] = {}
    for row in rows:
        grouped.setdefault(row.fingerprint, []).append(row.id)
    duplicates = {fp: ids for fp, ids in grouped.items() if len(ids) > 1}
    return {
        "unique_fingerprints": len(grouped),
        "duplicate_groups_count": len(duplicates),
        "duplicates": duplicates,
    }


@router.get("/{finding_id}")
def get_secret_finding_detail(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a single SecretScanFinding including count of matching fingerprints."""
    finding = _get_finding_or_404(db, finding_id)
    matches = list(
        db.execute(select(SecretScanFinding).where(SecretScanFinding.fingerprint == finding.fingerprint)).scalars().all()
    )
    mapped = map_secret_finding(finding)
    mapped["same_fingerprint_count"] = len(matches)
    return mapped


@router.patch("/{finding_id}")
def update_secret_finding(
    finding_id: str,
    payload: SecretScanFindingUpdate = Body(default_factory=SecretScanFindingUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update severity, masked preview, or status of a secret scan finding."""
    finding = _get_finding_or_404(db, finding_id)
    fields = payload.model_fields_set
    if "severity" in fields and payload.severity is not None:
        finding.severity = payload.severity.value
    if "preview" in fields and payload.preview is not None:
        finding.preview = mask_secret_preview(payload.preview)[:64]
    if "status" in fields and payload.status is not None:
        _apply_finding_transition(finding, payload.status)
    db.commit()
    db.refresh(finding)
    return map_secret_finding(finding)


@router.delete("/{finding_id}")
def delete_secret_finding(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a secret scan finding permanently and record severity metadata in audit chain."""
    finding = _get_finding_or_404(db, finding_id)
    repo = ensure_repo_or_404(db, finding.repo_id)
    removed_rule = finding.rule_id
    removed_severity = finding.severity
    removed_fp = finding.fingerprint
    was_open = finding.status == FindingStatus.OPEN.value
    db.delete(finding)
    record_chain_audit_entry(
        db,
        org_id=repo.org_id,
        action="secret_scan.finding_deleted",
        resource_type="secret_scan_finding",
        resource_id=finding_id,
        payload={"rule_id": removed_rule, "severity": removed_severity, "fingerprint": removed_fp[:16], "was_open": was_open},
    )
    db.commit()
    return {"deleted": True, "id": finding_id, "rule_id": removed_rule, "severity": removed_severity, "was_open": was_open}


@router.get("/{finding_id}/remediation")
def get_finding_remediation_guide(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Provide rule-specific credential rotation and history-scrub remediation guidance."""
    finding = _get_finding_or_404(db, finding_id)
    playbooks: dict[str, list[str]] = {
        "aws_access_key": [
            "Deactivate the IAM access key in AWS Console immediately",
            "Inspect CloudTrail for unauthorized API calls since commit timestamp",
            "Rotate credentials into secret manager and rewrite git history via git-filter-repo",
        ],
        "github_pat": [
            "Revoke the personal access token under GitHub Developer Settings",
            "Audit repository deploy logs and webhook deliveries for anomalous pushes",
            "Replace with short-lived GitHub App installation tokens",
        ],
        "private_key_pem": [
            "Remove PEM block from repository and rotate the underlying keypair",
            "Update authorized_keys or TLS certificate trust stores",
            "Purge historical blobs across all mirrored remotes",
        ],
    }
    steps = playbooks.get(
        finding.rule_id,
        [
            "Revoke or rotate the exposed credential at the issuing provider",
            "Audit access logs covering the commit exposure window",
            "Enable pre-receive secret scanning rules before force-cleaning history",
        ],
    )
    return {
        "finding_id": finding.id,
        "rule_id": finding.rule_id,
        "severity": finding.severity,
        "file_path": finding.file_path,
        "steps": steps,
    }


@router.get("/{finding_id}/by-file-siblings")
def list_same_file_findings(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return other secret scan findings located inside the same repository file path."""
    finding = _get_finding_or_404(db, finding_id)
    siblings = list(
        db.execute(
            select(SecretScanFinding)
            .where(SecretScanFinding.repo_id == finding.repo_id, SecretScanFinding.file_path == finding.file_path)
            .order_by(SecretScanFinding.lineno.asc())
        )
        .scalars()
        .all()
    )
    return {
        "file_path": finding.file_path,
        "count": len(siblings),
        "items": [map_secret_finding(row) for row in siblings],
    }


@router.get("/{finding_id}/fingerprint-matches")
def list_fingerprint_matches(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Locate all findings sharing the exact cryptographic fingerprint of this item."""
    finding = _get_finding_or_404(db, finding_id)
    siblings = list(
        db.execute(
            select(SecretScanFinding)
            .where(SecretScanFinding.fingerprint == finding.fingerprint)
            .order_by(desc(SecretScanFinding.created_at))
        )
        .scalars()
        .all()
    )
    return {"fingerprint": finding.fingerprint, "count": len(siblings), "items": [map_secret_finding(s) for s in siblings]}


@router.post("/{finding_id}/acknowledge")
def acknowledge_secret_finding(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Transition an open finding to acknowledged during active remediation."""
    finding = _get_finding_or_404(db, finding_id)
    _apply_finding_transition(finding, FindingStatus.ACKNOWLEDGED)
    db.commit()
    db.refresh(finding)
    return map_secret_finding(finding)


@router.post("/{finding_id}/resolve")
def resolve_secret_finding(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Mark a secret finding resolved after credential rotation and history scrub."""
    finding = _get_finding_or_404(db, finding_id)
    _apply_finding_transition(finding, FindingStatus.RESOLVED)
    db.commit()
    db.refresh(finding)
    return map_secret_finding(finding)


@router.post("/{finding_id}/false-positive")
def mark_finding_false_positive(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Suppress a verified non-secret finding as false_positive."""
    finding = _get_finding_or_404(db, finding_id)
    _apply_finding_transition(finding, FindingStatus.FALSE_POSITIVE)
    db.commit()
    db.refresh(finding)
    return map_secret_finding(finding)


@router.post("/{finding_id}/reopen")
def reopen_secret_finding(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Reopen a previously resolved or suppressed finding for re-investigation."""
    finding = _get_finding_or_404(db, finding_id)
    _apply_finding_transition(finding, FindingStatus.OPEN)
    db.commit()
    db.refresh(finding)
    return map_secret_finding(finding)
