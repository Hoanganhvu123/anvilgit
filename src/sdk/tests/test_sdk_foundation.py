"""Tests for AnvilGit SDK config, exceptions, pagination, and async transport."""

from __future__ import annotations

import asyncio
import pathlib
import sys

import httpx
import pytest

SRC_DIR = pathlib.Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from anvilgit_sdk.async_resources import AsyncTrailsResource  # noqa: E402
from anvilgit_sdk.config import SDKConfig  # noqa: E402
from anvilgit_sdk.exceptions import AnvilGitSSRFError, error_from_response  # noqa: E402
from anvilgit_sdk.transport import AsyncTransport, SyncTransport  # noqa: E402


def test_sdk_config_root_probes_and_redaction() -> None:
    cfg = SDKConfig(base_url="http://127.0.0.1:8930", bearer_token="tok-placeholder")
    assert cfg.full_url("/health") == "http://127.0.0.1:8930/health"
    assert cfg.full_url("/ready") == "http://127.0.0.1:8930/ready"
    assert cfg.full_url("/metrics") == "http://127.0.0.1:8930/metrics"
    assert cfg.full_url("/trails") == "http://127.0.0.1:8930/api/v1/trails"
    assert cfg.full_url("/api/v2/trails/evaluate-batch") == "http://127.0.0.1:8930/api/v2/trails/evaluate-batch"
    summary = cfg.redacted_summary()
    assert summary["has_bearer_token"] is True
    assert "tok-placeholder" not in str(summary)


def test_ssrf_error_mapping() -> None:
    exc = error_from_response(400, {"detail": "SSRF blocked private address"})
    assert isinstance(exc, AnvilGitSSRFError)
    assert exc.status_code == 400


def test_sync_and_async_transport_mock() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(200, json={"items": [{"id": "t-1"}], "total": 1, "page": 1, "page_size": 50})

    cfg = SDKConfig(base_url="http://anvilgit.test", max_retries=0)
    sync_client = httpx.Client(transport=httpx.MockTransport(handler))
    st = SyncTransport(cfg, http_client=sync_client)
    assert st.request("GET", "/health")["status"] == "ok"
    st.close()

    async def _run() -> None:
        async_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        at = AsyncTransport(cfg, http_client=async_client)
        trails = AsyncTrailsResource(at)
        page = await trails.list()
        assert page.total == 1
        assert page.items[0]["id"] == "t-1"
        await at.aclose()

    asyncio.run(_run())


def test_invalid_scheme_rejected() -> None:
    with pytest.raises(ValueError, match="http or https"):
        SDKConfig(base_url="ftp://invalid.local")
