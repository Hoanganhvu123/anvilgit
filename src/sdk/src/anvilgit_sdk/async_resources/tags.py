"""Async SDK resource client for `/tags`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncTagsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/tags` endpoints."""

    resource_path: str = "/tags"

    async def stats(self) -> Any:
        """Fetch summary counters for `/tags`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/tags`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
