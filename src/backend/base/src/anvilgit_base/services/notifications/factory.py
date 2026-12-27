"""Factory helpers for constructing the AnvilGit notifications service."""

from __future__ import annotations

from .service import NotificationsService
from .settings import NotificationsSettings


def create_notifications_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> NotificationsService:
    """Create a configured NotificationsService instance."""
    settings = NotificationsSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return NotificationsService(settings=settings)
