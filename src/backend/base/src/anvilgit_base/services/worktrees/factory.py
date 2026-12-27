"""Factory helpers for constructing the AnvilGit worktrees service."""

from __future__ import annotations

from .service import WorktreesService
from .settings import WorktreesSettings


def create_worktrees_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> WorktreesService:
    """Create a configured WorktreesService instance."""
    settings = WorktreesSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return WorktreesService(settings=settings)
