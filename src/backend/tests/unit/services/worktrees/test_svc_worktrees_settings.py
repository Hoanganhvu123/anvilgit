"""Settings and metrics tests for `worktrees` service."""

from __future__ import annotations

from anvilgit_base.services.worktrees.settings import WorktreesSettings
from anvilgit_base.services.worktrees.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_worktrees_settings_defaults() -> None:
    cfg = WorktreesSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_WORKTREES_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
