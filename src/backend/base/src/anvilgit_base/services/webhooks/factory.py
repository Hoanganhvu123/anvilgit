"""Factory helpers for constructing the AnvilGit webhooks service."""

from __future__ import annotations

from .service import WebhooksService
from .settings import WebhooksSettings


def create_webhooks_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> WebhooksService:
    """Create a configured WebhooksService instance."""
    settings = WebhooksSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return WebhooksService(settings=settings)
