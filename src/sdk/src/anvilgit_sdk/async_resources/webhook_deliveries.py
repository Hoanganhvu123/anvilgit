"""Async SDK resource client for `/webhook-deliveries`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncWebhookDeliveriesResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/webhook-deliveries` endpoints."""

    resource_path: str = "/webhook-deliveries"

    async def stats(self) -> Any:
        """Fetch summary counters for `/webhook-deliveries`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/webhook-deliveries`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
