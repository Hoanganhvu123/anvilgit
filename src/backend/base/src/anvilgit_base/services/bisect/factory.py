"""Factory helpers for constructing the AnvilGit bisect service."""

from __future__ import annotations

from .service import BisectService
from .settings import BisectSettings


def create_bisect_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> BisectService:
    """Create a configured BisectService instance."""
    settings = BisectSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return BisectService(settings=settings)
