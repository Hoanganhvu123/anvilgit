"""Factory helpers for constructing the AnvilGit cache service."""

from __future__ import annotations

from .service import CacheService
from .settings import CacheSettings


def create_cache_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> CacheService:
    """Create a configured CacheService instance."""
    settings = CacheSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return CacheService(settings=settings)
