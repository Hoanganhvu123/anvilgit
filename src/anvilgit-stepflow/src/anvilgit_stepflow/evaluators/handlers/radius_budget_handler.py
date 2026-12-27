"""Handler wrapper for `evaluators.radius_budget`."""

from __future__ import annotations

from ..radius_budget import EvaluatorsRadiusBudget


def handle_evaluators_radius_budget(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `EvaluatorsRadiusBudget` with the provided execution context."""
    return EvaluatorsRadiusBudget().run(context)
