"""Handler wrapper for `steps.ci_job`."""

from __future__ import annotations

from ..ci_job import StepsCiJob


def handle_steps_ci_job(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StepsCiJob` with the provided execution context."""
    return StepsCiJob().run(context)
