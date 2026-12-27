"""Async SDK resource client for `/trail-comments`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncTrailCommentsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/trail-comments` endpoints."""

    resource_path: str = "/trail-comments"

    async def stats(self) -> Any:
        """Fetch summary counters for `/trail-comments`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/trail-comments`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
