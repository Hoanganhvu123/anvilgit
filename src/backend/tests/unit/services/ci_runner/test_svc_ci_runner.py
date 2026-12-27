"""Unit tests for AnvilGit `ci_runner` service."""

from __future__ import annotations

from anvilgit_base.services.ci_runner import CiRunnerState, create_ci_runner_service


def test_ci_runner_lifecycle() -> None:
    service = create_ci_runner_service()
    assert service.name == "ci_runner"
    assert service.layer == "ci"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "ci_runner"


def test_ci_runner_state_transition() -> None:
    service = create_ci_runner_service()
    target = CiRunnerState.FAILED
    assert service.transition(target) is target
    assert service.current_state() is target
