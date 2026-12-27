"""Handler wrapper for `steps.registry_push`."""

from __future__ import annotations

from ..registry_push import StepsRegistryPush


def handle_steps_registry_push(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StepsRegistryPush` with the provided execution context."""
    return StepsRegistryPush().run(context)
