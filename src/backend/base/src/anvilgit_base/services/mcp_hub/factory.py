"""Factory helpers for constructing the AnvilGit mcp_hub service."""

from __future__ import annotations

from .service import McpHubService
from .settings import McpHubSettings


def create_mcp_hub_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> McpHubService:
    """Create a configured McpHubService instance."""
    settings = McpHubSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return McpHubService(settings=settings)
