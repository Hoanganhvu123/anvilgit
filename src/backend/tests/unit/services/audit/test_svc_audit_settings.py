"""Settings and metrics tests for `audit` service."""

from __future__ import annotations

from anvilgit_base.services.audit.settings import AuditSettings
from anvilgit_base.services.audit.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_audit_settings_defaults() -> None:
    cfg = AuditSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_AUDIT_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
