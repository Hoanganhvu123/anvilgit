"""Shared base resource abstractions, query builders, validators, and telemetry for the AnvilGit SDK."""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Generic, Literal, TypeVar
from urllib.parse import quote

from ..exceptions import AnvilGitValidationError
from ..pagination import Page, SyncPaginator, parse_page_dict
from ..transport import AsyncTransport, SyncTransport

TModel = TypeVar("TModel")

HTTPMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE"]

_HEX_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_SEMVER_RE = re.compile(
    r"^v?(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<pre>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+(?P<build>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


def encode_path_segment(value: str, *, label: str = "identifier") -> str:
    """Validate and percent-encode a single URL path segment safely."""
    raw = str(value).strip()
    if not raw:
        raise ValueError(f"{label} must be a non-empty string")
    if _CONTROL_RE.search(raw):
        raise ValueError(f"{label} contains forbidden control characters")
    if raw in {".", ".."} or "/" in raw or "\\" in raw:
        raise ValueError(f"{label} must not contain path separators or traversal segments")
    return quote(raw, safe="")


def validate_resource_uuid(value: str, *, label: str = "resource_id") -> str:
    """Validate canonical UUIDv4/RFC-4122 identifier strings before mutating requests."""
    candidate = str(value).strip()
    if not _UUID_RE.fullmatch(candidate):
        raise AnvilGitValidationError(
            f"{label} must be a valid UUID string, got {candidate!r}",
            status_code=422,
            code="INVALID_UUID",
        )
    return candidate


def validate_slug_value(value: str, *, label: str = "slug") -> str:
    """Verify URL-safe slug syntax matching AnvilGit backend rules."""
    candidate = str(value).strip()
    if not candidate or ".." in candidate or not _SLUG_RE.fullmatch(candidate):
        raise ValueError(f"Invalid {label}: {candidate!r}")
    return candidate


def is_valid_hex_sha(value: str, *, exact_length: int | None = None) -> bool:
    """Return True when value is a valid abbreviated or full Git hex SHA."""
    candidate = str(value).strip()
    if exact_length is not None and len(candidate) != exact_length:
        return False
    return bool(_HEX_SHA_RE.fullmatch(candidate))


def parse_semver_tuple(version: str) -> tuple[int, int, int, int, str] | None:
    """Parse a SemVer string into a sortable comparison tuple (release sorts above pre)."""
    match = _SEMVER_RE.fullmatch(str(version).strip())
    if not match:
        return None
    major = int(match.group("major"))
    minor = int(match.group("minor"))
    patch = int(match.group("patch"))
    pre = match.group("pre") or ""
    return (major, minor, patch, 0 if pre else 1, pre)


def parse_iso_timestamp(value: Any) -> datetime | None:
    """Parse ISO-8601 timestamp strings into timezone-aware UTC datetime objects."""
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def coerce_str_list(value: Any) -> list[str]:
    """Coerce list/tuple/comma-string values into stripped non-empty string lists."""
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, Iterable) and not isinstance(value, (bytes, bytearray, Mapping)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()] if str(value).strip() else []


def coerce_float(value: Any, default: float = 0.0) -> float:
    """Safely convert numeric payload values into float."""
    if value is None or isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def coerce_int(value: Any, default: int = 0) -> int:
    """Safely convert numeric payload values into int."""
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def coerce_bool(value: Any, default: bool = False) -> bool:
    """Safely convert boolean/string flags into bool."""
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def compact_dict(data: Mapping[str, Any] | None, *, drop_empty_str: bool = False) -> dict[str, Any]:
    """Return a shallow dict excluding None values (and optionally blank strings)."""
    if not data:
        return {}
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        if value is None:
            continue
        if drop_empty_str and isinstance(value, str) and not value.strip():
            continue
        cleaned[str(key)] = value
    return cleaned


def normalize_query_params(params: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Serialize query parameter mappings for httpx without leaking None or raw booleans inconsistently."""
    if not params:
        return None
    out: dict[str, Any] = {}
    for key, value in params.items():
        if value is None:
            continue
        if isinstance(value, bool):
            out[str(key)] = "true" if value else "false"
        elif isinstance(value, datetime):
            dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
            out[str(key)] = dt.isoformat()
        elif isinstance(value, (list, tuple, set)):
            items = [str(v) for v in value if v is not None]
            if items:
                out[str(key)] = items
        else:
            out[str(key)] = value
    return out or None


def canonical_json_bytes(payload: Any) -> bytes:
    """Serialize JSON value deterministically for hashing and idempotency digests."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8")


def deterministic_idempotency_key(namespace: str, payload: Mapping[str, Any] | None = None) -> str:
    """Derive a reproducible idempotency key from namespace and canonical request payload."""
    digest = hashlib.sha256(canonical_json_bytes({"ns": namespace, "body": dict(payload or {})})).hexdigest()[:24]
    return f"ag-{namespace.strip().lower().replace(' ', '-')[:20]}-{digest}"


def random_idempotency_key(prefix: str = "req") -> str:
    """Generate a fresh random UUID-based idempotency key."""
    return f"ag-{prefix}-{uuid.uuid4().hex[:20]}"


@dataclass(slots=True)
class RequestTrace:
    """Recorded SDK call metadata stored in an optional bounded ring buffer."""

    method: str
    path: str
    status: str
    duration_ms: float
    idempotency_key: str | None = None
    error_type: str | None = None
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass(slots=True)
class ExportArtifact:
    """Typed wrapper returned by resource CSV/JSON export endpoints."""

    resource: str
    format: str
    content: str | bytes
    row_estimate: int = 0
    raw_metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_csv(self) -> bool:
        return self.format.lower() == "csv"

    def as_text(self, encoding: str = "utf-8") -> str:
        if isinstance(self.content, bytes):
            return self.content.decode(encoding, errors="replace")
        if isinstance(self.content, str):
            return self.content
        return json.dumps(self.content, ensure_ascii=False, indent=2, default=str)

    @property
    def byte_length(self) -> int:
        if isinstance(self.content, bytes):
            return len(self.content)
        return len(self.as_text().encode("utf-8"))


@dataclass(slots=True)
class BulkOperationReport:
    """Normalized summary for bulk-status/bulk-delete/bulk-create endpoints."""

    operation: str
    requested_count: int = 0
    succeeded_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0
    errors: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.failed_count == 0

    @classmethod
    def from_payload(cls, operation: str, payload: Any, *, requested: int = 0) -> BulkOperationReport:
        data = payload if isinstance(payload, dict) else {"result": payload}
        succeeded = coerce_int(
            data.get("updated", data.get("succeeded", data.get("created", data.get("count", 0))))
        )
        failed_list = data.get("errors") or data.get("failed_items") or []
        errors = [item if isinstance(item, dict) else {"message": str(item)} for item in failed_list]
        failed = coerce_int(data.get("failed", len(errors)))
        skipped = coerce_int(data.get("skipped", 0))
        req_count = requested or coerce_int(data.get("requested", succeeded + failed + skipped))
        return cls(
            operation=operation,
            requested_count=req_count,
            succeeded_count=succeeded,
            failed_count=failed,
            skipped_count=skipped,
            errors=errors,
            raw=dict(data),
        )


@dataclass(slots=True)
class ValidationReport:
    """Structured outcome returned by pre-flight or server-side validation routes."""

    valid: bool
    subject: str = ""
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, subject: str, payload: Any) -> ValidationReport:
        data = payload if isinstance(payload, dict) else {"valid": bool(payload)}
        raw_reasons = data.get("reasons") or data.get("errors") or []
        reason_single = data.get("reason")
        reasons = coerce_str_list(raw_reasons)
        if reason_single and str(reason_single) not in reasons and not bool(data.get("valid", data.get("ok", True))):
            reasons.append(str(reason_single))
        warnings = coerce_str_list(data.get("warnings"))
        is_valid = bool(data.get("valid", data.get("allowed", data.get("ok", not reasons))))
        return cls(valid=is_valid, subject=subject, reasons=reasons, warnings=warnings, raw=dict(data))


class FilterBuilder:
    """Fluent, immutable-feeling query string builder for AnvilGit list endpoints."""

    def __init__(self, initial: Mapping[str, Any] | None = None) -> None:
        self._params: dict[str, Any] = dict(initial or {})

    def eq(self, key: str, value: Any) -> FilterBuilder:
        if value is not None and value != "":
            self._params[key] = value
        return self

    def flag(self, key: str, value: bool | None) -> FilterBuilder:
        if value is not None:
            self._params[key] = "true" if value else "false"
        return self

    def in_csv(self, key: str, values: Sequence[str] | None) -> FilterBuilder:
        cleaned = [str(v).strip() for v in (values or []) if str(v).strip()]
        if cleaned:
            self._params[key] = ",".join(cleaned)
        return self

    def search(self, query: str | None, *, param: str = "q") -> FilterBuilder:
        if query and query.strip():
            self._params[param] = query.strip()
        return self

    def window(
        self,
        *,
        since: str | datetime | None = None,
        until: str | datetime | None = None,
    ) -> FilterBuilder:
        if since is not None:
            self._params["since"] = since.isoformat() if isinstance(since, datetime) else str(since)
        if until is not None:
            self._params["until"] = until.isoformat() if isinstance(until, datetime) else str(until)
        return self

    def sort(self, field_name: str, *, direction: Literal["asc", "desc"] = "desc") -> FilterBuilder:
        if field_name.strip():
            self._params["sort_by"] = field_name.strip()
            self._params["sort_dir"] = direction
        return self

    def paginate(self, *, page: int = 1, page_size: int = 50) -> FilterBuilder:
        self._params["page"] = max(1, int(page))
        self._params["page_size"] = max(1, min(200, int(page_size)))
        return self

    def build(self) -> dict[str, Any]:
        return normalize_query_params(self._params) or {}


class RequestRecorder:
    """Thread-naive bounded ring buffer recording recent SDK invocations."""

    def __init__(self, maxlen: int = 256) -> None:
        self._entries: deque[RequestTrace] = deque(maxlen=max(16, maxlen))

    def record(self, entry: RequestTrace) -> None:
        self._entries.append(entry)

    def recent(self, limit: int = 25) -> list[RequestTrace]:
        items = list(self._entries)
        return items[-max(1, limit) :]

    def error_rate(self) -> float:
        if not self._entries:
            return 0.0
        errors = sum(1 for item in self._entries if item.status == "error")
        return round(errors / len(self._entries), 4)

    def avg_duration_ms(self) -> float:
        if not self._entries:
            return 0.0
        return round(sum(item.duration_ms for item in self._entries) / len(self._entries), 2)

    def clear(self) -> None:
        self._entries.clear()


class BaseSyncResource(Generic[TModel]):
    """Shared synchronous base client for typed AnvilGit REST resources."""

    resource_path: str = ""
    resource_name: str = "resource"
    strict_uuid_paths: bool = False
    model_factory: Callable[[dict[str, Any]], TModel] | None = None

    def __init__(
        self,
        transport: SyncTransport,
        *,
        recorder: RequestRecorder | None = None,
        strict_uuid_paths: bool | None = None,
    ) -> None:
        self._transport = transport
        self._recorder = recorder
        if strict_uuid_paths is not None:
            self.strict_uuid_paths = strict_uuid_paths

    @property
    def base_path(self) -> str:
        return self.resource_path.rstrip("/")

    def _item_path(self, item_id: str, suffix: str = "") -> str:
        raw = str(item_id).strip()
        if self.strict_uuid_paths:
            raw = validate_resource_uuid(raw, label=f"{self.resource_name}_id")
        segment = encode_path_segment(raw, label=f"{self.resource_name}_id")
        clean_suffix = suffix if not suffix or suffix.startswith("/") else f"/{suffix}"
        return f"{self.base_path}/{segment}{clean_suffix}"

    def _sub_path(self, suffix: str) -> str:
        clean = suffix.lstrip("/")
        return f"{self.base_path}/{clean}" if clean else self.base_path

    def _execute(
        self,
        method: HTTPMethod,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        started = time.perf_counter()
        normalized = normalize_query_params(params)
        try:
            response = self._transport.request(
                method,
                path,
                params=normalized,
                json_body=json_body,
                headers=headers,
                idempotency_key=idempotency_key,
            )
        except Exception as exc:
            if self._recorder is not None:
                elapsed = (time.perf_counter() - started) * 1000.0
                self._recorder.record(
                    RequestTrace(
                        method=method,
                        path=path,
                        status="error",
                        duration_ms=round(elapsed, 2),
                        idempotency_key=idempotency_key,
                        error_type=type(exc).__name__,
                    )
                )
            raise
        if self._recorder is not None:
            elapsed = (time.perf_counter() - started) * 1000.0
            self._recorder.record(
                RequestTrace(
                    method=method,
                    path=path,
                    status="ok",
                    duration_ms=round(elapsed, 2),
                    idempotency_key=idempotency_key,
                )
            )
        return response

    def _request(
        self,
        method: HTTPMethod,
        suffix: str = "",
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Any = None,
    ) -> Any:
        return self._execute(method, self._sub_path(suffix), params=params, json_body=json_body)

    def list_page(self, *, params: Mapping[str, Any] | None = None) -> Page[TModel]:
        query = dict(params or {})
        raw = self._execute("GET", self.base_path, params=query)
        limit = coerce_int(query.get("limit"), 50)
        offset = coerce_int(query.get("offset"), 0)
        page_num = (offset // max(1, limit)) + 1
        base_page = parse_page_dict(raw, page=page_num, page_size=limit)
        parser = getattr(self, "parse_item", None)
        typed_items = [parser(x) if callable(parser) else self._coerce_model(x) for x in base_page.items]
        return Page(
            items=typed_items,
            total=base_page.total,
            page=base_page.page,
            page_size=base_page.page_size,
            has_next=base_page.has_next,
        )

    def _get(self, suffix: str = "", *, params: Mapping[str, Any] | None = None) -> Any:
        return self._execute("GET", self._sub_path(suffix), params=params)

    def _post(
        self,
        suffix: str = "",
        body: Any = None,
        *,
        params: Mapping[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        return self._execute("POST", self._sub_path(suffix), params=params, json_body=body, idempotency_key=idempotency_key)

    def _patch(self, suffix: str = "", body: Any = None, *, params: Mapping[str, Any] | None = None) -> Any:
        return self._execute("PATCH", self._sub_path(suffix), params=params, json_body=body)

    def _put(self, suffix: str = "", body: Any = None, *, params: Mapping[str, Any] | None = None) -> Any:
        return self._execute("PUT", self._sub_path(suffix), params=params, json_body=body)

    def _delete(self, suffix: str = "", *, params: Mapping[str, Any] | None = None, body: Any = None) -> Any:
        return self._execute("DELETE", self._sub_path(suffix), params=params, json_body=body)

    def _get_item(self, item_id: str, suffix: str = "", *, params: Mapping[str, Any] | None = None) -> Any:
        return self._execute("GET", self._item_path(item_id, suffix), params=params)

    def _post_item(
        self,
        item_id: str,
        suffix: str = "",
        body: Any = None,
        *,
        params: Mapping[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        return self._execute("POST", self._item_path(item_id, suffix), params=params, json_body=body, idempotency_key=idempotency_key)

    def _patch_item(
        self,
        item_id: str,
        suffix: str = "",
        body: Any = None,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        return self._execute("PATCH", self._item_path(item_id, suffix), params=params, json_body=body)

    def _put_item(
        self,
        item_id: str,
        suffix: str = "",
        body: Any = None,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        return self._execute("PUT", self._item_path(item_id, suffix), params=params, json_body=body)

    def _delete_item(self, item_id: str, suffix: str = "", *, params: Mapping[str, Any] | None = None) -> Any:
        return self._execute("DELETE", self._item_path(item_id, suffix), params=params)

    def _coerce_model(self, data: Any) -> TModel:
        if self.model_factory is not None and isinstance(data, dict):
            return self.model_factory(data)
        return data  # type: ignore[return-value]

    def _coerce_page(self, payload: Any, *, page: int, page_size: int) -> Page[dict[str, Any]]:
        return parse_page_dict(payload, page=page, page_size=page_size)

    def _list_raw_page(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        params: Mapping[str, Any] | None = None,
    ) -> Page[dict[str, Any]]:
        query = FilterBuilder(params).paginate(page=page, page_size=page_size).build()
        payload = self._get("", params=query)
        return self._coerce_page(payload, page=page, page_size=page_size)

    def _iter_raw_all(
        self,
        *,
        page_size: int = 50,
        max_pages: int = 100,
        params: Mapping[str, Any] | None = None,
    ) -> SyncPaginator[dict[str, Any]]:
        base_params = dict(params or {})

        def _fetch(page_num: int, size: int) -> Page[dict[str, Any]]:
            return self._list_raw_page(page=page_num, page_size=size, params=base_params)

        return SyncPaginator(_fetch, page_size=page_size, max_pages=max_pages)

    def _export_artifact(
        self,
        suffix: str,
        *,
        fmt: str = "csv",
        params: Mapping[str, Any] | None = None,
    ) -> ExportArtifact:
        payload = self._get(suffix, params=params)
        row_est = 0
        if isinstance(payload, str):
            lines = [ln for ln in payload.splitlines() if ln.strip()]
            row_est = max(0, len(lines) - (1 if fmt.lower() == "csv" else 0))
        elif isinstance(payload, list):
            row_est = len(payload)
        elif isinstance(payload, dict):
            row_est = len(payload.get("items") or payload.get("rows") or [])
        return ExportArtifact(resource=self.resource_name, format=fmt.lower(), content=payload, row_estimate=row_est)

    def _expect_dict(self, payload: Any) -> dict[str, Any]:
        return dict(payload) if isinstance(payload, dict) else {"value": payload}

    def _expect_list(self, payload: Any) -> list[dict[str, Any]]:
        if isinstance(payload, list):
            return [row for row in payload if isinstance(row, dict)]
        if isinstance(payload, dict):
            items = payload.get("items") or payload.get("data") or payload.get("results") or []
            return [row for row in items if isinstance(row, dict)]
        return []

    def _bulk_post(
        self,
        suffix: str,
        operation: str,
        payload: Mapping[str, Any],
        *,
        requested_count: int = 0,
    ) -> BulkOperationReport:
        raw = self._post(suffix, body=dict(payload))
        return BulkOperationReport.from_payload(operation, raw, requested=requested_count)

    def probe_root(self, probe_path: Literal["/health", "/ready", "/metrics"] = "/health") -> Any:
        """Query an AnvilGit root probe path independent of the resource prefix."""
        return self._transport.request("GET", probe_path)


def extract_id_field(payload: Mapping[str, Any] | None, *, fallback: str = "") -> str:
    """Pull canonical UUID/id string from a resource response mapping."""
    if not payload:
        return fallback
    raw = payload.get("id")
    return str(raw) if raw is not None else fallback


def iter_chunked(items: Sequence[str], size: int = 50) -> Iterator[list[str]]:
    """Yield bounded batches of identifiers for safe bulk requests."""
    step = max(1, int(size))
    for idx in range(0, len(items), step):
        yield list(items[idx : idx + step])


def build_async_item_url(resource_path: str, item_id: str, suffix: str = "") -> str:
    """Encode an item path for async helper wrappers."""
    clean_base = resource_path.rstrip("/")
    seg = encode_path_segment(item_id, label="async_item_id")
    clean_suffix = suffix if not suffix or suffix.startswith("/") else f"/{suffix}"
    return f"{clean_base}/{seg}{clean_suffix}"


class AsyncTypedBridge:
    """Lightweight async request helper pairing AsyncTransport with query normalization."""

    def __init__(self, transport: AsyncTransport, resource_path: str) -> None:
        self._transport = transport
        self._resource_path = resource_path.rstrip("/")

    async def get_json(self, suffix: str = "", *, params: Mapping[str, Any] | None = None) -> Any:
        target = f"{self._resource_path}/{suffix.lstrip('/')}" if suffix else self._resource_path
        return await self._transport.request("GET", target, params=normalize_query_params(params))

    async def post_json(
        self,
        suffix: str = "",
        body: Any = None,
        *,
        idempotency_key: str | None = None,
    ) -> Any:
        target = f"{self._resource_path}/{suffix.lstrip('/')}" if suffix else self._resource_path
        return await self._transport.request("POST", target, json_body=body, idempotency_key=idempotency_key)

    async def patch_item_json(self, item_id: str, body: Any = None, suffix: str = "") -> Any:
        target = build_async_item_url(self._resource_path, item_id, suffix)
        return await self._transport.request("PATCH", target, json_body=body)

    async def delete_item_json(self, item_id: str, suffix: str = "") -> Any:
        target = build_async_item_url(self._resource_path, item_id, suffix)
        return await self._transport.request("DELETE", target)
