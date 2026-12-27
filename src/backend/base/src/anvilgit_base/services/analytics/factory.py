"""Factory helpers for constructing the AnvilGit analytics service."""

from __future__ import annotations

from .service import AnalyticsService
from .settings import AnalyticsSettings


def create_analytics_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> AnalyticsService:
    """Create a configured AnalyticsService instance."""
    settings = AnalyticsSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return AnalyticsService(settings=settings)
