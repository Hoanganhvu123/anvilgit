"""Handler wrapper for `evaluators.bisect_confidence`."""

from __future__ import annotations

from ..bisect_confidence import EvaluatorsBisectConfidence


def handle_evaluators_bisect_confidence(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `EvaluatorsBisectConfidence` with the provided execution context."""
    return EvaluatorsBisectConfidence().run(context)
