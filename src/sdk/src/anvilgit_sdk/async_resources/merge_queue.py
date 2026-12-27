"""Async SDK resource client for `/merge-queue`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncMergeQueueResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/merge-queue` endpoints."""

    resource_path: str = "/merge-queue"

    async def stats(self) -> Any:
        """Fetch summary counters for `/merge-queue`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/merge-queue`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
