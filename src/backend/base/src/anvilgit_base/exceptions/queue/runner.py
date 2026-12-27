"""`exceptions.queue.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ExceptionsQueueRunner:
    """Handles `runner` responsibilities within `exceptions.queue`."""

    identifier: str = "exceptions.queue.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_exceptions_queue_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `exceptions.queue`."""
    return ExceptionsQueueRunner().execute(item or {})
