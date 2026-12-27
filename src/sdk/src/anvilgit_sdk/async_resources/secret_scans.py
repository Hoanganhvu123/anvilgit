"""Async SDK resource client for `/secret-scans`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncSecretScansResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/secret-scans` endpoints."""

    resource_path: str = "/secret-scans"

    async def stats(self) -> Any:
        """Fetch summary counters for `/secret-scans`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/secret-scans`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
