"""Async SDK resource client for `/bisect-runs`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncBisectRunsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/bisect-runs` endpoints."""

    resource_path: str = "/bisect-runs"

    async def stats(self) -> Any:
        """Fetch summary counters for `/bisect-runs`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/bisect-runs`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
