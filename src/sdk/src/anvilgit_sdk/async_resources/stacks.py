"""Async SDK resource client for `/stacks`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncStacksResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/stacks` endpoints."""

    resource_path: str = "/stacks"

    async def stats(self) -> Any:
        """Fetch summary counters for `/stacks`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/stacks`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
