"""Factory helpers for constructing the AnvilGit database service."""

from __future__ import annotations

from .service import DatabaseService
from .settings import DatabaseSettings


def create_database_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> DatabaseService:
    """Create a configured DatabaseService instance."""
    settings = DatabaseSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return DatabaseService(settings=settings)
