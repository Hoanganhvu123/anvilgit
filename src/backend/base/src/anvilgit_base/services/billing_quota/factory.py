"""Factory helpers for constructing the AnvilGit billing_quota service."""

from __future__ import annotations

from .service import BillingQuotaService
from .settings import BillingQuotaSettings


def create_billing_quota_service(
    *,
    enabled: bool = True,
    timeout_seconds: float = 15.0,
) -> BillingQuotaService:
    """Create a configured BillingQuotaService instance."""
    settings = BillingQuotaSettings(enabled=enabled, timeout_seconds=timeout_seconds)
    return BillingQuotaService(settings=settings)
