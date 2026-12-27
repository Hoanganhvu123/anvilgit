"""Unit tests for AnvilGit `variable` service."""

from __future__ import annotations

from anvilgit_base.services.variable import VariableState, create_variable_service


def test_variable_lifecycle() -> None:
    service = create_variable_service()
    assert service.name == "variable"
    assert service.layer == "infra"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "variable"


def test_variable_state_transition() -> None:
    service = create_variable_service()
    target = VariableState.FROZEN
    assert service.transition(target) is target
    assert service.current_state() is target
