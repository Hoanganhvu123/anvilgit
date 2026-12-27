"""Async SDK resource client for `/stack-layers`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncStackLayersResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/stack-layers` endpoints."""

    resource_path: str = "/stack-layers"

    async def stats(self) -> Any:
        """Fetch summary counters for `/stack-layers`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/stack-layers`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
