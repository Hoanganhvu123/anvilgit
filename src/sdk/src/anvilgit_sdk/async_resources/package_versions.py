"""Async SDK resource client for `/package-versions`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncPackageVersionsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/package-versions` endpoints."""

    resource_path: str = "/package-versions"

    async def stats(self) -> Any:
        """Fetch summary counters for `/package-versions`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/package-versions`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
