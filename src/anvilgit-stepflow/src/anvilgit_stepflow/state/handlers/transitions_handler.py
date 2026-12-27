"""Handler wrapper for `state.transitions`."""

from __future__ import annotations

from ..transitions import StateTransitions


def handle_state_transitions(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StateTransitions` with the provided execution context."""
    return StateTransitions().run(context)
