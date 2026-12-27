"""Async SDK resource client for `/memory-edges`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncMemoryEdgesResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/memory-edges` endpoints."""

    resource_path: str = "/memory-edges"

    async def stats(self) -> Any:
        """Fetch summary counters for `/memory-edges`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/memory-edges`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
