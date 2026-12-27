"""Factory helpers for constructing the AnvilGit socket service."""

from __future__ import annotations

from .service import SocketService
from .settings import SocketSettings


def create_socket_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> SocketService:
    """Create a configured SocketService instance."""
    settings = SocketSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return SocketService(settings=settings)
