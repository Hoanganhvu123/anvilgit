"""Factory helpers for constructing the AnvilGit plugins service."""

from __future__ import annotations

from .service import PluginsService
from .settings import PluginsSettings


def create_plugins_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> PluginsService:
    """Create a configured PluginsService instance."""
    settings = PluginsSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return PluginsService(settings=settings)
