"""Async SDK resource client for `/users`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncUsersResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/users` endpoints."""

    resource_path: str = "/users"

    async def stats(self) -> Any:
        """Fetch summary counters for `/users`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/users`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
