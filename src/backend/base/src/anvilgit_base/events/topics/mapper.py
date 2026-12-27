"""`events.topics.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsTopicsMapper:
    """Handles `mapper` responsibilities within `events.topics`."""

    identifier: str = "events.topics.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_events_topics_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `events.topics`."""
    return EventsTopicsMapper().execute(item or {})
