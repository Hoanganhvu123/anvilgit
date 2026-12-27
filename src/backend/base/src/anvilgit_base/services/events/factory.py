"""Factory helpers for constructing the AnvilGit events service."""

from __future__ import annotations

from .service import EventsService
from .settings import EventsSettings


def create_events_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> EventsService:
    """Create a configured EventsService instance."""
    settings = EventsSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return EventsService(settings=settings)
