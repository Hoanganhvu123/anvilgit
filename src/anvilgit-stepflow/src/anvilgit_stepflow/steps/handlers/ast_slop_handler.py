"""Handler wrapper for `steps.ast_slop`."""

from __future__ import annotations

from ..ast_slop import StepsAstSlop


def handle_steps_ast_slop(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StepsAstSlop` with the provided execution context."""
    return StepsAstSlop().run(context)
