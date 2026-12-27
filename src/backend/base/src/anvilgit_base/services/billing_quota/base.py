"""Abstract contract for billing_quota service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import BillingQuotaSnapshot, BillingQuotaState


class BillingQuotaBase(ABC):
    """Protocol base class for AnvilGit billing_quota (infra)."""

    name: str = "billing_quota"
    layer: str = "infra"

    @abstractmethod
    def current_state(self) -> BillingQuotaState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> BillingQuotaSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
