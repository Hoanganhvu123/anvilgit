"""Handler wrapper for `state.snapshots`."""

from __future__ import annotations

from ..snapshots import StateSnapshots


def handle_state_snapshots(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StateSnapshots` with the provided execution context."""
    return StateSnapshots().run(context)
