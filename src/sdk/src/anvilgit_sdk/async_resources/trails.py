"""Async SDK resource client for `/trails`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncTrailsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/trails` endpoints."""

    resource_path: str = "/trails"

    async def stats(self) -> Any:
        """Fetch summary counters for `/trails`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/trails`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
