"""Async SDK resource client for `/branches`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncBranchesResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/branches` endpoints."""

    resource_path: str = "/branches"

    async def stats(self) -> Any:
        """Fetch summary counters for `/branches`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/branches`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
