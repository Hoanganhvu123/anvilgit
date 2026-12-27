"""Async SDK resource client for `/mirrors`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncMirrorsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/mirrors` endpoints."""

    resource_path: str = "/mirrors"

    async def stats(self) -> Any:
        """Fetch summary counters for `/mirrors`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/mirrors`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
