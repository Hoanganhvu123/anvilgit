"""Async SDK resource client for `/repositories`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncRepositoriesResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/repositories` endpoints."""

    resource_path: str = "/repositories"

    async def stats(self) -> Any:
        """Fetch summary counters for `/repositories`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/repositories`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
