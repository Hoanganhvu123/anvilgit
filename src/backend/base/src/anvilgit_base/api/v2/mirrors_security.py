"""API v2 Mirrors & Security Hub: strict SSRF URL guard, webhook HMAC/breaker tools, secret scan, and audit chain integrity."""

from __future__ import annotations

import hashlib
from collections import Counter
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines import audit_chain_engine as audit_eng
from anvilgit_base.api.utils.engines import registry_mirror_engine as mir_eng
from anvilgit_base.api.utils.engines import webhooks_ssrf_engine as ssrf_eng
from anvilgit_base.api.v2.schemas import (
    AuditChainVerifyRequest,
    AuditTamperSimRequest,
    BatchUrlAuditRequest,
    HookPreReceiveSimRequest,
    MirrorComplianceCheckRequest,
    MirrorSyncPlanRequest,
    SecretScanRequest,
    UrlValidationRequest,
    WebhookCircuitEvalRequest,
    WebhookEnvelopePreviewRequest,
    WebhookSignatureVerifyRequest,
)
from anvilgit_base.api.v2.trails_hub import _fetch_repo_or_404
from anvilgit_base.db.models import (
    AuditLog,
    BranchProtectionRule,
    Organization,
    RepoMirror,
    SecretScanFinding,
    WebhookDelivery,
    WebhookEndpoint,
)
from anvilgit_base.db.session import get_db
from anvilgit_base.git_core.hook_guard import BranchRule, HookGuard, scan_content_secrets
from anvilgit_base.git_core.pkt_line import PushCommand

router = APIRouter(prefix="/security", tags=["v2-mirrors-security"])


def _resolve_org_id(db: Session, org_id: str | None) -> str | None:
    if org_id:
        if db.get(Organization, org_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization '{org_id}' not found")
        return org_id
    first_org = db.execute(select(Organization).order_by(Organization.created_at.asc())).scalars().first()
    return first_org.id if first_org else None


@router.get("/overview")
def security_hub_overview(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Unified mirror health, secret triage, webhook SLA, and audit chain integrity summary."""
    eff_org = _resolve_org_id(db, org_id)
    if repo_id:
        _fetch_repo_or_404(db, repo_id)
    mirrors = list(
        db.execute(select(RepoMirror).where(RepoMirror.repo_id == repo_id) if repo_id else select(RepoMirror)).scalars().all()
    )
    findings = list(
        db.execute(select(SecretScanFinding).where(SecretScanFinding.repo_id == repo_id) if repo_id else select(SecretScanFinding)).scalars().all()
    )
    endpoints = list(
        db.execute(select(WebhookEndpoint).where(WebhookEndpoint.org_id == eff_org) if eff_org else select(WebhookEndpoint)).scalars().all()
    )
    deliveries = list(db.execute(select(WebhookDelivery).limit(200)).scalars().all())
    chain = audit_eng.verify_org_audit_chain(db, eff_org) if eff_org else None
    return {
        "org_id": eff_org,
        "mirrors": {
            "total": len(mirrors),
            "by_status": dict(Counter(m.status for m in mirrors)),
            "by_provider": dict(Counter(m.provider for m in mirrors)),
        },
        "secrets": ssrf_eng.summarize_secret_scan_triage(findings),
        "webhooks": {
            "endpoint_count": len(endpoints),
            "active_endpoints": sum(1 for e in endpoints if e.is_active),
            "delivery_sla": ssrf_eng.compute_delivery_sla_metrics(deliveries),
        },
        "audit_chain": {
            "valid": chain.valid if chain else True,
            "checked_count": chain.checked_count if chain else 0,
            "merkle_root": chain.merkle_root if chain else audit_eng.GENESIS_HASH,
            "head_hash": chain.head_hash if chain else audit_eng.GENESIS_HASH,
        },
    }


@router.get("/ssrf/vectors")
def get_ssrf_defense_vectors() -> dict[str, Any]:
    """Enumerate blocked CIDR networks, metadata hosts, suffixes, and encoding guards."""
    return ssrf_eng.list_ssrf_defense_vectors()


@router.post("/ssrf/validate-url")
def validate_url_strict(payload: UrlValidationRequest) -> dict[str, Any]:
    """Strictly validate outbound URL and raise HTTP 400 on any SSRF vector."""
    safe_url = ssrf_eng.enforce_safe_url(payload.url, allow_http=payload.allow_http)
    rebinding = ssrf_eng.check_dns_rebinding_heuristics(safe_url)
    return {
        "allowed": True,
        "url": safe_url,
        "defanged": ssrf_eng.defang_url(safe_url),
        "rebinding_check": rebinding,
    }


@router.post("/ssrf/validate-batch")
def validate_urls_batch(payload: BatchUrlAuditRequest) -> dict[str, Any]:
    """Audit multiple outbound URLs returning threat classifications without raising."""
    return ssrf_eng.batch_audit_urls(payload.urls[:100], allow_http=payload.allow_http)


@router.post("/mirrors/sync-plan")
def plan_mirror_sync_endpoint(payload: MirrorSyncPlanRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Validate mirror URL via SSRF guard (400 if unsafe) and plan ref sync delta."""
    if payload.remote_url is not None:
        ssrf_eng.enforce_safe_url(payload.remote_url, allow_http=True)
    if payload.mirror_id:
        mirror = db.get(RepoMirror, payload.mirror_id)
        if mirror is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"RepoMirror '{payload.mirror_id}' not found")
        if payload.remote_url:
            mirror_snapshot = RepoMirror(
                id=mirror.id,
                repo_id=mirror.repo_id,
                provider=mirror.provider,
                direction=mirror.direction,
                remote_url=payload.remote_url,
                branch_filter=mirror.branch_filter,
                status=mirror.status,
                sync_interval_minutes=mirror.sync_interval_minutes,
            )
            plan = mir_eng.plan_mirror_sync(
                mirror_snapshot,
                local_refs=payload.local_refs,
                remote_refs=payload.remote_refs,
                dry_run=payload.dry_run,
            )
        else:
            plan = mir_eng.plan_mirror_sync(
                mirror,
                local_refs=payload.local_refs,
                remote_refs=payload.remote_refs,
                dry_run=payload.dry_run,
            )
        out = plan.to_dict()
        out["sla"] = mir_eng.evaluate_mirror_sla(mirror)
        return out

    first_mirror = db.execute(select(RepoMirror).order_by(RepoMirror.created_at.asc())).scalars().first()
    if first_mirror is None:
        safe = ssrf_eng.enforce_safe_url(payload.remote_url or "https://github.com/anvil-labs/anvilgit-core.git")
        return {"mirror_id": None, "remote_url": safe, "ssrf_verified": True, "refs_to_pull": [], "refs_to_push": [], "conflicts": [], "dry_run": payload.dry_run}
    if payload.remote_url:
        clone_mir = RepoMirror(
            id=first_mirror.id,
            repo_id=first_mirror.repo_id,
            provider=first_mirror.provider,
            direction=first_mirror.direction,
            remote_url=payload.remote_url,
            branch_filter=first_mirror.branch_filter,
            status=first_mirror.status,
            sync_interval_minutes=first_mirror.sync_interval_minutes,
        )
        return mir_eng.plan_mirror_sync(clone_mir, local_refs=payload.local_refs, remote_refs=payload.remote_refs, dry_run=payload.dry_run).to_dict()
    return mir_eng.plan_mirror_sync(first_mirror, local_refs=payload.local_refs, remote_refs=payload.remote_refs, dry_run=payload.dry_run).to_dict()


@router.post("/mirrors/compliance")
def mirror_compliance_check(payload: MirrorComplianceCheckRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Audit repository mirrors against SSRF policy and SLA freshness bounds."""
    stmt = select(RepoMirror)
    if payload.repo_id:
        _fetch_repo_or_404(db, payload.repo_id)
        stmt = stmt.where(RepoMirror.repo_id == payload.repo_id)
    mirrors = list(db.execute(stmt).scalars().all())
    report = mir_eng.evaluate_mirror_compliance(mirrors)
    if payload.include_backoff_preview:
        report["backoff_schedule"] = mir_eng.simulate_mirror_backoff_schedule(payload.base_interval_minutes)
    return report


@router.get("/mirrors/sla")
def list_mirror_slas(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compute lag minutes and health band for each configured repository mirror."""
    stmt = select(RepoMirror)
    if repo_id:
        _fetch_repo_or_404(db, repo_id)
        stmt = stmt.where(RepoMirror.repo_id == repo_id)
    mirrors = list(db.execute(stmt).scalars().all())
    items = [
        {
            **mir_eng.evaluate_mirror_sla(m),
            "error_classification": mir_eng.classify_mirror_error(m.last_error) if m.last_error else None,
        }
        for m in mirrors
    ]
    return {"count": len(items), "items": items}


@router.post("/webhooks/preview-envelope")
def preview_webhook_envelope(payload: WebhookEnvelopePreviewRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Construct redacted, HMAC-SHA256 signed webhook delivery envelope."""
    eff_org = _resolve_org_id(db, payload.org_id) or "default-org"
    if payload.repo_id:
        _fetch_repo_or_404(db, payload.repo_id)
    if payload.endpoint_id:
        ep = db.get(WebhookEndpoint, payload.endpoint_id)
        if ep is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"WebhookEndpoint '{payload.endpoint_id}' not found")
        ssrf_eng.enforce_safe_url(ep.target_url, allow_http=True)
        matched = ssrf_eng.matches_event_subscription(payload.event_type, list(ep.events_json or []))
    else:
        matched = True
    env = ssrf_eng.build_delivery_envelope(
        payload.event_type,
        eff_org,
        payload.payload,
        repo_id=payload.repo_id,
        secret=payload.secret,
    )
    env["endpoint_subscribed"] = matched
    return env


@router.post("/webhooks/verify-signature")
def verify_webhook_sig_endpoint(payload: WebhookSignatureVerifyRequest) -> dict[str, Any]:
    """Verify timestamp freshness and constant-time HMAC-SHA256 webhook signature."""
    ok, reason = ssrf_eng.verify_webhook_signature(
        payload.secret,
        payload.body_text.encode("utf-8"),
        payload.timestamp_header,
        payload.signature_header,
        tolerance_seconds=payload.tolerance_seconds,
    )
    return {"valid": ok, "reason": reason, "tolerance_seconds": payload.tolerance_seconds}


@router.post("/webhooks/circuit-eval")
def evaluate_webhook_circuit_endpoint(payload: WebhookCircuitEvalRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compute circuit-breaker state and retry backoff for a webhook endpoint."""
    failures = payload.failure_count
    if payload.endpoint_id:
        ep = db.get(WebhookEndpoint, payload.endpoint_id)
        if ep is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"WebhookEndpoint '{payload.endpoint_id}' not found")
        failures = ep.failure_count
    breaker = ssrf_eng.evaluate_circuit_breaker(
        failures,
        open_threshold=payload.open_threshold,
        half_open_cooldown_s=payload.half_open_cooldown_s,
        seconds_since_last_attempt=payload.seconds_since_last_attempt,
    )
    backoff = ssrf_eng.plan_delivery_backoff(payload.attempt_number, seed=payload.seed)
    return {"endpoint_id": payload.endpoint_id, "circuit_breaker": breaker, "backoff": backoff}


@router.get("/webhooks/routing-matrix")
def webhook_routing_matrix(
    event_type: str = Query(default="trail.evaluated"),
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Simulate which webhook endpoints receive a domain event after SSRF and breaker filters."""
    eff_org = _resolve_org_id(db, org_id)
    stmt = select(WebhookEndpoint).where(WebhookEndpoint.org_id == eff_org) if eff_org else select(WebhookEndpoint)
    endpoints = list(db.execute(stmt).scalars().all())
    return ssrf_eng.evaluate_event_routing_matrix(endpoints, event_type)


@router.get("/webhooks/sla")
def webhook_delivery_sla(limit: int = Query(default=200, ge=1, le=1000), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compute webhook delivery success rate, SSRF block count, and p50/p95 latency."""
    deliveries = list(db.execute(select(WebhookDelivery).order_by(desc(WebhookDelivery.delivered_at)).limit(limit)).scalars().all())
    return ssrf_eng.compute_delivery_sla_metrics(deliveries)


@router.post("/secrets/scan")
def scan_content_for_secrets_endpoint(payload: SecretScanRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Run pure-Python secret regex and Shannon entropy scanner over supplied content."""
    hits = scan_content_secrets(payload.content, file_path=payload.file_path, entropy_threshold=payload.entropy_threshold)
    persisted = 0
    if payload.persist_repo_id:
        repo = _fetch_repo_or_404(db, payload.persist_repo_id)
        if repo is not None:
            fake_sha = hashlib.sha1(payload.content.encode("utf-8"), usedforsecurity=False).hexdigest()
            for h in hits:
                db.add(
                    SecretScanFinding(
                        repo_id=repo.id,
                        commit_sha=fake_sha,
                        rule_id=h.rule_id,
                        severity=h.severity,
                        file_path=h.file_path,
                        lineno=h.lineno,
                        preview=h.preview,
                        entropy_bits=h.entropy_bits,
                        fingerprint=h.fingerprint,
                        status="open",
                    )
                )
                persisted += 1
            db.commit()
    return {
        "file_path": payload.file_path,
        "entropy_threshold": payload.entropy_threshold,
        "hit_count": len(hits),
        "persisted_count": persisted,
        "hits": [
            {
                "rule_id": h.rule_id,
                "severity": h.severity,
                "file_path": h.file_path,
                "lineno": h.lineno,
                "preview": h.preview,
                "entropy_bits": h.entropy_bits,
                "fingerprint": h.fingerprint,
            }
            for h in hits
        ],
    }


@router.get("/secrets/triage")
def secret_triage_summary(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Prioritize unresolved SecretScanFinding records by severity and entropy."""
    stmt = select(SecretScanFinding)
    if repo_id:
        _fetch_repo_or_404(db, repo_id)
        stmt = stmt.where(SecretScanFinding.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return ssrf_eng.summarize_secret_scan_triage(rows)


@router.post("/audit/verify-chain")
def verify_audit_chain_v2(payload: AuditChainVerifyRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Verify full SHA-256 hash chain, Merkle root, and compliance attestation."""
    eff_org = _resolve_org_id(db, payload.org_id)
    if not eff_org:
        return {"valid": True, "checked_count": 0, "merkle_root": audit_eng.GENESIS_HASH, "anomalies": []}
    result = audit_eng.verify_org_audit_chain(db, eff_org)
    response = result.to_dict()
    if payload.include_anomalies:
        rows = list(db.execute(select(AuditLog).where(AuditLog.org_id == eff_org).order_by(AuditLog.sequence.asc())).scalars().all())
        response["anomaly_report"] = audit_eng.detect_audit_anomalies(rows)
        response["attestation"] = audit_eng.build_compliance_attestation(db, eff_org, framework=payload.framework)
    return response


@router.get("/audit/checkpoint")
def audit_checkpoint_manifest(
    org_id: str | None = Query(default=None),
    bucket_hours: int = Query(default=1, ge=1, le=24),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Emit HMAC-sealed Merkle checkpoint manifest and UTC timeline buckets."""
    eff_org = _resolve_org_id(db, org_id)
    if not eff_org:
        return {"manifest": None, "timeline": [], "actors": {"actor_count": 0, "actors": []}}
    rows = list(db.execute(select(AuditLog).where(AuditLog.org_id == eff_org).order_by(AuditLog.sequence.asc())).scalars().all())
    manifest = audit_eng.export_checkpoint_manifest(rows, org_id=eff_org)
    return {
        "manifest": manifest,
        "seal_verified": audit_eng.verify_checkpoint_manifest(manifest),
        "timeline": audit_eng.build_audit_timeline_buckets(rows, bucket_hours=bucket_hours),
        "actors": audit_eng.summarize_actor_activity(rows),
        "retention_preview": audit_eng.build_retention_preview(rows),
    }


@router.post("/audit/simulate-tamper")
def simulate_audit_tamper_endpoint(payload: AuditTamperSimRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Non-destructive simulation proving one-byte mutation invalidates hash chain and Merkle root."""
    eff_org = _resolve_org_id(db, payload.org_id)
    if not eff_org:
        return {"found": False, "target_sequence": payload.target_sequence}
    rows = list(db.execute(select(AuditLog).where(AuditLog.org_id == eff_org).order_by(AuditLog.sequence.asc())).scalars().all())
    return audit_eng.simulate_tamper_impact(rows, target_sequence=payload.target_sequence)


@router.get("/audit/merkle-proof/{sequence}")
def get_audit_merkle_proof(
    sequence: int,
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Generate and self-verify Merkle inclusion proof for one audit log sequence number."""
    eff_org = _resolve_org_id(db, org_id)
    if not eff_org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    rows = list(db.execute(select(AuditLog).where(AuditLog.org_id == eff_org).order_by(AuditLog.sequence.asc())).scalars().all())
    idx = next((i for i, r in enumerate(rows) if r.sequence == sequence), None)
    if idx is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"AuditLog sequence {sequence} not found")
    leaves = [r.entry_hash for r in rows]
    proof_obj = audit_eng.generate_merkle_proof(leaves, idx)
    proof_obj["verified"] = audit_eng.verify_merkle_proof(proof_obj["leaf_hash"], proof_obj["proof"], proof_obj["root"])
    proof_obj["sequence"] = sequence
    return proof_obj


@router.post("/hooks/simulate-pre-receive")
def simulate_pre_receive_hook(payload: HookPreReceiveSimRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Simulate Git pre-receive policy guard (secrets, stack depth, branch protection, blob size)."""
    db_rules = list(db.execute(select(BranchProtectionRule).where(BranchProtectionRule.is_enabled.is_(True))).scalars().all())
    rules = [
        BranchRule(
            pattern=r.pattern,
            block_force_push=r.block_force_push,
            block_delete=r.block_delete,
            require_trail_gate=r.require_trail_gate,
            require_signed_commits=r.require_signed_commits,
            allowed_roles=tuple(r.allowed_roles_json or ("maintainer", "admin")),
        )
        for r in db_rules
    ] or None
    guard = HookGuard(rules=rules)
    cmd = PushCommand(old_oid=payload.old_oid, new_oid=payload.new_oid, ref_name=payload.ref_name)
    non_ff = {payload.ref_name} if not payload.is_fast_forward else set()
    decision = guard.evaluate_pre_receive(
        payload.org_slug,
        payload.repo_slug,
        [cmd],
        actor=payload.actor,
        actor_role=payload.actor_role,
        blobs_by_path=payload.blobs_by_path,
        blob_sizes=payload.blob_sizes,
        stack_depth=payload.stack_depth,
        non_fast_forward_refs=non_ff,
        trail_gate_passed=payload.trail_gate_passed,
        commits_signed=payload.commits_signed,
    )
    return {
        "allowed": decision.allowed,
        "audit_hash": decision.audit_hash,
        "ref_results": decision.ref_results,
        "violation_count": len(decision.violations),
        "violations": [
            {"gate": v.gate, "severity": v.severity, "ref_name": v.ref_name, "message": v.message}
            for v in decision.violations
        ],
        "secret_hits": [
            {"rule_id": s.rule_id, "severity": s.severity, "file_path": s.file_path, "lineno": s.lineno, "preview": s.preview}
            for s in decision.secret_hits
        ],
    }


@router.get("/webhooks/events")
def list_supported_webhook_events() -> dict[str, Any]:
    """Enumerate all domain event topics supported by AnvilGit webhooks."""
    grouped: dict[str, list[str]] = {}
    for ev in ssrf_eng.SUPPORTED_WEBHOOK_EVENTS:
        domain = ev.split(".", 1)[0] if "." in ev else "git"
        grouped.setdefault(domain, []).append(ev)
    return {
        "total": len(ssrf_eng.SUPPORTED_WEBHOOK_EVENTS),
        "events": list(ssrf_eng.SUPPORTED_WEBHOOK_EVENTS),
        "by_domain": grouped,
    }


@router.post("/webhooks/test-ping")
def build_webhook_test_ping(payload: UrlValidationRequest) -> dict[str, Any]:
    """Validate destination URL against SSRF (400 if blocked) and emit signed ping payload."""
    safe_url = ssrf_eng.enforce_safe_url(payload.url, allow_http=payload.allow_http)
    env = ssrf_eng.build_delivery_envelope(
        "ping",
        "anvil-labs",
        {"message": "AnvilGit SSRF-verified webhook ping", "target_defanged": ssrf_eng.defang_url(safe_url)},
    )
    return {"target_url": safe_url, "ssrf_verified": True, "ping": env}


@router.get("/mirrors/classify-error")
def classify_mirror_error_endpoint(message: str = Query(default="connection timeout")) -> dict[str, Any]:
    """Classify a mirror sync error message into retryable category and backoff hint."""
    return {"message": message[:240], "classification": mir_eng.classify_mirror_error(message)}


@router.get("/audit/actors")
def audit_actor_activity_endpoint(
    org_id: str | None = Query(default=None),
    actor_label: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize actor frequencies, resource diversity, and high-risk actions from AuditLog."""
    eff_org = _resolve_org_id(db, org_id)
    if not eff_org:
        return {"actor_count": 0, "actors": []}
    rows = list(db.execute(select(AuditLog).where(AuditLog.org_id == eff_org).order_by(AuditLog.sequence.asc())).scalars().all())
    summary = audit_eng.summarize_actor_activity(rows, actor_label=actor_label)
    summary["org_id"] = eff_org
    return summary


@router.get("/audit/retention")
def audit_retention_preview_endpoint(
    org_id: str | None = Query(default=None),
    retention_days: int = Query(default=365, ge=30, le=3650),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Preview AuditLog entries eligible for cold archival while keeping chain immutable."""
    eff_org = _resolve_org_id(db, org_id)
    if not eff_org:
        return {"total_records": 0, "active_hot_records": 0, "archivable_cold_records": 0}
    rows = list(db.execute(select(AuditLog).where(AuditLog.org_id == eff_org).order_by(AuditLog.sequence.asc())).scalars().all())
    return audit_eng.build_retention_preview(rows, retention_days=retention_days)


@router.get("/ssrf/defang")
def defang_url_endpoint(url: str = Query(default="https://example.com/hook")) -> dict[str, Any]:
    """Safely defang and classify an untrusted URL without executing network requests."""
    verdict = ssrf_eng.audit_outbound_url(url)
    return {
        "defanged": ssrf_eng.defang_url(url),
        "verdict": verdict.to_dict(),
        "rebinding": ssrf_eng.check_dns_rebinding_heuristics(url),
    }
