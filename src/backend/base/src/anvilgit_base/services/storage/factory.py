"""Factory helpers for constructing the AnvilGit storage service."""

from __future__ import annotations

from .service import StorageService
from .settings import StorageSettings


def create_storage_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> StorageService:
    """Create a configured StorageService instance."""
    settings = StorageSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return StorageService(settings=settings)
