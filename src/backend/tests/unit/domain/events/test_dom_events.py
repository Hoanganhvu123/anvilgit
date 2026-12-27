"""Smoke test for AnvilGit domain `events`."""

from __future__ import annotations

from anvilgit_base.events import SUBMODULES
from anvilgit_base.events.envelopes.spec import run_events_envelopes_spec


def test_events_submodules_and_spec() -> None:
    assert "envelopes" in SUBMODULES
    res = run_events_envelopes_spec({"repo": "core-forge"})
    assert res["module"] == "events.envelopes.spec"
    assert res["input_keys"] == ["repo"]
