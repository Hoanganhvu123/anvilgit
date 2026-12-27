"""Factory helpers for constructing the AnvilGit audit service."""

from __future__ import annotations

from .service import AuditService
from .settings import AuditSettings


def create_audit_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> AuditService:
    """Create a configured AuditService instance."""
    settings = AuditSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return AuditService(settings=settings)
