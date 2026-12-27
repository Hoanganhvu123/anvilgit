"""Async SDK resource client for `/edit-radius`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncEditRadiusResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/edit-radius` endpoints."""

    resource_path: str = "/edit-radius"

    async def stats(self) -> Any:
        """Fetch summary counters for `/edit-radius`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/edit-radius`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
