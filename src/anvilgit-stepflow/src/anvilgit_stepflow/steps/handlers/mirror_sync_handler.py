"""Handler wrapper for `steps.mirror_sync`."""

from __future__ import annotations

from ..mirror_sync import StepsMirrorSync


def handle_steps_mirror_sync(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StepsMirrorSync` with the provided execution context."""
    return StepsMirrorSync().run(context)
