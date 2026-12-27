"""Async SDK resource client for `/api-keys`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncApiKeysResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/api-keys` endpoints."""

    resource_path: str = "/api-keys"

    async def stats(self) -> Any:
        """Fetch summary counters for `/api-keys`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/api-keys`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
