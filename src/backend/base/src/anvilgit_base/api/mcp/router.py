"""Native MCP HTTP & JSON-RPC 2.0 router exposing 100 AnvilGit tools, resources, and strict SSRF URL guard."""

from __future__ import annotations

from collections import Counter
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base import __version__
from anvilgit_base.api.mcp.resources import (
    list_mcp_resources,
    read_mcp_resource,
    resource_catalog_summary,
    validate_resource_uri,
)
from anvilgit_base.api.mcp.tools import (
    MCP_TOOL_SPECS,
    TOOL_SPEC_MAP,
    invoke_mcp_tool,
    search_mcp_tools,
    summarize_tool_categories,
)
from anvilgit_base.api.utils.engines import webhooks_ssrf_engine as ssrf_eng
from anvilgit_base.api.v2.schemas import (
    BatchUrlAuditRequest,
    McpBatchInvokeRequest,
    McpInvokeRequest,
    McpSearchToolsRequest,
    UrlValidationRequest,
)
from anvilgit_base.db.models import AgentSession, McpToolInvocation, Organization
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/api/v2/mcp", tags=["mcp"])


def _verify_optional_fks(db: Session, org_id: str | None, session_id: str | None) -> None:
    if org_id and db.get(Organization, org_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization '{org_id}' not found")
    if session_id and db.get(AgentSession, session_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"AgentSession '{session_id}' not found")


@router.get("")
def mcp_server_manifest() -> dict[str, Any]:
    """Return MCP server identity, protocol version, tool count, and capabilities."""
    cat_summary = summarize_tool_categories()
    res_summary = resource_catalog_summary()
    return {
        "name": "anvilgit-mcp",
        "version": __version__,
        "protocol_version": "2024-11-05",
        "capabilities": {
            "tools": {"listChanged": False, "count": cat_summary["total_tools"]},
            "resources": {"subscribe": False, "count": res_summary["total_templates"]},
            "ssrf_guard": {"enabled": True, "reject_status": 400},
        },
        "endpoints": {
            "tools_list": "/api/v2/mcp/tools",
            "tools_search": "/api/v2/mcp/tools/search",
            "invoke": "/api/v2/mcp/invoke",
            "resources": "/api/v2/mcp/resources",
            "validate_url": "/api/v2/mcp/validate-url",
            "json_rpc": "/api/v2/mcp/rpc",
        },
    }


@router.get("/health")
def mcp_health() -> dict[str, Any]:
    """Verify 100 MCP tools are registered and SSRF guard rejects metadata URLs."""
    ssrf_blocked = not ssrf_eng.audit_outbound_url("http://169.254.169.254/latest/meta-data/").allowed
    return {
        "status": "ok" if (len(MCP_TOOL_SPECS) == 100 and ssrf_blocked) else "degraded",
        "tool_count": len(MCP_TOOL_SPECS),
        "ssrf_guard_active": ssrf_blocked,
        "version": __version__,
    }


@router.get("/categories")
def list_tool_categories() -> dict[str, Any]:
    """Summarize registered MCP tools across the 8 domain categories and risk tiers."""
    return summarize_tool_categories()


@router.get("/tools")
def list_all_tools(
    category: str | None = Query(default=None),
    risk_tier: str | None = Query(default=None),
    read_only: bool | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=100),
) -> dict[str, Any]:
    """List AnvilGit MCP tools with optional category, risk tier, and mutability filters."""
    items = search_mcp_tools(category=category, risk_tier=risk_tier, read_only=read_only, limit=limit)
    return {"total": len(MCP_TOOL_SPECS), "returned": len(items), "tools": items}


# STATIC /tools/search MUST remain registered BEFORE dynamic /tools/{tool_name}
@router.get("/tools/search")
def search_tools_get(
    q: str = Query(default=""),
    category: str | None = Query(default=None),
    risk_tier: str | None = Query(default=None),
    read_only: bool | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=100),
) -> dict[str, Any]:
    """Search registered MCP tools by keyword across name, category, and description."""
    matched = search_mcp_tools(query=q, category=category, risk_tier=risk_tier, read_only=read_only, limit=limit)
    return {"query": q, "count": len(matched), "total_catalog": len(MCP_TOOL_SPECS), "tools": matched}


@router.post("/tools/search")
def search_tools_post(payload: McpSearchToolsRequest) -> dict[str, Any]:
    """Structured POST search across the 100 AnvilGit MCP tools."""
    matched = search_mcp_tools(
        query=payload.query,
        category=payload.category,
        risk_tier=payload.risk_tier,
        read_only=payload.read_only,
        limit=payload.limit,
    )
    return {"query": payload.query, "count": len(matched), "total_catalog": len(MCP_TOOL_SPECS), "tools": matched}


@router.get("/tools/{tool_name}")
def get_tool_spec(tool_name: str) -> dict[str, Any]:
    """Fetch JSON Schema specification for one registered MCP tool."""
    spec = TOOL_SPEC_MAP.get(tool_name.strip())
    if spec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MCP tool '{tool_name}' not found")
    return spec.to_dict()


@router.post("/invoke")
def invoke_tool_endpoint(payload: McpInvokeRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Invoke one AnvilGit MCP tool by name (defaults to get_platform_kpis when empty {})."""
    _verify_optional_fks(db, payload.org_id, payload.session_id)
    chosen_tool = payload.tool_name.strip() or "get_platform_kpis"
    if chosen_tool not in TOOL_SPEC_MAP:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MCP tool '{chosen_tool}' not found")
    if chosen_tool in {"validate_outbound_url", "validate_ci_include_url"}:
        ssrf_eng.enforce_safe_url(str(payload.arguments.get("url", "")), allow_http=bool(payload.arguments.get("allow_http", True)))
    elif chosen_tool in {"lint_github_action_yaml", "dry_run_github_action"} and payload.arguments.get("raw_yaml"):
        from anvilgit_base.api.utils.engines.github_actions_engine import compile_workflow_yaml

        compile_workflow_yaml(str(payload.arguments["raw_yaml"]))
    outcome = invoke_mcp_tool(
        db,
        chosen_tool,
        payload.arguments,
        org_id=payload.org_id,
        session_id=payload.session_id,
        dry_run=payload.dry_run,
    )
    if not outcome.get("ok"):
        raise HTTPException(status_code=int(outcome.get("status_code", 404)), detail=outcome.get("error", "Tool invocation failed"))
    return outcome


@router.post("/invoke/batch")
def invoke_tools_batch_endpoint(payload: McpBatchInvokeRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Execute up to 20 MCP tool invocations sequentially and collect results."""
    results: list[dict[str, Any]] = []
    errors = 0
    for call in payload.calls:
        _verify_optional_fks(db, call.org_id, call.session_id)
        name = call.tool_name.strip() or "get_platform_kpis"
        if name not in TOOL_SPEC_MAP:
            errors += 1
            results.append({"ok": False, "tool_name": name, "error": f"Unknown tool '{name}'"})
            if payload.stop_on_error:
                break
            continue
        if name in {"validate_outbound_url", "validate_ci_include_url"}:
            verdict = ssrf_eng.audit_outbound_url(str(call.arguments.get("url", "")), allow_http=bool(call.arguments.get("allow_http", True)))
            if not verdict.allowed:
                errors += 1
                results.append({"ok": False, "tool_name": name, "error": f"SSRF blocked: {verdict.reason}", "threat_class": verdict.threat_class})
                if payload.stop_on_error:
                    break
                continue
        res = invoke_mcp_tool(
            db,
            name,
            call.arguments,
            org_id=call.org_id,
            session_id=call.session_id,
            dry_run=call.dry_run,
        )
        results.append(res)
    return {"total": len(results), "error_count": errors, "results": results}


@router.get("/resources")
def list_resources_endpoint(
    category: str | None = Query(default=None),
    include_instances: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List static and parameterized anvilgit:// MCP resource URIs."""
    items = list_mcp_resources(db, category=category, include_dynamic_instances=include_instances)
    summary = resource_catalog_summary()
    return {"summary": summary, "count": len(items), "resources": items}


@router.get("/resources/read")
def read_resource_endpoint(
    uri: str = Query(default="anvilgit://platform/overview"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Read one anvilgit:// MCP resource URI returning MCP-compatible contents payload."""
    res = read_mcp_resource(db, uri)
    if not res.get("found"):
        raise HTTPException(status_code=int(res.get("status_code", 404)), detail=res.get("error", "Resource not found"))
    return res


@router.get("/resources/validate")
def validate_resource_uri_endpoint(uri: str = Query(default="anvilgit://platform/overview")) -> dict[str, Any]:
    """Validate syntax and traversal safety of an anvilgit:// MCP resource URI."""
    res = validate_resource_uri(uri)
    if not res["valid"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=res["reason"])
    return res


@router.post("/validate-url")
def mcp_validate_url_strict(payload: UrlValidationRequest) -> dict[str, Any]:
    """Strictly validate outbound URL against SSRF vectors (returns HTTP 400 when blocked)."""
    safe_url = ssrf_eng.enforce_safe_url(payload.url, allow_http=payload.allow_http)
    rebinding = ssrf_eng.check_dns_rebinding_heuristics(safe_url)
    return {
        "allowed": True,
        "url": safe_url,
        "defanged": ssrf_eng.defang_url(safe_url),
        "rebinding_risk": rebinding["rebinding_risk"],
        "warnings": rebinding["warnings"],
    }


@router.post("/validate-url/batch")
def mcp_validate_url_batch(payload: BatchUrlAuditRequest) -> dict[str, Any]:
    """Audit multiple outbound URLs returning threat classification counts."""
    return ssrf_eng.batch_audit_urls(payload.urls[:100], allow_http=payload.allow_http)


@router.get("/invocations")
def list_recent_invocations(
    tool_name: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List persisted MCP tool invocation audit records."""
    stmt = select(McpToolInvocation)
    if tool_name:
        stmt = stmt.where(McpToolInvocation.tool_name == tool_name.strip())
    rows = list(db.execute(stmt.order_by(desc(McpToolInvocation.invoked_at)).limit(limit)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "org_id": r.org_id,
                "session_id": r.session_id,
                "tool_name": r.tool_name,
                "status": r.status,
                "duration_ms": r.duration_ms,
                "arguments": r.arguments_json,
                "invoked_at": r.invoked_at.isoformat() if r.invoked_at else None,
            }
            for r in rows
        ],
    }


@router.get("/invocations/stats")
def get_invocation_stats(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Aggregate MCP call frequencies, status breakdown, and average latency."""
    rows = list(db.execute(select(McpToolInvocation).limit(1000)).scalars().all())
    by_tool = Counter(r.tool_name for r in rows)
    by_status = Counter(r.status for r in rows)
    avg_ms = round(sum(r.duration_ms for r in rows) / len(rows), 2) if rows else 0.0
    return {
        "total_invocations": len(rows),
        "unique_tools_used": len(by_tool),
        "avg_duration_ms": avg_ms,
        "by_status": dict(by_status),
        "top_tools": [{"tool_name": name, "count": cnt} for name, cnt in by_tool.most_common(15)],
    }


@router.get("/prompts")
def list_mcp_prompts() -> dict[str, Any]:
    """Return built-in reusable MCP workflow prompts for coding agents."""
    prompts = [
        {"name": "review_agent_trail", "description": "Evaluate an agent trail, scan assertion tampers, and draft gate summary", "arguments": ["trail_id"]},
        {"name": "diagnose_queue_culprit", "description": "Inspect failed merge batch and run binary bisection to isolate culprit", "arguments": ["batch_id"]},
        {"name": "verify_repo_provenance", "description": "Trace commit SHA back to authoring agent session and eval run", "arguments": ["repo_id", "commit_sha"]},
        {"name": "audit_outbound_security", "description": "Verify webhooks/mirrors against SSRF and inspect audit Merkle root", "arguments": ["org_id"]},
        {"name": "plan_stack_ci", "description": "Select minimal stack-fast CI stages for changed file globs", "arguments": ["changed_paths"]},
    ]
    return {"count": len(prompts), "prompts": prompts}


@router.post("/rpc")
def mcp_json_rpc_dispatch(body: dict[str, Any], db: Session = Depends(get_db)) -> dict[str, Any]:
    """Minimal MCP JSON-RPC 2.0 endpoint supporting initialize, tools/list, tools/call, resources/list, and resources/read."""
    req_id = body.get("id")
    method = str(body.get("method", "")).strip()
    params = dict(body.get("params") or {})

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "anvilgit-mcp", "version": __version__},
                "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": [s.to_dict() for s in MCP_TOOL_SPECS]}}
    if method == "tools/call":
        t_name = str(params.get("name", "get_platform_kpis"))
        t_args = dict(params.get("arguments") or {})
        if t_name == "validate_outbound_url":
            verdict = ssrf_eng.audit_outbound_url(str(t_args.get("url", "")))
            if not verdict.allowed:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": f"SSRF blocked: {verdict.reason}"}}
        res = invoke_mcp_tool(db, t_name, t_args)
        if not res.get("ok"):
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": res.get("error", "Unknown tool")}}
        return {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "json", "data": res["result"]}], "isError": False}}
    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": list_mcp_resources(db)}}
    if method == "resources/read":
        uri = str(params.get("uri", "anvilgit://platform/overview"))
        out = read_mcp_resource(db, uri)
        if not out.get("found"):
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32002, "message": out.get("error", "Resource not found")}}
        return {"jsonrpc": "2.0", "id": req_id, "result": {"contents": out["contents"]}}
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method '{method or 'empty'}' not supported"}}


@router.get("/tools/category/{category}")
def list_tools_by_category(category: str) -> dict[str, Any]:
    """Return MCP tools registered inside one domain category."""
    cat = category.strip().lower()
    matched = search_mcp_tools(category=cat, limit=100)
    if not matched:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MCP tool category '{category}' not found")
    return {"category": cat, "count": len(matched), "tools": matched}


@router.get("/tools/risk/{risk_tier}")
def list_tools_by_risk_tier(risk_tier: str) -> dict[str, Any]:
    """Filter MCP tools by risk classification (low/medium/high)."""
    tier = risk_tier.strip().lower()
    if tier not in ("low", "medium", "high"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown risk tier '{risk_tier}'")
    matched = search_mcp_tools(risk_tier=tier, limit=100)
    return {"risk_tier": tier, "count": len(matched), "tools": matched}


@router.get("/tools/{tool_name}/schema")
def get_tool_input_schema(tool_name: str) -> dict[str, Any]:
    """Return JSON Schema input specification and risk metadata for one MCP tool."""
    spec = TOOL_SPEC_MAP.get(tool_name.strip())
    if spec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MCP tool '{tool_name}' not found")
    return {
        "name": spec.name,
        "category": spec.category,
        "risk_tier": spec.risk_tier,
        "read_only": spec.read_only,
        "input_schema": spec.input_schema,
    }


@router.post("/tools/{tool_name}/dry-run")
def dry_run_tool(tool_name: str, arguments: dict[str, Any] | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Validate and preview an MCP tool call without mutating DB or recording invocations."""
    spec = TOOL_SPEC_MAP.get(tool_name.strip())
    if spec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MCP tool '{tool_name}' not found")
    args = dict(arguments or {})
    if spec.name == "validate_outbound_url" and "url" in args:
        ssrf_eng.enforce_safe_url(str(args["url"]))
    return invoke_mcp_tool(db, spec.name, args, dry_run=True, record_invocation=False)


@router.post("/tools/{tool_name}/validate-args")
def validate_tool_arguments(tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Check supplied arguments against required keys and known properties of a tool schema."""
    spec = TOOL_SPEC_MAP.get(tool_name.strip())
    if spec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MCP tool '{tool_name}' not found")
    args = dict(arguments or {})
    props = set((spec.input_schema.get("properties") or {}).keys())
    required = set(spec.input_schema.get("required") or [])
    missing = sorted(required - set(args.keys()))
    unknown = sorted(set(args.keys()) - props) if props else []
    ssrf_issue: str | None = None
    if spec.name in ("validate_outbound_url", "plan_mirror_sync") and args.get("url"):
        verdict = ssrf_eng.audit_outbound_url(str(args["url"]))
        if not verdict.allowed:
            ssrf_issue = verdict.reason
    return {
        "tool_name": spec.name,
        "valid": not missing and ssrf_issue is None,
        "missing_required": missing,
        "unknown_keys": unknown,
        "ssrf_issue": ssrf_issue,
    }


@router.get("/resources/categories")
def list_mcp_resource_categories() -> dict[str, Any]:
    """Return MCP resource category breakdown with sample URIs."""
    from anvilgit_base.api.mcp.resources import list_resource_categories

    items = list_resource_categories()
    return {"count": len(items), "categories": items}


@router.get("/resources/search")
def search_resources_endpoint(
    q: str = Query(default=""),
    category: str | None = Query(default=None),
    mime_type: str | None = Query(default=None),
) -> dict[str, Any]:
    """Search MCP resource templates by keyword, category, or MIME type."""
    from anvilgit_base.api.mcp.resources import search_mcp_resources

    matched = search_mcp_resources(q, category=category, mime_type=mime_type)
    return {"query": q, "count": len(matched), "resources": matched}


@router.post("/resources/batch")
def read_resources_batch_endpoint(payload: dict[str, Any] | list[str] | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Read up to 15 anvilgit:// MCP resource URIs in one batch request."""
    from anvilgit_base.api.mcp.resources import batch_read_resources

    if isinstance(payload, list):
        target = [str(u) for u in payload]
    elif isinstance(payload, dict) and payload.get("uris"):
        raw = payload["uris"]
        target = [str(u) for u in raw] if isinstance(raw, list) else [str(raw)]
    else:
        target = ["anvilgit://platform/overview", "anvilgit://platform/ssrf-vectors"]
    return batch_read_resources(db, target)


@router.get("/resources/examples")
def resource_examples_endpoint(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Populate live example URIs for parameterized resource templates from DB."""
    from anvilgit_base.api.mcp.resources import expand_resource_examples

    examples = expand_resource_examples(db)
    return {"count": len(examples), "examples": examples}


@router.get("/prompts/{prompt_name}")
def get_mcp_prompt_detail(prompt_name: str) -> dict[str, Any]:
    """Fetch structured workflow prompt template details by name."""
    catalog = list_mcp_prompts()["prompts"]
    found = next((p for p in catalog if p["name"] == prompt_name.strip()), None)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MCP prompt '{prompt_name}' not found")
    return {
        **found,
        "recommended_tools": [
            s.name for s in MCP_TOOL_SPECS if prompt_name.split("_")[-1] in s.category or prompt_name.split("_")[-1] in s.name
        ][:8],
    }


@router.get("/sessions/{session_id}/trace")
def get_session_mcp_trace(session_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Trace every MCP tool call executed under a specific AgentSession."""
    sess = db.get(AgentSession, session_id)
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"AgentSession '{session_id}' not found")
    calls = list(
        db.execute(
            select(McpToolInvocation)
            .where(McpToolInvocation.session_id == session_id)
            .order_by(McpToolInvocation.invoked_at.asc())
        ).scalars().all()
    )
    return {
        "session_id": session_id,
        "agent_name": sess.agent_name,
        "call_count": len(calls),
        "total_duration_ms": sum(c.duration_ms for c in calls),
        "calls": [
            {
                "id": c.id,
                "tool_name": c.tool_name,
                "status": c.status,
                "duration_ms": c.duration_ms,
                "arguments": c.arguments_json,
                "invoked_at": c.invoked_at.isoformat() if c.invoked_at else None,
            }
            for c in calls
        ],
    }


@router.get("/diagnostics")
def mcp_diagnostics(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Run live self-test verifying 100 tools, resources, and SSRF guard posture."""
    from anvilgit_base.api.mcp.resources import MCP_RESOURCE_TEMPLATES

    ssrf_probes = (
        "http://127.0.0.1/",
        "http://2130706433/",
        "http://0177.0.0.1/",
        "http://100.100.100.200/",
        "http://198.18.0.1/",
        "http://[::ffff:127.0.0.1]/",
        "http://[fd00:ec2::254]/",
        "file:///etc/passwd",
    )
    audit = ssrf_eng.batch_audit_urls(ssrf_probes)
    kpis = invoke_mcp_tool(db, "get_platform_kpis", {}, record_invocation=False)
    return {
        "tool_count": len(MCP_TOOL_SPECS),
        "exact_100_tools": len(MCP_TOOL_SPECS) == 100,
        "resource_templates": len(MCP_RESOURCE_TEMPLATES),
        "ssrf_probes_tested": len(ssrf_probes),
        "ssrf_probes_blocked": audit["blocked_count"],
        "all_ssrf_blocked": audit["blocked_count"] == len(ssrf_probes),
        "kpi_probe_ok": bool(kpis.get("ok")),
    }


@router.get("/capabilities")
def mcp_capabilities() -> dict[str, Any]:
    """Expose MCP protocol capabilities, tool summary, and security boundaries."""
    return {
        "server": "anvilgit-mcp",
        "version": __version__,
        "protocol_version": "2024-11-05",
        "transports": ["http-rest", "json-rpc-2.0"],
        "tools": summarize_tool_categories(),
        "resources": resource_catalog_summary(),
        "security": {
            "ssrf_guard": True,
            "ssrf_http_status": 400,
            "credential_redaction": True,
            "uri_traversal_blocked": True,
        },
    }
