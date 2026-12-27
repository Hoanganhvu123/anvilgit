"""Top-level API v2 Control Plane router mounting all 9 enterprise hub routers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from anvilgit_base import __version__
from anvilgit_base.api.utils.engines import (
    audit_chain_engine,
    ci_dag_engine,
    memory_graph_engine,
    registry_mirror_engine,
    stack_bisect_engine,
    tamper_detector_engine,
    trail_gate_engine,
    webhooks_ssrf_engine,
)
from anvilgit_base.api.v2 import (
    ci_registry,
    exports,
    github_ai_hub,
    gitlab_parity,
    memory_graph,
    mirrors_security,
    queue_simulator,
    search,
    trails_hub,
)
from anvilgit_base.api.v2.schemas import CapabilityMatrixResponse, FleetDiagnosticsRequest
from anvilgit_base.config import get_settings
from anvilgit_base.db.models import (
    DOMAIN_STATUS_ENUMS,
    MODEL_REGISTRY,
    TABLE_DOMAIN_GROUPS,
    AgentSession,
    AgentTrail,
    AuditLog,
    DiffStack,
    McpToolInvocation,
    MergeQueueItem,
    Organization,
    PackageRecord,
    PipelineRun,
    RepoMirror,
    Repository,
    SecretScanFinding,
    TamperFinding,
    WebhookEndpoint,
    build_foreign_key_graph,
    collect_table_row_counts,
    validate_schema_completeness,
)
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/api/v2")

ENGINE_REGISTRY_META: tuple[dict[str, str], ...] = (
    {
        "id": "trail_gate_engine",
        "module": "anvilgit_base.api.utils.engines.trail_gate_engine",
        "purpose": "Deterministic multi-axis Agent Trail Gate evaluation, Decimal rubric scoring, FSM transitions, and threshold sweeps",
    },
    {
        "id": "tamper_detector_engine",
        "module": "anvilgit_base.api.utils.engines.tamper_detector_engine",
        "purpose": "Unified diff and Python AST assertion-tamper detection, fingerprinting, trend analytics, and SARIF 2.1.0 reporting",
    },
    {
        "id": "stack_bisect_engine",
        "module": "anvilgit_base.api.utils.engines.stack_bisect_engine",
        "purpose": "MAX_STACK_DEPTH=5 enforcement, top-down Change-Id rebase planning, speculative batching, lock tokens, and binary bisection",
    },
    {
        "id": "memory_graph_engine",
        "module": "anvilgit_base.api.utils.engines.memory_graph_engine",
        "purpose": "Commit-to-agent provenance multigraph traversal, PageRank centrality, blast radius, cycle checks, and Mermaid/DOT/Cytoscape export",
    },
    {
        "id": "ci_dag_engine",
        "module": "anvilgit_base.api.utils.engines.ci_dag_engine",
        "purpose": "Kahn cycle validation, selective stack-fast vs merge-queue planning, critical-path method, runner bin-packing, and cost estimation",
    },
    {
        "id": "registry_mirror_engine",
        "module": "anvilgit_base.api.utils.engines.registry_mirror_engine",
        "purpose": "PEP 503/691, npm packument, OCI manifest, SemVer 2.0.0 resolver, SRI verifier, and SSRF-safe bidirectional mirror planner",
    },
    {
        "id": "webhooks_ssrf_engine",
        "module": "anvilgit_base.api.utils.engines.webhooks_ssrf_engine",
        "purpose": "Hardened outbound URL SSRF guard, HMAC-SHA256 replay-resistant signing, circuit breaker, and delivery SLA telemetry",
    },
    {
        "id": "audit_chain_engine",
        "module": "anvilgit_base.api.utils.engines.audit_chain_engine",
        "purpose": "Append-only SHA-256 hash chain verification, Merkle tree proofs, HMAC checkpoint seals, anomaly detection, and compliance export",
    },
)

FEATURE_FLAGS: dict[str, bool] = {
    "agent_trail_gate": True,
    "ast_tamper_detector": True,
    "stacked_diffs_cap_5": True,
    "speculative_merge_queue": True,
    "binary_bisection": True,
    "memory_provenance_graph": True,
    "selective_ci_dag": True,
    "multi_eco_registry": True,
    "bidirectional_mirrors": True,
    "hardened_ssrf_guard": True,
    "hmac_webhook_signing": True,
    "sha256_audit_chain": True,
    "merkle_audit_proofs": True,
    "owasp_csv_exports": True,
    "mcp_64_tool_hub": True,
    "git_smart_http": True,
}

ROUTE_GROUP_SUMMARIES: tuple[dict[str, str], ...] = (
    {"prefix": "/api/v2/trails-hub", "tag": "v2-trails-hub", "owner": "trails_hub"},
    {"prefix": "/api/v2/queue", "tag": "v2-queue-simulator", "owner": "queue_simulator"},
    {"prefix": "/api/v2/memory-graph", "tag": "v2-memory-graph", "owner": "memory_graph"},
    {"prefix": "/api/v2/ci-registry", "tag": "v2-ci-registry", "owner": "ci_registry"},
    {"prefix": "/api/v2/security", "tag": "v2-mirrors-security", "owner": "mirrors_security"},
    {"prefix": "/api/v2/search", "tag": "v2-search", "owner": "search"},
    {"prefix": "/api/v2/exports", "tag": "v2-exports", "owner": "exports"},
    {"prefix": "/api/v2/gitlab", "tag": "v2-gitlab-parity", "owner": "gitlab_parity"},
    {"prefix": "/api/v2/github-ai", "tag": "v2-github-ai-hub", "owner": "github_ai_hub"},
    {"prefix": "/api/v2/mcp", "tag": "mcp", "owner": "api.mcp.router"},
)

SLA_TARGETS: dict[str, dict[str, Any]] = {
    "api_p95_ms": {"target": 120, "warn": 250, "unit": "ms"},
    "trail_gate_eval_ms": {"target": 85, "warn": 200, "unit": "ms"},
    "ssrf_block_rate": {"target": 100.0, "warn": 100.0, "unit": "pct"},
    "audit_chain_integrity": {"target": 100.0, "warn": 100.0, "unit": "pct"},
    "mirror_lag_ratio": {"target": 1.0, "warn": 2.5, "unit": "x_interval"},
    "webhook_success_rate": {"target": 99.0, "warn": 95.0, "unit": "pct"},
}


@router.get("", tags=["v2-meta"])
def api_v2_index() -> dict[str, Any]:
    """Root descriptor listing AnvilGit API v2 hubs, engine count, and version metadata."""
    return {
        "service": "anvilgit",
        "api_version": "v2",
        "app_version": __version__,
        "engine_count": len(ENGINE_REGISTRY_META),
        "mcp_tool_count": 100,
        "route_groups": list(ROUTE_GROUP_SUMMARIES),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/overview", tags=["v2-meta"])
def api_v2_executive_overview(
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cross-domain executive control-plane KPI snapshot across all AnvilGit pillars."""
    if org_id and db.get(Organization, org_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization '{org_id}' not found")
    target_org = org_id
    if not target_org:
        first_org = db.execute(select(Organization).order_by(Organization.created_at.asc())).scalars().first()
        target_org = first_org.id if first_org else None

    repo_cnt = int(db.execute(select(func.count()).select_from(Repository)).scalar_one() or 0)
    trail_cnt = int(db.execute(select(func.count()).select_from(AgentTrail)).scalar_one() or 0)
    blocked_cnt = int(db.execute(select(func.count()).select_from(AgentTrail).where(AgentTrail.status == "blocked")).scalar_one() or 0)
    tamper_open = int(db.execute(select(func.count()).select_from(TamperFinding).where(TamperFinding.status == "open")).scalar_one() or 0)
    stack_cnt = int(db.execute(select(func.count()).select_from(DiffStack)).scalar_one() or 0)
    queue_cnt = int(db.execute(select(func.count()).select_from(MergeQueueItem)).scalar_one() or 0)
    pipe_cnt = int(db.execute(select(func.count()).select_from(PipelineRun)).scalar_one() or 0)
    pkg_cnt = int(db.execute(select(func.count()).select_from(PackageRecord)).scalar_one() or 0)
    mir_cnt = int(db.execute(select(func.count()).select_from(RepoMirror)).scalar_one() or 0)
    sec_open = int(db.execute(select(func.count()).select_from(SecretScanFinding).where(SecretScanFinding.status == "open")).scalar_one() or 0)
    hook_cnt = int(db.execute(select(func.count()).select_from(WebhookEndpoint)).scalar_one() or 0)
    sess_cnt = int(db.execute(select(func.count()).select_from(AgentSession)).scalar_one() or 0)
    mcp_cnt = int(db.execute(select(func.count()).select_from(McpToolInvocation)).scalar_one() or 0)
    audit_cnt = int(db.execute(select(func.count()).select_from(AuditLog)).scalar_one() or 0)
    chain = audit_chain_engine.verify_org_audit_chain(db, target_org) if target_org else None

    return {
        "org_id": target_org,
        "version": __version__,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "kpis": {
            "repositories": repo_cnt,
            "agent_sessions": sess_cnt,
            "agent_trails": trail_cnt,
            "blocked_trails": blocked_cnt,
            "open_tamper_findings": tamper_open,
            "diff_stacks": stack_cnt,
            "merge_queue_items": queue_cnt,
            "pipeline_runs": pipe_cnt,
            "packages": pkg_cnt,
            "mirrors": mir_cnt,
            "open_secret_findings": sec_open,
            "webhook_endpoints": hook_cnt,
            "mcp_invocations": mcp_cnt,
            "audit_log_entries": audit_cnt,
            "audit_chain_valid": chain.valid if chain else True,
        },
        "audit_merkle_root": chain.merkle_root if chain else audit_chain_engine.GENESIS_HASH,
    }


@router.get("/capabilities", response_model=CapabilityMatrixResponse, tags=["v2-meta"])
def get_capabilities() -> CapabilityMatrixResponse:
    """Return authoritative runtime capability flags and security guarantees."""
    settings = get_settings()
    return CapabilityMatrixResponse(
        version=__version__,
        api_surface="v2+mcp",
        engine_count=len(ENGINE_REGISTRY_META),
        mcp_tool_count=100,
        max_stack_depth=settings.max_stack_depth,
        ssrf_guard_active=True,
        audit_chain_algorithm="SHA-256+Merkle",
        owasp_csv_neutralization=True,
        features=dict(FEATURE_FLAGS),
        route_groups=[item["prefix"] for item in ROUTE_GROUP_SUMMARIES],
    )


@router.get("/engines", tags=["v2-meta"])
def list_registered_engines() -> dict[str, Any]:
    """List all 8 AnvilGit domain engines with runtime version metadata."""
    return {
        "count": len(ENGINE_REGISTRY_META),
        "gate_engine_version": trail_gate_engine.ENGINE_VERSION,
        "tamper_rule_count": len(tamper_detector_engine.RULE_CATALOG),
        "max_stack_depth": stack_bisect_engine.MAX_STACK_DEPTH,
        "ci_default_stage_count": len(ci_dag_engine.DEFAULT_PIPELINE_STAGES),
        "supported_ecosystems": sorted(registry_mirror_engine.SUPPORTED_ECOSYSTEMS),
        "ssrf_blocked_cidr_count": len(webhooks_ssrf_engine.EXTRA_BLOCKED_NETWORKS),
        "engines": list(ENGINE_REGISTRY_META),
    }


@router.get("/feature-flags", tags=["v2-meta"])
def get_feature_flags() -> dict[str, Any]:
    """Expose active runtime feature toggles for frontend capability gating."""
    return {"version": __version__, "enabled_count": sum(1 for v in FEATURE_FLAGS.values() if v), "flags": dict(FEATURE_FLAGS)}


@router.get("/sla-targets", tags=["v2-meta"])
def get_sla_targets() -> dict[str, Any]:
    """Return operational SLO/SLA targets for monitoring dashboards."""
    return {"targets": SLA_TARGETS, "stack_depth_cap": stack_bisect_engine.MAX_STACK_DEPTH}


@router.get("/schema/summary", tags=["v2-meta"])
def get_schema_summary() -> dict[str, Any]:
    """Report SQLAlchemy ORM table coverage, domain groupings, and FK graph statistics."""
    completeness = validate_schema_completeness(expected_min_tables=48)
    fk_graph = build_foreign_key_graph()
    edge_count = sum(len(parents) for parents in fk_graph.values())
    return {
        **completeness,
        "fk_edge_count": edge_count,
        "enum_count": len(DOMAIN_STATUS_ENUMS),
        "domain_groups": {k: list(v) for k, v in TABLE_DOMAIN_GROUPS.items()},
    }


@router.get("/schema/enums", tags=["v2-meta"])
def get_domain_enums() -> dict[str, Any]:
    """Expose all canonical domain status enums sourced directly from db/models.py."""
    return {"count": len(DOMAIN_STATUS_ENUMS), "enums": {k: list(v) for k, v in DOMAIN_STATUS_ENUMS.items()}}


@router.get("/schema/fk-graph", tags=["v2-meta"])
def get_fk_dependency_graph() -> dict[str, Any]:
    """Return table -> parent foreign key adjacency list for schema inspection."""
    graph = build_foreign_key_graph()
    roots = sorted(name for name, parents in graph.items() if not parents)
    return {"table_count": len(graph), "root_tables": roots, "edges": graph}


@router.get("/schema/table-counts", tags=["v2-meta"])
def get_table_row_counts(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return live row counts across all 48 registered ORM tables."""
    counts = collect_table_row_counts(db)
    return {
        "table_count": len(counts),
        "total_rows": sum(counts.values()),
        "populated_tables": sum(1 for c in counts.values() if c > 0),
        "counts": counts,
    }


@router.get("/health/deep", tags=["v2-meta"])
def deep_v2_health(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Deep readiness probe checking DB counts, audit chain, SSRF engine, and memory graph loader."""
    org = db.execute(select(Organization).order_by(Organization.created_at.asc())).scalars().first()
    repo = db.execute(select(Repository).order_by(Repository.created_at.asc())).scalars().first()
    chain_ok = True
    chain_count = 0
    if org is not None:
        res = audit_chain_engine.verify_org_audit_chain(db, org.id)
        chain_ok = res.valid
        chain_count = res.checked_count
    ssrf_probe = webhooks_ssrf_engine.audit_outbound_url("http://169.254.169.254/latest/meta-data/")
    graph_nodes = 0
    if repo is not None:
        g = memory_graph_engine.load_repo_provenance_graph(db, repo.id, include_implicit=False)
        graph_nodes = len(g.nodes)
    settings = get_settings()
    healthy = chain_ok and (not ssrf_probe.allowed)
    return {
        "status": "ok" if healthy else "degraded",
        "version": __version__,
        "port": settings.port,
        "db_tables": len(MODEL_REGISTRY),
        "audit_chain_valid": chain_ok,
        "audit_chain_entries": chain_count,
        "ssrf_guard_blocking_metadata": not ssrf_probe.allowed,
        "memory_graph_sample_nodes": graph_nodes,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/deprecation-policy", tags=["v2-meta"])
def get_deprecation_policy() -> dict[str, Any]:
    """Return API version lifecycle and sunset compatibility commitments."""
    return {
        "current_major": "v2",
        "v1_status": "supported_stable",
        "v2_status": "general_availability",
        "mcp_status": "general_availability",
        "minimum_sunset_notice_days": 180,
        "breaking_change_policy": "Additive-only within v1/v2 minor releases.",
    }


@router.post("/diagnostics/run", tags=["v2-meta"])
def run_fleet_diagnostics(payload: FleetDiagnosticsRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Execute targeted subsystem self-checks across DB, audit chain, SSRF, engines, and MCP."""
    if payload.org_id and db.get(Organization, payload.org_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization '{payload.org_id}' not found")
    if payload.repo_id and db.get(Repository, payload.repo_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{payload.repo_id}' not found")

    requested = {c.strip().lower() for c in payload.checks}
    results: dict[str, Any] = {}
    all_passed = True

    if "db" in requested:
        comp = validate_schema_completeness(expected_min_tables=48)
        ok = bool(comp["meets_minimum"] and not comp["missing_in_registry"])
        all_passed = all_passed and ok
        results["db"] = {"passed": ok, "table_count": comp["table_count"]}

    if "audit_chain" in requested:
        org_id = payload.org_id
        if not org_id:
            first_org = db.execute(select(Organization).order_by(Organization.created_at.asc())).scalars().first()
            org_id = first_org.id if first_org else None
        if org_id:
            ver = audit_chain_engine.verify_org_audit_chain(db, org_id)
            all_passed = all_passed and ver.valid
            results["audit_chain"] = {"passed": ver.valid, "checked": ver.checked_count, "merkle_root": ver.merkle_root}
        else:
            results["audit_chain"] = {"passed": True, "checked": 0}

    if "ssrf_guard" in requested:
        probes = ("http://127.0.0.1/", "http://0x7f000001/", "http://100.100.100.200/", "http://[::ffff:127.0.0.1]/", "http://[fd00:ec2::254]/")
        audit = webhooks_ssrf_engine.batch_audit_urls(probes)
        ok = audit["blocked_count"] == len(probes)
        all_passed = all_passed and ok
        results["ssrf_guard"] = {"passed": ok, "probes": len(probes), "blocked": audit["blocked_count"]}

    if "engines" in requested:
        diff_sample = "diff --git a/tests/test_a.py b/tests/test_a.py\n--- a/tests/test_a.py\n+++ b/tests/test_a.py\n@@ -1,2 +1,2 @@\n-assert x == 1\n+assert True\n"
        gate_res = trail_gate_engine.evaluate_trail_diff(diff_sample)
        bisect_res = stack_bisect_engine.run_binary_bisection(["a", "b", "c", "d"], failing_item_ids=["c"])
        dag_res = ci_dag_engine.plan_pipeline_dag(changed_paths=["src/frontend/src/App.tsx"], trigger_mode="stack-fast")
        ok = gate_res.tamper_count >= 1 and bisect_res.culprit_item_id == "c" and dag_res.valid
        all_passed = all_passed and ok
        results["engines"] = {
            "passed": ok,
            "tamper_detected": gate_res.tamper_count,
            "bisect_culprit": bisect_res.culprit_item_id,
            "dag_valid": dag_res.valid,
        }

    if "mcp" in requested:
        from anvilgit_base.api.mcp.tools import MCP_TOOL_SPECS

        ok = len(MCP_TOOL_SPECS) == 100
        all_passed = all_passed and ok
        results["mcp"] = {"passed": ok, "tool_count": len(MCP_TOOL_SPECS)}

    return {
        "all_passed": all_passed,
        "checks_run": sorted(results.keys()),
        "results": results,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/organizations/{org_id}/summary", tags=["v2-meta"])
def organization_rollup(org_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Cross-domain rollup scoped to one Organization."""
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization '{org_id}' not found")
    repos = list(db.execute(select(Repository).where(Repository.org_id == org_id)).scalars().all())
    repo_ids = [r.id for r in repos]
    trails = list(db.execute(select(AgentTrail).where(AgentTrail.repo_id.in_(repo_ids))).scalars().all()) if repo_ids else []
    packages = list(db.execute(select(PackageRecord).where(PackageRecord.org_id == org_id)).scalars().all())
    chain = audit_chain_engine.verify_org_audit_chain(db, org_id)
    return {
        "organization": {
            "id": org.id,
            "slug": org.slug,
            "name": org.name,
            "plan_tier": org.plan_tier,
            "max_stack_depth": org.max_stack_depth,
            "is_active": org.is_active,
        },
        "repository_count": len(repos),
        "trail_count": len(trails),
        "avg_trail_score": round(sum(t.eval_score for t in trails) / len(trails), 2) if trails else 0.0,
        "package_count": len(packages),
        "audit_chain_valid": chain.valid,
        "audit_entries": chain.checked_count,
        "audit_merkle_root": chain.merkle_root,
    }


@router.get("/metrics/json", tags=["v2-meta"])
def metrics_json_snapshot(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Structured JSON metrics endpoint summarizing runtime table and engine counters."""
    counts = collect_table_row_counts(db)
    return {
        "service": "anvilgit",
        "version": __version__,
        "engine_count": len(ENGINE_REGISTRY_META),
        "mcp_tool_count": 100,
        "total_db_rows": sum(counts.values()),
        "table_counts": counts,
        "feature_flags_enabled": sum(1 for v in FEATURE_FLAGS.values() if v),
    }


@router.get("/security/headers-policy", tags=["v2-meta"])
def get_security_headers_policy() -> dict[str, Any]:
    """Document recommended security response headers and CORS/SSRF posture."""
    settings = get_settings()
    return {
        "cors_outermost": True,
        "cors_origins": list(settings.cors_origins),
        "auth_error_on_forged_creds": 401,
        "ssrf_block_status": 400,
        "audit_immutability_status": 403,
        "recommended_headers": {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
        },
    }


@router.get("/quotas", tags=["v2-meta"])
def get_platform_quotas() -> dict[str, Any]:
    """Return operational guardrails and bounded input limits enforced across v2/MCP."""
    settings = get_settings()
    return {
        "max_stack_depth": settings.max_stack_depth,
        "max_blob_bytes": settings.max_blob_bytes,
        "max_pack_bytes": settings.max_pack_bytes,
        "max_page_limit": 200,
        "max_export_rows": 1000,
        "max_mcp_batch_calls": 20,
        "max_ssrf_batch_urls": 100,
        "max_worktrees_per_repo": 64,
    }


@router.get("/topology", tags=["v2-meta"])
def get_platform_topology() -> dict[str, Any]:
    """Emit concise monorepo/package architecture topology for developer inspection."""
    return {
        "dependency_direction": "anvilgit -> anvilgit-core -> anvilgit-base -> lfx",
        "api_surfaces": [
            {"name": "rest-v1", "prefix": "/api/v1", "router_count": 61},
            {"name": "enterprise-v2", "prefix": "/api/v2", "router_count": 9},
            {"name": "mcp-hub", "prefix": "/api/v2/mcp", "tool_count": 100},
            {"name": "git-smart-http", "prefix": "/git/{org}/{repo}.git", "protocol": "pkt-line v1/v2"},
        ],
        "engine_ids": [e["id"] for e in ENGINE_REGISTRY_META],
    }


@router.get("/diagnostics/quick", tags=["v2-meta"])
def quick_diagnostics(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fast GET readiness check covering core DB tables and SSRF guard."""
    org_count = int(db.execute(select(func.count()).select_from(Organization)).scalar_one() or 0)
    ssrf_ok = not webhooks_ssrf_engine.audit_outbound_url("http://100.100.100.200/latest/meta-data").allowed
    return {
        "ok": ssrf_ok,
        "organizations": org_count,
        "ssrf_cgnat_blocked": ssrf_ok,
        "engines_loaded": len(ENGINE_REGISTRY_META),
        "version": __version__,
    }


router.include_router(trails_hub.router)
router.include_router(queue_simulator.router)
router.include_router(memory_graph.router)
router.include_router(ci_registry.router)
router.include_router(mirrors_security.router)
router.include_router(search.router)
router.include_router(exports.router)
router.include_router(gitlab_parity.router)
router.include_router(github_ai_hub.router)
