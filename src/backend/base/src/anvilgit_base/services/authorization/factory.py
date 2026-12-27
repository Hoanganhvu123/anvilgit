"""Factory helpers for constructing the AnvilGit authorization service."""

from __future__ import annotations

from .service import AuthorizationService
from .settings import AuthorizationSettings


def create_authorization_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> AuthorizationService:
    """Create a configured AuthorizationService instance."""
    settings = AuthorizationSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return AuthorizationService(settings=settings)
