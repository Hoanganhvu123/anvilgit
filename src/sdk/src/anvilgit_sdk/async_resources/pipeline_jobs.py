"""Async SDK resource client for `/pipeline-jobs`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncPipelineJobsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/pipeline-jobs` endpoints."""

    resource_path: str = "/pipeline-jobs"

    async def stats(self) -> Any:
        """Fetch summary counters for `/pipeline-jobs`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/pipeline-jobs`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
