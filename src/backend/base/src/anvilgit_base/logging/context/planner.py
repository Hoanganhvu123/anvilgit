"""`logging.context.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LoggingContextPlanner:
    """Handles `planner` responsibilities within `logging.context`."""

    identifier: str = "logging.context.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_logging_context_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `logging.context`."""
    return LoggingContextPlanner().execute(item or {})
