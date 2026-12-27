"""Handler wrapper for `steps.tamper_check`."""

from __future__ import annotations

from ..tamper_check import StepsTamperCheck


def handle_steps_tamper_check(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StepsTamperCheck` with the provided execution context."""
    return StepsTamperCheck().run(context)
