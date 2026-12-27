"""Factory helpers for constructing the AnvilGit policy service."""

from __future__ import annotations

from .service import PolicyService
from .settings import PolicySettings


def create_policy_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> PolicyService:
    """Create a configured PolicyService instance."""
    settings = PolicySettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return PolicyService(settings=settings)
