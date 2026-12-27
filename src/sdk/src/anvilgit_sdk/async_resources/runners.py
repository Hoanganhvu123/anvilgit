"""Async SDK resource client for `/runners`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncRunnersResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/runners` endpoints."""

    resource_path: str = "/runners"

    async def stats(self) -> Any:
        """Fetch summary counters for `/runners`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/runners`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
