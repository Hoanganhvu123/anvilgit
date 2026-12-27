"""Factory helpers for constructing the AnvilGit git_storage service."""

from __future__ import annotations

from .service import GitStorageService
from .settings import GitStorageSettings


def create_git_storage_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> GitStorageService:
    """Create a configured GitStorageService instance."""
    settings = GitStorageSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return GitStorageService(settings=settings)
