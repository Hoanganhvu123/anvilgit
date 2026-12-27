"""Unit tests for AnvilGit `registry` service."""

from __future__ import annotations

from anvilgit_base.services.registry import RegistryState, create_registry_service


def test_registry_lifecycle() -> None:
    service = create_registry_service()
    assert service.name == "registry"
    assert service.layer == "artifacts"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "registry"


def test_registry_state_transition() -> None:
    service = create_registry_service()
    target = RegistryState.YANKED
    assert service.transition(target) is target
    assert service.current_state() is target
