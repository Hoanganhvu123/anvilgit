"""Asynchronous AnvilGit Python SDK client with concurrency, probes, and typed resource bridges."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

import httpx

from .async_resources import (
    AsyncAgentSessionsResource,
    AsyncApiKeysResource,
    AsyncArtifactsResource,
    AsyncAuditEventsResource,
    AsyncBisectRunsResource,
    AsyncBranchesResource,
    AsyncBranchProtectionsResource,
    AsyncChangeIdsResource,
    AsyncCommitsResource,
    AsyncConflictResolutionsResource,
    AsyncEditRadiusResource,
    AsyncMcpToolsResource,
    AsyncMemoryEdgesResource,
    AsyncMergeBatchesResource,
    AsyncMergeQueueResource,
    AsyncMirrorsResource,
    AsyncOrganizationsResource,
    AsyncPackagesResource,
    AsyncPackageVersionsResource,
    AsyncPipelineJobsResource,
    AsyncPipelinesResource,
    AsyncPipelineStagesResource,
    AsyncRepositoriesResource,
    AsyncReviewWaiversResource,
    AsyncRolesResource,
    AsyncRunnersResource,
    AsyncSecretScansResource,
    AsyncStackLayersResource,
    AsyncStacksResource,
    AsyncTagsResource,
    AsyncTamperFindingsResource,
    AsyncTrailCommentsResource,
    AsyncTrailEvalsResource,
    AsyncTrailsResource,
    AsyncUsersResource,
    AsyncWebhookDeliveriesResource,
    AsyncWebhooksResource,
    AsyncWorktreesResource,
)
from .client import SDK_VERSION, AuthSessionInfo, ProbeSnapshot, _normalize_probe_result, format_git_clone_url
from .config import ROOT_PROBE_PATHS, SDKConfig
from .exceptions import AnvilGitAuthError, AnvilGitError
from .pagination import AsyncPaginator, Page, parse_page_dict
from .resources.base import AsyncTypedBridge, compact_dict, normalize_query_params
from .transport import AsyncTransport

TResult = TypeVar("TResult")

ASYNC_RESOURCE_PATHS: dict[str, str] = {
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
class AsyncBatchResult:
    """Aggregated result of bounded concurrent async calls."""

    succeeded: list[Any] = field(default_factory=list)
    errors: list[tuple[int, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def total(self) -> int:
        return len(self.succeeded) + len(self.errors)


class AsyncAnvilGitClient:
    """Asyncio-native AnvilGit client supporting httpx.ASGITransport for in-process FastAPI testing."""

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
        http_client: httpx.AsyncClient | None = None,
        concurrency_limit: int = 8,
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
        self._transport = AsyncTransport(self.config, http_client=http_client)
        self._concurrency_limit = max(1, min(64, int(concurrency_limit)))
        self._closed = False

        self.repositories = AsyncRepositoriesResource(self._transport)
        self.branches = AsyncBranchesResource(self._transport)
        self.commits = AsyncCommitsResource(self._transport)
        self.worktrees = AsyncWorktreesResource(self._transport)
        self.trails = AsyncTrailsResource(self._transport)
        self.tamper_findings = AsyncTamperFindingsResource(self._transport)
        self.stacks = AsyncStacksResource(self._transport)
        self.merge_queue = AsyncMergeQueueResource(self._transport)
        self.bisect_runs = AsyncBisectRunsResource(self._transport)
        self.pipelines = AsyncPipelinesResource(self._transport)
        self.runners = AsyncRunnersResource(self._transport)
        self.packages = AsyncPackagesResource(self._transport)
        self.mirrors = AsyncMirrorsResource(self._transport)
        self.webhooks = AsyncWebhooksResource(self._transport)
        self.audit_logs = AsyncAuditEventsResource(self._transport)

        self.organizations = AsyncOrganizationsResource(self._transport)
        self.users = AsyncUsersResource(self._transport)
        self.api_keys = AsyncApiKeysResource(self._transport)
        self.roles = AsyncRolesResource(self._transport)
        self.tags = AsyncTagsResource(self._transport)
        self.branch_protections = AsyncBranchProtectionsResource(self._transport)
        self.agent_sessions = AsyncAgentSessionsResource(self._transport)
        self.memory_edges = AsyncMemoryEdgesResource(self._transport)
        self.trail_evals = AsyncTrailEvalsResource(self._transport)
        self.edit_radius = AsyncEditRadiusResource(self._transport)
        self.review_waivers = AsyncReviewWaiversResource(self._transport)
        self.trail_comments = AsyncTrailCommentsResource(self._transport)
        self.stack_layers = AsyncStackLayersResource(self._transport)
        self.change_ids = AsyncChangeIdsResource(self._transport)
        self.merge_batches = AsyncMergeBatchesResource(self._transport)
        self.conflict_resolutions = AsyncConflictResolutionsResource(self._transport)
        self.pipeline_stages = AsyncPipelineStagesResource(self._transport)
        self.pipeline_jobs = AsyncPipelineJobsResource(self._transport)
        self.artifacts = AsyncArtifactsResource(self._transport)
        self.package_versions = AsyncPackageVersionsResource(self._transport)
        self.secret_scans = AsyncSecretScansResource(self._transport)
        self.webhook_deliveries = AsyncWebhookDeliveriesResource(self._transport)
        self.mcp_tools = AsyncMcpToolsResource(self._transport)

        self._bridges: dict[str, AsyncTypedBridge] = {
            name: AsyncTypedBridge(self._transport, path) for name, path in ASYNC_RESOURCE_PATHS.items()
        }
        self.issues = self._bridges["issues"]
        self.merge_trains = self._bridges["merge_trains"]
        self.gitlab_ci = self._bridges["gitlab_ci"]
        self.wiki_snippets = self._bridges["wiki_snippets"]
        self.agent_flows = self._bridges["agent_flows"]
        self.pull_requests = self._bridges["pull_requests"]
        self.lfs = self._bridges["lfs"]
        self.github_actions = self._bridges["github_actions"]
        self.community = self._bridges["community"]
        self.eval_hub = self._bridges["eval_hub"]

    @classmethod
    def from_env(
        cls,
        *,
        http_client: httpx.AsyncClient | None = None,
        concurrency_limit: int = 8,
    ) -> AsyncAnvilGitClient:
        """Build AsyncAnvilGitClient using ANVILGIT_* environment variables."""
        return cls(
            config=SDKConfig.from_env(),
            http_client=http_client,
            concurrency_limit=concurrency_limit,
        )

    @classmethod
    def from_asgi_app(
        cls,
        app: Any,
        *,
        base_url: str = "http://anvilgit.test",
        bearer_token: str | None = None,
        api_key: str | None = None,
        max_retries: int = 0,
        raise_app_exceptions: bool = True,
    ) -> AsyncAnvilGitClient:
        """Create an async client wired directly to a FastAPI/ASGI app without TCP sockets."""
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions)
        http_client = httpx.AsyncClient(transport=transport, base_url=base_url)
        return cls(
            base_url=base_url,
            bearer_token=bearer_token,
            api_key=api_key,
            max_retries=max_retries,
            http_client=http_client,
        )

    async def __aenter__(self) -> AsyncAnvilGitClient:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close underlying httpx.AsyncClient session."""
        if not self._closed:
            await self._transport.aclose()
            self._closed = True

    @property
    def is_closed(self) -> bool:
        return self._closed

    def bridge(self, resource_name: str) -> AsyncTypedBridge:
        """Return typed AsyncTypedBridge for any of the 15 canonical core resources."""
        if resource_name not in self._bridges:
            available = ", ".join(sorted(self._bridges.keys()))
            raise KeyError(f"Unknown resource {resource_name!r}; expected one of: {available}")
        return self._bridges[resource_name]

    def set_bearer_token(self, token: str | None) -> None:
        self.config.bearer_token = token.strip() if token else None
        if self.config.bearer_token:
            self.config.api_key = None

    def set_api_key(self, api_key: str | None) -> None:
        self.config.api_key = api_key.strip() if api_key else None
        if self.config.api_key:
            self.config.bearer_token = None

    def clear_credentials(self) -> None:
        self.config.bearer_token = None
        self.config.api_key = None

    async def request_raw(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        return await self._transport.request(
            method,
            path,
            params=normalize_query_params(params),
            json_body=json_body,
            headers=headers,
            idempotency_key=idempotency_key,
        )

    async def health(self) -> dict[str, Any]:
        """Probe root GET /health."""
        return _normalize_probe_result(await self.request_raw("GET", "/health"))

    async def ready(self) -> dict[str, Any]:
        """Probe root GET /ready."""
        return _normalize_probe_result(await self.request_raw("GET", "/ready"))

    async def metrics(self) -> str:
        """Fetch raw root GET /metrics exposition text."""
        payload = await self.request_raw("GET", "/metrics")
        if isinstance(payload, str):
            return payload
        if isinstance(payload, dict):
            return str(payload.get("metrics", payload))
        return str(payload)

    async def probe_all(self) -> ProbeSnapshot:
        """Concurrently query /health, /ready, and /metrics."""
        h_res, r_res, m_res = await asyncio.gather(self.health(), self.ready(), self.metrics())
        return ProbeSnapshot(
            health=h_res,
            ready=r_res,
            metrics_excerpt="\n".join(m_res.splitlines()[:40]),
        )

    async def wait_until_ready(
        self,
        *,
        attempts: int = 10,
        interval_seconds: float = 0.25,
    ) -> bool:
        """Poll /ready until it reports healthy or attempts are exhausted."""
        tries = max(1, int(attempts))
        for idx in range(tries):
            try:
                data = await self.ready()
                if str(data.get("status", "")).lower() in {"ok", "ready", "healthy", "pass"}:
                    return True
            except (AnvilGitError, httpx.HTTPError):
                pass
            if idx + 1 < tries:
                await asyncio.sleep(max(0.0, float(interval_seconds)))
        return False

    async def login(self, email: str, password: str, *, store_token: bool = True) -> dict[str, Any]:
        if not email.strip() or not password:
            raise ValueError("email and password are required")
        resp = await self.request_raw(
            "POST",
            "/api/v1/auth/login",
            json_body={"email": email.strip(), "password": password},
        )
        data = dict(resp) if isinstance(resp, dict) else {"token": resp}
        token = data.get("access_token") or data.get("token")
        if store_token and isinstance(token, str) and token.strip():
            self.set_bearer_token(token)
        return data

    async def me(self) -> AuthSessionInfo:
        resp = await self.request_raw("GET", "/api/v1/auth/me")
        if not isinstance(resp, dict):
            raise AnvilGitAuthError("Invalid /api/v1/auth/me payload", status_code=401)
        return AuthSessionInfo.from_payload(resp)

    async def logout(self, *, clear_local: bool = True) -> dict[str, Any]:
        resp = await self.request_raw("POST", "/api/v1/auth/logout")
        if clear_local:
            self.clear_credentials()
        return dict(resp) if isinstance(resp, dict) else {"status": "logged_out"}

    async def list_page(
        self,
        resource_name: str,
        *,
        page: int = 1,
        page_size: int = 50,
        params: Mapping[str, Any] | None = None,
    ) -> Page[dict[str, Any]]:
        bridge = self.bridge(resource_name)
        query = {"page": max(1, page), "page_size": max(1, min(200, page_size)), **dict(params or {})}
        payload = await bridge.get_json("", params=query)
        return parse_page_dict(payload, page=page, page_size=page_size)

    def iter_resource(
        self,
        resource_name: str,
        *,
        page_size: int = 50,
        max_pages: int = 50,
        params: Mapping[str, Any] | None = None,
    ) -> AsyncPaginator[dict[str, Any]]:
        extra = dict(params or {})

        async def _fetch(page_num: int, size: int) -> Page[dict[str, Any]]:
            return await self.list_page(resource_name, page=page_num, page_size=size, params=extra)

        return AsyncPaginator(_fetch, page_size=page_size, max_pages=max_pages)

    async def fetch_stats_snapshot(
        self,
        resources: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Concurrently collect /stats summaries across selected core resources."""
        targets = list(resources or sorted(ASYNC_RESOURCE_PATHS.keys()))
        sem = asyncio.Semaphore(self._concurrency_limit)

        async def _one(name: str) -> tuple[str, Any]:
            async with sem:
                try:
                    data = await self.bridge(name).get_json("stats")
                    return name, data
                except (AnvilGitError, httpx.HTTPError) as exc:
                    return name, {"error": str(exc)}

        pairs = await asyncio.gather(*(_one(n) for n in targets))
        return {k: v for k, v in pairs}

    async def run_bounded(
        self,
        items: Sequence[Any],
        worker: Callable[[Any], Awaitable[TResult]],
        *,
        limit: int | None = None,
    ) -> AsyncBatchResult:
        """Execute async worker callbacks with bounded concurrency and error capture."""
        sem = asyncio.Semaphore(max(1, limit or self._concurrency_limit))
        result = AsyncBatchResult()

        async def _guard(index: int, item: Any) -> tuple[int, bool, Any]:
            async with sem:
                try:
                    return index, True, await worker(item)
                except Exception as exc:
                    return index, False, f"{type(exc).__name__}: {exc}"

        outcomes = await asyncio.gather(*(_guard(idx, it) for idx, it in enumerate(items)))
        for idx, ok, payload in outcomes:
            if ok:
                result.succeeded.append(payload)
            else:
                result.errors.append((idx, str(payload)))
        return result

    async def v2_overview(self) -> dict[str, Any]:
        data = await self.request_raw("GET", "/api/v2/overview")
        return dict(data) if isinstance(data, dict) else {"raw": data}

    async def v2_search(self, query: str, *, limit: int = 20, scope: str | None = None) -> dict[str, Any]:
        params = compact_dict({"q": query.strip(), "limit": max(1, min(100, limit)), "scope": scope})
        data = await self.request_raw("GET", "/api/v2/search", params=params)
        return dict(data) if isinstance(data, dict) else {"results": data}

    async def v2_capabilities(self) -> dict[str, Any]:
        data = await self.request_raw("GET", "/api/v2/capabilities")
        return dict(data) if isinstance(data, dict) else {"raw": data}

    async def register(
        self,
        email: str,
        password: str,
        *,
        full_name: str = "",
        username: str = "",
        org_slug: str | None = None,
    ) -> dict[str, Any]:
        payload = compact_dict(
            {
                "email": email.strip(),
                "password": password,
                "full_name": full_name.strip() or None,
                "username": username.strip() or None,
                "org_slug": org_slug,
            }
        )
        data = await self.request_raw("POST", "/api/v1/auth/register", json_body=payload)
        return dict(data) if isinstance(data, dict) else {"raw": data}

    async def refresh_token(self, *, store_token: bool = True) -> dict[str, Any]:
        data = await self.request_raw("POST", "/api/v1/auth/refresh")
        out = dict(data) if isinstance(data, dict) else {}
        tok = out.get("access_token") or out.get("token")
        if store_token and isinstance(tok, str) and tok.strip():
            self.set_bearer_token(tok)
        return out

    async def v2_diagnostics(self) -> dict[str, Any]:
        data = await self.request_raw("GET", "/api/v2/diagnostics")
        return dict(data) if isinstance(data, dict) else {"raw": data}

    async def v2_feature_flags(self) -> dict[str, Any]:
        data = await self.request_raw("GET", "/api/v2/feature-flags")
        return dict(data) if isinstance(data, dict) else {"flags": data}

    async def v2_quotas(self) -> dict[str, Any]:
        data = await self.request_raw("GET", "/api/v2/quotas")
        return dict(data) if isinstance(data, dict) else {"quotas": data}

    async def v2_topology(self) -> dict[str, Any]:
        data = await self.request_raw("GET", "/api/v2/topology")
        return dict(data) if isinstance(data, dict) else {"topology": data}

    async def v2_security_summary(self) -> dict[str, Any]:
        data = await self.request_raw("GET", "/api/v2/security")
        return dict(data) if isinstance(data, dict) else {"security": data}

    async def v2_memory_graph(self, *, subpath: str = "", params: Mapping[str, Any] | None = None) -> dict[str, Any]:
        target = f"/api/v2/memory-graph/{subpath.lstrip('/')}" if subpath else "/api/v2/memory-graph"
        data = await self.request_raw("GET", target, params=params)
        return dict(data) if isinstance(data, dict) else {"graph": data}

    async def v2_trails_hub(self, *, subpath: str = "") -> dict[str, Any]:
        target = f"/api/v2/trails-hub/{subpath.lstrip('/')}" if subpath else "/api/v2/trails-hub"
        data = await self.request_raw("GET", target)
        return dict(data) if isinstance(data, dict) else {"trails_hub": data}

    async def v2_ci_registry(self, *, subpath: str = "") -> dict[str, Any]:
        target = f"/api/v2/ci-registry/{subpath.lstrip('/')}" if subpath else "/api/v2/ci-registry"
        data = await self.request_raw("GET", target)
        return dict(data) if isinstance(data, dict) else {"ci_registry": data}

    async def mcp_list_tools(self) -> Any:
        return await self.request_raw("GET", "/api/v2/mcp/tools")

    async def mcp_tool_detail(self, tool_name: str) -> dict[str, Any]:
        clean = tool_name.strip()
        if not clean:
            raise ValueError("tool_name must be non-empty")
        data = await self.request_raw("GET", f"/api/v2/mcp/tools/{clean}")
        return dict(data) if isinstance(data, dict) else {"tool": data}

    async def mcp_resources(self) -> Any:
        return await self.request_raw("GET", "/api/v2/mcp/resources")

    async def mcp_rpc(self, method: str, params: Mapping[str, Any] | None = None, *, req_id: int | str = 1) -> dict[str, Any]:
        body = {"jsonrpc": "2.0", "id": req_id, "method": method.strip(), "params": dict(params or {})}
        data = await self.request_raw("POST", "/api/v2/mcp/rpc", json_body=body)
        return dict(data) if isinstance(data, dict) else {"result": data}

    def git_clone_url(self, org_slug: str, repo_slug: str) -> str:
        return format_git_clone_url(self.config.base_url, org_slug, repo_slug)

    async def batch_get_items(self, resource_name: str, item_ids: Sequence[str]) -> AsyncBatchResult:
        bridge = self.bridge(resource_name)

        async def _fetch_one(item_id: str) -> Any:
            return await bridge.get_json(item_id)

        return await self.run_bounded(list(item_ids), _fetch_one)

    async def verify_all_root_probes(self) -> dict[str, bool]:
        snap = await self.probe_all()
        return {
            "health": str(snap.health.get("status", "")).lower() in {"ok", "healthy", "pass"},
            "ready": str(snap.ready.get("status", "")).lower() in {"ok", "ready", "healthy", "pass"},
            "metrics": bool(snap.metrics_excerpt.strip()),
        }

    async def mcp_search_tools(self, query: str) -> Any:
        return await self.request_raw("GET", "/api/v2/mcp/tools/search", params={"q": query.strip()})

    async def mcp_invoke(self, tool_name: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        clean = tool_name.strip()
        if not clean:
            raise ValueError("tool_name must be non-empty")
        data = await self.request_raw(
            "POST",
            "/api/v2/mcp/invoke",
            json_body={"tool_name": clean, "arguments": dict(arguments or {})},
        )
        return dict(data) if isinstance(data, dict) else {"result": data}

    async def mcp_validate_url(self, url: str) -> dict[str, Any]:
        data = await self.request_raw("POST", "/api/v2/mcp/validate-url", json_body={"url": url})
        return dict(data) if isinstance(data, dict) else {"raw": data}

    def verify_probe_paths(self) -> tuple[str, ...]:
        """Expose configured root probe URLs resolved against base_url."""
        return tuple(self.config.full_url(p) for p in sorted(ROOT_PROBE_PATHS))

    def diagnostics(self) -> dict[str, Any]:
        """Return safe async client diagnostics without exposing secrets."""
        return {
            "sdk_version": SDK_VERSION,
            "mode": "async",
            "closed": self._closed,
            "concurrency_limit": self._concurrency_limit,
            "resource_count": len(ASYNC_RESOURCE_PATHS),
            **self.config.redacted_summary(),
        }

    async def evaluate_trail_bundle(
        self,
        trail_id: str,
        *,
        include_findings: bool = True,
        include_diff: bool = True,
    ) -> dict[str, Any]:
        """Fetch trail detail, diff inspection, and optionally linked tamper findings concurrently."""
        tasks: dict[str, Awaitable[Any]] = {
            "trail": self.bridge("trails").get_json(trail_id),
        }
        if include_diff:
            tasks["diff_inspect"] = self.bridge("trails").get_json(f"{trail_id}/diff-inspect")
        if include_findings:
            tasks["findings"] = self.bridge("tamper_findings").get_json("", params={"trail_id": trail_id})
        names = list(tasks.keys())
        values = await asyncio.gather(*(tasks[n] for n in names), return_exceptions=True)
        bundle: dict[str, Any] = {"trail_id": trail_id}
        for name, val in zip(names, values, strict=True):
            bundle[name] = {"error": str(val)} if isinstance(val, Exception) else val
        return bundle

    async def queue_health_snapshot(self) -> dict[str, Any]:
        """Gather merge queue, active bisect runs, pipelines, and runner capacity concurrently."""
        names = ("merge_queue", "bisect_runs", "pipelines", "runners")
        suffixes = ("stats", "active", "active", "capacity")
        results = await asyncio.gather(
            *(self.bridge(n).get_json(s) for n, s in zip(names, suffixes, strict=True)),
            return_exceptions=True,
        )
        return {
            name: ({"error": str(res)} if isinstance(res, Exception) else res)
            for name, res in zip(names, results, strict=True)
        }
