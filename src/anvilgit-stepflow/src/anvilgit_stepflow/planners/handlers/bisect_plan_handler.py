"""Handler wrapper for `planners.bisect_plan`."""

from __future__ import annotations

from ..bisect_plan import PlannersBisectPlan


def handle_planners_bisect_plan(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `PlannersBisectPlan` with the provided execution context."""
    return PlannersBisectPlan().run(context)
