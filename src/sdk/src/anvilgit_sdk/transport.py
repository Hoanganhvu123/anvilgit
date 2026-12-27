"""HTTPX-backed sync and async transports with retry, jitter, and request IDs."""

from __future__ import annotations

import asyncio
import random
import time
import uuid
from typing import Any

import httpx

from .config import SDKConfig
from .exceptions import error_from_response

RETRYABLE_STATUSES: frozenset[int] = frozenset({429, 502, 503, 504})


def _safe_json(response: httpx.Response) -> Any:
    if not response.content:
        return {}
    ctype = response.headers.get("content-type", "")
    if "json" in ctype.lower():
        try:
            return response.json()
        except ValueError:
            return {"raw": response.text[:500]}
    return response.text


def _backoff(attempt: int, base: float) -> float:
    jitter = random.uniform(0.0, base * 0.25)
    return (base * (2**attempt)) + jitter


class SyncTransport:
    """Synchronous HTTP transport wrapping httpx.Client."""

    def __init__(
        self,
        config: SDKConfig,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.config = config
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=config.timeout_seconds)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        url = self.config.full_url(path)
        req_id = str(uuid.uuid4())
        req_headers = self.config.build_headers({"X-Request-ID": req_id, **(headers or {})})
        if idempotency_key:
            req_headers["Idempotency-Key"] = idempotency_key

        last_exc: Exception | None = None
        for attempt in range(self.config.max_retries + 1):
            try:
                response = self._client.request(
                    method.upper(),
                    url,
                    params=params,
                    json=json_body,
                    headers=req_headers,
                )
            except httpx.TransportError as exc:
                last_exc = exc
                if attempt >= self.config.max_retries:
                    raise
                time.sleep(_backoff(attempt, self.config.retry_backoff_seconds))
                continue

            if response.status_code in RETRYABLE_STATUSES and attempt < self.config.max_retries:
                time.sleep(_backoff(attempt, self.config.retry_backoff_seconds))
                continue

            body = _safe_json(response)
            if response.status_code >= 400:
                raise error_from_response(
                    response.status_code,
                    body,
                    request_id=response.headers.get("x-request-id", req_id),
                )
            return body
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("Transport retry loop terminated unexpectedly")


class AsyncTransport:
    """Asynchronous HTTP transport wrapping httpx.AsyncClient."""

    def __init__(
        self,
        config: SDKConfig,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.config = config
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=config.timeout_seconds)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        url = self.config.full_url(path)
        req_id = str(uuid.uuid4())
        req_headers = self.config.build_headers({"X-Request-ID": req_id, **(headers or {})})
        if idempotency_key:
            req_headers["Idempotency-Key"] = idempotency_key

        last_exc: Exception | None = None
        for attempt in range(self.config.max_retries + 1):
            try:
                response = await self._client.request(
                    method.upper(),
                    url,
                    params=params,
                    json=json_body,
                    headers=req_headers,
                )
            except httpx.TransportError as exc:
                last_exc = exc
                if attempt >= self.config.max_retries:
                    raise
                await asyncio.sleep(_backoff(attempt, self.config.retry_backoff_seconds))
                continue

            if response.status_code in RETRYABLE_STATUSES and attempt < self.config.max_retries:
                await asyncio.sleep(_backoff(attempt, self.config.retry_backoff_seconds))
                continue

            body = _safe_json(response)
            if response.status_code >= 400:
                raise error_from_response(
                    response.status_code,
                    body,
                    request_id=response.headers.get("x-request-id", req_id),
                )
            return body
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("Async transport retry loop terminated unexpectedly")
