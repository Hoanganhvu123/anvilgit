"""Synchronous AnvilGit Python SDK client mounting all 25 typed domain resources."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx

from .config import ROOT_PROBE_PATHS, SDKConfig
from .exceptions import AnvilGitAuthError, AnvilGitError
from .resources.agent_flows import AgentFlowsResource
from .resources.audit_logs import AuditLogsResource
from .resources.base import RequestRecorder, RequestTrace, compact_dict, normalize_query_params
from .resources.bisect_runs import BisectRunsResource
from .resources.branches import BranchesResource
from .resources.commits import CommitsResource
from .resources.community import CommunityResource
from .resources.eval_hub import EvalHubResource
from .resources.github_actions import GitHubActionsResource
from .resources.gitlab_ci import GitLabCiResource
from .resources.issues import IssuesResource
from .resources.lfs import LfsAndSshResource
from .resources.merge_queue import MergeQueueResource
from .resources.merge_trains import MergeTrainsResource
from .resources.mirrors import MirrorsResource
from .resources.packages import PackagesResource
from .resources.pipelines import PipelinesResource
from .resources.pull_requests import PullRequestsResource
from .resources.repositories import RepositoriesResource
from .resources.runners import RunnersResource
from .resources.stacks import StacksResource
from .resources.tamper_findings import TamperFindingsResource
from .resources.trails import TrailsResource
from .resources.webhooks import WebhooksResource
from .resources.wiki_snippets import WikiSnippetsResource
from .resources.worktrees import WorktreesResource
from .transport import SyncTransport

SDK_VERSION = "3.0.0"

RESOURCE_ROUTE_MAP: dict[str, str] = {
    "repositories": "/api/v1/repositories",
    "branches": "/api/v1/branches",
    "commits": "/api/v1/commit-records",
    "worktrees": "/api/v1/worktrees",
    "trails": "/api/v1/agent-trails",
    "tamper_findings": "/api/v1/tamper-findings",
    "stacks": "/api/v1/stacks",
    "merge_queue": "/api/v1/merge-queue",
    "bisect_runs": "/api/v1/bisect-runs",
    "pipelines": "/api/v1/pipelines",
    "runners": "/api/v1/runners",
    "packages": "/api/v1/packages",
    "mirrors": "/api/v1/mirrors",
    "webhooks": "/api/v1/webhooks",
    "audit_logs": "/api/v1/audit-logs",
    "issues": "/api/v1/issues",
    "merge_trains": "/api/v1/merge-trains",
    "gitlab_ci": "/api/v1/gitlab-ci",
    "wiki_snippets": "/api/v1/wiki-pages",
    "agent_flows": "/api/v1/agent-flows",
    "pull_requests": "/api/v1/pull-requests",
    "lfs": "/api/v1/lfs-objects",
    "github_actions": "/api/v1/github-actions",
    "community": "/api/v1/repo-stars",
    "eval_hub": "/api/v1/agent-cards",
}


@dataclass(slots=True)
class ProbeSnapshot:
    """Result from querying AnvilGit root operational probes."""

    health: dict[str, Any] = field(default_factory=dict)
    ready: dict[str, Any] = field(default_factory=dict)
    metrics_excerpt: str = ""

    @property
    def is_healthy(self) -> bool:
        h_status = str(self.health.get("status", "")).lower()
        r_status = str(self.ready.get("status", "")).lower()
        return h_status in {"ok", "healthy", "pass"} and r_status in {"ok", "ready", "healthy", "pass", ""}


@dataclass(slots=True)
class AuthSessionInfo:
    """Current authenticated principal returned by /api/v1/auth/me."""

    user_id: str = ""
    email: str = ""
    role: str = ""
    org_id: str = ""
    auth_method: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> AuthSessionInfo:
        return cls(
            user_id=str(data.get("id") or data.get("user_id") or ""),
            email=str(data.get("email") or ""),
            role=str(data.get("role") or ""),
            org_id=str(data.get("org_id") or ""),
            auth_method=str(data.get("auth_method") or ""),
            raw=dict(data),
        )


@dataclass(slots=True)
class ClientDiagnostics:
    """Redacted client health and request telemetry summary."""

    sdk_version: str
    base_url: str
    api_prefix: str
    authenticated_via: str
    mounted_resources: list[str]
    request_error_rate: float
    avg_duration_ms: float
    recent_request_count: int
    timeout_seconds: float
    max_retries: int


def _normalize_probe_result(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict):
        return dict(payload)
    if isinstance(payload, str):
        return {"status": "ok" if payload.strip() else "unknown", "raw": payload[:400]}
    return {"raw": payload}


class AnvilGitClient:
    """Synchronous high-level client for AnvilGit v1/v2 APIs and root probes."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8930",
        *,
        config: SDKConfig | None = None,
        bearer_token: str | None = None,
        api_key: str | None = None,
        api_prefix: str = "/api/v1",
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        retry_backoff_seconds: float = 0.25,
        default_headers: dict[str, str] | None = None,
        http_client: httpx.Client | None = None,
        strict_uuid_paths: bool = False,
        trace_buffer_size: int = 256,
    ) -> None:
        if config is not None:
            self.config = config
        else:
            self.config = SDKConfig(
                base_url=base_url,
                api_prefix=api_prefix,
                bearer_token=bearer_token,
                api_key=api_key,
                timeout_seconds=timeout_seconds,
                max_retries=max_retries,
                retry_backoff_seconds=retry_backoff_seconds,
                default_headers=dict(default_headers or {}),
            )
        self._transport = SyncTransport(self.config, http_client=http_client)
        self._recorder = RequestRecorder(maxlen=trace_buffer_size)
        self._closed = False
        self._strict_uuid_paths = strict_uuid_paths

        self.repositories = RepositoriesResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.branches = BranchesResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.commits = CommitsResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.worktrees = WorktreesResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.trails = TrailsResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.tamper_findings = TamperFindingsResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.stacks = StacksResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.merge_queue = MergeQueueResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.bisect_runs = BisectRunsResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.pipelines = PipelinesResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.runners = RunnersResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.packages = PackagesResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.mirrors = MirrorsResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.webhooks = WebhooksResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.audit_logs = AuditLogsResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.issues = IssuesResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.merge_trains = MergeTrainsResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.gitlab_ci = GitLabCiResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.wiki_snippets = WikiSnippetsResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.agent_flows = AgentFlowsResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.pull_requests = PullRequestsResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.lfs = LfsAndSshResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.github_actions = GitHubActionsResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.community = CommunityResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )
        self.eval_hub = EvalHubResource(
            self._transport, recorder=self._recorder, strict_uuid_paths=strict_uuid_paths
        )

    @classmethod
    def from_env(
        cls,
        *,
        http_client: httpx.Client | None = None,
        strict_uuid_paths: bool = False,
    ) -> AnvilGitClient:
        """Instantiate AnvilGitClient from ANVILGIT_* environment variables."""
        cfg = SDKConfig.from_env()
        return cls(config=cfg, http_client=http_client, strict_uuid_paths=strict_uuid_paths)

    @classmethod
    def from_asgi_app(
        cls,
        app: Any,
        *,
        base_url: str = "http://anvilgit.local",
        bearer_token: str | None = None,
        api_key: str | None = None,
        max_retries: int = 0,
    ) -> AnvilGitClient:
        """Build a client bound to an in-process ASGI app via httpx.WSGITransport fallback or custom client."""
        if callable(getattr(app, "get_client", None)):
            client = app.get_client()
        else:
            client = httpx.Client(base_url=base_url)
        return cls(
            base_url=base_url,
            bearer_token=bearer_token,
            api_key=api_key,
            max_retries=max_retries,
            http_client=client,
        )

    def __enter__(self) -> AnvilGitClient:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying synchronous HTTPX client."""
        if not self._closed:
            self._transport.close()
            self._closed = True

    @property
    def is_closed(self) -> bool:
        return self._closed

    def with_bearer_token(self, token: str) -> AnvilGitClient:
        """Return a sibling client configured with the provided bearer token."""
        if not token or not token.strip():
            raise ValueError("bearer token must be non-empty")
        cfg = SDKConfig(
            base_url=self.config.base_url,
            api_prefix=self.config.api_prefix,
            bearer_token=token.strip(),
            api_key=None,
            timeout_seconds=self.config.timeout_seconds,
            max_retries=self.config.max_retries,
            retry_backoff_seconds=self.config.retry_backoff_seconds,
            user_agent=self.config.user_agent,
            default_headers=dict(self.config.default_headers),
        )
        return AnvilGitClient(config=cfg, strict_uuid_paths=self._strict_uuid_paths)

    def with_api_key(self, api_key: str) -> AnvilGitClient:
        """Return a sibling client configured with the provided X-API-Key."""
        if not api_key or not api_key.strip():
            raise ValueError("api_key must be non-empty")
        cfg = SDKConfig(
            base_url=self.config.base_url,
            api_prefix=self.config.api_prefix,
            bearer_token=None,
            api_key=api_key.strip(),
            timeout_seconds=self.config.timeout_seconds,
            max_retries=self.config.max_retries,
            retry_backoff_seconds=self.config.retry_backoff_seconds,
            user_agent=self.config.user_agent,
            default_headers=dict(self.config.default_headers),
        )
        return AnvilGitClient(config=cfg, strict_uuid_paths=self._strict_uuid_paths)

    def set_bearer_token(self, token: str | None) -> None:
        """Update bearer token in place (clears API key when set)."""
        self.config.bearer_token = token.strip() if token else None
        if self.config.bearer_token:
            self.config.api_key = None

    def set_api_key(self, api_key: str | None) -> None:
        """Update API key in place (clears bearer token when set)."""
        self.config.api_key = api_key.strip() if api_key else None
        if self.config.api_key:
            self.config.bearer_token = None

    def clear_credentials(self) -> None:
        """Remove bearer token and API key from the active SDK config."""
        self.config.bearer_token = None
        self.config.api_key = None

    def request_raw(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        """Send an arbitrary request through the shared sync transport."""
        return self._transport.request(
            method,
            path,
            params=normalize_query_params(params),
            json_body=json_body,
            headers=headers,
            idempotency_key=idempotency_key,
        )

    def health(self) -> dict[str, Any]:
        """Probe root GET /health endpoint."""
        return _normalize_probe_result(self.request_raw("GET", "/health"))

    def ready(self) -> dict[str, Any]:
        """Probe root GET /ready endpoint."""
        return _normalize_probe_result(self.request_raw("GET", "/ready"))

    def metrics(self) -> str:
        """Fetch raw Prometheus/text payload from root GET /metrics endpoint."""
        result = self.request_raw("GET", "/metrics")
        if isinstance(result, str):
            return result
        if isinstance(result, dict):
            return str(result.get("metrics", result))
        return str(result)

    def probe_all(self) -> ProbeSnapshot:
        """Query /health, /ready, and /metrics and bundle them into a ProbeSnapshot."""
        health_data = self.health()
        ready_data = self.ready()
        metrics_text = self.metrics()
        return ProbeSnapshot(
            health=health_data,
            ready=ready_data,
            metrics_excerpt="\n".join(metrics_text.splitlines()[:40]),
        )

    def login(self, email: str, password: str, *, store_token: bool = True) -> dict[str, Any]:
        """Authenticate via POST /api/v1/auth/login and optionally store the issued JWT."""
        if not email.strip() or not password:
            raise ValueError("email and password are required")
        resp = self.request_raw(
            "POST",
            "/api/v1/auth/login",
            json_body={"email": email.strip(), "password": password},
        )
        data = dict(resp) if isinstance(resp, dict) else {"token": resp}
        token = data.get("access_token") or data.get("token")
        if store_token and isinstance(token, str) and token.strip():
            self.set_bearer_token(token)
        return data

    def register(
        self,
        email: str,
        password: str,
        *,
        full_name: str = "",
        username: str = "",
        org_slug: str | None = None,
    ) -> dict[str, Any]:
        """Register a new standard user via POST /api/v1/auth/register."""
        payload = compact_dict(
            {
                "email": email.strip(),
                "password": password,
                "full_name": full_name.strip() or None,
                "username": username.strip() or None,
                "org_slug": org_slug,
            }
        )
        resp = self.request_raw("POST", "/api/v1/auth/register", json_body=payload)
        return dict(resp) if isinstance(resp, dict) else {"raw": resp}

    def me(self) -> AuthSessionInfo:
        """Fetch authenticated session metadata from GET /api/v1/auth/me."""
        resp = self.request_raw("GET", "/api/v1/auth/me")
        if not isinstance(resp, dict):
            raise AnvilGitAuthError("Unexpected /api/v1/auth/me response payload", status_code=401)
        return AuthSessionInfo.from_payload(resp)

    def logout(self, *, clear_local: bool = True) -> dict[str, Any]:
        """Revoke the current JWT via POST /api/v1/auth/logout."""
        resp = self.request_raw("POST", "/api/v1/auth/logout")
        if clear_local:
            self.clear_credentials()
        return dict(resp) if isinstance(resp, dict) else {"status": "logged_out"}

    def refresh_token(self, *, store_token: bool = True) -> dict[str, Any]:
        """Rotate the active JWT via POST /api/v1/auth/refresh."""
        resp = self.request_raw("POST", "/api/v1/auth/refresh")
        data = dict(resp) if isinstance(resp, dict) else {}
        token = data.get("access_token") or data.get("token")
        if store_token and isinstance(token, str) and token.strip():
            self.set_bearer_token(token)
        return data

    def v2_overview(self) -> dict[str, Any]:
        """Fetch consolidated forge overview from GET /api/v2/overview."""
        resp = self.request_raw("GET", "/api/v2/overview")
        return dict(resp) if isinstance(resp, dict) else {"raw": resp}

    def v2_capabilities(self) -> dict[str, Any]:
        """Fetch server capability manifest from GET /api/v2/capabilities."""
        resp = self.request_raw("GET", "/api/v2/capabilities")
        return dict(resp) if isinstance(resp, dict) else {"raw": resp}

    def v2_search(self, query: str, *, limit: int = 20, scope: str | None = None) -> dict[str, Any]:
        """Query federated enterprise search via GET /api/v2/search."""
        params = compact_dict({"q": query.strip(), "limit": max(1, min(100, limit)), "scope": scope})
        resp = self.request_raw("GET", "/api/v2/search", params=params)
        return dict(resp) if isinstance(resp, dict) else {"results": resp}

    def v2_diagnostics(self) -> dict[str, Any]:
        """Fetch enterprise runtime diagnostics from GET /api/v2/diagnostics."""
        resp = self.request_raw("GET", "/api/v2/diagnostics")
        return dict(resp) if isinstance(resp, dict) else {"raw": resp}

    def v2_trails_hub(self, *, subpath: str = "") -> dict[str, Any]:
        target = f"/api/v2/trails-hub/{subpath.lstrip('/')}" if subpath else "/api/v2/trails-hub"
        resp = self.request_raw("GET", target)
        return dict(resp) if isinstance(resp, dict) else {"data": resp}

    def v2_queue_summary(self, *, subpath: str = "") -> dict[str, Any]:
        target = f"/api/v2/queue/{subpath.lstrip('/')}" if subpath else "/api/v2/queue"
        resp = self.request_raw("GET", target)
        return dict(resp) if isinstance(resp, dict) else {"data": resp}

    def v2_memory_graph(self, *, subpath: str = "", params: Mapping[str, Any] | None = None) -> dict[str, Any]:
        target = f"/api/v2/memory-graph/{subpath.lstrip('/')}" if subpath else "/api/v2/memory-graph"
        resp = self.request_raw("GET", target, params=params)
        return dict(resp) if isinstance(resp, dict) else {"data": resp}

    def v2_ci_registry(self, *, subpath: str = "") -> dict[str, Any]:
        target = f"/api/v2/ci-registry/{subpath.lstrip('/')}" if subpath else "/api/v2/ci-registry"
        resp = self.request_raw("GET", target)
        return dict(resp) if isinstance(resp, dict) else {"data": resp}

    def v2_security_audit(self, *, subpath: str = "") -> dict[str, Any]:
        target = f"/api/v2/security/{subpath.lstrip('/')}" if subpath else "/api/v2/security"
        resp = self.request_raw("GET", target)
        return dict(resp) if isinstance(resp, dict) else {"data": resp}

    def v2_exports(self, *, subpath: str = "", params: Mapping[str, Any] | None = None) -> Any:
        target = f"/api/v2/exports/{subpath.lstrip('/')}" if subpath else "/api/v2/exports"
        return self.request_raw("GET", target, params=params)

    def v2_feature_flags(self) -> dict[str, Any]:
        resp = self.request_raw("GET", "/api/v2/feature-flags")
        return dict(resp) if isinstance(resp, dict) else {"flags": resp}

    def v2_quotas(self) -> dict[str, Any]:
        resp = self.request_raw("GET", "/api/v2/quotas")
        return dict(resp) if isinstance(resp, dict) else {"quotas": resp}

    def v2_sla_targets(self) -> dict[str, Any]:
        resp = self.request_raw("GET", "/api/v2/sla-targets")
        return dict(resp) if isinstance(resp, dict) else {"targets": resp}

    def v2_topology(self) -> dict[str, Any]:
        resp = self.request_raw("GET", "/api/v2/topology")
        return dict(resp) if isinstance(resp, dict) else {"topology": resp}

    def v2_engines(self) -> dict[str, Any]:
        resp = self.request_raw("GET", "/api/v2/engines")
        return dict(resp) if isinstance(resp, dict) else {"engines": resp}

    def mcp_list_tools(self, *, query: str | None = None) -> Any:
        """List or search AnvilGit's 100 MCP tools under /api/v2/mcp."""
        if query and query.strip():
            return self.request_raw("GET", "/api/v2/mcp/tools/search", params={"q": query.strip()})
        return self.request_raw("GET", "/api/v2/mcp/tools")

    def mcp_tool_detail(self, tool_name: str) -> dict[str, Any]:
        clean_tool = tool_name.strip()
        if not clean_tool:
            raise ValueError("tool_name must be non-empty")
        resp = self.request_raw("GET", f"/api/v2/mcp/tools/{clean_tool}")
        return dict(resp) if isinstance(resp, dict) else {"tool": resp}

    def mcp_resources(self) -> Any:
        return self.request_raw("GET", "/api/v2/mcp/resources")

    def mcp_rpc(self, method: str, params: Mapping[str, Any] | None = None, *, req_id: int | str = 1) -> dict[str, Any]:
        payload = {"jsonrpc": "2.0", "id": req_id, "method": method.strip(), "params": dict(params or {})}
        resp = self.request_raw("POST", "/api/v2/mcp/rpc", json_body=payload)
        return dict(resp) if isinstance(resp, dict) else {"result": resp}

    def api_route_for(self, resource_name: str) -> str:
        if resource_name not in RESOURCE_ROUTE_MAP:
            raise KeyError(f"Unknown resource {resource_name!r}; expected one of {sorted(RESOURCE_ROUTE_MAP)}")
        return self.config.full_url(RESOURCE_ROUTE_MAP[resource_name])

    def collect_platform_health_matrix(self) -> dict[str, Any]:
        matrix: dict[str, Any] = {}
        probes = self.probe_all()
        matrix["root_healthy"] = probes.is_healthy
        for name, path in RESOURCE_ROUTE_MAP.items():
            try:
                resp = self.request_raw("GET", f"{path}/stats")
                matrix[name] = {"ok": True, "stats": resp}
            except (AnvilGitError, httpx.HTTPError) as exc:
                matrix[name] = {"ok": False, "error": str(exc)}
        return matrix

    def mcp_invoke(self, tool_name: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Invoke a named MCP tool via POST /api/v2/mcp/invoke."""
        clean_tool = tool_name.strip()
        if not clean_tool:
            raise ValueError("tool_name must be non-empty")
        resp = self.request_raw(
            "POST",
            "/api/v2/mcp/invoke",
            json_body={"tool_name": clean_tool, "arguments": dict(arguments or {})},
        )
        return dict(resp) if isinstance(resp, dict) else {"result": resp}

    def mcp_validate_url(self, url: str) -> dict[str, Any]:
        """Run server-side SSRF URL check via POST /api/v2/mcp/validate-url."""
        resp = self.request_raw("POST", "/api/v2/mcp/validate-url", json_body={"url": url})
        return dict(resp) if isinstance(resp, dict) else {"raw": resp}

    def git_clone_url(self, org_slug: str, repo_slug: str) -> str:
        """Construct the canonical Smart HTTP clone URL for an AnvilGit repository."""
        return format_git_clone_url(self.config.base_url, org_slug, repo_slug)

    def mounted_resources(self) -> dict[str, str]:
        """Return mapping of mounted typed resource attribute names to API prefixes."""
        return dict(RESOURCE_ROUTE_MAP)

    def root_probe_paths(self) -> tuple[str, ...]:
        """Return supported root probe paths bypassing /api/v1 prefixing."""
        return tuple(sorted(ROOT_PROBE_PATHS))

    def recent_traces(self, limit: int = 25) -> list[RequestTrace]:
        """Inspect recent SDK request telemetry entries."""
        return self._recorder.recent(limit)

    def clear_traces(self) -> None:
        """Reset recorded SDK request telemetry."""
        self._recorder.clear()

    def diagnostics(self) -> ClientDiagnostics:
        """Return redacted diagnostics describing client auth mode and request stats."""
        if self.config.bearer_token:
            auth_mode = "bearer"
        elif self.config.api_key:
            auth_mode = "api_key"
        else:
            auth_mode = "anonymous"
        return ClientDiagnostics(
            sdk_version=SDK_VERSION,
            base_url=self.config.base_url,
            api_prefix=self.config.api_prefix,
            authenticated_via=auth_mode,
            mounted_resources=sorted(RESOURCE_ROUTE_MAP.keys()),
            request_error_rate=self._recorder.error_rate(),
            avg_duration_ms=self._recorder.avg_duration_ms(),
            recent_request_count=len(self._recorder.recent(256)),
            timeout_seconds=self.config.timeout_seconds,
            max_retries=self.config.max_retries,
        )

    def verify_connectivity(self) -> bool:
        """Return True if /health and /ready both respond with healthy payloads."""
        try:
            snapshot = self.probe_all()
        except AnvilGitError:
            return False
        except httpx.HTTPError:
            return False
        return snapshot.is_healthy

    def resolve_org_from_env(self) -> str:
        """Read default org slug from ANVILGIT_ORG or return 'anvil-labs'."""
        return os.environ.get("ANVILGIT_ORG", "anvil-labs").strip() or "anvil-labs"


def format_git_clone_url(base_url: str, org_slug: str, repo_slug: str) -> str:
    """Format a canonical AnvilGit Smart HTTP clone URL ending with .git."""
    org = org_slug.strip().strip("/")
    repo = repo_slug.strip().strip("/")
    if not org or not repo:
        raise ValueError("org_slug and repo_slug must be non-empty")
    if repo.endswith(".git"):
        repo = repo[:-4]
    return f"{base_url.rstrip('/')}/git/{org}/{repo}.git"
