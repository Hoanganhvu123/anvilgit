"""Aggregate API v1 router mounting all 61 AnvilGit domain routers under /api/v1."""

from __future__ import annotations

import importlib
from typing import Any

from fastapi import APIRouter

V1_A_ROUTE_MODULES: tuple[str, ...] = (
    "auth",
    "organizations",
    "users",
    "api_keys",
    "role_assignments",
    "repositories",
    "branches",
    "commit_records",
    "git_tags",
    "worktrees",
    "branch_protection_rules",
    "agent_sessions",
    "memory_edges",
    "agent_trails",
    "trail_eval_runs",
    "tamper_findings",
    "edit_radius_reports",
    "review_waivers",
    "audit_logs",
    "mcp_tool_invocations",
)

V1_B_ROUTE_MODULES: tuple[str, ...] = (
    "trail_comments",
    "diff_stacks",
    "stack_layers",
    "change_id_records",
    "merge_queue_items",
    "merge_batches",
    "bisect_runs",
    "conflict_resolutions",
    "pipeline_runs",
    "pipeline_stages",
    "pipeline_jobs",
    "ci_runners",
    "artifact_records",
    "package_records",
    "package_versions",
    "repo_mirrors",
    "secret_scan_findings",
    "webhooks",
    "webhook_deliveries",
)

V1_GITLAB_ROUTE_MODULES: tuple[str, ...] = (
    "issues",
    "issue_boards",
    "epics",
    "project_milestones",
    "merge_trains",
    "gitlab_ci_configs",
    "wiki_pages",
    "code_snippets",
    "container_helm_registry",
    "agent_flows",
)

V1_GITHUB_AI_ROUTE_MODULES: tuple[str, ...] = (
    "pull_requests",
    "repo_stars",
    "repo_forks",
    "releases",
    "discussions",
    "lfs_objects",
    "lfs_locks",
    "github_actions",
    "github_action_runs",
    "ssh_keys",
    "agent_cards",
    "eval_leaderboard",
)

V1_ROUTE_MODULES: tuple[str, ...] = (
    V1_A_ROUTE_MODULES + V1_B_ROUTE_MODULES + V1_GITLAB_ROUTE_MODULES + V1_GITHUB_AI_ROUTE_MODULES
)


def _load_child_router(module_name: str) -> APIRouter | None:
    full_path = f"anvilgit_base.api.v1.routes.{module_name}"
    try:
        mod = importlib.import_module(full_path)
    except ModuleNotFoundError as exc:
        if exc.name == full_path or (exc.name and full_path.startswith(f"{exc.name}.")):
            return None
        raise
    candidate: Any = getattr(mod, "router", None)
    if isinstance(candidate, APIRouter):
        return candidate
    return None


_EXPLICIT_MOUNT_PREFIXES: dict[str, str] = {
    "gitlab_ci_configs": "/gitlab-ci",
    "container_helm_registry": "/container-helm",
}


def _resolve_mount_prefix(child: APIRouter, module_name: str) -> str:
    expected = _EXPLICIT_MOUNT_PREFIXES.get(module_name, "/" + module_name.replace("_", "-"))
    routes = list(child.routes)
    if not routes:
        return f"/api/v1{expected}"
    sample_path = str(getattr(routes[0], "path", ""))
    if sample_path.startswith("/api/v1/") or sample_path == "/api/v1":
        return ""
    child_prefix = str(getattr(child, "prefix", "") or "")
    if child_prefix.startswith("/api/v1"):
        return ""
    if child_prefix:
        return "/api/v1"
    if sample_path.startswith(f"{expected}/") or sample_path == expected:
        return "/api/v1"
    return f"/api/v1{expected}"


def build_v1_router() -> APIRouter:
    v1_router = APIRouter()
    loaded_modules: list[str] = []
    for mod_name in V1_ROUTE_MODULES:
        child = _load_child_router(mod_name)
        if child is None:
            continue
        mount_prefix = _resolve_mount_prefix(child, mod_name)
        v1_router.include_router(child, prefix=mount_prefix)
        loaded_modules.append(mod_name)
    v1_router.routes_loaded = loaded_modules  # type: ignore[attr-defined]
    return v1_router


router = build_v1_router()
