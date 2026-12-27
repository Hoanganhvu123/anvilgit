"""events.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsBackendsLimits:
    """Structured limits record for the events backends subsystem."""

    key: str = "events.backends.limits"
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


def build_events_backends_limits(**overrides: object) -> EventsBackendsLimits:
    """Build a EventsBackendsLimits instance with optional metadata overrides."""
    return EventsBackendsLimits(metadata=dict(overrides))
