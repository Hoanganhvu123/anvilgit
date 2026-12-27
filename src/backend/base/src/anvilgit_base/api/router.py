"""Top-level API router mounting v1, v2, and mcp routers gracefully when present."""

from __future__ import annotations

import importlib
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status

from anvilgit_base import __version__


def _try_import_router(module_path: str) -> APIRouter | None:
    try:
        mod = importlib.import_module(module_path)
    except ModuleNotFoundError as exc:
        if exc.name and module_path.startswith(exc.name):
            return None
        raise
    candidate: Any = getattr(mod, "router", None) or getattr(mod, "api_router", None)
    return candidate if isinstance(candidate, APIRouter) else None


def _route_path_exists(router: APIRouter, target_path: str) -> bool:
    for route in router.routes:
        if getattr(route, "path", None) == target_path:
            return True
    return False


def build_api_router() -> APIRouter:
    api_router = APIRouter()

    v1_router = _try_import_router("anvilgit_base.api.v1.router")
    if v1_router is not None:
        prefix = "" if any(str(getattr(r, "path", "")).startswith("/api/v1") for r in v1_router.routes) else "/api/v1"
        api_router.include_router(v1_router, prefix=prefix)

    v2_router = _try_import_router("anvilgit_base.api.v2.router")
    if v2_router is not None:
        prefix = "" if any(str(getattr(r, "path", "")).startswith("/api/v2") for r in v2_router.routes) else "/api/v2"
        api_router.include_router(v2_router, prefix=prefix)

    mcp_router = _try_import_router("anvilgit_base.api.mcp.router")
    if mcp_router is not None:
        prefix = "" if any(str(getattr(r, "path", "")).startswith("/api/") for r in mcp_router.routes) else "/api/v2/mcp"
        api_router.include_router(mcp_router, prefix=prefix)

    if not _route_path_exists(api_router, "/api/v1/health"):
        @api_router.get("/api/v1/health", tags=["system"])
        async def api_v1_health() -> dict[str, str]:
            return {"status": "ok", "service": "anvilgit", "version": __version__}

    if not _route_path_exists(api_router, "/api/v1/auth/me"):
        @api_router.get("/api/v1/auth/me", tags=["auth"])
        async def api_v1_auth_me(request: Request) -> dict[str, Any]:
            user_id = getattr(request.state, "auth_user_id", None)
            if not user_id:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication required",
                )
            return {
                "id": user_id,
                "role": getattr(request.state, "auth_role", "developer"),
                "org_id": getattr(request.state, "auth_org_id", None),
                "email": getattr(request.state, "auth_email", None),
                "auth_method": getattr(request.state, "auth_method", "bearer"),
            }

    return api_router
