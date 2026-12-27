"""Real Git Smart HTTP CGI bridge wrapping git-http-backend with strict traversal guards and pre-receive hooks."""

from __future__ import annotations

import gzip
import os
import re
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from anvilgit_base.git_core.object_store import BareObjectStore, init_bare_repo
from anvilgit_base.git_core.pkt_line import (
    NegotiationError,
    PktLineError,
    PushCommand,
    RefAdvertisement,
    format_report_status,
    parse_receive_pack_commands,
    parse_v1_ref_advertisement,
)

SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
ALLOWED_SERVICES = frozenset({"git-upload-pack", "git-receive-pack"})
ALLOWED_SMART_PATHS = frozenset({"info/refs", "git-upload-pack", "git-receive-pack", "HEAD"})
MAX_DECOMPRESSED_BODY = 128 * 1024 * 1024
CGI_TIMEOUT_SECONDS = 60

CONTENT_TYPE_UPLOAD_ADV = "application/x-git-upload-pack-advertisement"
CONTENT_TYPE_RECEIVE_ADV = "application/x-git-receive-pack-advertisement"
CONTENT_TYPE_UPLOAD_RES = "application/x-git-upload-pack-result"
CONTENT_TYPE_RECEIVE_RES = "application/x-git-receive-pack-result"

PreReceiveCallback = Callable[[str, str, Path, tuple[PushCommand, ...], bytes], tuple[bool, dict[str, str | None], str]]
PostReceiveCallback = Callable[[str, str, Path, tuple[PushCommand, ...]], None]


class SmartHttpError(Exception):
    """Base error mapped directly to an HTTP status by FastAPI Smart HTTP routes."""

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class TraversalBlockedError(SmartHttpError):
    """Raised when an org, repo, or subpath attempts path traversal."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=400)


class ServiceNotAllowedError(SmartHttpError):
    """Raised for unsupported Git Smart HTTP service names or HTTP verbs."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=403)


class BackendUnavailableError(SmartHttpError):
    """Raised when git-http-backend executable cannot be located."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=503)


@dataclass(frozen=True)
class SmartHttpRoute:
    org: str
    repo: str
    subpath: str
    service: str | None
    is_write: bool


@dataclass(frozen=True)
class SmartHttpResult:
    status_code: int
    headers: dict[str, str]
    body: bytes
    service: str | None = None
    advertised_refs: dict[str, str] = field(default_factory=dict)
    commands: tuple[PushCommand, ...] = ()
    duration_ms: float = 0.0


@dataclass
class SmartHttpMetrics:
    lock: threading.Lock = field(default_factory=threading.Lock)
    requests_total: int = 0
    info_refs_total: int = 0
    upload_pack_total: int = 0
    receive_pack_total: int = 0
    blocked_traversal: int = 0
    blocked_pre_receive: int = 0
    errors_total: int = 0
    bytes_in: int = 0
    bytes_out: int = 0

    def record(self, kind: str, *, in_bytes: int = 0, out_bytes: int = 0, status_code: int = 200) -> None:
        with self.lock:
            self.requests_total += 1
            self.bytes_in += in_bytes
            self.bytes_out += out_bytes
            if kind == "info/refs":
                self.info_refs_total += 1
            elif kind == "git-upload-pack":
                self.upload_pack_total += 1
            elif kind == "git-receive-pack":
                self.receive_pack_total += 1
            elif kind == "traversal":
                self.blocked_traversal += 1
            elif kind == "pre_receive_block":
                self.blocked_pre_receive += 1
            if status_code >= 400:
                self.errors_total += 1

    def snapshot(self) -> dict[str, int]:
        with self.lock:
            return {
                "requests_total": self.requests_total,
                "info_refs_total": self.info_refs_total,
                "upload_pack_total": self.upload_pack_total,
                "receive_pack_total": self.receive_pack_total,
                "blocked_traversal": self.blocked_traversal,
                "blocked_pre_receive": self.blocked_pre_receive,
                "errors_total": self.errors_total,
                "bytes_in": self.bytes_in,
                "bytes_out": self.bytes_out,
            }


def validate_repo_slug(slug: str, *, label: str = "slug") -> str:
    candidate = slug.strip() if isinstance(slug, str) else ""
    if candidate.endswith(".git") and label == "repo":
        candidate = candidate[:-4]
    if not candidate or ".." in candidate or "/" in candidate or "\\" in candidate or "\x00" in candidate:
        raise TraversalBlockedError(f"Unsafe {label}: traversal characters detected")
    if candidate.startswith(".") or candidate.endswith("."):
        raise TraversalBlockedError(f"Unsafe {label}: leading or trailing dot is forbidden")
    if not SLUG_RE.fullmatch(candidate):
        raise TraversalBlockedError(f"Invalid {label}: {slug!r}")
    return candidate


def validate_git_subpath(subpath: str) -> str:
    raw = (subpath or "").lstrip("/")
    if not raw or "\\" in raw or "\x00" in raw or ".." in raw:
        raise TraversalBlockedError(f"Unsafe Git Smart HTTP subpath: {subpath!r}")
    normalized = raw.rstrip("/")
    if normalized in ALLOWED_SMART_PATHS:
        return normalized
    if re.fullmatch(r"objects/[0-9a-f]{2}/[0-9a-f]{38,62}", normalized):
        return normalized
    if re.fullmatch(r"objects/pack/pack-[0-9a-f]{40,64}\.(?:pack|idx)", normalized):
        return normalized
    if normalized in ("objects/info/packs", "objects/info/alternates"):
        return normalized
    raise SmartHttpError(f"Unsupported Git Smart HTTP path: {normalized}", status_code=404)


def resolve_safe_repo_path(storage_root: Path, org: str, repo: str, *, must_exist: bool = True) -> Path:
    safe_org = validate_repo_slug(org, label="org")
    safe_repo = validate_repo_slug(repo, label="repo")
    root_resolved = storage_root.resolve()
    candidate = (root_resolved / safe_org / f"{safe_repo}.git").resolve()
    if not candidate.is_relative_to(root_resolved):
        raise TraversalBlockedError("Resolved repository path escapes GIT_STORAGE_ROOT")
    if candidate.parent.parent != root_resolved:
        raise TraversalBlockedError("Repository nesting depth violation")
    if must_exist and not (candidate.is_dir() and (candidate / "HEAD").is_file()):
        raise SmartHttpError(f"Repository {safe_org}/{safe_repo}.git not found", status_code=404)
    return candidate


def classify_smart_http_request(
    method: str,
    org: str,
    repo: str,
    subpath: str,
    query_string: str,
) -> SmartHttpRoute:
    safe_org = validate_repo_slug(org, label="org")
    safe_repo = validate_repo_slug(repo, label="repo")
    clean_path = validate_git_subpath(subpath)
    verb = method.upper()
    qs = parse_qs(query_string, keep_blank_values=False)
    if clean_path == "info/refs":
        if verb != "GET":
            raise ServiceNotAllowedError(f"Method {verb} not allowed on info/refs")
        services = qs.get("service", [])
        if not services:
            raise ServiceNotAllowedError("Dumb HTTP protocol is disabled; supply ?service=")
        svc = services[0]
        if svc not in ALLOWED_SERVICES:
            raise ServiceNotAllowedError(f"Service {svc!r} is not allowed")
        return SmartHttpRoute(
            org=safe_org,
            repo=safe_repo,
            subpath=clean_path,
            service=svc,
            is_write=(svc == "git-receive-pack"),
        )
    if clean_path in ("git-upload-pack", "git-receive-pack"):
        if verb != "POST":
            raise ServiceNotAllowedError(f"Method {verb} not allowed on {clean_path}")
        return SmartHttpRoute(
            org=safe_org,
            repo=safe_repo,
            subpath=clean_path,
            service=clean_path,
            is_write=(clean_path == "git-receive-pack"),
        )
    if verb != "GET":
        raise ServiceNotAllowedError(f"Method {verb} not allowed on {clean_path}")
    return SmartHttpRoute(org=safe_org, repo=safe_repo, subpath=clean_path, service=None, is_write=False)


def decode_request_body(body: bytes, content_encoding: str | None) -> bytes:
    encoding = (content_encoding or "").strip().lower()
    if not encoding or encoding == "identity":
        return body
    if encoding != "gzip":
        raise SmartHttpError(f"Unsupported Content-Encoding: {encoding}", status_code=415)
    try:
        decompressed = gzip.decompress(body)
    except (OSError, EOFError) as exc:
        raise SmartHttpError(f"Malformed gzip payload: {exc}", status_code=400) from exc
    if len(decompressed) > MAX_DECOMPRESSED_BODY:
        raise SmartHttpError("Decompressed Git payload exceeds limit", status_code=413)
    return decompressed


def build_cgi_env(
    storage_root: Path,
    *,
    method: str,
    path_info: str,
    query_string: str,
    content_type: str,
    content_length: int,
    remote_user: str = "anvilgit-anonymous",
    remote_addr: str = "127.0.0.1",
    git_protocol: str | None = None,
) -> dict[str, str]:
    safe_env: dict[str, str] = {}
    for passthrough in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "HOME", "PATHEXT", "COMSPEC"):
        val = os.environ.get(passthrough)
        if val:
            safe_env[passthrough] = val
    safe_env.update(
        {
            "GIT_PROJECT_ROOT": str(storage_root.resolve()),
            "GIT_HTTP_EXPORT_ALL": "1",
            "REQUEST_METHOD": method.upper(),
            "PATH_INFO": path_info if path_info.startswith("/") else f"/{path_info}",
            "QUERY_STRING": query_string,
            "CONTENT_TYPE": content_type,
            "CONTENT_LENGTH": str(max(0, content_length)),
            "REMOTE_USER": remote_user[:128],
            "REMOTE_ADDR": remote_addr[:64],
            "SERVER_PROTOCOL": "HTTP/1.1",
            "GATEWAY_INTERFACE": "CGI/1.1",
            "SERVER_SOFTWARE": "AnvilGit-SmartHTTP/1.0.0",
            "GIT_HTTP_MAX_REQUEST_BUFFER": str(MAX_DECOMPRESSED_BODY),
        }
    )
    if git_protocol:
        safe_env["GIT_PROTOCOL"] = git_protocol[:64]
    return safe_env


def parse_cgi_response(raw_stdout: bytes) -> tuple[int, dict[str, str], bytes]:
    if b"\r\n\r\n" in raw_stdout:
        header_blob, body = raw_stdout.split(b"\r\n\r\n", 1)
    elif b"\n\n" in raw_stdout:
        header_blob, body = raw_stdout.split(b"\n\n", 1)
    else:
        raise SmartHttpError("CGI backend returned response without header separator", status_code=502)
    status_code = 200
    headers: dict[str, str] = {}
    for raw_line in header_blob.splitlines():
        line = raw_line.decode("latin-1", errors="replace").strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        lower_key = key.strip().lower()
        clean_val = value.strip()
        if lower_key == "status":
            first_tok = clean_val.split(" ", 1)[0]
            try:
                status_code = int(first_tok)
            except ValueError:
                status_code = 502
            continue
        if lower_key in ("transfer-encoding", "connection", "content-length"):
            continue
        headers[lower_key] = clean_val
    headers.setdefault("cache-control", "no-cache")
    return status_code, headers, body


class GitSmartHttpBridge:
    """Executes real Git Smart HTTP operations via git-http-backend with shell=False."""

    def __init__(
        self,
        storage_root: Path,
        backend_executable: Path,
        *,
        timeout_seconds: int = CGI_TIMEOUT_SECONDS,
        pre_receive_hook: PreReceiveCallback | None = None,
        post_receive_hook: PostReceiveCallback | None = None,
    ) -> None:
        self.storage_root = storage_root.resolve()
        self.storage_root.mkdir(parents=True, exist_ok=True)
        self.backend_executable = Path(backend_executable)
        self.timeout_seconds = timeout_seconds
        self.pre_receive_hook = pre_receive_hook
        self.post_receive_hook = post_receive_hook
        self.metrics = SmartHttpMetrics()

    def ensure_bare_repo(self, org: str, repo: str, *, default_branch: str = "main") -> Path:
        repo_path = resolve_safe_repo_path(self.storage_root, org, repo, must_exist=False)
        if not repo_path.is_dir():
            init_bare_repo(repo_path, default_branch=default_branch)
        return repo_path

    def _run_cgi(
        self,
        *,
        method: str,
        path_info: str,
        query_string: str,
        content_type: str,
        body: bytes,
        remote_user: str,
        remote_addr: str,
        git_protocol: str | None,
    ) -> tuple[int, dict[str, str], bytes]:
        if not self.backend_executable.is_file():
            raise BackendUnavailableError(f"git-http-backend not found at {self.backend_executable}")
        env = build_cgi_env(
            self.storage_root,
            method=method,
            path_info=path_info,
            query_string=query_string,
            content_type=content_type,
            content_length=len(body),
            remote_user=remote_user,
            remote_addr=remote_addr,
            git_protocol=git_protocol,
        )
        try:
            proc = subprocess.run(
                [str(self.backend_executable)],
                input=body,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                shell=False,
                timeout=self.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise SmartHttpError(f"git-http-backend timed out after {self.timeout_seconds}s", status_code=504) from exc
        except OSError as exc:
            raise BackendUnavailableError(f"Failed launching git-http-backend: {exc}") from exc
        if proc.returncode != 0 and not proc.stdout:
            err_text = proc.stderr.decode("utf-8", errors="replace").strip()
            raise SmartHttpError(f"git-http-backend exited {proc.returncode}: {err_text[:300]}", status_code=502)
        return parse_cgi_response(proc.stdout)

    def handle_info_refs(
        self,
        org: str,
        repo: str,
        service: str,
        *,
        remote_user: str = "anvilgit-anonymous",
        remote_addr: str = "127.0.0.1",
        git_protocol: str | None = None,
    ) -> SmartHttpResult:
        started = time.perf_counter()
        route = classify_smart_http_request("GET", org, repo, "info/refs", f"service={service}")
        resolve_safe_repo_path(self.storage_root, route.org, route.repo, must_exist=True)
        path_info = f"/{route.org}/{route.repo}.git/info/refs"
        status_code, headers, body = self._run_cgi(
            method="GET",
            path_info=path_info,
            query_string=f"service={route.service}",
            content_type="",
            body=b"",
            remote_user=remote_user,
            remote_addr=remote_addr,
            git_protocol=git_protocol,
        )
        advertised: dict[str, str] = {}
        if status_code == 200 and route.service:
            expected_ct = CONTENT_TYPE_UPLOAD_ADV if route.service == "git-upload-pack" else CONTENT_TYPE_RECEIVE_ADV
            headers["content-type"] = expected_ct
            try:
                parsed: RefAdvertisement = parse_v1_ref_advertisement(body)
                advertised = dict(parsed.refs)
            except (PktLineError, NegotiationError):
                advertised = {}
        self.metrics.record("info/refs", out_bytes=len(body), status_code=status_code)
        return SmartHttpResult(
            status_code=status_code,
            headers=headers,
            body=body,
            service=route.service,
            advertised_refs=advertised,
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )

    def handle_upload_pack(
        self,
        org: str,
        repo: str,
        body: bytes,
        *,
        content_type: str = "application/x-git-upload-pack-request",
        content_encoding: str | None = None,
        remote_user: str = "anvilgit-anonymous",
        remote_addr: str = "127.0.0.1",
        git_protocol: str | None = None,
    ) -> SmartHttpResult:
        started = time.perf_counter()
        route = classify_smart_http_request("POST", org, repo, "git-upload-pack", "")
        resolve_safe_repo_path(self.storage_root, route.org, route.repo, must_exist=True)
        decoded = decode_request_body(body, content_encoding)
        status_code, headers, resp_body = self._run_cgi(
            method="POST",
            path_info=f"/{route.org}/{route.repo}.git/git-upload-pack",
            query_string="",
            content_type=content_type or "application/x-git-upload-pack-request",
            body=decoded,
            remote_user=remote_user,
            remote_addr=remote_addr,
            git_protocol=git_protocol,
        )
        if status_code == 200:
            headers.setdefault("content-type", CONTENT_TYPE_UPLOAD_RES)
        self.metrics.record("git-upload-pack", in_bytes=len(decoded), out_bytes=len(resp_body), status_code=status_code)
        return SmartHttpResult(
            status_code=status_code,
            headers=headers,
            body=resp_body,
            service="git-upload-pack",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )

    def handle_receive_pack(
        self,
        org: str,
        repo: str,
        body: bytes,
        *,
        content_type: str = "application/x-git-receive-pack-request",
        content_encoding: str | None = None,
        remote_user: str = "anvilgit-anonymous",
        remote_addr: str = "127.0.0.1",
        git_protocol: str | None = None,
    ) -> SmartHttpResult:
        started = time.perf_counter()
        route = classify_smart_http_request("POST", org, repo, "git-receive-pack", "")
        repo_path = resolve_safe_repo_path(self.storage_root, route.org, route.repo, must_exist=True)
        decoded = decode_request_body(body, content_encoding)
        commands: tuple[PushCommand, ...] = ()
        if decoded:
            try:
                update_req = parse_receive_pack_commands(decoded)
                commands = update_req.commands
            except (PktLineError, NegotiationError):
                commands = ()
        if self.pre_receive_hook is not None and commands:
            allowed, ref_results, unpack_msg = self.pre_receive_hook(
                route.org, route.repo, repo_path, commands, decoded
            )
            if not allowed:
                report = format_report_status(unpack_status=unpack_msg or "ok", ref_results=ref_results)
                self.metrics.record("pre_receive_block", in_bytes=len(decoded), out_bytes=len(report), status_code=403)
                return SmartHttpResult(
                    status_code=200,
                    headers={"content-type": CONTENT_TYPE_RECEIVE_RES, "cache-control": "no-cache", "x-anvilgit-guard": "blocked"},
                    body=report,
                    service="git-receive-pack",
                    commands=commands,
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                )
        status_code, headers, resp_body = self._run_cgi(
            method="POST",
            path_info=f"/{route.org}/{route.repo}.git/git-receive-pack",
            query_string="",
            content_type=content_type or "application/x-git-receive-pack-request",
            body=decoded,
            remote_user=remote_user,
            remote_addr=remote_addr,
            git_protocol=git_protocol,
        )
        if status_code == 200:
            headers.setdefault("content-type", CONTENT_TYPE_RECEIVE_RES)
            if self.post_receive_hook is not None and commands:
                self.post_receive_hook(route.org, route.repo, repo_path, commands)
        self.metrics.record("git-receive-pack", in_bytes=len(decoded), out_bytes=len(resp_body), status_code=status_code)
        return SmartHttpResult(
            status_code=status_code,
            headers=headers,
            body=resp_body,
            service="git-receive-pack",
            commands=commands,
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )

    def dispatch_request(
        self,
        *,
        method: str,
        org: str,
        repo: str,
        subpath: str,
        query_string: str = "",
        headers: Mapping[str, str] | None = None,
        body: bytes = b"",
        remote_user: str = "anvilgit-anonymous",
        remote_addr: str = "127.0.0.1",
    ) -> SmartHttpResult:
        hdrs = {k.lower(): v for k, v in (headers or {}).items()}
        try:
            route = classify_smart_http_request(method, org, repo, subpath, query_string)
        except TraversalBlockedError:
            self.metrics.record("traversal", status_code=400)
            raise
        git_proto = hdrs.get("git-protocol")
        if route.subpath == "info/refs" and route.service:
            return self.handle_info_refs(
                route.org,
                route.repo,
                route.service,
                remote_user=remote_user,
                remote_addr=remote_addr,
                git_protocol=git_proto,
            )
        if route.subpath == "git-upload-pack":
            return self.handle_upload_pack(
                route.org,
                route.repo,
                body,
                content_type=hdrs.get("content-type", "application/x-git-upload-pack-request"),
                content_encoding=hdrs.get("content-encoding"),
                remote_user=remote_user,
                remote_addr=remote_addr,
                git_protocol=git_proto,
            )
        if route.subpath == "git-receive-pack":
            return self.handle_receive_pack(
                route.org,
                route.repo,
                body,
                content_type=hdrs.get("content-type", "application/x-git-receive-pack-request"),
                content_encoding=hdrs.get("content-encoding"),
                remote_user=remote_user,
                remote_addr=remote_addr,
                git_protocol=git_proto,
            )
        resolve_safe_repo_path(self.storage_root, route.org, route.repo, must_exist=True)
        status_code, resp_hdrs, resp_body = self._run_cgi(
            method=method,
            path_info=f"/{route.org}/{route.repo}.git/{route.subpath}",
            query_string=query_string,
            content_type=hdrs.get("content-type", ""),
            body=b"",
            remote_user=remote_user,
            remote_addr=remote_addr,
            git_protocol=git_proto,
        )
        self.metrics.record("other", out_bytes=len(resp_body), status_code=status_code)
        return SmartHttpResult(status_code=status_code, headers=resp_hdrs, body=resp_body)

    def inspect_repo_refs(self, org: str, repo: str) -> dict[str, Any]:
        repo_path = resolve_safe_repo_path(self.storage_root, org, repo, must_exist=True)
        store = BareObjectStore(repo_path)
        refs = store.list_refs("refs/")
        return {
            "org": validate_repo_slug(org, label="org"),
            "repo": validate_repo_slug(repo, label="repo"),
            "head": store.read_head(),
            "head_oid": store.resolve_ref("HEAD"),
            "ref_count": len(refs),
            "refs": refs,
        }
