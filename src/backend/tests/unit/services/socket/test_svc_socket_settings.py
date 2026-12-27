"""Settings and metrics tests for `socket` service."""

from __future__ import annotations

from anvilgit_base.services.socket.settings import SocketSettings
from anvilgit_base.services.socket.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_socket_settings_defaults() -> None:
    cfg = SocketSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_SOCKET_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
