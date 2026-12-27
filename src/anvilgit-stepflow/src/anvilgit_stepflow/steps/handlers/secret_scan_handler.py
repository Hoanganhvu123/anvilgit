"""Handler wrapper for `steps.secret_scan`."""

from __future__ import annotations

from ..secret_scan import StepsSecretScan


def handle_steps_secret_scan(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StepsSecretScan` with the provided execution context."""
    return StepsSecretScan().run(context)
