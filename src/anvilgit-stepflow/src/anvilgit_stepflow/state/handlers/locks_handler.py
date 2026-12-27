"""Handler wrapper for `state.locks`."""

from __future__ import annotations

from ..locks import StateLocks


def handle_state_locks(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StateLocks` with the provided execution context."""
    return StateLocks().run(context)
