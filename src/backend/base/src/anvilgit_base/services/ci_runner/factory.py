"""Factory helpers for constructing the AnvilGit ci_runner service."""

from __future__ import annotations

from .service import CiRunnerService
from .settings import CiRunnerSettings


def create_ci_runner_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> CiRunnerService:
    """Create a configured CiRunnerService instance."""
    settings = CiRunnerSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return CiRunnerService(settings=settings)
