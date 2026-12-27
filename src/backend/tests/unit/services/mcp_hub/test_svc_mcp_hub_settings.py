"""Settings and metrics tests for `mcp_hub` service."""

from __future__ import annotations

from anvilgit_base.services.mcp_hub.settings import McpHubSettings
from anvilgit_base.services.mcp_hub.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_mcp_hub_settings_defaults() -> None:
    cfg = McpHubSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_MCP_HUB_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
