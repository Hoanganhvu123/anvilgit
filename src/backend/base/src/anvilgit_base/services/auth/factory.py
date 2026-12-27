"""Factory helpers for constructing the AnvilGit auth service."""

from __future__ import annotations

from .service import AuthService
from .settings import AuthSettings


def create_auth_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> AuthService:
    """Create a configured AuthService instance."""
    settings = AuthSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return AuthService(settings=settings)
