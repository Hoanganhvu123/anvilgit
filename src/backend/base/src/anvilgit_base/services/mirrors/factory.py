"""Factory helpers for constructing the AnvilGit mirrors service."""

from __future__ import annotations

from .service import MirrorsService
from .settings import MirrorsSettings


def create_mirrors_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> MirrorsService:
    """Create a configured MirrorsService instance."""
    settings = MirrorsSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return MirrorsService(settings=settings)
