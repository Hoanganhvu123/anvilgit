"""policy.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PolicyHandlersEvents:
    """Structured events record for the policy handlers subsystem."""

    key: str = "policy.handlers.events"
    layer: str = "security"
    active: bool = True
    tags: tuple[str, ...] = ("max_depth_5", "waiver_ttl", "protected_ref")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_policy_handlers_events(**overrides: object) -> PolicyHandlersEvents:
    """Build a PolicyHandlersEvents instance with optional metadata overrides."""
    return PolicyHandlersEvents(metadata=dict(overrides))
