"""notifications.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class NotificationsPoliciesGuards:
    """Structured guards record for the notifications policies subsystem."""

    key: str = "notifications.policies.guards"
    layer: str = "integration"
    active: bool = True
    tags: tuple[str, ...] = ("digest_batch", "mention_route", "escalation")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_notifications_policies_guards(**overrides: object) -> NotificationsPoliciesGuards:
    """Build a NotificationsPoliciesGuards instance with optional metadata overrides."""
    return NotificationsPoliciesGuards(metadata=dict(overrides))
