"""Async SDK resource client for `/agent-sessions`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncAgentSessionsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/agent-sessions` endpoints."""

    resource_path: str = "/agent-sessions"

    async def stats(self) -> Any:
        """Fetch summary counters for `/agent-sessions`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/agent-sessions`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
