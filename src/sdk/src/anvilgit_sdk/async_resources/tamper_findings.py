"""Async SDK resource client for `/tamper-findings`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncTamperFindingsResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/tamper-findings` endpoints."""

    resource_path: str = "/tamper-findings"

    async def stats(self) -> Any:
        """Fetch summary counters for `/tamper-findings`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/tamper-findings`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
