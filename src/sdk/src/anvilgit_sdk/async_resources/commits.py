"""Async SDK resource client for `/commits`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncCommitsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/commits` endpoints."""

    resource_path: str = "/commits"

    async def stats(self) -> Any:
        """Fetch summary counters for `/commits`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/commits`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
