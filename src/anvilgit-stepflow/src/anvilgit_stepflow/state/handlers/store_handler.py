"""Handler wrapper for `state.store`."""

from __future__ import annotations

from ..store import StateStore


def handle_state_store(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StateStore` with the provided execution context."""
    return StateStore().run(context)
