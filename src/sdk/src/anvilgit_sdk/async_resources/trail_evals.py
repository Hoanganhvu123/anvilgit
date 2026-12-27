"""Async SDK resource client for `/trail-evals`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncTrailEvalsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/trail-evals` endpoints."""

    resource_path: str = "/trail-evals"

    async def stats(self) -> Any:
        """Fetch summary counters for `/trail-evals`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/trail-evals`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
