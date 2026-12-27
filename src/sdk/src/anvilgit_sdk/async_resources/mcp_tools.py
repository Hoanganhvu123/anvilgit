"""Async SDK resource client for `/mcp-tools`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncMcpToolsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/mcp-tools` endpoints."""

    resource_path: str = "/mcp-tools"

    async def stats(self) -> Any:
        """Fetch summary counters for `/mcp-tools`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/mcp-tools`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
