"""Handler wrapper for `evaluators.tamper_severity`."""

from __future__ import annotations

from ..tamper_severity import EvaluatorsTamperSeverity


def handle_evaluators_tamper_severity(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `EvaluatorsTamperSeverity` with the provided execution context."""
    return EvaluatorsTamperSeverity().run(context)
