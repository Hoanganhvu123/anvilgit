"""Async SDK resource client for `/conflict-resolutions`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncConflictResolutionsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/conflict-resolutions` endpoints."""

    resource_path: str = "/conflict-resolutions"

    async def stats(self) -> Any:
        """Fetch summary counters for `/conflict-resolutions`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/conflict-resolutions`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
