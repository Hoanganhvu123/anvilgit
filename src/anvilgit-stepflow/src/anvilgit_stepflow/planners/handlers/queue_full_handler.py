"""Handler wrapper for `planners.queue_full`."""

from __future__ import annotations

from ..queue_full import PlannersQueueFull


def handle_planners_queue_full(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `PlannersQueueFull` with the provided execution context."""
    return PlannersQueueFull().run(context)
