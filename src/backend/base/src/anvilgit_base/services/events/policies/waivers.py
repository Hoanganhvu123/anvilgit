"""events.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsPoliciesWaivers:
    """Structured waivers record for the events policies subsystem."""

    key: str = "events.policies.waivers"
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


def build_events_policies_waivers(**overrides: object) -> EventsPoliciesWaivers:
    """Build a EventsPoliciesWaivers instance with optional metadata overrides."""
    return EventsPoliciesWaivers(metadata=dict(overrides))
