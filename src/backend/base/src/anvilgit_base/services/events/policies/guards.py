"""events.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsPoliciesGuards:
    """Structured guards record for the events policies subsystem."""

    key: str = "events.policies.guards"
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


def build_events_policies_guards(**overrides: object) -> EventsPoliciesGuards:
    """Build a EventsPoliciesGuards instance with optional metadata overrides."""
    return EventsPoliciesGuards(metadata=dict(overrides))
