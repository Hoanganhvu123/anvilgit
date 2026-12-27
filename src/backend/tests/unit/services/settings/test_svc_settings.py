"""Unit tests for AnvilGit `settings` service."""

from __future__ import annotations

from anvilgit_base.services.settings import SettingsState, create_settings_service


def test_settings_lifecycle() -> None:
    service = create_settings_service()
    assert service.name == "settings"
    assert service.layer == "infra"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "settings"


def test_settings_state_transition() -> None:
    service = create_settings_service()
    target = SettingsState.LOCKED
    assert service.transition(target) is target
    assert service.current_state() is target
