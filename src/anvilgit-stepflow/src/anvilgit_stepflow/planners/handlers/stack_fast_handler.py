"""Handler wrapper for `planners.stack_fast`."""

from __future__ import annotations

from ..stack_fast import PlannersStackFast


def handle_planners_stack_fast(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `PlannersStackFast` with the provided execution context."""
    return PlannersStackFast().run(context)
