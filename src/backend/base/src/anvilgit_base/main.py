"""AnvilGit FastAPI application factory with outermost CORS, credential validation middleware, and Git Smart HTTP routes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from anvilgit_base import __version__
from anvilgit_base.api.router import build_api_router
from anvilgit_base.config import get_settings
from anvilgit_base.db.models import ApiKey, User
from anvilgit_base.db.session import get_db, get_engine, init_db
from anvilgit_base.git_core.smart_http import GitSmartHttpBridge, SmartHttpError
from anvilgit_base.security import decode_access_token, hash_api_key, utc_now


def _resolve_db_session(app: FastAPI) -> tuple[Session, bool]:
    """Yield DB session honoring FastAPI dependency overrides on get_db."""
    override = app.dependency_overrides.get(get_db)
    if override is not None:
        gen = override()
        session = next(gen)
        return session, False
    gen = get_db()
    return next(gen), True


def _validate_api_key_in_db(app: FastAPI, raw_key: str) -> dict[str, Any] | None:
    if not raw_key or not raw_key.strip():
        return None
    digest = hash_api_key(raw_key.strip())
    session, should_close = _resolve_db_session(app)
    try:
        key_row = session.execute(select(ApiKey).where(ApiKey.key_hash == digest)).scalar_one_or_none()
        if key_row is None or not key_row.is_active or key_row.revoked_at is not None:
            return None
        if key_row.expires_at is not None:
            exp_dt = key_row.expires_at
            now = utc_now()
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=now.tzinfo)
            if exp_dt <= now:
                return None
        user_row = session.get(User, key_row.user_id)
        if user_row is None or not user_row.is_active:
            return None
        return {
            "user_id": user_row.id,
            "role": user_row.role,
            "org_id": user_row.org_id,
            "email": user_row.email,
            "auth_method": "api_key",
        }
    except Exception:
        return None
    finally:
        if should_close:
            session.close()


def _create_smart_http_bridge() -> GitSmartHttpBridge:
    settings = get_settings()
    return GitSmartHttpBridge(
        storage_root=settings.resolved_git_storage_dir(),
        backend_executable=settings.resolved_git_http_backend(),
    )


def create_app() -> FastAPI:
    """Create and configure AnvilGit FastAPI application."""
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        init_db()
        if settings.seed_on_startup:
            from anvilgit_base.db.seed import seed_demo_data
            from anvilgit_base.db.session import get_session_factory

            with get_session_factory()() as session:
                seed_demo_data(session)
        yield

    application = FastAPI(
        title="AnvilGit API",
        version=__version__,
        description="Agent-Native Git Forge — Deterministic Agent Trails, Stacked Diffs, Speculative Merge Queue, Selective DAG CI, Package Registry, Git Smart HTTP & MCP Hub.",
        lifespan=lifespan,
    )
    application.state.smart_http_bridge = _create_smart_http_bridge()

    @application.middleware("http")
    async def validate_supplied_credentials(request: Request, call_next: Any) -> Response:
        if request.method.upper() == "OPTIONS":
            return await call_next(request)

        raw_path_bytes: bytes = request.scope.get("raw_path", b"")
        raw_path_lower = raw_path_bytes.decode("latin-1", errors="ignore").lower()
        if request.url.path.startswith("/git/") or raw_path_lower.startswith("/git/"):
            if "%2e%2e" in raw_path_lower or "%2f" in raw_path_lower or "%5c" in raw_path_lower or ".." in request.url.path or "\\" in request.url.path:
                return JSONResponse(status_code=400, content={"detail": "Path traversal blocked"})

        auth_header = request.headers.get("authorization")
        api_key_header = request.headers.get("x-api-key")

        request.state.auth_user_id = None
        request.state.auth_role = None
        request.state.auth_org_id = None
        request.state.auth_email = None
        request.state.auth_method = None

        if auth_header is not None:
            parts = auth_header.strip().split(" ", 1)
            if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
                return JSONResponse(status_code=401, content={"detail": "Invalid Authorization Bearer header"})
            token = parts[1].strip()
            try:
                claims = decode_access_token(token, check_revocation=True)
            except Exception as exc:
                return JSONResponse(status_code=401, content={"detail": f"Invalid or revoked bearer token: {exc}"})
            request.state.auth_user_id = str(claims.get("sub", ""))
            request.state.auth_role = str(claims.get("role", "developer"))
            request.state.auth_org_id = claims.get("org_id")
            request.state.auth_email = claims.get("email")
            request.state.auth_method = "bearer"

        if api_key_header is not None:
            verified = _validate_api_key_in_db(application, api_key_header)
            if verified is None:
                return JSONResponse(status_code=401, content={"detail": "Invalid, expired, or revoked X-API-Key"})
            request.state.auth_user_id = verified["user_id"]
            request.state.auth_role = verified["role"]
            request.state.auth_org_id = verified["org_id"]
            request.state.auth_email = verified["email"]
            request.state.auth_method = verified["auth_method"]

        return await call_next(request)

    # Registered AFTER validate_supplied_credentials so CORSMiddleware is OUTERMOST (attaches ACAO on 401).
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "anvilgit", "version": __version__}

    @application.get("/ready", tags=["system"])
    async def ready() -> Response:
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception as exc:
            return JSONResponse(status_code=503, content={"status": "unavailable", "detail": str(exc)})
        return JSONResponse(status_code=200, content={"status": "ready", "version": __version__})

    @application.get("/metrics", tags=["system"])
    async def metrics(request: Request) -> dict[str, Any]:
        bridge: GitSmartHttpBridge = request.app.state.smart_http_bridge
        return {
            "service": "anvilgit",
            "version": __version__,
            "git_smart_http": bridge.metrics.snapshot(),
        }

    async def _handle_git_smart_http(org: str, repo: str, subpath: str, request: Request) -> Response:
        raw_path_bytes: bytes = request.scope.get("raw_path", b"")
        raw_path_lower = raw_path_bytes.decode("latin-1", errors="ignore").lower()
        if "%2e%2e" in raw_path_lower or "%5c" in raw_path_lower or ".." in subpath:
            return JSONResponse(status_code=400, content={"detail": "Path traversal blocked"})
        bridge: GitSmartHttpBridge = request.app.state.smart_http_bridge
        body = await request.body()
        remote_user = getattr(request.state, "auth_user_id", None) or "anvilgit-anonymous"
        client_host = request.client.host if request.client else "127.0.0.1"
        try:
            result = bridge.dispatch_request(
                method=request.method,
                org=org,
                repo=repo,
                subpath=subpath,
                query_string=request.url.query,
                headers=dict(request.headers),
                body=body,
                remote_user=str(remote_user),
                remote_addr=client_host,
            )
        except SmartHttpError as exc:
            return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})
        return Response(content=result.body, status_code=result.status_code, headers=result.headers)

    @application.get("/git/{org}/{repo}.git/{subpath:path}", tags=["git-smart-http"], operation_id="git_smart_http_get")
    async def git_smart_http_get(org: str, repo: str, subpath: str, request: Request) -> Response:
        return await _handle_git_smart_http(org, repo, subpath, request)

    @application.post("/git/{org}/{repo}.git/{subpath:path}", tags=["git-smart-http"], operation_id="git_smart_http_post")
    async def git_smart_http_post(org: str, repo: str, subpath: str, request: Request) -> Response:
        return await _handle_git_smart_http(org, repo, subpath, request)

    application.include_router(build_api_router())
    return application


app = create_app()
