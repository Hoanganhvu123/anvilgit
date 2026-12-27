"""Factory helpers for constructing the AnvilGit settings service."""

from __future__ import annotations

from .service import SettingsService
from .settings import SettingsSettings


def create_settings_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> SettingsService:
    """Create a configured SettingsService instance."""
    settings = SettingsSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return SettingsService(settings=settings)
