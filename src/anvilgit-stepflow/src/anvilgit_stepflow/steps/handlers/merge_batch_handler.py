"""Handler wrapper for `steps.merge_batch`."""

from __future__ import annotations

from ..merge_batch import StepsMergeBatch


def handle_steps_merge_batch(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StepsMergeBatch` with the provided execution context."""
    return StepsMergeBatch().run(context)
