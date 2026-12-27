"""Handler wrapper for `steps.bisect_split`."""

from __future__ import annotations

from ..bisect_split import StepsBisectSplit


def handle_steps_bisect_split(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StepsBisectSplit` with the provided execution context."""
    return StepsBisectSplit().run(context)
