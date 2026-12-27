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
from anvilgit_base.api.utils.engines.git_lfs_engine import (
    LFS_MEDIA_TYPE,
    ChunkedLocalLfsStore,
    LfsError,
    LfsLockConflictError,
    create_db_lfs_lock,
    format_lfs_lock_payload,
    partition_locks_for_verify,
    process_lfs_batch_request,
    strict_validate_oid,
    strict_validate_slug,
    sync_lfs_object_record,
    unlock_db_lfs_lock,
    validate_lfs_lock_path,
)
from anvilgit_base.config import get_settings
from anvilgit_base.db.models import ApiKey, LfsLock, Organization, Repository, User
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
        description="AnvilGit v3.0.0 — Open-Source GitHub for AI Agents: Git Smart HTTP, Git LFS Batch API & Locks, SSH Keys, Pull Requests, GitHub Actions & GitLab CI DAG Compilers, Agent Repo Cards & Eval Leaderboard, Semantic AST Code Search, Deterministic Agent Trails, Stacked Diffs, Speculative Merge Trains, Duo Agent Flows & 100-Tool MCP Hub.",
        lifespan=lifespan,
    )
    application.state.smart_http_bridge = _create_smart_http_bridge()
    application.state.lfs_store = ChunkedLocalLfsStore(settings.resolved_git_storage_dir() / "_lfs_objects")
    application.state.lfs_mem_locks = {}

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

    def _lookup_repo_in_db(session: Session, org_slug: str, repo_slug: str) -> tuple[Organization, Repository] | None:
        org_row = session.execute(select(Organization).where(Organization.slug == org_slug)).scalar_one_or_none()
        if org_row is None:
            return None
        repo_row = session.execute(
            select(Repository).where(Repository.org_id == org_row.id, Repository.slug == repo_slug)
        ).scalar_one_or_none()
        if repo_row is None:
            return None
        return org_row, repo_row

    def _lfs_actor(request: Request) -> tuple[str | None, str]:
        uid = getattr(request.state, "auth_user_id", None)
        label = getattr(request.state, "auth_email", None) or uid or "anvilgit-anonymous"
        return (str(uid) if uid else None), str(label)

    def _lfs_json(payload: dict[str, Any], status_code: int = 200) -> JSONResponse:
        return JSONResponse(content=payload, status_code=status_code, media_type=LFS_MEDIA_TYPE)

    @application.post("/git/{org}/{repo}.git/info/lfs/objects/batch", tags=["git-lfs"], operation_id="git_lfs_batch")
    async def git_lfs_batch(org: str, repo: str, request: Request) -> Response:
        s_org = strict_validate_slug(org, label="org")
        s_repo = strict_validate_slug(repo, label="repo")
        try:
            body = await request.json()
        except Exception:
            return _lfs_json({"message": "Invalid JSON payload"}, status_code=422)
        if not isinstance(body, dict):
            return _lfs_json({"message": "Batch payload must be a JSON object"}, status_code=422)
        store: ChunkedLocalLfsStore = request.app.state.lfs_store
        base_url = str(request.base_url).rstrip("/")
        try:
            payload = process_lfs_batch_request(
                operation=str(body.get("operation", "")),
                objects=list(body.get("objects") or []),
                org=s_org,
                repo=s_repo,
                base_url=base_url,
                store=store,
                transfers=list(body.get("transfers") or ["basic"]),
                hash_algo=str(body.get("hash_algo", "sha256")),
                auth_header=request.headers.get("authorization"),
            )
        except LfsError as exc:
            return _lfs_json({"message": str(exc)}, status_code=exc.status_code)
        return _lfs_json(payload, status_code=200)

    @application.put("/git/{org}/{repo}.git/info/lfs/objects/{oid}", tags=["git-lfs"], operation_id="git_lfs_upload_object")
    async def git_lfs_upload_object(org: str, repo: str, oid: str, request: Request) -> Response:
        s_org = strict_validate_slug(org, label="org")
        s_repo = strict_validate_slug(repo, label="repo")
        s_oid = strict_validate_oid(oid)
        raw_bytes = await request.body()
        store: ChunkedLocalLfsStore = request.app.state.lfs_store
        try:
            saved = store.put_object(s_org, s_repo, s_oid, raw_bytes)
        except LfsError as exc:
            return _lfs_json({"message": str(exc)}, status_code=exc.status_code)
        actor_id, _ = _lfs_actor(request)
        session, should_close = _resolve_db_session(application)
        try:
            found = _lookup_repo_in_db(session, s_org, s_repo)
            if found is not None:
                org_row, repo_row = found
                sync_lfs_object_record(
                    session,
                    org_id=org_row.id,
                    repo_id=repo_row.id,
                    oid=s_oid,
                    size_bytes=saved["size"],
                    storage_uri=saved["storage_uri"],
                    chunk_count=saved["chunk_count"],
                    verified=True,
                    uploaded_by_id=actor_id,
                )
                session.commit()
        finally:
            if should_close:
                session.close()
        return _lfs_json({"oid": s_oid, "size": saved["size"], "verified": True}, status_code=200)

    @application.get("/git/{org}/{repo}.git/info/lfs/objects/{oid}", tags=["git-lfs"], operation_id="git_lfs_download_object")
    async def git_lfs_download_object(org: str, repo: str, oid: str, request: Request) -> Response:
        s_org = strict_validate_slug(org, label="org")
        s_repo = strict_validate_slug(repo, label="repo")
        s_oid = strict_validate_oid(oid)
        store: ChunkedLocalLfsStore = request.app.state.lfs_store
        try:
            data = store.read_object(s_org, s_repo, s_oid)
        except LfsError as exc:
            return _lfs_json({"message": str(exc)}, status_code=exc.status_code)
        return Response(content=data, status_code=200, media_type="application/octet-stream", headers={"Content-Length": str(len(data))})

    @application.post("/git/{org}/{repo}.git/info/lfs/objects/verify", tags=["git-lfs"], operation_id="git_lfs_verify_object")
    async def git_lfs_verify_object(org: str, repo: str, request: Request) -> Response:
        s_org = strict_validate_slug(org, label="org")
        s_repo = strict_validate_slug(repo, label="repo")
        try:
            body = await request.json()
        except Exception:
            return _lfs_json({"message": "Invalid JSON payload"}, status_code=422)
        s_oid = strict_validate_oid(str(body.get("oid", "")))
        exp_size = body.get("size")
        store: ChunkedLocalLfsStore = request.app.state.lfs_store
        ver = store.verify_object(s_org, s_repo, s_oid, expected_size=exp_size if isinstance(exp_size, int) else None)
        if not ver["exists"]:
            return _lfs_json({"message": "Object not found"}, status_code=404)
        if not ver["verified"]:
            return _lfs_json({"message": f"Object verification failed: {ver['reason']}"}, status_code=422)
        return _lfs_json(ver, status_code=200)

    @application.get("/git/{org}/{repo}.git/info/lfs/locks", tags=["git-lfs"], operation_id="git_lfs_list_locks")
    async def git_lfs_list_locks(org: str, repo: str, request: Request, path: str | None = None, id: str | None = None, refspec: str | None = None, limit: int = 100) -> Response:
        s_org = strict_validate_slug(org, label="org")
        s_repo = strict_validate_slug(repo, label="repo")
        session, should_close = _resolve_db_session(application)
        try:
            found = _lookup_repo_in_db(session, s_org, s_repo)
            if found is not None:
                _, repo_row = found
                stmt = select(LfsLock).where(LfsLock.repo_id == repo_row.id, LfsLock.state == "active")
                if path:
                    stmt = stmt.where(LfsLock.path == validate_lfs_lock_path(path))
                if id:
                    stmt = stmt.where(LfsLock.id == id)
                if refspec:
                    stmt = stmt.where(LfsLock.refspec == refspec)
                rows = session.execute(stmt.limit(max(1, min(limit, 500)))).scalars().all()
                return _lfs_json({"locks": [format_lfs_lock_payload(r) for r in rows]}, status_code=200)
        finally:
            if should_close:
                session.close()
        mem_bucket: dict[str, dict[str, Any]] = request.app.state.lfs_mem_locks.get(f"{s_org}/{s_repo}", {})
        locks_out = [
            format_lfs_lock_payload(entry)
            for entry in mem_bucket.values()
            if entry["state"] == "active"
            and (not path or entry["path"] == validate_lfs_lock_path(path))
            and (not id or entry["id"] == id)
            and (not refspec or entry["refspec"] == refspec)
        ][: max(1, min(limit, 500))]
        return _lfs_json({"locks": locks_out}, status_code=200)

    @application.post("/git/{org}/{repo}.git/info/lfs/locks", tags=["git-lfs"], operation_id="git_lfs_create_lock")
    async def git_lfs_create_lock(org: str, repo: str, request: Request) -> Response:
        s_org = strict_validate_slug(org, label="org")
        s_repo = strict_validate_slug(repo, label="repo")
        try:
            body = await request.json()
        except Exception:
            return _lfs_json({"message": "Invalid JSON payload"}, status_code=422)
        lock_path = validate_lfs_lock_path(str(body.get("path", "")))
        ref_obj = body.get("ref") or {}
        refspec = str(ref_obj.get("name", "refs/heads/main")) if isinstance(ref_obj, dict) else "refs/heads/main"
        actor_id, actor_name = _lfs_actor(request)
        session, should_close = _resolve_db_session(application)
        try:
            found = _lookup_repo_in_db(session, s_org, s_repo)
            if found is not None:
                org_row, repo_row = found
                try:
                    row = create_db_lfs_lock(
                        session,
                        org_id=org_row.id,
                        repo_id=repo_row.id,
                        path=lock_path,
                        owner_name=actor_name,
                        owner_id=actor_id,
                        refspec=refspec,
                    )
                    session.commit()
                except LfsLockConflictError as exc:
                    return _lfs_json({"lock": exc.existing_lock, "message": str(exc)}, status_code=409)
                return _lfs_json({"lock": format_lfs_lock_payload(row)}, status_code=201)
        finally:
            if should_close:
                session.close()
        import uuid as _uuid

        key = f"{s_org}/{s_repo}"
        bucket: dict[str, dict[str, Any]] = request.app.state.lfs_mem_locks.setdefault(key, {})
        for entry in bucket.values():
            if entry["state"] == "active" and entry["path"] == lock_path and entry["refspec"] == refspec:
                return _lfs_json({"lock": format_lfs_lock_payload(entry), "message": "already created lock"}, status_code=409)
        lock_id = str(_uuid.uuid4())
        entry = {"id": lock_id, "path": lock_path, "refspec": refspec, "owner_name": actor_name, "state": "active", "locked_at": utc_now()}
        bucket[lock_id] = entry
        return _lfs_json({"lock": format_lfs_lock_payload(entry)}, status_code=201)

    @application.post("/git/{org}/{repo}.git/info/lfs/locks/verify", tags=["git-lfs"], operation_id="git_lfs_verify_locks")
    async def git_lfs_verify_locks(org: str, repo: str, request: Request) -> Response:
        s_org = strict_validate_slug(org, label="org")
        s_repo = strict_validate_slug(repo, label="repo")
        try:
            body = await request.json()
        except Exception:
            body = {}
        ref_obj = body.get("ref") if isinstance(body, dict) else None
        refspec = str(ref_obj.get("name", "")) if isinstance(ref_obj, dict) and ref_obj.get("name") else None
        cursor = str(body.get("cursor", "")) if isinstance(body, dict) else ""
        limit = int(body.get("limit", 100)) if isinstance(body, dict) and isinstance(body.get("limit"), int) else 100
        _, actor_name = _lfs_actor(request)
        session, should_close = _resolve_db_session(application)
        try:
            found = _lookup_repo_in_db(session, s_org, s_repo)
            if found is not None:
                _, repo_row = found
                rows = session.execute(select(LfsLock).where(LfsLock.repo_id == repo_row.id, LfsLock.state == "active")).scalars().all()
                items = [{"id": r.id, "path": r.path, "refspec": r.refspec, "owner_name": r.owner_name, "state": r.state, "locked_at": r.locked_at} for r in rows]
                return _lfs_json(partition_locks_for_verify(items, actor_name=actor_name, refspec=refspec, cursor=cursor, limit=limit), status_code=200)
        finally:
            if should_close:
                session.close()
        bucket = list(request.app.state.lfs_mem_locks.get(f"{s_org}/{s_repo}", {}).values())
        return _lfs_json(partition_locks_for_verify(bucket, actor_name=actor_name, refspec=refspec, cursor=cursor, limit=limit), status_code=200)

    @application.post("/git/{org}/{repo}.git/info/lfs/locks/{lock_id}/unlock", tags=["git-lfs"], operation_id="git_lfs_unlock_lock")
    async def git_lfs_unlock_lock(org: str, repo: str, lock_id: str, request: Request) -> Response:
        s_org = strict_validate_slug(org, label="org")
        s_repo = strict_validate_slug(repo, label="repo")
        try:
            body = await request.json()
        except Exception:
            body = {}
        force = bool(body.get("force", False)) if isinstance(body, dict) else False
        actor_id, actor_name = _lfs_actor(request)
        session, should_close = _resolve_db_session(application)
        try:
            found = _lookup_repo_in_db(session, s_org, s_repo)
            if found is not None:
                _, repo_row = found
                row = session.execute(select(LfsLock).where(LfsLock.repo_id == repo_row.id, LfsLock.id == lock_id)).scalar_one_or_none()
                if row is None:
                    return _lfs_json({"message": "Lock not found"}, status_code=404)
                try:
                    unlock_db_lfs_lock(session, lock_row=row, actor_name=actor_name, actor_id=actor_id, force=force)
                    session.commit()
                except LfsError as exc:
                    return _lfs_json({"message": str(exc)}, status_code=exc.status_code)
                return _lfs_json({"lock": format_lfs_lock_payload(row)}, status_code=200)
        finally:
            if should_close:
                session.close()
        bucket = request.app.state.lfs_mem_locks.get(f"{s_org}/{s_repo}", {})
        entry = bucket.get(lock_id)
        if entry is None:
            return _lfs_json({"message": "Lock not found"}, status_code=404)
        if entry["owner_name"] != actor_name and not force:
            return _lfs_json({"message": "Only lock owner can unlock without force=true"}, status_code=403)
        entry["state"] = "force_unlocked" if (force and entry["owner_name"] != actor_name) else "released"
        return _lfs_json({"lock": format_lfs_lock_payload(entry)}, status_code=200)

    @application.get("/git/{org}/{repo}.git/{subpath:path}", tags=["git-smart-http"], operation_id="git_smart_http_get")
    async def git_smart_http_get(org: str, repo: str, subpath: str, request: Request) -> Response:
        return await _handle_git_smart_http(org, repo, subpath, request)

    @application.post("/git/{org}/{repo}.git/{subpath:path}", tags=["git-smart-http"], operation_id="git_smart_http_post")
    async def git_smart_http_post(org: str, repo: str, subpath: str, request: Request) -> Response:
        return await _handle_git_smart_http(org, repo, subpath, request)

    application.include_router(build_api_router())
    return application


app = create_app()
