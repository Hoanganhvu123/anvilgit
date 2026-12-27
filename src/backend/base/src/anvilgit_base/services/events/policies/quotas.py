"""events.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsPoliciesQuotas:
    """Structured quotas record for the events policies subsystem."""

    key: str = "events.policies.quotas"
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


def build_events_policies_quotas(**overrides: object) -> EventsPoliciesQuotas:
    """Build a EventsPoliciesQuotas instance with optional metadata overrides."""
    return EventsPoliciesQuotas(metadata=dict(overrides))
