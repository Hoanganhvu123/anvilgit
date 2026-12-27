"""Factory helpers for constructing the AnvilGit variable service."""

from __future__ import annotations

from .service import VariableService
from .settings import VariableSettings


def create_variable_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> VariableService:
    """Create a configured VariableService instance."""
    settings = VariableSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return VariableService(settings=settings)
