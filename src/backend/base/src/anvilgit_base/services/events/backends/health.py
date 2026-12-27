"""events.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsBackendsHealth:
    """Structured health record for the events backends subsystem."""

    key: str = "events.backends.health"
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


def build_events_backends_health(**overrides: object) -> EventsBackendsHealth:
    """Build a EventsBackendsHealth instance with optional metadata overrides."""
    return EventsBackendsHealth(metadata=dict(overrides))
