"""notifications.policies.rules: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class NotificationsPoliciesRules:
    """Structured rules record for the notifications policies subsystem."""

    key: str = "notifications.policies.rules"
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


def build_notifications_policies_rules(**overrides: object) -> NotificationsPoliciesRules:
    """Build a NotificationsPoliciesRules instance with optional metadata overrides."""
    return NotificationsPoliciesRules(metadata=dict(overrides))
