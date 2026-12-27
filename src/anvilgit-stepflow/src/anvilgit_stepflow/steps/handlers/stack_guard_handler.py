"""Handler wrapper for `steps.stack_guard`."""

from __future__ import annotations

from ..stack_guard import StepsStackGuard


def handle_steps_stack_guard(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StepsStackGuard` with the provided execution context."""
    return StepsStackGuard().run(context)
