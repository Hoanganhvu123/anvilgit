"""Async SDK resource client for `/pipelines`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncPipelinesResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/pipelines` endpoints."""

    resource_path: str = "/pipelines"

    async def stats(self) -> Any:
        """Fetch summary counters for `/pipelines`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/pipelines`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
