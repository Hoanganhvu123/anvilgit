"""events.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsHandlersQueries:
    """Structured queries record for the events handlers subsystem."""

    key: str = "events.handlers.queries"
    layer: str = "async"
    active: bool = True
    tags: tuple[str, ...] = ("topic_glob", "ordered_key", "replay_log")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_events_handlers_queries(**overrides: object) -> EventsHandlersQueries:
    """Build a EventsHandlersQueries instance with optional metadata overrides."""
    return EventsHandlersQueries(metadata=dict(overrides))
