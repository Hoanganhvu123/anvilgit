"""Factory helpers for constructing the AnvilGit telemetry service."""

from __future__ import annotations

from .service import TelemetryService
from .settings import TelemetrySettings


def create_telemetry_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> TelemetryService:
    """Create a configured TelemetryService instance."""
    settings = TelemetrySettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return TelemetryService(settings=settings)
