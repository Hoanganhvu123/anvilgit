"""API v1 router for GitLab-style Container (OCI) and Helm Chart registry artifacts."""

from __future__ import annotations

import hashlib
import secrets
from collections import Counter
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.git_mappers import ensure_org_or_404, ensure_repo_or_404
from anvilgit_base.api.v1.mappers.gitlab_mappers import (
    aggregate_registry_security_posture,
    ensure_artifact_or_404,
    generate_gitlab_entity_code,
    map_container_helm_artifact,
    project_gitlab_csv_rows,
    verify_optional_fk_row,
)
from anvilgit_base.api.v1.schemas.gitlab_parity import (
    ContainerHelmArtifactCreate,
    ContainerHelmArtifactUpdate,
    calculate_artifact_vuln_score,
    validate_oci_repo_and_tag,
)
from anvilgit_base.db.models import ContainerHelmArtifact, PipelineRun, User
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/container-helm", tags=["container-helm"])

REGISTRY_EXPORT_COLUMNS: tuple[str, ...] = (
    "id",
    "org_id",
    "repo_id",
    "artifact_code",
    "artifact_kind",
    "repository_path",
    "tag",
    "digest_sha256",
    "architecture",
    "os_name",
    "size_bytes",
    "layer_count",
    "vuln_critical",
    "vuln_high",
    "vuln_risk_score",
    "signature_status",
    "is_immutable",
    "pull_count",
)

DEFAULT_MEDIA_TYPES: dict[str, str] = {
    "oci_image": "application/vnd.oci.image.manifest.v1+json",
    "helm_chart": "application/vnd.cncf.helm.config.v1+json",
    "sbom_bundle": "application/spdx+json",
    "cosign_sig": "application/vnd.dev.cosign.simplesigning.v1+json",
}


def _normalize_digest(raw: str | None, repo_path: str, tag: str) -> str:
    if raw and raw.strip():
        clean = raw.strip().lower()
        return clean if clean.startswith("sha256:") else f"sha256:{clean}"
    hex_val = hashlib.sha256(f"{repo_path}:{tag}:{secrets.token_hex(4)}".encode("utf-8")).hexdigest()
    return f"sha256:{hex_val}"


def _build_oci_manifest(artifact: ContainerHelmArtifact) -> dict[str, Any]:
    if artifact.manifest_json:
        return dict(artifact.manifest_json)
    return {
        "schemaVersion": 2,
        "mediaType": artifact.media_type,
        "config": {
            "mediaType": "application/vnd.oci.image.config.v1+json",
            "digest": artifact.digest_sha256,
            "size": max(512, artifact.size_bytes // max(1, artifact.layer_count)),
        },
        "platform": {"architecture": artifact.architecture, "os": artifact.os_name},
        "annotations": {
            "org.opencontainers.image.ref.name": f"{artifact.repository_path}:{artifact.tag}",
            "io.anvilgit.artifact.code": artifact.artifact_code,
            "io.anvilgit.signature.status": artifact.signature_status,
        },
        "layers": [
            {
                "mediaType": "application/vnd.oci.image.layer.v1.tar+gzip",
                "digest": f"sha256:{hashlib.sha256(f'{artifact.digest_sha256}:{idx}'.encode('utf-8')).hexdigest()}",
                "size": max(1024, artifact.size_bytes // max(1, artifact.layer_count)),
            }
            for idx in range(max(1, min(artifact.layer_count, 8)))
        ],
    }


def _build_helm_chart_index(artifacts: list[ContainerHelmArtifact]) -> dict[str, Any]:
    entries: dict[str, list[dict[str, Any]]] = {}
    for art in artifacts:
        if art.artifact_kind != "helm_chart":
            continue
        chart_name = art.repository_path.rsplit("/", 1)[-1]
        meta = dict(art.chart_metadata_json or {})
        entries.setdefault(chart_name, []).append(
            {
                "name": meta.get("name", chart_name),
                "version": meta.get("version", art.tag),
                "appVersion": meta.get("appVersion", art.tag),
                "description": meta.get("description", f"Helm chart {chart_name}"),
                "digest": art.digest_sha256.removeprefix("sha256:"),
                "urls": [f"/api/v1/container-helm/{art.id}/pull"],
                "created": art.pushed_at.isoformat() if art.pushed_at else None,
            }
        )
    return {"apiVersion": "v1", "entries": entries}


@router.get("")
def list_registry_artifacts(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    artifact_kind: str | None = Query(default=None),
    signature_status: str | None = Query(default=None),
    is_immutable: bool | None = Query(default=None),
    repository_path: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List OCI container images, Helm charts, SBOM bundles, and Cosign signatures."""
    stmt = select(ContainerHelmArtifact).order_by(desc(ContainerHelmArtifact.pushed_at))
    if org_id:
        stmt = stmt.where(ContainerHelmArtifact.org_id == org_id)
    if repo_id:
        stmt = stmt.where(ContainerHelmArtifact.repo_id == repo_id)
    if artifact_kind:
        stmt = stmt.where(ContainerHelmArtifact.artifact_kind == artifact_kind)
    if signature_status:
        stmt = stmt.where(ContainerHelmArtifact.signature_status == signature_status)
    if is_immutable is not None:
        stmt = stmt.where(ContainerHelmArtifact.is_immutable.is_(is_immutable))
    if repository_path:
        stmt = stmt.where(ContainerHelmArtifact.repository_path == repository_path.strip().lower())
    if search:
        pat = f"%{search.strip()}%"
        stmt = stmt.where(
            ContainerHelmArtifact.repository_path.ilike(pat)
            | ContainerHelmArtifact.tag.ilike(pat)
            | ContainerHelmArtifact.artifact_code.ilike(pat)
        )
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "items": [map_container_helm_artifact(row) for row in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def publish_registry_artifact(
    payload: ContainerHelmArtifactCreate = Body(default_factory=ContainerHelmArtifactCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Publish a container image, Helm chart, SBOM bundle, or signature artifact."""
    org = ensure_org_or_404(db, payload.org_id)
    repo = ensure_repo_or_404(db, payload.repo_id)
    pipeline_run_id = verify_optional_fk_row(db, PipelineRun, payload.pipeline_run_id, "PipelineRun")
    published_by = verify_optional_fk_row(db, User, payload.published_by, "User")
    code = (payload.artifact_code or generate_gitlab_entity_code("OCI", seed=secrets.token_hex(4))).strip().upper()
    default_repo_path = f"{org.slug}/{repo.slug}-{secrets.token_hex(2)}"
    repo_path, tag = validate_oci_repo_and_tag(payload.repository_path or default_repo_path, payload.tag)
    digest = _normalize_digest(payload.digest_sha256, repo_path, tag)
    media_type = payload.media_type if "media_type" in payload.model_fields_set else DEFAULT_MEDIA_TYPES.get(payload.artifact_kind, payload.media_type)

    row = ContainerHelmArtifact(
        org_id=org.id,
        repo_id=repo.id,
        pipeline_run_id=pipeline_run_id,
        published_by=published_by,
        artifact_code=code,
        artifact_kind=payload.artifact_kind,
        repository_path=repo_path,
        tag=tag,
        digest_sha256=digest,
        media_type=media_type,
        architecture=payload.architecture,
        os_name=payload.os_name,
        size_bytes=payload.size_bytes,
        layer_count=payload.layer_count,
        manifest_json=dict(payload.manifest_json or {}),
        chart_metadata_json=dict(payload.chart_metadata_json or {}),
        vuln_critical=payload.vuln_critical,
        vuln_high=payload.vuln_high,
        vuln_medium=payload.vuln_medium,
        vuln_low=payload.vuln_low,
        signature_status=payload.signature_status,
        sbom_uri=payload.sbom_uri,
        is_immutable=payload.is_immutable,
        pull_count=0,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Artifact '{repo_path}:{tag}' ({payload.artifact_kind}) already exists in repo '{repo.id}'",
        ) from exc
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="container_helm.published",
        resource_type="container_helm_artifact",
        resource_id=row.id,
        payload={"pull_ref": f"{repo_path}:{tag}", "artifact_kind": row.artifact_kind, "digest": digest},
    )
    db.commit()
    db.refresh(row)
    return map_container_helm_artifact(row)


@router.get("/stats")
def get_registry_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize artifact inventory, pull volume, platform mix, and vulnerability totals."""
    stmt = select(ContainerHelmArtifact)
    if org_id:
        stmt = stmt.where(ContainerHelmArtifact.org_id == org_id)
    if repo_id:
        stmt = stmt.where(ContainerHelmArtifact.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    posture = aggregate_registry_security_posture(rows)
    return {
        **posture,
        "total_pulls": sum(r.pull_count for r in rows),
        "by_architecture": dict(Counter(r.architecture for r in rows)),
        "by_os": dict(Counter(r.os_name for r in rows)),
    }


@router.get("/export", response_model=None)
def export_registry_artifacts(
    fmt: str = Query(default="csv", alias="format"),
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export container & Helm registry catalog as OWASP-neutralized CSV, JSONL, or JSON."""
    stmt = select(ContainerHelmArtifact).order_by(desc(ContainerHelmArtifact.pushed_at)).limit(limit)
    if repo_id:
        stmt = stmt.where(ContainerHelmArtifact.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    projected = project_gitlab_csv_rows(rows, map_container_helm_artifact, REGISTRY_EXPORT_COLUMNS)
    fmt_low = fmt.strip().lower()
    if fmt_low == "csv":
        fname = sanitize_export_filename("container_helm_artifacts.csv", default_ext=".csv")
        return Response(
            content=rows_to_csv_bytes(projected, fieldnames=REGISTRY_EXPORT_COLUMNS),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    if fmt_low in {"jsonl", "ndjson"}:
        fname = sanitize_export_filename("container_helm_artifacts.jsonl", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(projected),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"count": len(projected), "items": projected}


@router.get("/posture")
def get_registry_security_posture(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute signing adoption, immutable tag ratio, and CVE risk score across registry."""
    stmt = select(ContainerHelmArtifact)
    if org_id:
        stmt = stmt.where(ContainerHelmArtifact.org_id == org_id)
    if repo_id:
        stmt = stmt.where(ContainerHelmArtifact.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    posture = aggregate_registry_security_posture(rows)
    high_risk = [map_container_helm_artifact(r)["pull_ref"] for r in rows if r.vuln_critical > 0 or r.vuln_high >= 5]
    return {**posture, "high_risk_refs": high_risk[:25]}


@router.get("/oci-index")
def get_oci_image_index(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Emit OCI v1 image index descriptor listing published container image manifests."""
    stmt = select(ContainerHelmArtifact).where(ContainerHelmArtifact.artifact_kind == "oci_image")
    if repo_id:
        stmt = stmt.where(ContainerHelmArtifact.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [
            {
                "mediaType": r.media_type,
                "digest": r.digest_sha256,
                "size": r.size_bytes,
                "platform": {"architecture": r.architecture, "os": r.os_name},
                "annotations": {"org.opencontainers.image.ref.name": f"{r.repository_path}:{r.tag}"},
            }
            for r in rows
        ],
    }


@router.get("/helm-index")
def get_helm_repo_index(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Emit Helm index.yaml-compatible JSON payload for published Helm charts."""
    stmt = select(ContainerHelmArtifact).where(ContainerHelmArtifact.artifact_kind == "helm_chart")
    if repo_id:
        stmt = stmt.where(ContainerHelmArtifact.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return _build_helm_chart_index(rows)


@router.get("/unsigned")
def list_unsigned_artifacts(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List artifacts lacking verified Cosign or KMS cryptographic signatures."""
    stmt = select(ContainerHelmArtifact).where(
        ContainerHelmArtifact.signature_status.in_(("unsigned", "cosign_failed"))
    )
    if org_id:
        stmt = stmt.where(ContainerHelmArtifact.org_id == org_id)
    if repo_id:
        stmt = stmt.where(ContainerHelmArtifact.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(ContainerHelmArtifact.pushed_at))).scalars().all())
    return {"count": len(rows), "items": [map_container_helm_artifact(r) for r in rows]}


@router.post("/policy-check")
def check_registry_promotion_policy(
    payload: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Evaluate candidate artifacts against max CVE and mandatory signing release policies."""
    max_crit = int(payload.get("max_critical", 0))
    max_high = int(payload.get("max_high", 5))
    require_signed = bool(payload.get("require_signed", True))
    repo_id = payload.get("repo_id")
    stmt = select(ContainerHelmArtifact)
    if repo_id:
        ensure_repo_or_404(db, str(repo_id))
        stmt = stmt.where(ContainerHelmArtifact.repo_id == str(repo_id))
    rows = list(db.execute(stmt).scalars().all())
    violations: list[dict[str, Any]] = []
    for row in rows:
        reasons: list[str] = []
        if row.vuln_critical > max_crit:
            reasons.append(f"critical={row.vuln_critical}>{max_crit}")
        if row.vuln_high > max_high:
            reasons.append(f"high={row.vuln_high}>{max_high}")
        if require_signed and row.signature_status not in {"cosign_verified", "kms_signed"}:
            reasons.append(f"signature={row.signature_status}")
        if reasons:
            violations.append({"artifact_id": row.id, "pull_ref": f"{row.repository_path}:{row.tag}", "reasons": reasons})
    return {
        "evaluated": len(rows),
        "compliant": len(rows) - len(violations),
        "violations": violations,
        "all_pass": not violations,
    }


@router.get("/immutable")
def list_immutable_artifacts(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List registry artifacts locked against deletion or overwrite."""
    stmt = select(ContainerHelmArtifact).where(ContainerHelmArtifact.is_immutable.is_(True))
    if repo_id:
        stmt = stmt.where(ContainerHelmArtifact.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "items": [map_container_helm_artifact(r) for r in rows]}


@router.get("/critical-cves")
def list_critical_cve_artifacts(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List artifacts containing one or more critical vulnerability findings."""
    stmt = select(ContainerHelmArtifact).where(ContainerHelmArtifact.vuln_critical > 0)
    if repo_id:
        stmt = stmt.where(ContainerHelmArtifact.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(ContainerHelmArtifact.vuln_critical))).scalars().all())
    return {"count": len(rows), "items": [map_container_helm_artifact(r) for r in rows]}


@router.get("/sboms")
def list_sbom_bundles(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List SPDX/SBOM artifacts and artifacts declaring an external sbom_uri."""
    stmt = select(ContainerHelmArtifact).where((ContainerHelmArtifact.artifact_kind == "sbom_bundle") | (ContainerHelmArtifact.sbom_uri != ""))
    if repo_id:
        stmt = stmt.where(ContainerHelmArtifact.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "items": [map_container_helm_artifact(r) for r in rows]}


@router.get("/repositories")
def list_registry_repository_paths(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List distinct OCI/Helm repository paths and tag counts."""
    stmt = select(ContainerHelmArtifact.repository_path)
    if org_id:
        stmt = stmt.where(ContainerHelmArtifact.org_id == org_id)
    counts = Counter(db.execute(stmt).scalars().all())
    return {"count": len(counts), "repositories": dict(counts.most_common())}


@router.get("/platforms")
def list_registry_platforms(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Summarize os/architecture platform combinations published to the registry."""
    rows = db.execute(select(ContainerHelmArtifact.os_name, ContainerHelmArtifact.architecture)).all()
    counts = Counter(f"{os_n}/{arch}" for os_n, arch in rows)
    return {"platforms": dict(counts.most_common())}


@router.get("/popular")
def list_most_pulled_artifacts(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return registry artifacts ranked by pull volume."""
    rows = list(db.execute(select(ContainerHelmArtifact).order_by(desc(ContainerHelmArtifact.pull_count)).limit(limit)).scalars().all())
    return {"count": len(rows), "items": [map_container_helm_artifact(r) for r in rows]}


@router.get("/tags")
def list_tags_for_repository(repository_path: str = Query(default=""), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List published tags and digests for a given OCI/Helm repository path."""
    stmt = select(ContainerHelmArtifact)
    if repository_path.strip():
        stmt = stmt.where(ContainerHelmArtifact.repository_path == repository_path.strip().lower())
    rows = list(db.execute(stmt.order_by(desc(ContainerHelmArtifact.pushed_at))).scalars().all())
    return {"repository_path": repository_path, "tags": [{"tag": r.tag, "digest": r.digest_sha256, "immutable": r.is_immutable} for r in rows]}


@router.post("/validate-reference")
def validate_registry_reference_endpoint(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Validate candidate OCI repository path and tag syntax."""
    try:
        path, tag = validate_oci_repo_and_tag(str(payload.get("repository_path") or "org/app"), str(payload.get("tag") or "latest"))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"valid": True, "repository_path": path, "tag": tag, "pull_ref": f"{path}:{tag}"}


@router.get("/{artifact_id}")
def get_registry_artifact(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a single ContainerHelmArtifact record by UUID."""
    return map_container_helm_artifact(ensure_artifact_or_404(db, artifact_id))


@router.patch("/{artifact_id}")
def update_registry_artifact(
    artifact_id: str,
    payload: ContainerHelmArtifactUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update CVE scan metrics, signing status, SBOM URI, or immutability flags."""
    row = ensure_artifact_or_404(db, artifact_id)
    fields = payload.model_fields_set
    if row.is_immutable and "is_immutable" in fields and payload.is_immutable is False:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Immutable registry artifacts cannot be unlocked once frozen",
        )
    if "vuln_critical" in fields and payload.vuln_critical is not None:
        row.vuln_critical = payload.vuln_critical
    if "vuln_high" in fields and payload.vuln_high is not None:
        row.vuln_high = payload.vuln_high
    if "vuln_medium" in fields and payload.vuln_medium is not None:
        row.vuln_medium = payload.vuln_medium
    if "vuln_low" in fields and payload.vuln_low is not None:
        row.vuln_low = payload.vuln_low
    if "signature_status" in fields and payload.signature_status is not None:
        row.signature_status = payload.signature_status
    if "sbom_uri" in fields and payload.sbom_uri is not None:
        row.sbom_uri = payload.sbom_uri
    if "is_immutable" in fields and payload.is_immutable is not None:
        row.is_immutable = payload.is_immutable
    if "manifest_json" in fields and payload.manifest_json is not None:
        row.manifest_json = dict(payload.manifest_json)
    if "chart_metadata_json" in fields and payload.chart_metadata_json is not None:
        row.chart_metadata_json = dict(payload.chart_metadata_json)
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="container_helm.updated",
        resource_type="container_helm_artifact",
        resource_id=row.id,
        payload={"signature_status": row.signature_status, "is_immutable": row.is_immutable},
    )
    db.commit()
    db.refresh(row)
    return map_container_helm_artifact(row)


@router.delete("/{artifact_id}")
def delete_registry_artifact(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete an artifact unless it is protected by immutability lock."""
    row = ensure_artifact_or_404(db, artifact_id)
    if row.is_immutable:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Artifact '{row.repository_path}:{row.tag}' is immutable and cannot be deleted",
        )
    org_id = row.org_id
    pull_ref = f"{row.repository_path}:{row.tag}"
    db.delete(row)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="container_helm.deleted",
        resource_type="container_helm_artifact",
        resource_id=artifact_id,
        payload={"pull_ref": pull_ref},
    )
    db.commit()
    return {"deleted": True, "id": artifact_id, "pull_ref": pull_ref}


@router.post("/{artifact_id}/pull")
def record_artifact_pull(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Increment artifact pull counter and return manifest pull coordinates."""
    row = ensure_artifact_or_404(db, artifact_id)
    row.pull_count += 1
    db.commit()
    db.refresh(row)
    return {
        "artifact_id": row.id,
        "pull_ref": f"{row.repository_path}:{row.tag}",
        "digest_sha256": row.digest_sha256,
        "pull_count": row.pull_count,
        "manifest": _build_oci_manifest(row),
    }


@router.post("/{artifact_id}/sign")
def sign_registry_artifact(
    artifact_id: str,
    signature_status: str = Query(default="cosign_verified"),
    make_immutable: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Record Cosign or KMS cryptographic signing attestation for an artifact."""
    if signature_status not in {"cosign_verified", "kms_signed", "cosign_failed", "unsigned"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid signature_status '{signature_status}'")
    row = ensure_artifact_or_404(db, artifact_id)
    row.signature_status = signature_status
    if make_immutable and signature_status in {"cosign_verified", "kms_signed"}:
        row.is_immutable = True
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="container_helm.signed",
        resource_type="container_helm_artifact",
        resource_id=row.id,
        payload={"signature_status": row.signature_status, "is_immutable": row.is_immutable},
    )
    db.commit()
    db.refresh(row)
    return map_container_helm_artifact(row)


@router.get("/{artifact_id}/vulnerabilities")
def get_artifact_vulnerabilities(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Summarize CVE counts, risk tier, and promotion gate recommendation for an artifact."""
    row = ensure_artifact_or_404(db, artifact_id)
    score = calculate_artifact_vuln_score(row.vuln_critical, row.vuln_high, row.vuln_medium, row.vuln_low)
    gate = "block" if row.vuln_critical > 0 else ("warn" if row.vuln_high > 0 else "pass")
    return {
        "artifact_id": row.id,
        "pull_ref": f"{row.repository_path}:{row.tag}",
        "counts": {"critical": row.vuln_critical, "high": row.vuln_high, "medium": row.vuln_medium, "low": row.vuln_low},
        "weighted_risk_score": score,
        "promotion_gate": gate,
        "sbom_uri": row.sbom_uri,
    }


@router.get("/{artifact_id}/manifest")
def get_artifact_manifest(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return canonical OCI v2 manifest descriptor for an artifact."""
    return _build_oci_manifest(ensure_artifact_or_404(db, artifact_id))


@router.get("/{artifact_id}/sbom")
def get_artifact_sbom_summary(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return SPDX-style SBOM metadata descriptor linked to the artifact digest."""
    row = ensure_artifact_or_404(db, artifact_id)
    return {
        "artifact_id": row.id,
        "spdxVersion": "SPDX-2.3",
        "name": f"{row.repository_path}:{row.tag}",
        "digest_sha256": row.digest_sha256,
        "sbom_uri": row.sbom_uri or f"anvilgit://sbom/{row.artifact_code}",
        "signature_status": row.signature_status,
        "packages_estimated": max(8, row.layer_count * 12),
    }


@router.post("/{artifact_id}/promote")
def promote_artifact_immutable(
    artifact_id: str,
    target_tag: str = Query(default="stable"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Verify release readiness and promote an artifact to an immutable production tag."""
    row = ensure_artifact_or_404(db, artifact_id)
    if row.vuln_critical > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot promote artifact with {row.vuln_critical} critical vulnerabilities",
        )
    _, clean_tag = validate_oci_repo_and_tag(row.repository_path, target_tag)
    row.tag = clean_tag
    row.is_immutable = True
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="container_helm.promoted",
        resource_type="container_helm_artifact",
        resource_id=row.id,
        payload={"target_tag": clean_tag, "digest": row.digest_sha256},
    )
    db.commit()
    db.refresh(row)
    return map_container_helm_artifact(row)


@router.get("/{artifact_id}/chart-metadata")
def get_helm_chart_metadata(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return Helm Chart.yaml metadata stored on a registry artifact."""
    row = ensure_artifact_or_404(db, artifact_id)
    return {"artifact_id": row.id, "artifact_kind": row.artifact_kind, "chart_metadata": dict(row.chart_metadata_json or {})}


@router.post("/{artifact_id}/lock-immutable")
def lock_artifact_immutable(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Permanently mark an artifact tag immutable against overwrite or deletion."""
    row = ensure_artifact_or_404(db, artifact_id)
    row.is_immutable = True
    db.commit()
    db.refresh(row)
    return {"artifact_id": row.id, "is_immutable": True, "pull_ref": f"{row.repository_path}:{row.tag}"}


@router.get("/{artifact_id}/pull-ref")
def get_artifact_pull_reference(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return canonical tag-based and digest-pinned pull references."""
    row = ensure_artifact_or_404(db, artifact_id)
    return {"pull_ref": f"{row.repository_path}:{row.tag}", "digest_ref": f"{row.repository_path}@{row.digest_sha256}", "size_bytes": row.size_bytes}


@router.post("/{artifact_id}/verify-signature")
def verify_artifact_signature_endpoint(artifact_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Check whether an artifact holds a trusted cryptographic signature attestation."""
    row = ensure_artifact_or_404(db, artifact_id)
    trusted = row.signature_status in {"cosign_verified", "kms_signed"}
    return {"artifact_id": row.id, "signature_status": row.signature_status, "trusted": trusted, "digest_sha256": row.digest_sha256}
