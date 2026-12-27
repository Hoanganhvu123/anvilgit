"""Async SDK resource client for `/pipeline-stages`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncPipelineStagesResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/pipeline-stages` endpoints."""

    resource_path: str = "/pipeline-stages"

    async def stats(self) -> Any:
        """Fetch summary counters for `/pipeline-stages`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/pipeline-stages`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
