"""events.policies.rules: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsPoliciesRules:
    """Structured rules record for the events policies subsystem."""

    key: str = "events.policies.rules"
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


def build_events_policies_rules(**overrides: object) -> EventsPoliciesRules:
    """Build a EventsPoliciesRules instance with optional metadata overrides."""
    return EventsPoliciesRules(metadata=dict(overrides))
