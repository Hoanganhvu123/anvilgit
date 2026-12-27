"""`events.topics.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsTopicsPlanner:
    """Handles `planner` responsibilities within `events.topics`."""

    identifier: str = "events.topics.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_events_topics_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `events.topics`."""
    return EventsTopicsPlanner().execute(item or {})
