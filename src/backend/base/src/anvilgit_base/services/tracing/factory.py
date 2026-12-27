"""Factory helpers for constructing the AnvilGit tracing service."""

from __future__ import annotations

from .service import TracingService
from .settings import TracingSettings


def create_tracing_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> TracingService:
    """Create a configured TracingService instance."""
    settings = TracingSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return TracingService(settings=settings)
