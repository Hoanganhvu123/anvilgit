"""Async SDK resource client for `/branch-protections`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncBranchProtectionsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/branch-protections` endpoints."""

    resource_path: str = "/branch-protections"

    async def stats(self) -> Any:
        """Fetch summary counters for `/branch-protections`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/branch-protections`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
