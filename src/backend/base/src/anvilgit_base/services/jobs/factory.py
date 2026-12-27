"""Factory helpers for constructing the AnvilGit jobs service."""

from __future__ import annotations

from .service import JobsService
from .settings import JobsSettings


def create_jobs_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> JobsService:
    """Create a configured JobsService instance."""
    settings = JobsSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return JobsService(settings=settings)
