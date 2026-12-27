"""events.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsHandlersDispatch:
    """Structured dispatch record for the events handlers subsystem."""

    key: str = "events.handlers.dispatch"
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


def build_events_handlers_dispatch(**overrides: object) -> EventsHandlersDispatch:
    """Build a EventsHandlersDispatch instance with optional metadata overrides."""
    return EventsHandlersDispatch(metadata=dict(overrides))
