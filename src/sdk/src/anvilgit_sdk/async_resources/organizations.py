"""Async SDK resource client for `/organizations`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncOrganizationsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/organizations` endpoints."""

    resource_path: str = "/organizations"

    async def stats(self) -> Any:
        """Fetch summary counters for `/organizations`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/organizations`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
