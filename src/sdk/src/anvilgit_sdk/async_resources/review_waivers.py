"""Async SDK resource client for `/review-waivers`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncReviewWaiversResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/review-waivers` endpoints."""

    resource_path: str = "/review-waivers"

    async def stats(self) -> Any:
        """Fetch summary counters for `/review-waivers`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/review-waivers`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
