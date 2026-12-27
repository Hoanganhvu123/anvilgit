"""Handler wrapper for `steps.edit_radius`."""

from __future__ import annotations

from ..edit_radius import StepsEditRadius


def handle_steps_edit_radius(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StepsEditRadius` with the provided execution context."""
    return StepsEditRadius().run(context)
