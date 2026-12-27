"""Unit tests for AnvilGit `socket` service."""

from __future__ import annotations

from anvilgit_base.services.socket import SocketState, create_socket_service


def test_socket_lifecycle() -> None:
    service = create_socket_service()
    assert service.name == "socket"
    assert service.layer == "realtime"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "socket"


def test_socket_state_transition() -> None:
    service = create_socket_service()
    target = SocketState.CLOSED
    assert service.transition(target) is target
    assert service.current_state() is target
