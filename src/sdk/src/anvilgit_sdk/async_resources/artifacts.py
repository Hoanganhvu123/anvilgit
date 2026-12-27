"""Async SDK resource client for `/artifacts`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncArtifactsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/artifacts` endpoints."""

    resource_path: str = "/artifacts"

    async def stats(self) -> Any:
        """Fetch summary counters for `/artifacts`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/artifacts`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
