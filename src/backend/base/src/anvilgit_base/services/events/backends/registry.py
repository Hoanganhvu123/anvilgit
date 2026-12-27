"""events.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsBackendsRegistry:
    """Structured registry record for the events backends subsystem."""

    key: str = "events.backends.registry"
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


def build_events_backends_registry(**overrides: object) -> EventsBackendsRegistry:
    """Build a EventsBackendsRegistry instance with optional metadata overrides."""
    return EventsBackendsRegistry(metadata=dict(overrides))
