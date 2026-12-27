"""Unit tests for AnvilGit `plugins` service."""

from __future__ import annotations

from anvilgit_base.services.plugins import PluginsState, create_plugins_service


def test_plugins_lifecycle() -> None:
    service = create_plugins_service()
    assert service.name == "plugins"
    assert service.layer == "ext"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "plugins"


def test_plugins_state_transition() -> None:
    service = create_plugins_service()
    target = PluginsState.DISABLED
    assert service.transition(target) is target
    assert service.current_state() is target
