"""Async SDK resource client for `/change-ids`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncChangeIdsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/change-ids` endpoints."""

    resource_path: str = "/change-ids"

    async def stats(self) -> Any:
        """Fetch summary counters for `/change-ids`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/change-ids`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
