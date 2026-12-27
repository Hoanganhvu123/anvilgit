"""Async SDK resource client for `/packages`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncPackagesResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/packages` endpoints."""

    resource_path: str = "/packages"

    async def stats(self) -> Any:
        """Fetch summary counters for `/packages`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/packages`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
