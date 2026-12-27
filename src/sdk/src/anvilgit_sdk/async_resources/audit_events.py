"""Async SDK resource client for `/audit-events`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncAuditEventsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/audit-events` endpoints."""

    resource_path: str = "/audit-events"

    async def stats(self) -> Any:
        """Fetch summary counters for `/audit-events`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/audit-events`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
