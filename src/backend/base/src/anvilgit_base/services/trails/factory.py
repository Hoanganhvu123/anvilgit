"""Factory helpers for constructing the AnvilGit trails service."""

from __future__ import annotations

from .service import TrailsService
from .settings import TrailsSettings


def create_trails_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> TrailsService:
    """Create a configured TrailsService instance."""
    settings = TrailsSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return TrailsService(settings=settings)
