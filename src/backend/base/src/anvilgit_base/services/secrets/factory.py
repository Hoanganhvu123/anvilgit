"""Factory helpers for constructing the AnvilGit secrets service."""

from __future__ import annotations

from .service import SecretsService
from .settings import SecretsSettings


def create_secrets_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> SecretsService:
    """Create a configured SecretsService instance."""
    settings = SecretsSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return SecretsService(settings=settings)
