"""Native 100-tool MCP tool catalog and real execution dispatch backed by SQLAlchemy and AnvilGit engines."""

from __future__ import annotations

import hashlib
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from anvilgit_base.api.mcp.tools_github_ai import (
    build_github_ai_mcp_handlers,
    build_github_ai_mcp_specs,
)
from anvilgit_base.api.utils.engines import audit_chain_engine as audit_eng
from anvilgit_base.api.utils.engines import ci_dag_engine as ci_eng
from anvilgit_base.api.utils.engines import duo_agent_flow_engine as flow_eng
from anvilgit_base.api.utils.engines import gitlab_ci_parser_engine as gl_ci_eng
from anvilgit_base.api.utils.engines import issue_board_engine as board_eng
from anvilgit_base.api.utils.engines import memory_graph_engine as mg_eng
from anvilgit_base.api.utils.engines import merge_train_engine as train_eng
from anvilgit_base.api.utils.engines import registry_mirror_engine as reg_eng
from anvilgit_base.api.utils.engines import stack_bisect_engine as sb_eng
from anvilgit_base.api.utils.engines import tamper_detector_engine as tamper_eng
from anvilgit_base.api.utils.engines import trail_gate_engine as gate_eng
from anvilgit_base.api.utils.engines import webhooks_ssrf_engine as ssrf_eng
from anvilgit_base.db.models import (
    DOMAIN_STATUS_ENUMS,
    AgentFlowRun,
    AgentSession,
    AgentTrail,
    ApiKey,
    ArtifactRecord,
    AuditLog,
    Branch,
    BranchProtectionRule,
    CiRunner,
    CodeSnippet,
    CommitRecord,
    ContainerHelmArtifact,
    DiffStack,
    EpicRecord,
    GitTag,
    IssueBoard,
    IssueItem,
    McpToolInvocation,
    MemoryEdge,
    MergeQueueItem,
    MergeTrainCar,
    Organization,
    PackageRecord,
    PackageVersion,
    PipelineJob,
    PipelineRun,
    ProjectMilestone,
    RepoMirror,
    Repository,
    ReviewWaiver,
    RoleAssignment,
    SecretScanFinding,
    StackLayer,
    User,
    WebhookEndpoint,
    WikiPage,
    Worktree,
    collect_table_row_counts,
    validate_schema_completeness,
)
from anvilgit_base.git_core.diff_blame import (
    calculate_edit_radius,
    compute_diff_fingerprint,
    extract_touched_symbols,
    summarize_diff_stats,
)
from anvilgit_base.git_core.hook_guard import scan_content_secrets


@dataclass(frozen=True)
class McpToolSpec:
    """Declarative metadata and JSON Schema for one AnvilGit MCP tool."""

    name: str
    category: str
    description: str
    risk_tier: str
    read_only: bool
    input_schema: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _obj_schema(props: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": props}
    if required:
        schema["required"] = list(required)
    return schema


MCP_TOOL_SPECS: tuple[McpToolSpec, ...] = (
    # 1. Identity & Platform (8)
    McpToolSpec("list_orgs", "identity", "List all AnvilGit organizations and stack depth limits", "low", True, _obj_schema({"limit": {"type": "integer"}})),
    McpToolSpec("get_org_summary", "identity", "Summarize repositories, trails, and audit integrity for an org", "low", True, _obj_schema({"org_id": {"type": "string"}})),
    McpToolSpec("list_users", "identity", "List organization users without exposing password hashes", "low", True, _obj_schema({"org_id": {"type": "string"}, "limit": {"type": "integer"}})),
    McpToolSpec("list_role_assignments", "identity", "List scoped RBAC role grants", "low", True, _obj_schema({"org_id": {"type": "string"}, "user_id": {"type": "string"}})),
    McpToolSpec("list_api_keys", "identity", "List API key prefixes, scopes, and revocation states", "medium", True, _obj_schema({"org_id": {"type": "string"}})),
    McpToolSpec("check_schema_health", "identity", "Validate ORM table registry and live table counts", "low", True, _obj_schema({})),
    McpToolSpec("get_domain_enums", "identity", "Return all 19 canonical domain lifecycle status enums", "low", True, _obj_schema({})),
    McpToolSpec("get_platform_kpis", "identity", "Aggregate executive platform KPIs across all domains", "low", True, _obj_schema({})),
    # 2. Git Core (8)
    McpToolSpec("list_repos", "git", "List hosted repositories with branch and object format metadata", "low", True, _obj_schema({"org_id": {"type": "string"}, "limit": {"type": "integer"}})),
    McpToolSpec("get_repo", "git", "Fetch single repository details by ID or slug", "low", True, _obj_schema({"repo_id": {"type": "string"}, "slug": {"type": "string"}})),
    McpToolSpec("list_branches", "git", "List branches, head SHAs, and protection flags", "low", True, _obj_schema({"repo_id": {"type": "string"}})),
    McpToolSpec("list_commits", "git", "List recent commits with Change-Id trailers and diff stats", "low", True, _obj_schema({"repo_id": {"type": "string"}, "limit": {"type": "integer"}})),
    McpToolSpec("list_tags", "git", "List annotated and lightweight Git release tags", "low", True, _obj_schema({"repo_id": {"type": "string"}})),
    McpToolSpec("list_worktrees", "git", "List isolated agent worktrees, leases, and lock state", "low", True, _obj_schema({"repo_id": {"type": "string"}})),
    McpToolSpec("list_protection_rules", "git", "List branch protection rules and minimum eval score floors", "low", True, _obj_schema({"repo_id": {"type": "string"}})),
    McpToolSpec("inspect_diff_stats", "git", "Compute churn stats, symbols, edit radius, and SHA-256 fingerprint of a diff", "low", True, _obj_schema({"diff_text": {"type": "string"}, "declared_globs": {"type": "array"}})),
    # 3. Agent Trails & Tamper Detection (8)
    McpToolSpec("list_trails", "trails", "List AgentTrails filtered by repo or status", "low", True, _obj_schema({"repo_id": {"type": "string"}, "status": {"type": "string"}, "limit": {"type": "integer"}})),
    McpToolSpec("get_trail", "trails", "Fetch one AgentTrail record by ID or trail_code", "low", True, _obj_schema({"trail_id": {"type": "string"}, "trail_code": {"type": "string"}})),
    McpToolSpec("evaluate_trail_gate", "trails", "Run deterministic multi-axis Agent Trail Gate scoring on diff or trail", "medium", False, _obj_schema({"trail_id": {"type": "string"}, "diff_text": {"type": "string"}, "target_branch": {"type": "string"}, "persist": {"type": "boolean"}})),
    McpToolSpec("scan_diff_tampers", "trails", "Scan unified diff for removed assertions, skips, and tautologies", "low", True, _obj_schema({"trail_id": {"type": "string"}, "diff_text": {"type": "string"}, "emit_sarif": {"type": "boolean"}})),
    McpToolSpec("compare_python_test_ast", "trails", "Compare old/new Python test source AST for assertion stripping", "low", True, _obj_schema({"old_source": {"type": "string"}, "new_source": {"type": "string"}})),
    McpToolSpec("simulate_gate_thresholds", "trails", "Sweep candidate min_eval_score thresholds against a diff", "low", True, _obj_schema({"diff_text": {"type": "string"}, "thresholds": {"type": "array"}})),
    McpToolSpec("list_waivers", "trails", "List pending and decided review waivers", "low", True, _obj_schema({"status": {"type": "string"}})),
    McpToolSpec("check_waiver_eligibility", "trails", "Check policy eligibility to waive blocking findings", "low", True, _obj_schema({"diff_text": {"type": "string"}, "waiver_type": {"type": "string"}, "approver_role": {"type": "string"}, "justification": {"type": "string"}})),
    # 4. Stacks & Merge Queue (8)
    McpToolSpec("list_stacks", "stacks_queue", "List DiffStacks with depth compliance flags", "low", True, _obj_schema({"repo_id": {"type": "string"}})),
    McpToolSpec("get_stack_health", "stacks_queue", "Inspect ordered StackLayers, CI state, and rebase cascade", "low", True, _obj_schema({"stack_id": {"type": "string"}})),
    McpToolSpec("check_stack_depth", "stacks_queue", "Validate projected layer count against MAX_STACK_DEPTH=5", "low", True, _obj_schema({"current_layers": {"type": "integer"}, "adding": {"type": "integer"}})),
    McpToolSpec("plan_stack_rebase", "stacks_queue", "Generate top-down rebase steps preserving Change-Ids", "low", True, _obj_schema({"stack_id": {"type": "string"}, "new_base_sha": {"type": "string"}})),
    McpToolSpec("list_merge_queue", "stacks_queue", "List MergeQueueItems with optimistic lock tokens", "low", True, _obj_schema({"repo_id": {"type": "string"}})),
    McpToolSpec("plan_speculative_batch", "stacks_queue", "Assemble ordered bors-ng speculative batch preview", "low", True, _obj_schema({"repo_id": {"type": "string"}, "max_batch_size": {"type": "integer"}})),
    McpToolSpec("simulate_queue_throughput", "stacks_queue", "Simulate CI minutes saved by speculative merge batching", "low", True, _obj_schema({"repo_id": {"type": "string"}, "batch_size": {"type": "integer"}})),
    McpToolSpec("run_binary_bisect", "stacks_queue", "Isolate culprit item via binary bisection over [left, right]", "low", True, _obj_schema({"item_ids": {"type": "array"}, "failing_item_ids": {"type": "array"}})),
    # 5. Provenance Memory Graph (8)
    McpToolSpec("list_agent_sessions", "memory", "List AI coding agent sessions with tokens and costs", "low", True, _obj_schema({"repo_id": {"type": "string"}, "limit": {"type": "integer"}})),
    McpToolSpec("list_memory_edges", "memory", "List explicit SHA/session/trail provenance edges", "low", True, _obj_schema({"repo_id": {"type": "string"}, "limit": {"type": "integer"}})),
    McpToolSpec("get_graph_stats", "memory", "Compute graph density, node counts, and top PageRank hubs", "low", True, _obj_schema({"repo_id": {"type": "string"}})),
    McpToolSpec("extract_subgraph", "memory", "Extract k-hop ego subgraph around a provenance node", "low", True, _obj_schema({"repo_id": {"type": "string"}, "root_type": {"type": "string"}, "root_id": {"type": "string"}, "depth": {"type": "integer"}})),
    McpToolSpec("find_shortest_path", "memory", "Compute BFS shortest provenance path between two nodes", "low", True, _obj_schema({"repo_id": {"type": "string"}, "source_type": {"type": "string"}, "source_id": {"type": "string"}, "target_type": {"type": "string"}, "target_id": {"type": "string"}})),
    McpToolSpec("compute_blast_radius", "memory", "Estimate downstream impact of touching a commit or trail", "low", True, _obj_schema({"repo_id": {"type": "string"}, "target_type": {"type": "string"}, "target_id": {"type": "string"}, "max_depth": {"type": "integer"}})),
    McpToolSpec("pack_agent_context", "memory", "Pack provenance subgraph facts inside a token budget", "low", True, _obj_schema({"repo_id": {"type": "string"}, "root_type": {"type": "string"}, "root_id": {"type": "string"}, "token_budget": {"type": "integer"}})),
    McpToolSpec("export_graph_mermaid", "memory", "Render Mermaid flowchart markup of repo provenance graph", "low", True, _obj_schema({"repo_id": {"type": "string"}, "max_edges": {"type": "integer"}})),
    # 6. Selective CI DAG (8)
    McpToolSpec("list_pipeline_runs", "ci", "List recent CI pipeline runs and trigger modes", "low", True, _obj_schema({"repo_id": {"type": "string"}, "limit": {"type": "integer"}})),
    McpToolSpec("get_pipeline_telemetry", "ci", "Inspect pipeline stages, skips, layers, and job failures", "low", True, _obj_schema({"run_id": {"type": "string"}})),
    McpToolSpec("plan_selective_ci_dag", "ci", "Compute selective stack-fast vs merge-queue DAG schedule", "low", True, _obj_schema({"changed_paths": {"type": "array"}, "trigger_mode": {"type": "string"}})),
    McpToolSpec("validate_ci_dag", "ci", "Check DAG stage specs for cycles and missing dependencies", "low", True, _obj_schema({"stages": {"type": "array"}})),
    McpToolSpec("compute_ci_retry_policy", "ci", "Calculate exponential CI retry backoff and flake guidance", "low", True, _obj_schema({"attempt": {"type": "integer"}, "flake_rate": {"type": "number"}})),
    McpToolSpec("list_ci_runners", "ci", "Report CI runner fleet capacity, labels, and active load", "low", True, _obj_schema({"org_id": {"type": "string"}})),
    McpToolSpec("list_failed_jobs", "ci", "List failed CI jobs with log excerpts", "low", True, _obj_schema({"limit": {"type": "integer"}})),
    McpToolSpec("list_artifacts", "ci", "List build artifacts, SHA-256 digests, and expirations", "low", True, _obj_schema({"limit": {"type": "integer"}})),
    # 7. Package Registry & Mirrors (8)
    McpToolSpec("list_packages", "registry_mirrors", "List packages across PyPI, npm, OCI, Cargo, and generic ecosystems", "low", True, _obj_schema({"ecosystem": {"type": "string"}, "limit": {"type": "integer"}})),
    McpToolSpec("resolve_package_semver", "registry_mirrors", "Resolve highest compatible version matching a SemVer range", "low", True, _obj_schema({"package_id": {"type": "string"}, "constraint": {"type": "string"}})),
    McpToolSpec("check_package_coordinate", "registry_mirrors", "Canonicalize package name and validate SemVer triple", "low", True, _obj_schema({"ecosystem": {"type": "string"}, "name": {"type": "string"}, "version": {"type": "string"}})),
    McpToolSpec("get_package_index", "registry_mirrors", "Render PEP 691 JSON, npm packument, or OCI manifest descriptor", "low", True, _obj_schema({"package_id": {"type": "string"}})),
    McpToolSpec("verify_artifact_integrity", "registry_mirrors", "Verify payload SHA-256 digest and emit W3C SRI hash", "low", True, _obj_schema({"payload_text": {"type": "string"}, "expected_sha256": {"type": "string"}})),
    McpToolSpec("list_mirrors", "registry_mirrors", "List configured remote mirrors and directions", "low", True, _obj_schema({"repo_id": {"type": "string"}})),
    McpToolSpec("check_mirror_sla", "registry_mirrors", "Evaluate sync lag, SLA breaches, and error classifications", "low", True, _obj_schema({"repo_id": {"type": "string"}})),
    McpToolSpec("plan_mirror_sync", "registry_mirrors", "Validate remote URL (SSRF 400) and plan bidirectional ref sync", "medium", True, _obj_schema({"mirror_id": {"type": "string"}, "remote_url": {"type": "string"}, "local_refs": {"type": "object"}, "remote_refs": {"type": "object"}})),
    # 8. Security, SSRF, Webhooks & Audit Chain (8)
    McpToolSpec("validate_outbound_url", "security_audit", "Strictly validate outbound URL against SSRF vectors (HTTP 400 on block)", "high", True, _obj_schema({"url": {"type": "string"}, "allow_http": {"type": "boolean"}})),
    McpToolSpec("audit_url_batch", "security_audit", "Audit multiple URLs returning threat classifications", "low", True, _obj_schema({"urls": {"type": "array"}})),
    McpToolSpec("check_dns_rebinding", "security_audit", "Inspect host for wildcard DNS rebinding risk patterns", "low", True, _obj_schema({"url": {"type": "string"}})),
    McpToolSpec("scan_content_secrets", "security_audit", "Run secret regex and Shannon entropy scanner on text", "medium", True, _obj_schema({"content": {"type": "string"}, "file_path": {"type": "string"}})),
    McpToolSpec("list_secret_findings", "security_audit", "List prioritized secret scan findings", "low", True, _obj_schema({"repo_id": {"type": "string"}})),
    McpToolSpec("list_webhook_endpoints", "security_audit", "List webhook destinations and circuit-breaker states", "low", True, _obj_schema({"org_id": {"type": "string"}})),
    McpToolSpec("verify_audit_chain", "security_audit", "Verify immutable SHA-256 hash chain and compute Merkle root", "high", True, _obj_schema({"org_id": {"type": "string"}})),
    McpToolSpec("get_audit_merkle_proof", "security_audit", "Build and self-verify Merkle inclusion proof for audit sequence", "medium", True, _obj_schema({"org_id": {"type": "string"}, "sequence": {"type": "integer"}})),
    # 9. GitLab Parity: Issues, Boards, Epics, Milestones (6)
    McpToolSpec("list_issues", "gitlab_planning", "List GitLab-parity issues filtered by repo, state, or board column", "low", True, _obj_schema({"repo_id": {"type": "string"}, "state": {"type": "string"}, "limit": {"type": "integer"}})),
    McpToolSpec("triage_issue_text", "gitlab_planning", "Run deterministic AI auto-triage classifier on issue title and description", "low", True, _obj_schema({"title": {"type": "string"}, "description": {"type": "string"}})),
    McpToolSpec("get_board_kanban_snapshot", "gitlab_planning", "Inspect Kanban board columns, WIP limits, and overflow warnings", "low", True, _obj_schema({"board_id": {"type": "string"}})),
    McpToolSpec("list_epics", "gitlab_planning", "List organizational Epics with rolled-up Decimal progress percentages", "low", True, _obj_schema({"org_id": {"type": "string"}, "limit": {"type": "integer"}})),
    McpToolSpec("list_milestones", "gitlab_planning", "List repository milestones with issue and weight completion totals", "low", True, _obj_schema({"repo_id": {"type": "string"}, "limit": {"type": "integer"}})),
    McpToolSpec("detect_issue_blocker_cycles", "gitlab_planning", "Detect circular blocked_by dependency chains across repo issues", "low", True, _obj_schema({"repo_id": {"type": "string"}})),
    # 10. GitLab Parity: Merge Trains & .gitlab-ci.yml (4)
    McpToolSpec("list_merge_train_cars", "gitlab_delivery", "List ordered merge train cars with speculative SHAs and pipeline refs", "low", True, _obj_schema({"repo_id": {"type": "string"}, "target_branch": {"type": "string"}})),
    McpToolSpec("simulate_merge_train_chain", "gitlab_delivery", "Build speculative merge train SHA chain and overlap risk matrix", "low", True, _obj_schema({"repo_id": {"type": "string"}, "target_branch": {"type": "string"}})),
    McpToolSpec("lint_gitlab_ci_yaml", "gitlab_delivery", "Parse and compile .gitlab-ci.yml with strict SSRF include validation (400)", "high", True, _obj_schema({"raw_yaml": {"type": "string"}, "ref_name": {"type": "string"}})),
    McpToolSpec("validate_ci_include_url", "gitlab_delivery", "Validate remote .gitlab-ci.yml include URL against SSRF rules (HTTP 400)", "high", True, _obj_schema({"url": {"type": "string"}})),
    # 11. GitLab Parity: Wiki, Snippets, Container/Helm & Duo Flows (6)
    McpToolSpec("list_wiki_pages", "gitlab_knowledge", "List hierarchical wiki pages with canonical slugs and word counts", "low", True, _obj_schema({"repo_id": {"type": "string"}, "limit": {"type": "integer"}})),
    McpToolSpec("list_code_snippets", "gitlab_knowledge", "List multi-file code snippets with language and secret-flag metadata", "low", True, _obj_schema({"org_id": {"type": "string"}, "limit": {"type": "integer"}})),
    McpToolSpec("list_container_helm_artifacts", "gitlab_delivery", "List OCI container images, Helm charts, SBOMs, and Cosign statuses", "low", True, _obj_schema({"repo_id": {"type": "string"}, "artifact_kind": {"type": "string"}})),
    McpToolSpec("get_registry_security_posture", "gitlab_delivery", "Aggregate OCI/Helm signing coverage and weighted CVE risk scores", "low", True, _obj_schema({"repo_id": {"type": "string"}})),
    McpToolSpec("list_agent_flow_runs", "gitlab_duo", "List autonomous Duo Agent Flow runs with stages and budget consumption", "low", True, _obj_schema({"repo_id": {"type": "string"}, "status": {"type": "string"}})),
    McpToolSpec("preview_duo_flow_plan", "gitlab_duo", "Preview 6-stage Duo Agent Flow plan, scope globs, and cost estimate", "low", True, _obj_schema({"issue_code": {"type": "string"}, "title": {"type": "string"}, "weight": {"type": "integer"}})),
) + build_github_ai_mcp_specs(McpToolSpec)

TOOL_SPEC_MAP: dict[str, McpToolSpec] = {spec.name: spec for spec in MCP_TOOL_SPECS}


def _first_repo(db: Session, repo_id: str | None) -> Repository | None:
    if repo_id:
        return db.get(Repository, repo_id)
    return db.execute(select(Repository).order_by(Repository.created_at.asc())).scalars().first()


def _first_org(db: Session, org_id: str | None) -> Organization | None:
    if org_id:
        return db.get(Organization, org_id)
    return db.execute(select(Organization).order_by(Organization.created_at.asc())).scalars().first()


def _h_list_orgs(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    lim = min(100, max(1, int(args.get("limit", 25))))
    rows = db.execute(select(Organization).limit(lim)).scalars().all()
    return {"items": [{"id": o.id, "slug": o.slug, "name": o.name, "plan_tier": o.plan_tier, "max_stack_depth": o.max_stack_depth} for o in rows]}


def _h_get_org_summary(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    org = _first_org(db, args.get("org_id"))
    if org is None:
        return {"found": False}
    repos = db.execute(select(Repository).where(Repository.org_id == org.id)).scalars().all()
    chain = audit_eng.verify_org_audit_chain(db, org.id)
    return {"found": True, "org_id": org.id, "slug": org.slug, "repo_count": len(repos), "audit_valid": chain.valid, "merkle_root": chain.merkle_root}


def _h_list_users(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    lim = min(100, max(1, int(args.get("limit", 30))))
    stmt = select(User).where(User.org_id == args["org_id"]) if args.get("org_id") else select(User)
    rows = db.execute(stmt.limit(lim)).scalars().all()
    return {"items": [{"id": u.id, "username": u.username, "email": u.email, "role": u.role, "is_agent_account": u.is_agent_account} for u in rows]}


def _h_list_role_assignments(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stmt = select(RoleAssignment)
    if args.get("org_id"):
        stmt = stmt.where(RoleAssignment.org_id == args["org_id"])
    if args.get("user_id"):
        stmt = stmt.where(RoleAssignment.user_id == args["user_id"])
    rows = db.execute(stmt.limit(100)).scalars().all()
    return {"items": [{"id": r.id, "user_id": r.user_id, "role_name": r.role_name, "scope_type": r.scope_type, "scope_id": r.scope_id} for r in rows]}


def _h_list_api_keys(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stmt = select(ApiKey).where(ApiKey.org_id == args["org_id"]) if args.get("org_id") else select(ApiKey)
    rows = db.execute(stmt.limit(100)).scalars().all()
    return {"items": [{"id": k.id, "name": k.name, "key_prefix": k.key_prefix, "is_active": k.is_active, "scopes": list(k.scopes_json or [])} for k in rows]}


def _h_platform_kpis(db: Session, _args: dict[str, Any]) -> dict[str, Any]:
    return {
        "repositories": int(db.execute(select(func.count()).select_from(Repository)).scalar_one() or 0),
        "trails": int(db.execute(select(func.count()).select_from(AgentTrail)).scalar_one() or 0),
        "stacks": int(db.execute(select(func.count()).select_from(DiffStack)).scalar_one() or 0),
        "pipelines": int(db.execute(select(func.count()).select_from(PipelineRun)).scalar_one() or 0),
        "packages": int(db.execute(select(func.count()).select_from(PackageRecord)).scalar_one() or 0),
        "audit_logs": int(db.execute(select(func.count()).select_from(AuditLog)).scalar_one() or 0),
    }


def _h_get_repo(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    repo = db.get(Repository, args["repo_id"]) if args.get("repo_id") else None
    if repo is None and args.get("slug"):
        repo = db.execute(select(Repository).where(Repository.slug == args["slug"])).scalars().first()
    if repo is None and not args.get("repo_id") and not args.get("slug"):
        repo = _first_repo(db, None)
    if repo is None:
        return {"found": False}
    return {"found": True, "id": repo.id, "slug": repo.slug, "name": repo.name, "default_branch": repo.default_branch, "object_format": repo.object_format, "max_stack_depth": repo.max_stack_depth}


def _h_inspect_diff(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    _ = db
    diff_text = str(args.get("diff_text", ""))
    globs = list(args.get("declared_globs") or [])
    radius = calculate_edit_radius(diff_text, globs)
    return {
        "fingerprint": compute_diff_fingerprint(diff_text),
        "stats": summarize_diff_stats(diff_text),
        "symbols": extract_touched_symbols(diff_text),
        "radius_tier": radius.risk_tier,
        "collateral_ratio": radius.collateral_ratio,
    }


def _h_get_trail(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    tr = db.get(AgentTrail, args["trail_id"]) if args.get("trail_id") else None
    if tr is None and args.get("trail_code"):
        tr = db.execute(select(AgentTrail).where(AgentTrail.trail_code == args["trail_code"])).scalars().first()
    if tr is None and not args.get("trail_id") and not args.get("trail_code"):
        tr = db.execute(select(AgentTrail).order_by(desc(AgentTrail.updated_at))).scalars().first()
    if tr is None:
        return {"found": False}
    return {"found": True, "id": tr.id, "trail_code": tr.trail_code, "title": tr.title, "status": tr.status, "gate_decision": tr.gate_decision, "eval_score": tr.eval_score, "tamper_count": tr.tamper_count}


def _h_eval_gate(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    if args.get("trail_id"):
        tr = db.get(AgentTrail, args["trail_id"])
        if tr is None:
            return {"found": False, "error": "trail_not_found"}
        res, er = gate_eng.evaluate_and_persist_trail(db, tr, persist=bool(args.get("persist", False)))
        out = res.to_dict()
        out["eval_run_id"] = er.id if er else None
        return out
    return gate_eng.evaluate_trail_diff(str(args.get("diff_text", "")), target_branch=str(args.get("target_branch", "main"))).to_dict()


def _h_scan_tampers(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    diff_text = str(args.get("diff_text", ""))
    if not diff_text and args.get("trail_id"):
        tr = db.get(AgentTrail, args["trail_id"])
        if tr is not None:
            diff_text = tr.diff_text or ""
    rep = tamper_eng.scan_diff_for_tampers(diff_text)
    out = rep.to_dict()
    if args.get("emit_sarif"):
        out["sarif"] = tamper_eng.export_findings_sarif(rep)
    return out


def _h_waiver_elig(_db: Session, args: dict[str, Any]) -> dict[str, Any]:
    res = gate_eng.evaluate_trail_diff(str(args.get("diff_text", "")))
    ok, reason = gate_eng.can_apply_waiver(
        res,
        waiver_type=str(args.get("waiver_type", "edit_radius")),
        justification=str(args.get("justification", "Reviewed and approved by senior maintainer for scoped rollout.")),
        approver_role=str(args.get("approver_role", "reviewer")),
    )
    return {"eligible": ok, "reason": reason, "verdict": res.verdict, "overall_score": res.axes.overall_score}


def _h_stack_health(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stack = db.get(DiffStack, args["stack_id"]) if args.get("stack_id") else db.execute(select(DiffStack)).scalars().first()
    if stack is None:
        return {"found": False}
    return sb_eng.build_stack_health_report(db, stack)


def _h_plan_rebase(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stack = db.get(DiffStack, args["stack_id"]) if args.get("stack_id") else db.execute(select(DiffStack)).scalars().first()
    if stack is None:
        return {"layer_count": 0, "steps": []}
    layers = list(db.execute(select(StackLayer).where(StackLayer.stack_id == stack.id).order_by(StackLayer.layer_order.asc())).scalars().all())
    return sb_eng.plan_stack_rebase_cascade(layers, new_base_sha=str(args.get("new_base_sha") or "0" * 40))


def _h_plan_batch(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    repo = _first_repo(db, args.get("repo_id"))
    if repo is None:
        return {"ordered_items": []}
    items = list(db.execute(select(MergeQueueItem).where(MergeQueueItem.repo_id == repo.id)).scalars().all())
    return asdict(sb_eng.plan_speculative_batch(items, max_batch_size=int(args.get("max_batch_size", 8))))


def _h_graph_action(db: Session, args: dict[str, Any], mode: str) -> dict[str, Any]:
    repo = _first_repo(db, args.get("repo_id"))
    if repo is None:
        return {"repo_id": None, "empty": True}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    if mode == "stats":
        return mg_eng.summarize_graph_stats(graph)
    if mode == "mermaid":
        return {"repo_id": repo.id, "mermaid": mg_eng.export_graph_mermaid(graph, max_edges=int(args.get("max_edges", 40)))}
    default_root = sorted(graph.nodes.keys())[0] if graph.nodes else ""
    if mode == "subgraph":
        rid = args.get("root_id")
        root_key = mg_eng.make_node_key(str(args.get("root_type", "trail")), str(rid)) if rid else default_root
        return mg_eng.extract_k_hop_subgraph(graph, root_key, depth=int(args.get("depth", 2))) if root_key else {"nodes": [], "edges": []}
    if mode == "blast":
        tid = args.get("target_id")
        t_key = mg_eng.make_node_key(str(args.get("target_type", "commit")), str(tid)) if tid else default_root
        return mg_eng.compute_blast_radius(graph, t_key, max_depth=int(args.get("max_depth", 3))) if t_key else {"nodes": []}
    if mode == "pack":
        rid = args.get("root_id")
        root_key = mg_eng.make_node_key(str(args.get("root_type", "trail")), str(rid)) if rid else default_root
        return mg_eng.pack_agent_context(graph, root_key, token_budget=int(args.get("token_budget", 1200))) if root_key else {"context_text": ""}
    src_k = mg_eng.make_node_key(str(args.get("source_type", "session")), str(args.get("source_id", ""))) if args.get("source_id") else default_root
    dst_k = mg_eng.make_node_key(str(args.get("target_type", "commit")), str(args.get("target_id", ""))) if args.get("target_id") else (sorted(graph.nodes.keys())[-1] if graph.nodes else "")
    return mg_eng.shortest_provenance_path(graph, src_k, dst_k) if (src_k and dst_k) else {"found": False, "path": []}


def _h_semver_resolve(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    pkg = db.get(PackageRecord, args["package_id"]) if args.get("package_id") else db.execute(select(PackageRecord)).scalars().first()
    if pkg is None:
        return {"matched": False, "selected": None}
    versions = list(db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all())
    best = reg_eng.select_best_version(versions, constraint=str(args.get("constraint", "*")))
    return {"package": pkg.name, "matched": best is not None, "selected": best}


def _h_package_index(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    pkg = db.get(PackageRecord, args["package_id"]) if args.get("package_id") else db.execute(select(PackageRecord)).scalars().first()
    if pkg is None:
        return {"found": False}
    versions = list(db.execute(select(PackageVersion).where(PackageVersion.package_id == pkg.id)).scalars().all())
    if pkg.ecosystem == "pypi":
        return reg_eng.build_pypi_simple_index(pkg, versions)
    if pkg.ecosystem == "npm":
        return reg_eng.build_npm_packument(pkg, versions)
    return reg_eng.build_registry_coordinate(pkg)


def _h_plan_mirror(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    explicit_url = args.get("remote_url")
    if explicit_url is not None:
        ssrf_eng.enforce_safe_url(str(explicit_url), allow_http=True)
    mir = db.get(RepoMirror, args["mirror_id"]) if args.get("mirror_id") else db.execute(select(RepoMirror)).scalars().first()
    if mir is None:
        safe = ssrf_eng.enforce_safe_url(str(explicit_url or "https://github.com/anvil-labs/anvilgit-core.git"))
        return {"remote_url": safe, "ssrf_verified": True, "refs_to_pull": [], "refs_to_push": []}
    if explicit_url:
        clone = RepoMirror(id=mir.id, repo_id=mir.repo_id, provider=mir.provider, direction=mir.direction, remote_url=str(explicit_url), branch_filter=mir.branch_filter, status=mir.status, sync_interval_minutes=mir.sync_interval_minutes)
        return mir_plan_or_dict(clone, args)
    return mir_plan_or_dict(mir, args)


def mir_plan_or_dict(mirror: RepoMirror, args: dict[str, Any]) -> dict[str, Any]:
    return reg_eng.plan_mirror_sync(
        mirror,
        local_refs=dict(args.get("local_refs") or {"main": "1" * 40}),
        remote_refs=dict(args.get("remote_refs") or {"main": "1" * 40}),
        dry_run=True,
    ).to_dict()


def _h_merkle_proof(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    org = _first_org(db, args.get("org_id"))
    if org is None:
        return {"valid": False, "reason": "no_org"}
    rows = list(db.execute(select(AuditLog).where(AuditLog.org_id == org.id).order_by(AuditLog.sequence.asc())).scalars().all())
    if not rows:
        return {"valid": False, "reason": "no_audit_entries"}
    seq = int(args.get("sequence", rows[0].sequence))
    idx = next((i for i, r in enumerate(rows) if r.sequence == seq), 0)
    proof = audit_eng.generate_merkle_proof([r.entry_hash for r in rows], idx)
    proof["verified"] = audit_eng.verify_merkle_proof(proof["leaf_hash"], proof["proof"], proof["root"])
    return proof


def _h_gl_board_snapshot(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    board = db.get(IssueBoard, args["board_id"]) if args.get("board_id") else db.execute(select(IssueBoard)).scalars().first()
    if board is None:
        return {"found": False}
    issues = list(db.execute(select(IssueItem).where(IssueItem.repo_id == board.repo_id)).scalars().all())
    cols: dict[str, int] = {c: 0 for c in (board.columns_json or [])}
    for iss in issues:
        cols[iss.board_column] = cols.get(iss.board_column, 0) + 1
    return {"found": True, "board_id": board.id, "board_code": board.board_code, "column_counts": cols, "wip_limits": dict(board.wip_limits_json or {})}


def _h_gl_ci_lint(_db: Session, args: dict[str, Any]) -> dict[str, Any]:
    raw_yaml = str(args.get("raw_yaml") or "stages:\n  - test\nunit:\n  stage: test\n  script:\n    - pytest\n")
    parsed = gl_ci_eng.parse_gitlab_ci_yaml(raw_yaml)
    for inc in gl_ci_eng.normalize_includes(parsed.get("include")):
        if inc.kind == "remote" and inc.location:
            safe = ssrf_eng.enforce_safe_url(inc.location, allow_http=True)
            gl_ci_eng.validate_remote_include_url(safe)
    return gl_ci_eng.compile_gitlab_ci(raw_yaml, context_vars={"CI_COMMIT_BRANCH": str(args.get("ref_name", "main"))}).to_dict()


def _h_gl_train_sim(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    repo = _first_repo(db, args.get("repo_id"))
    if repo is None:
        return {"active_cars": 0, "chain": []}
    branch = str(args.get("target_branch") or repo.default_branch)
    cars = list(db.execute(select(MergeTrainCar).where(MergeTrainCar.repo_id == repo.id, MergeTrainCar.target_branch == branch).order_by(MergeTrainCar.position.asc())).scalars().all())
    active = [c for c in cars if c.status in train_eng.ACTIVE_TRAIN_STATUSES]
    base_sha = active[0].target_sha if (active and active[0].target_sha) else "a" * 40
    chain = train_eng.build_speculative_chain(active, target_branch=branch, base_sha=base_sha)
    return {"target_branch": branch, "active_cars": len(active), "chain": [n.to_dict() for n in chain]}


def _h_gl_registry_posture(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stmt = select(ContainerHelmArtifact).where(ContainerHelmArtifact.repo_id == args["repo_id"]) if args.get("repo_id") else select(ContainerHelmArtifact)
    rows = list(db.execute(stmt).scalars().all())
    crit = sum(r.vuln_critical for r in rows)
    high = sum(r.vuln_high for r in rows)
    signed = sum(1 for r in rows if r.signature_status in {"cosign_verified", "kms_signed"})
    return {"total_artifacts": len(rows), "signed_count": signed, "vuln_critical": crit, "vuln_high": high}


def _build_handlers() -> dict[str, Callable[[Session, dict[str, Any]], dict[str, Any]]]:
    return {
        "list_orgs": _h_list_orgs,
        "get_org_summary": _h_get_org_summary,
        "list_users": _h_list_users,
        "list_role_assignments": _h_list_role_assignments,
        "list_api_keys": _h_list_api_keys,
        "check_schema_health": lambda db, _a: {**validate_schema_completeness(38), "table_counts": collect_table_row_counts(db)},
        "get_domain_enums": lambda _db, _a: {"count": len(DOMAIN_STATUS_ENUMS), "enums": {k: list(v) for k, v in DOMAIN_STATUS_ENUMS.items()}},
        "get_platform_kpis": _h_platform_kpis,
        "list_repos": lambda db, a: {"items": [{"id": r.id, "slug": r.slug, "name": r.name, "default_branch": r.default_branch} for r in db.execute(select(Repository).limit(int(a.get("limit", 30)))).scalars().all()]},
        "get_repo": _h_get_repo,
        "list_branches": lambda db, a: {"items": [{"name": b.name, "head_sha": b.head_sha, "is_protected": b.is_protected} for b in db.execute(select(Branch).where(Branch.repo_id == a["repo_id"]) if a.get("repo_id") else select(Branch)).scalars().all()[:50]]},
        "list_commits": lambda db, a: {"items": [{"sha": c.sha, "subject": c.subject, "author": c.author_name, "change_id": c.change_id} for c in db.execute((select(CommitRecord).where(CommitRecord.repo_id == a["repo_id"]) if a.get("repo_id") else select(CommitRecord)).order_by(desc(CommitRecord.authored_at)).limit(int(a.get("limit", 25)))).scalars().all()]},
        "list_tags": lambda db, a: {"items": [{"name": t.name, "target_sha": t.target_sha, "is_release": t.is_release} for t in db.execute(select(GitTag).where(GitTag.repo_id == a["repo_id"]) if a.get("repo_id") else select(GitTag)).scalars().all()[:50]]},
        "list_worktrees": lambda db, a: {"items": [{"worktree_key": w.worktree_key, "branch": w.branch_name, "agent_id": w.agent_id, "status": w.status} for w in db.execute(select(Worktree).where(Worktree.repo_id == a["repo_id"]) if a.get("repo_id") else select(Worktree)).scalars().all()[:50]]},
        "list_protection_rules": lambda db, a: {"items": [{"pattern": p.pattern, "min_eval_score": p.min_eval_score, "block_force_push": p.block_force_push} for p in db.execute(select(BranchProtectionRule).where(BranchProtectionRule.repo_id == a["repo_id"]) if a.get("repo_id") else select(BranchProtectionRule)).scalars().all()[:50]]},
        "inspect_diff_stats": _h_inspect_diff,
        "list_trails": lambda db, a: {"items": [{"id": t.id, "trail_code": t.trail_code, "title": t.title, "status": t.status, "eval_score": t.eval_score} for t in db.execute((select(AgentTrail).where(AgentTrail.status == a["status"]) if a.get("status") else select(AgentTrail)).order_by(desc(AgentTrail.updated_at)).limit(int(a.get("limit", 25)))).scalars().all()]},
        "get_trail": _h_get_trail,
        "evaluate_trail_gate": _h_eval_gate,
        "scan_diff_tampers": _h_scan_tampers,
        "compare_python_test_ast": lambda _db, a: tamper_eng.compare_python_test_ast(str(a.get("old_source", "def test_x():\n    assert 1 == 1\n")), str(a.get("new_source", "def test_x():\n    assert True\n"))),
        "simulate_gate_thresholds": lambda _db, a: {"sweep": gate_eng.simulate_threshold_sweep(str(a.get("diff_text", "")), list(a.get("thresholds") or (65.0, 75.0, 85.0)))},
        "list_waivers": lambda db, a: {"items": [{"id": w.id, "trail_id": w.trail_id, "waiver_type": w.waiver_type, "status": w.status} for w in db.execute(select(ReviewWaiver).where(ReviewWaiver.status == a["status"]) if a.get("status") else select(ReviewWaiver)).scalars().all()[:50]]},
        "check_waiver_eligibility": _h_waiver_elig,
        "list_stacks": lambda db, a: {"items": [{"id": s.id, "stack_code": s.stack_code, "title": s.title, "depth": s.depth, "max_depth": s.max_depth, "status": s.status} for s in db.execute(select(DiffStack).where(DiffStack.repo_id == a["repo_id"]) if a.get("repo_id") else select(DiffStack)).scalars().all()[:50]]},
        "get_stack_health": _h_stack_health,
        "check_stack_depth": lambda _db, a: (lambda r: {"allowed": r[0], "message": r[1]})(sb_eng.validate_stack_depth(int(a.get("current_layers", 0)), adding=int(a.get("adding", 1)))),
        "plan_stack_rebase": _h_plan_rebase,
        "list_merge_queue": lambda db, a: {"items": [{"id": q.id, "status": q.status, "position": q.position, "priority": q.priority, "lock_token": sb_eng.compute_queue_lock_token(q)} for q in db.execute(select(MergeQueueItem).where(MergeQueueItem.repo_id == a["repo_id"]) if a.get("repo_id") else select(MergeQueueItem)).scalars().all()[:50]]},
        "plan_speculative_batch": _h_plan_batch,
        "simulate_queue_throughput": lambda db, a: sb_eng.simulate_queue_throughput(db, (_first_repo(db, a.get("repo_id")).id if _first_repo(db, a.get("repo_id")) else ""), batch_size=int(a.get("batch_size", 4))) if _first_repo(db, a.get("repo_id")) else {"active_items": 0},
        "run_binary_bisect": lambda _db, a: sb_eng.run_binary_bisection(list(a.get("item_ids") or ["a", "b", "c", "d"]), failing_item_ids=list(a.get("failing_item_ids") or ["c"])).to_dict(),
        "list_agent_sessions": lambda db, a: {"items": [{"id": s.id, "agent_name": s.agent_name, "model_name": s.model_name, "status": s.status, "token_count": s.token_count} for s in db.execute((select(AgentSession).where(AgentSession.repo_id == a["repo_id"]) if a.get("repo_id") else select(AgentSession)).limit(int(a.get("limit", 25)))).scalars().all()]},
        "list_memory_edges": lambda db, a: {"items": [{"id": e.id, "source": f"{e.source_type}:{e.source_id}", "relation": e.relation, "target": f"{e.target_type}:{e.target_id}", "weight": e.weight} for e in db.execute((select(MemoryEdge).where(MemoryEdge.repo_id == a["repo_id"]) if a.get("repo_id") else select(MemoryEdge)).limit(int(a.get("limit", 40)))).scalars().all()]},
        "get_graph_stats": lambda db, a: _h_graph_action(db, a, "stats"),
        "extract_subgraph": lambda db, a: _h_graph_action(db, a, "subgraph"),
        "find_shortest_path": lambda db, a: _h_graph_action(db, a, "path"),
        "compute_blast_radius": lambda db, a: _h_graph_action(db, a, "blast"),
        "pack_agent_context": lambda db, a: _h_graph_action(db, a, "pack"),
        "export_graph_mermaid": lambda db, a: _h_graph_action(db, a, "mermaid"),
        "list_pipeline_runs": lambda db, a: {"items": [{"id": p.id, "run_code": p.run_code, "trigger_mode": p.trigger_mode, "status": p.status, "duration_seconds": p.duration_seconds} for p in db.execute((select(PipelineRun).where(PipelineRun.repo_id == a["repo_id"]) if a.get("repo_id") else select(PipelineRun)).order_by(desc(PipelineRun.created_at)).limit(int(a.get("limit", 20)))).scalars().all()]},
        "get_pipeline_telemetry": lambda db, a: ci_eng.build_pipeline_telemetry(db, db.get(PipelineRun, a["run_id"])) if (a.get("run_id") and db.get(PipelineRun, a["run_id"])) else {"found": False},
        "plan_selective_ci_dag": lambda _db, a: ci_eng.plan_pipeline_dag(changed_paths=list(a.get("changed_paths") or []), trigger_mode=str(a.get("trigger_mode", "selective_stack"))).to_dict(),
        "validate_ci_dag": lambda _db, a: ci_eng.validate_dag_topology(ci_eng.normalize_stage_specs(a.get("stages") or None)),
        "compute_ci_retry_policy": lambda _db, a: ci_eng.compute_retry_backoff(int(a.get("attempt", 1)), flake_rate=float(a.get("flake_rate", 0.0))),
        "list_ci_runners": lambda db, a: ci_eng.compute_runner_fleet_capacity(list(db.execute(select(CiRunner).where(CiRunner.org_id == a["org_id"]) if a.get("org_id") else select(CiRunner)).scalars().all())),
        "list_failed_jobs": lambda db, a: {"items": [{"id": j.id, "name": j.name, "exit_code": j.exit_code} for j in db.execute(select(PipelineJob).where(PipelineJob.status == "failed").limit(int(a.get("limit", 25)))).scalars().all()]},
        "list_artifacts": lambda db, a: {"items": [{"id": ar.id, "name": ar.name, "artifact_type": ar.artifact_type, "size_bytes": ar.size_bytes} for ar in db.execute(select(ArtifactRecord).limit(int(a.get("limit", 25)))).scalars().all()]},
        "list_packages": lambda db, a: {"items": [reg_eng.build_registry_coordinate(p) for p in db.execute((select(PackageRecord).where(PackageRecord.ecosystem == a["ecosystem"]) if a.get("ecosystem") else select(PackageRecord)).limit(int(a.get("limit", 30)))).scalars().all()]},
        "resolve_package_semver": _h_semver_resolve,
        "check_package_coordinate": lambda _db, a: (lambda r: {"ecosystem": a.get("ecosystem", "pypi"), "normalized_name": r[0], "valid": r[1], "note": r[2]})(reg_eng.normalize_package_name(str(a.get("ecosystem", "pypi")), str(a.get("name", "anvilgit-sdk")))),
        "get_package_index": _h_package_index,
        "verify_artifact_integrity": lambda _db, a: reg_eng.verify_artifact_integrity(str(a.get("payload_text", "anvilgit")).encode("utf-8"), str(a.get("expected_sha256") or hashlib.sha256(str(a.get("payload_text", "anvilgit")).encode("utf-8")).hexdigest())),
        "list_mirrors": lambda db, a: {"items": [{"id": m.id, "provider": m.provider, "direction": m.direction, "remote_url": m.remote_url, "status": m.status} for m in db.execute(select(RepoMirror).where(RepoMirror.repo_id == a["repo_id"]) if a.get("repo_id") else select(RepoMirror)).scalars().all()[:50]]},
        "check_mirror_sla": lambda db, a: {"items": [reg_eng.evaluate_mirror_sla(m) for m in db.execute(select(RepoMirror).where(RepoMirror.repo_id == a["repo_id"]) if a.get("repo_id") else select(RepoMirror)).scalars().all()[:50]]},
        "plan_mirror_sync": _h_plan_mirror,
        "validate_outbound_url": lambda _db, a: {"allowed": True, "url": ssrf_eng.enforce_safe_url(str(a.get("url", "")), allow_http=bool(a.get("allow_http", True)))},
        "audit_url_batch": lambda _db, a: ssrf_eng.batch_audit_urls(list(a.get("urls") or [])),
        "check_dns_rebinding": lambda _db, a: ssrf_eng.check_dns_rebinding_heuristics(str(a.get("url", ""))),
        "scan_content_secrets": lambda _db, a: {"hits": [asdict(h) for h in scan_content_secrets(str(a.get("content", "")), file_path=str(a.get("file_path", "snippet.env")))]},
        "list_secret_findings": lambda db, a: ssrf_eng.summarize_secret_scan_triage(list(db.execute(select(SecretScanFinding).where(SecretScanFinding.repo_id == a["repo_id"]) if a.get("repo_id") else select(SecretScanFinding)).scalars().all()[:100])),
        "list_webhook_endpoints": lambda db, a: {"items": [{"id": w.id, "name": w.name, "target_url": w.target_url, "breaker": ssrf_eng.evaluate_circuit_breaker(w.failure_count)} for w in db.execute(select(WebhookEndpoint).where(WebhookEndpoint.org_id == a["org_id"]) if a.get("org_id") else select(WebhookEndpoint)).scalars().all()[:50]]},
        "verify_audit_chain": lambda db, a: audit_eng.verify_org_audit_chain(db, _first_org(db, a.get("org_id")).id).to_dict() if _first_org(db, a.get("org_id")) else {"valid": True, "checked_count": 0},
        "get_audit_merkle_proof": _h_merkle_proof,
        "list_issues": lambda db, a: {"items": [{"id": i.id, "issue_code": i.issue_code, "title": i.title, "state": i.state, "board_column": i.board_column, "priority": i.priority} for i in db.execute((select(IssueItem).where(IssueItem.state == a["state"]) if a.get("state") else select(IssueItem)).limit(int(a.get("limit", 30)))).scalars().all()]},
        "triage_issue_text": lambda _db, a: asdict(board_eng.auto_triage_issue(str(a.get("title", "Investigate bug")), str(a.get("description", "")))),
        "get_board_kanban_snapshot": _h_gl_board_snapshot,
        "list_epics": lambda db, a: {"items": [{"id": e.id, "epic_code": e.epic_code, "title": e.title, "status": e.status, "progress_pct": e.progress_pct} for e in db.execute((select(EpicRecord).where(EpicRecord.org_id == a["org_id"]) if a.get("org_id") else select(EpicRecord)).limit(int(a.get("limit", 25)))).scalars().all()]},
        "list_milestones": lambda db, a: {"items": [{"id": m.id, "milestone_code": m.milestone_code, "title": m.title, "state": m.state, "closed_issues": m.closed_issues, "total_issues": m.total_issues} for m in db.execute((select(ProjectMilestone).where(ProjectMilestone.repo_id == a["repo_id"]) if a.get("repo_id") else select(ProjectMilestone)).limit(int(a.get("limit", 25)))).scalars().all()]},
        "detect_issue_blocker_cycles": lambda db, a: {"cycles": board_eng.detect_blocker_cycles(list(db.execute(select(IssueItem).where(IssueItem.repo_id == a["repo_id"]) if a.get("repo_id") else select(IssueItem)).scalars().all()))},
        "list_merge_train_cars": lambda db, a: {"items": [{"id": c.id, "car_code": c.car_code, "target_branch": c.target_branch, "position": c.position, "status": c.status, "merged_ref": c.merged_ref} for c in db.execute((select(MergeTrainCar).where(MergeTrainCar.target_branch == a["target_branch"]) if a.get("target_branch") else select(MergeTrainCar)).order_by(MergeTrainCar.position.asc()).limit(40)).scalars().all()]},
        "simulate_merge_train_chain": _h_gl_train_sim,
        "lint_gitlab_ci_yaml": _h_gl_ci_lint,
        "validate_ci_include_url": lambda _db, a: (lambda u: {"allowed": True, "url": u})(gl_ci_eng.validate_remote_include_url(ssrf_eng.enforce_safe_url(str(a.get("url") or "https://gitlab.example.com/ci/base.yml"), allow_http=True)) or str(a.get("url") or "https://gitlab.example.com/ci/base.yml")),
        "list_wiki_pages": lambda db, a: {"items": [{"id": w.id, "canonical_slug": w.canonical_slug, "title": w.title, "format": w.format, "version_number": w.version_number} for w in db.execute((select(WikiPage).where(WikiPage.repo_id == a["repo_id"]) if a.get("repo_id") else select(WikiPage)).limit(int(a.get("limit", 30)))).scalars().all()]},
        "list_code_snippets": lambda db, a: {"items": [{"id": s.id, "snippet_code": s.snippet_code, "title": s.title, "language": s.language, "secret_flagged": s.secret_flagged} for s in db.execute((select(CodeSnippet).where(CodeSnippet.org_id == a["org_id"]) if a.get("org_id") else select(CodeSnippet)).limit(int(a.get("limit", 30)))).scalars().all()]},
        "list_container_helm_artifacts": lambda db, a: {"items": [{"id": ar.id, "artifact_code": ar.artifact_code, "artifact_kind": ar.artifact_kind, "pull_ref": f"{ar.repository_path}:{ar.tag}", "signature_status": ar.signature_status} for ar in db.execute((select(ContainerHelmArtifact).where(ContainerHelmArtifact.artifact_kind == a["artifact_kind"]) if a.get("artifact_kind") else select(ContainerHelmArtifact)).limit(40)).scalars().all()]},
        "get_registry_security_posture": _h_gl_registry_posture,
        "list_agent_flow_runs": lambda db, a: {"items": [{"id": f.id, "flow_code": f.flow_code, "current_stage": f.current_stage, "status": f.status, "spent_budget_usd": f.spent_budget_usd} for f in db.execute((select(AgentFlowRun).where(AgentFlowRun.status == a["status"]) if a.get("status") else select(AgentFlowRun)).limit(30)).scalars().all()]},
        "preview_duo_flow_plan": lambda _db, a: flow_eng.build_flow_plan(issue_code=str(a.get("issue_code", "ISS-MCP01")), title=str(a.get("title", "MCP Planned Task")), weight=int(a.get("weight", 3))).to_dict(),
        **build_github_ai_mcp_handlers(),
    }


TOOL_HANDLERS: dict[str, Callable[[Session, dict[str, Any]], dict[str, Any]]] = _build_handlers()


def search_mcp_tools(
    *,
    query: str = "",
    category: str | None = None,
    risk_tier: str | None = None,
    read_only: bool | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Filter and rank the 100 AnvilGit MCP tools by keyword, category, risk, and mutability."""
    needle = (query or "").strip().lower()
    cat = category.strip().lower() if category else None
    risk = risk_tier.strip().lower() if risk_tier else None
    scored: list[tuple[int, dict[str, Any]]] = []
    for spec in MCP_TOOL_SPECS:
        if cat and spec.category.lower() != cat:
            continue
        if risk and spec.risk_tier.lower() != risk:
            continue
        if read_only is not None and spec.read_only is not read_only:
            continue
        score = 1
        if needle:
            name_low = spec.name.lower()
            desc_low = spec.description.lower()
            cat_low = spec.category.lower()
            if needle == name_low:
                score = 100
            elif needle in name_low:
                score = 40
            elif needle in cat_low:
                score = 20
            elif needle in desc_low:
                score = 10
            else:
                continue
        scored.append((score, spec.to_dict()))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["name"]))
    return [item for _, item in scored[: max(1, min(limit, 100))]]


def summarize_tool_categories() -> dict[str, Any]:
    """Return tool counts grouped by category and risk tier."""
    by_cat = Counter(spec.category for spec in MCP_TOOL_SPECS)
    by_risk = Counter(spec.risk_tier for spec in MCP_TOOL_SPECS)
    read_only_count = sum(1 for spec in MCP_TOOL_SPECS if spec.read_only)
    return {
        "total_tools": len(MCP_TOOL_SPECS),
        "read_only_count": read_only_count,
        "mutating_count": len(MCP_TOOL_SPECS) - read_only_count,
        "by_category": dict(by_cat),
        "by_risk_tier": dict(by_risk),
    }


def invoke_mcp_tool(
    db: Session,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    *,
    org_id: str | None = None,
    session_id: str | None = None,
    dry_run: bool = False,
    record_invocation: bool = True,
) -> dict[str, Any]:
    """Execute one MCP tool handler and persist an audit row in mcp_tool_invocations."""
    name = (tool_name or "").strip()
    args = dict(arguments or {})
    if name not in TOOL_HANDLERS:
        return {"ok": False, "tool_name": name, "error": f"Unknown MCP tool '{name}'", "status_code": 404}
    spec = TOOL_SPEC_MAP[name]
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "tool_name": name,
            "category": spec.category,
            "risk_tier": spec.risk_tier,
            "arguments": args,
            "status_code": 200,
        }
    started = time.perf_counter()
    result = TOOL_HANDLERS[name](db, args)
    duration_ms = max(1, int((time.perf_counter() - started) * 1000))
    invocation_id: str | None = None
    if record_invocation:
        eff_org = _first_org(db, org_id)
        if eff_org is not None:
            valid_sess = session_id if (session_id and db.get(AgentSession, session_id) is not None) else None
            row = McpToolInvocation(
                org_id=eff_org.id,
                session_id=valid_sess,
                tool_name=name,
                arguments_json=ssrf_eng.redact_sensitive_fields(args),
                result_summary_json={"keys": sorted(result.keys()) if isinstance(result, dict) else [], "ok": True},
                status="ok",
                duration_ms=duration_ms,
                error_message="",
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            invocation_id = row.id
    return {
        "ok": True,
        "tool_name": name,
        "category": spec.category,
        "risk_tier": spec.risk_tier,
        "duration_ms": duration_ms,
        "invocation_id": invocation_id,
        "result": result,
        "status_code": 200,
    }
