"""Factory helpers for constructing the AnvilGit state service."""

from __future__ import annotations

from .service import StateService
from .settings import StateSettings


def create_state_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> StateService:
    """Create a configured StateService instance."""
    settings = StateSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return StateService(settings=settings)
