"""Native MCP resource registry, URI router, and live SQLAlchemy resource readers for AnvilGit."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines import audit_chain_engine as audit_eng
from anvilgit_base.api.utils.engines import ci_dag_engine as ci_eng
from anvilgit_base.api.utils.engines import memory_graph_engine as mg_eng
from anvilgit_base.api.utils.engines import registry_mirror_engine as reg_eng
from anvilgit_base.api.utils.engines import stack_bisect_engine as sb_eng
from anvilgit_base.api.utils.engines import tamper_detector_engine as tamper_eng
from anvilgit_base.api.utils.engines import trail_gate_engine as gate_eng
from anvilgit_base.api.utils.engines import webhooks_ssrf_engine as ssrf_eng
from anvilgit_base.db.models import (
    DOMAIN_STATUS_ENUMS,
    AgentSession,
    AgentTrail,
    AuditLog,
    BisectRun,
    Branch,
    BranchProtectionRule,
    CiRunner,
    CommitRecord,
    DiffStack,
    McpToolInvocation,
    MergeBatch,
    MergeQueueItem,
    Organization,
    PackageRecord,
    PipelineRun,
    RepoMirror,
    Repository,
    ReviewWaiver,
    SecretScanFinding,
    TamperFinding,
    WebhookEndpoint,
    Worktree,
    collect_table_row_counts,
)

URI_PREFIX = "anvilgit://"
_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._:@/-]+$")


@dataclass(frozen=True)
class McpResourceDescriptor:
    """Declarative descriptor for one MCP resource exposed by AnvilGit."""

    uri: str
    name: str
    description: str
    mime_type: str = "application/json"
    category: str = "platform"
    read_only: bool = True


MCP_RESOURCE_TEMPLATES: tuple[McpResourceDescriptor, ...] = (
    McpResourceDescriptor("anvilgit://platform/overview", "Platform Overview", "Live counts across all 38 AnvilGit ORM tables", category="platform"),
    McpResourceDescriptor("anvilgit://platform/enums", "Domain Status Enums", "All 19 canonical lifecycle and status enums from db/models.py", category="platform"),
    McpResourceDescriptor("anvilgit://platform/ssrf-vectors", "SSRF Defense Matrix", "Blocked CIDR networks, metadata hosts, suffixes, and encoding guards", category="security"),
    McpResourceDescriptor("anvilgit://platform/gate-policy", "Trail Gate Policy", "Rubric weights, branch tier thresholds, and FSM transitions", category="trails"),
    McpResourceDescriptor("anvilgit://platform/tamper-rules", "Tamper Rule Catalog", "All assertion-tamper detection rules with severities and remediations", category="trails"),
    McpResourceDescriptor("anvilgit://platform/dag-defaults", "CI DAG Defaults", "Default selective CI pipeline stages and critical escalation paths", category="ci"),
    McpResourceDescriptor("anvilgit://organizations", "Organizations", "All registered AnvilGit organizations", category="identity"),
    McpResourceDescriptor("anvilgit://repositories", "Repositories", "All hosted Git repositories with default branches and object formats", category="git"),
    McpResourceDescriptor("anvilgit://repositories/{repo_id}/branches", "Repository Branches", "Branch heads, protection flags, and ahead/behind counts", category="git"),
    McpResourceDescriptor("anvilgit://repositories/{repo_id}/commits", "Repository Commits", "Recent commit records with Change-Id trailers and diff stats", category="git"),
    McpResourceDescriptor("anvilgit://repositories/{repo_id}/protection", "Branch Protection Rules", "Active protection rules, eval score floors, and tamper guards", category="git"),
    McpResourceDescriptor("anvilgit://repositories/{repo_id}/worktrees", "Agent Worktrees", "Isolated agent worktree leases and lock statuses", category="git"),
    McpResourceDescriptor("anvilgit://repositories/{repo_id}/graph/mermaid", "Provenance Mermaid Graph", "Mermaid flowchart export of SHA-session-trail provenance", mime_type="text/plain", category="memory"),
    McpResourceDescriptor("anvilgit://repositories/{repo_id}/graph/stats", "Provenance Graph Stats", "Graph density, node/relation counts, and PageRank hubs", category="memory"),
    McpResourceDescriptor("anvilgit://trails", "Agent Trails", "All deterministic agent review trails sorted by recency", category="trails"),
    McpResourceDescriptor("anvilgit://trails/{trail_id}/dossier", "Trail Dossier", "Detailed trail metadata, findings, waivers, and gate preview", category="trails"),
    McpResourceDescriptor("anvilgit://trails/{trail_id}/sarif", "Trail SARIF Report", "SARIF 2.1.0 report generated from trail unified diff", category="trails"),
    McpResourceDescriptor("anvilgit://tamper-findings", "Tamper Findings", "Open and resolved assertion-tamper findings", category="trails"),
    McpResourceDescriptor("anvilgit://waivers", "Review Waivers", "Pending and decided trail review waivers", category="trails"),
    McpResourceDescriptor("anvilgit://stacks", "Diff Stacks", "Stacked diffs with depth compliance against MAX_STACK_DEPTH=5", category="queue"),
    McpResourceDescriptor("anvilgit://stacks/{stack_id}/health", "Stack Health", "Ordered stack layers, CI readiness, and rebase cascade preview", category="queue"),
    McpResourceDescriptor("anvilgit://merge-queue", "Merge Queue", "Ordered speculative merge queue items and lock tokens", category="queue"),
    McpResourceDescriptor("anvilgit://merge-batches", "Merge Batches", "bors-ng speculative batch history and bisect depths", category="queue"),
    McpResourceDescriptor("anvilgit://bisect-runs", "Bisect Runs", "Binary bisection culprit isolation traces", category="queue"),
    McpResourceDescriptor("anvilgit://ci/runners", "CI Runners", "Runner fleet capacity, CPU/memory, and job load", category="ci"),
    McpResourceDescriptor("anvilgit://ci/pipelines", "Pipeline Runs", "Recent selective and merge-queue CI pipeline runs", category="ci"),
    McpResourceDescriptor("anvilgit://registry/packages", "Packages", "Multi-ecosystem package registry catalog and download totals", category="registry"),
    McpResourceDescriptor("anvilgit://mirrors", "Repository Mirrors", "Configured remote mirrors with SLA health bands", category="security"),
    McpResourceDescriptor("anvilgit://secrets", "Secret Scan Findings", "Prioritized secret and entropy findings", category="security"),
    McpResourceDescriptor("anvilgit://webhooks", "Webhook Endpoints", "Registered outbound webhook destinations and breaker states", category="security"),
    McpResourceDescriptor("anvilgit://audit/verify", "Audit Chain Integrity", "Live SHA-256 hash-chain verification and Merkle root", category="security"),
    McpResourceDescriptor("anvilgit://audit/recent", "Recent Audit Entries", "Latest immutable SHA-256 chained audit log rows", category="security"),
    McpResourceDescriptor("anvilgit://sessions", "Agent Sessions", "AI coding agent sessions with token and cost metrics", category="memory"),
    McpResourceDescriptor("anvilgit://mcp/invocations", "MCP Invocation Log", "Recent MCP tool executions recorded in DB", category="mcp"),
)


def list_mcp_resources(
    db: Session | None = None,
    *,
    category: str | None = None,
    include_dynamic_instances: bool = False,
) -> list[dict[str, Any]]:
    """List static MCP resource templates and optionally append live DB instance URIs."""
    cat_filter = category.strip().lower() if category else None
    items = [
        asdict(desc)
        for desc in MCP_RESOURCE_TEMPLATES
        if not cat_filter or desc.category.lower() == cat_filter
    ]
    if include_dynamic_instances and db is not None:
        for repo in db.execute(select(Repository).limit(10)).scalars().all():
            if not cat_filter or cat_filter in ("git", "memory"):
                items.append(
                    {
                        "uri": f"anvilgit://repositories/{repo.id}/graph/stats",
                        "name": f"Graph Stats: {repo.slug}",
                        "description": f"Live provenance stats for repository {repo.slug}",
                        "mime_type": "application/json",
                        "category": "memory",
                        "read_only": True,
                    }
                )
        for trail in db.execute(select(AgentTrail).order_by(desc(AgentTrail.updated_at)).limit(10)).scalars().all():
            if not cat_filter or cat_filter == "trails":
                items.append(
                    {
                        "uri": f"anvilgit://trails/{trail.id}/dossier",
                        "name": f"Trail {trail.trail_code}",
                        "description": trail.title,
                        "mime_type": "application/json",
                        "category": "trails",
                        "read_only": True,
                    }
                )
    return items


def _read_platform_overview(db: Session) -> dict[str, Any]:
    counts = collect_table_row_counts(db)
    return {"table_count": len(counts), "total_rows": sum(counts.values()), "counts": counts}


def _read_gate_policy(_db: Session) -> dict[str, Any]:
    return {
        "engine_version": gate_eng.ENGINE_VERSION,
        "rubric_weights": {k: float(v) for k, v in gate_eng.RUBRIC_WEIGHTS.items()},
        "lifecycle_transitions": {k: sorted(v) for k, v in gate_eng.TRAIL_LIFECYCLE_TRANSITIONS.items()},
    }


def _read_organizations(db: Session) -> dict[str, Any]:
    rows = db.execute(select(Organization)).scalars().all()
    return {
        "count": len(rows),
        "items": [{"id": o.id, "slug": o.slug, "name": o.name, "plan_tier": o.plan_tier, "max_stack_depth": o.max_stack_depth} for o in rows],
    }


def _read_repositories(db: Session) -> dict[str, Any]:
    rows = db.execute(select(Repository)).scalars().all()
    return {
        "count": len(rows),
        "items": [
            {"id": r.id, "org_id": r.org_id, "slug": r.slug, "name": r.name, "default_branch": r.default_branch, "object_format": r.object_format, "language": r.language}
            for r in rows
        ],
    }


def _read_trails(db: Session) -> dict[str, Any]:
    rows = db.execute(select(AgentTrail).order_by(desc(AgentTrail.updated_at)).limit(50)).scalars().all()
    return {
        "count": len(rows),
        "items": [
            {"id": t.id, "trail_code": t.trail_code, "title": t.title, "status": t.status, "gate_decision": t.gate_decision, "eval_score": t.eval_score, "tamper_count": t.tamper_count}
            for t in rows
        ],
    }


def _read_tamper_findings(db: Session) -> dict[str, Any]:
    rows = db.execute(select(TamperFinding).limit(100)).scalars().all()
    return {
        "count": len(rows),
        "items": [{"id": f.id, "trail_id": f.trail_id, "rule_id": f.rule_id, "severity": f.severity, "file_path": f.file_path, "lineno": f.lineno, "status": f.status} for f in rows],
    }


def _read_waivers(db: Session) -> dict[str, Any]:
    rows = db.execute(select(ReviewWaiver).limit(100)).scalars().all()
    return {
        "count": len(rows),
        "items": [{"id": w.id, "trail_id": w.trail_id, "waiver_type": w.waiver_type, "status": w.status, "justification": w.justification} for w in rows],
    }


def _read_stacks(db: Session) -> dict[str, Any]:
    rows = db.execute(select(DiffStack).limit(100)).scalars().all()
    return {
        "count": len(rows),
        "max_stack_depth": sb_eng.MAX_STACK_DEPTH,
        "items": [{"id": s.id, "stack_code": s.stack_code, "title": s.title, "depth": s.depth, "max_depth": s.max_depth, "status": s.status} for s in rows],
    }


def _read_merge_queue(db: Session) -> dict[str, Any]:
    rows = db.execute(select(MergeQueueItem).order_by(MergeQueueItem.position.asc()).limit(100)).scalars().all()
    return {
        "count": len(rows),
        "items": [
            {"id": q.id, "trail_id": q.trail_id, "status": q.status, "position": q.position, "priority": q.priority, "is_culprit": q.is_culprit, "lock_token": sb_eng.compute_queue_lock_token(q)}
            for q in rows
        ],
    }


def _read_merge_batches(db: Session) -> dict[str, Any]:
    rows = db.execute(select(MergeBatch).order_by(desc(MergeBatch.created_at)).limit(50)).scalars().all()
    return {
        "count": len(rows),
        "items": [{"id": b.id, "batch_code": b.batch_code, "target_branch": b.target_branch, "status": b.status, "item_count": b.item_count, "bisect_depth": b.bisect_depth} for b in rows],
    }


def _read_bisect_runs(db: Session) -> dict[str, Any]:
    rows = db.execute(select(BisectRun).order_by(desc(BisectRun.created_at)).limit(50)).scalars().all()
    return {
        "count": len(rows),
        "items": [{"id": r.id, "batch_id": r.batch_id, "bisect_code": r.bisect_code, "status": r.status, "iterations": r.iterations, "culprit_item_id": r.culprit_item_id} for r in rows],
    }


def _read_ci_runners(db: Session) -> dict[str, Any]:
    rows = list(db.execute(select(CiRunner)).scalars().all())
    summary = ci_eng.compute_runner_fleet_capacity(rows)
    summary["items"] = [{"id": r.id, "name": r.name, "status": r.status, "cpu_cores": r.cpu_cores, "memory_mb": r.memory_mb, "active_jobs": r.active_jobs} for r in rows]
    return summary


def _read_ci_pipelines(db: Session) -> dict[str, Any]:
    rows = db.execute(select(PipelineRun).order_by(desc(PipelineRun.created_at)).limit(50)).scalars().all()
    return {
        "count": len(rows),
        "items": [{"id": p.id, "run_code": p.run_code, "trigger_mode": p.trigger_mode, "branch_name": p.branch_name, "status": p.status, "duration_seconds": p.duration_seconds} for p in rows],
    }


def _read_registry_packages(db: Session) -> dict[str, Any]:
    rows = db.execute(select(PackageRecord).order_by(desc(PackageRecord.download_count)).limit(100)).scalars().all()
    return {
        "count": len(rows),
        "items": [reg_eng.build_registry_coordinate(p) for p in rows],
    }


def _read_mirrors(db: Session) -> dict[str, Any]:
    rows = db.execute(select(RepoMirror).limit(100)).scalars().all()
    return {
        "count": len(rows),
        "items": [{**reg_eng.evaluate_mirror_sla(m), "remote_url": m.remote_url} for m in rows],
    }


def _read_secrets(db: Session) -> dict[str, Any]:
    rows = list(db.execute(select(SecretScanFinding).limit(100)).scalars().all())
    return ssrf_eng.summarize_secret_scan_triage(rows)


def _read_webhooks(db: Session) -> dict[str, Any]:
    rows = db.execute(select(WebhookEndpoint).limit(100)).scalars().all()
    return {
        "count": len(rows),
        "items": [
            {
                "id": w.id,
                "name": w.name,
                "target_url": w.target_url,
                "is_active": w.is_active,
                "failure_count": w.failure_count,
                "breaker": ssrf_eng.evaluate_circuit_breaker(w.failure_count),
            }
            for w in rows
        ],
    }


def _read_audit_verify(db: Session) -> dict[str, Any]:
    org = db.execute(select(Organization).order_by(Organization.created_at.asc())).scalars().first()
    if org is None:
        return {"valid": True, "checked_count": 0, "merkle_root": audit_eng.GENESIS_HASH}
    return audit_eng.verify_org_audit_chain(db, org.id).to_dict()


def _read_audit_recent(db: Session) -> dict[str, Any]:
    rows = db.execute(select(AuditLog).order_by(desc(AuditLog.sequence)).limit(40)).scalars().all()
    return {
        "count": len(rows),
        "items": [
            {"sequence": r.sequence, "actor_label": r.actor_label, "action": r.action, "resource_type": r.resource_type, "resource_id": r.resource_id, "entry_hash": r.entry_hash}
            for r in rows
        ],
    }


def _read_sessions(db: Session) -> dict[str, Any]:
    rows = db.execute(select(AgentSession).order_by(desc(AgentSession.started_at)).limit(50)).scalars().all()
    return {
        "count": len(rows),
        "items": [{"id": s.id, "agent_name": s.agent_name, "agent_kind": s.agent_kind, "model_name": s.model_name, "status": s.status, "token_count": s.token_count, "cost_usd": s.cost_usd} for s in rows],
    }


def _read_mcp_invocations(db: Session) -> dict[str, Any]:
    rows = db.execute(select(McpToolInvocation).order_by(desc(McpToolInvocation.invoked_at)).limit(50)).scalars().all()
    return {
        "count": len(rows),
        "items": [{"id": m.id, "tool_name": m.tool_name, "status": m.status, "duration_ms": m.duration_ms, "invoked_at": m.invoked_at.isoformat() if m.invoked_at else None} for m in rows],
    }


STATIC_HANDLERS: dict[str, Callable[[Session], dict[str, Any]]] = {
    "anvilgit://platform/overview": _read_platform_overview,
    "anvilgit://platform/enums": lambda _db: {"count": len(DOMAIN_STATUS_ENUMS), "enums": {k: list(v) for k, v in DOMAIN_STATUS_ENUMS.items()}},
    "anvilgit://platform/ssrf-vectors": lambda _db: ssrf_eng.list_ssrf_defense_vectors(),
    "anvilgit://platform/gate-policy": _read_gate_policy,
    "anvilgit://platform/tamper-rules": lambda _db: {"rules": tamper_eng.list_rule_catalog()},
    "anvilgit://platform/dag-defaults": lambda _db: {"stages": list(ci_eng.DEFAULT_PIPELINE_STAGES), "trigger_modes": sorted(ci_eng.TRIGGER_MODES)},
    "anvilgit://organizations": _read_organizations,
    "anvilgit://repositories": _read_repositories,
    "anvilgit://trails": _read_trails,
    "anvilgit://tamper-findings": _read_tamper_findings,
    "anvilgit://waivers": _read_waivers,
    "anvilgit://stacks": _read_stacks,
    "anvilgit://merge-queue": _read_merge_queue,
    "anvilgit://merge-batches": _read_merge_batches,
    "anvilgit://bisect-runs": _read_bisect_runs,
    "anvilgit://ci/runners": _read_ci_runners,
    "anvilgit://ci/pipelines": _read_ci_pipelines,
    "anvilgit://registry/packages": _read_registry_packages,
    "anvilgit://mirrors": _read_mirrors,
    "anvilgit://secrets": _read_secrets,
    "anvilgit://webhooks": _read_webhooks,
    "anvilgit://audit/verify": _read_audit_verify,
    "anvilgit://audit/recent": _read_audit_recent,
    "anvilgit://sessions": _read_sessions,
    "anvilgit://mcp/invocations": _read_mcp_invocations,
}


def _resolve_dynamic_resource(db: Session, uri: str) -> tuple[bool, str, Any]:
    path = uri[len(URI_PREFIX) :]
    parts = path.split("/")
    if len(parts) == 3 and parts[0] == "repositories":
        repo_id, leaf = parts[1], parts[2]
        repo = db.get(Repository, repo_id)
        if repo is None:
            return False, "application/json", {"error": f"Repository '{repo_id}' not found"}
        if leaf == "branches":
            rows = db.execute(select(Branch).where(Branch.repo_id == repo.id)).scalars().all()
            return True, "application/json", {"repo_id": repo.id, "items": [{"name": b.name, "head_sha": b.head_sha, "is_default": b.is_default, "is_protected": b.is_protected} for b in rows]}
        if leaf == "commits":
            rows = db.execute(select(CommitRecord).where(CommitRecord.repo_id == repo.id).order_by(desc(CommitRecord.authored_at)).limit(40)).scalars().all()
            return True, "application/json", {"repo_id": repo.id, "items": [{"sha": c.sha, "subject": c.subject, "author": c.author_name, "change_id": c.change_id} for c in rows]}
        if leaf == "protection":
            rows = db.execute(select(BranchProtectionRule).where(BranchProtectionRule.repo_id == repo.id)).scalars().all()
            return True, "application/json", {"repo_id": repo.id, "items": [{"pattern": p.pattern, "min_eval_score": p.min_eval_score, "block_assertion_tamper": p.block_assertion_tamper, "block_force_push": p.block_force_push} for p in rows]}
        if leaf == "worktrees":
            rows = db.execute(select(Worktree).where(Worktree.repo_id == repo.id)).scalars().all()
            return True, "application/json", {"repo_id": repo.id, "items": [{"worktree_key": w.worktree_key, "branch_name": w.branch_name, "agent_id": w.agent_id, "status": w.status, "is_locked": w.is_locked} for w in rows]}
    if len(parts) == 4 and parts[0] == "repositories" and parts[2] == "graph":
        repo_id, leaf = parts[1], parts[3]
        repo = db.get(Repository, repo_id)
        if repo is None:
            return False, "application/json", {"error": f"Repository '{repo_id}' not found"}
        graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
        if leaf == "mermaid":
            return True, "text/plain", mg_eng.export_graph_mermaid(graph)
        if leaf == "stats":
            return True, "application/json", mg_eng.summarize_graph_stats(graph)
    if len(parts) == 3 and parts[0] == "trails":
        trail_id, leaf = parts[1], parts[2]
        trail = db.get(AgentTrail, trail_id)
        if trail is None:
            return False, "application/json", {"error": f"AgentTrail '{trail_id}' not found"}
        if leaf == "dossier":
            res, _ = gate_eng.evaluate_and_persist_trail(db, trail, persist=False)
            return True, "application/json", {"trail_id": trail.id, "trail_code": trail.trail_code, "title": trail.title, "status": trail.status, "gate_preview": res.to_dict()}
        if leaf == "sarif":
            rep = tamper_eng.scan_diff_for_tampers(trail.diff_text or "")
            return True, "application/json", tamper_eng.export_findings_sarif(rep)
    if len(parts) == 3 and parts[0] == "stacks" and parts[2] == "health":
        stack = db.get(DiffStack, parts[1])
        if stack is None:
            return False, "application/json", {"error": f"DiffStack '{parts[1]}' not found"}
        return True, "application/json", sb_eng.build_stack_health_report(db, stack)
    return False, "application/json", {"error": f"Unknown MCP resource URI '{uri}'"}


def read_mcp_resource(db: Session, uri: str) -> dict[str, Any]:
    """Read a static or parameterized anvilgit:// MCP resource safely."""
    clean = (uri or "").strip()
    if not clean.startswith(URI_PREFIX) or ".." in clean or "\\" in clean:
        return {"found": False, "uri": clean, "error": "Invalid resource URI scheme or traversal detected", "status_code": 400}
    tail = clean[len(URI_PREFIX) :]
    if not _SAFE_SEGMENT_RE.match(tail):
        return {"found": False, "uri": clean, "error": "Resource URI contains forbidden characters", "status_code": 400}

    handler = STATIC_HANDLERS.get(clean)
    if handler is not None:
        data = handler(db)
        return {
            "found": True,
            "uri": clean,
            "mime_type": "application/json",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "contents": [{"uri": clean, "mimeType": "application/json", "text": json.dumps(data, default=str)}],
            "data": data,
            "status_code": 200,
        }

    ok, mime, payload = _resolve_dynamic_resource(db, clean)
    if not ok:
        return {"found": False, "uri": clean, "error": payload.get("error", "Not found"), "status_code": 404}
    text_repr = payload if isinstance(payload, str) else json.dumps(payload, default=str)
    return {
        "found": True,
        "uri": clean,
        "mime_type": mime,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "contents": [{"uri": clean, "mimeType": mime, "text": text_repr}],
        "data": payload,
        "status_code": 200,
    }


def validate_resource_uri(uri: str) -> dict[str, Any]:
    """Validate syntax and safety of an MCP resource URI without executing DB reads."""
    clean = (uri or "").strip()
    if not clean.startswith(URI_PREFIX):
        return {"valid": False, "reason": "URI must start with anvilgit://"}
    if ".." in clean or "\\" in clean:
        return {"valid": False, "reason": "Path traversal characters blocked"}
    if not _SAFE_SEGMENT_RE.match(clean[len(URI_PREFIX) :]):
        return {"valid": False, "reason": "Disallowed characters in URI"}
    return {"valid": True, "uri": clean, "is_static": clean in STATIC_HANDLERS}


def resource_catalog_summary() -> dict[str, Any]:
    """Summarize MCP resource template count grouped by category."""
    by_cat: dict[str, int] = {}
    for desc_item in MCP_RESOURCE_TEMPLATES:
        by_cat[desc_item.category] = by_cat.get(desc_item.category, 0) + 1
    return {
        "total_templates": len(MCP_RESOURCE_TEMPLATES),
        "static_count": len(STATIC_HANDLERS),
        "parameterized_count": len(MCP_RESOURCE_TEMPLATES) - len(STATIC_HANDLERS),
        "by_category": by_cat,
    }


def list_resource_categories() -> list[dict[str, Any]]:
    """Return sorted MCP resource categories with template counts and sample URIs."""
    grouped: dict[str, list[str]] = {}
    for item in MCP_RESOURCE_TEMPLATES:
        grouped.setdefault(item.category, []).append(item.uri)
    return [
        {"category": cat, "count": len(uris), "sample_uris": uris[:5]}
        for cat, uris in sorted(grouped.items())
    ]


def search_mcp_resources(query: str = "", *, category: str | None = None, mime_type: str | None = None) -> list[dict[str, Any]]:
    """Search MCP resource templates by URI, name, description, category, or MIME type."""
    needle = (query or "").strip().lower()
    cat_f = category.strip().lower() if category else None
    mime_f = mime_type.strip().lower() if mime_type else None
    matches: list[dict[str, Any]] = []
    for item in MCP_RESOURCE_TEMPLATES:
        if cat_f and item.category.lower() != cat_f:
            continue
        if mime_f and item.mime_type.lower() != mime_f:
            continue
        haystack = f"{item.uri} {item.name} {item.description} {item.category}".lower()
        if needle and needle not in haystack:
            continue
        matches.append(asdict(item))
    return matches


def batch_read_resources(db: Session, uris: list[str]) -> dict[str, Any]:
    """Read up to 15 MCP resource URIs in a single request collecting partial errors."""
    bounded = uris[:15]
    results: list[dict[str, Any]] = []
    errors = 0
    for uri in bounded:
        outcome = read_mcp_resource(db, uri)
        if not outcome.get("found"):
            errors += 1
        results.append(outcome)
    return {
        "requested": len(bounded),
        "ok_count": len(bounded) - errors,
        "error_count": errors,
        "results": results,
    }


def expand_resource_examples(db: Session) -> list[dict[str, str]]:
    """Populate concrete example URIs for parameterized templates using seeded rows."""
    repo = db.execute(select(Repository).order_by(Repository.created_at.asc())).scalars().first()
    trail = db.execute(select(AgentTrail).order_by(desc(AgentTrail.updated_at))).scalars().first()
    stack = db.execute(select(DiffStack).order_by(DiffStack.created_at.asc())).scalars().first()
    examples: list[dict[str, str]] = []
    if repo is not None:
        examples.extend(
            [
                {"template": "anvilgit://repositories/{repo_id}/branches", "example": f"anvilgit://repositories/{repo.id}/branches"},
                {"template": "anvilgit://repositories/{repo_id}/commits", "example": f"anvilgit://repositories/{repo.id}/commits"},
                {"template": "anvilgit://repositories/{repo_id}/graph/mermaid", "example": f"anvilgit://repositories/{repo.id}/graph/mermaid"},
                {"template": "anvilgit://repositories/{repo_id}/graph/stats", "example": f"anvilgit://repositories/{repo.id}/graph/stats"},
            ]
        )
    if trail is not None:
        examples.extend(
            [
                {"template": "anvilgit://trails/{trail_id}/dossier", "example": f"anvilgit://trails/{trail.id}/dossier"},
                {"template": "anvilgit://trails/{trail_id}/sarif", "example": f"anvilgit://trails/{trail.id}/sarif"},
            ]
        )
    if stack is not None:
        examples.append({"template": "anvilgit://stacks/{stack_id}/health", "example": f"anvilgit://stacks/{stack.id}/health"})
    return examples
