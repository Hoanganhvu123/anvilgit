"""Handler wrapper for `planners.cache_plan`."""

from __future__ import annotations

from ..cache_plan import PlannersCachePlan


def handle_planners_cache_plan(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `PlannersCachePlan` with the provided execution context."""
    return PlannersCachePlan().run(context)
