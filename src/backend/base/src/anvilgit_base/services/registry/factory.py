"""Factory helpers for constructing the AnvilGit registry service."""

from __future__ import annotations

from .service import RegistryService
from .settings import RegistrySettings


def create_registry_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> RegistryService:
    """Create a configured RegistryService instance."""
    settings = RegistrySettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return RegistryService(settings=settings)
