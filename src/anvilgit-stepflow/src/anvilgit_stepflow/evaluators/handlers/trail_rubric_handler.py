"""Handler wrapper for `evaluators.trail_rubric`."""

from __future__ import annotations

from ..trail_rubric import EvaluatorsTrailRubric


def handle_evaluators_trail_rubric(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `EvaluatorsTrailRubric` with the provided execution context."""
    return EvaluatorsTrailRubric().run(context)
