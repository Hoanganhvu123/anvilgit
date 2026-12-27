"""Async SDK resource client for `/worktrees`."""

from __future__ import annotations

from typing import Any

from ._base import AsyncResource


class AsyncWorktreesResource(AsyncResource):
    """Asynchronous wrapper over AnvilGit `/worktrees` endpoints."""

    resource_path: str = "/worktrees"

    async def stats(self) -> Any:
        """Fetch summary counters for `/worktrees`."""
        return await self._transport.request("GET", f"{self.resource_path}/stats")

    async def export_json(self) -> Any:
        """Request JSON export payload for `/worktrees`."""
        return await self._transport.request("GET", f"{self.resource_path}/export")
