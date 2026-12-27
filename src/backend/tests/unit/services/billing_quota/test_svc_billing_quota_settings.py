"""Settings and metrics tests for `billing_quota` service."""

from __future__ import annotations

from anvilgit_base.services.billing_quota.settings import BillingQuotaSettings
from anvilgit_base.services.billing_quota.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_billing_quota_settings_defaults() -> None:
    cfg = BillingQuotaSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_BILLING_QUOTA_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
