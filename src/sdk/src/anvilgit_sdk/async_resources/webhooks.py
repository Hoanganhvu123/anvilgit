"""Async SDK resource client for `/webhooks`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncWebhooksResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/webhooks` endpoints."""

    resource_path: str = "/webhooks"

    async def stats(self) -> Any:
        """Fetch summary counters for `/webhooks`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/webhooks`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
