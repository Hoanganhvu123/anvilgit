"""Handler wrapper for `evaluators.flaky_score`."""

from __future__ import annotations

from ..flaky_score import EvaluatorsFlakyScore


def handle_evaluators_flaky_score(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `EvaluatorsFlakyScore` with the provided execution context."""
    return EvaluatorsFlakyScore().run(context)
