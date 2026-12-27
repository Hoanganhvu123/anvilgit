"""notifications.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class NotificationsPoliciesQuotas:
    """Structured quotas record for the notifications policies subsystem."""

    key: str = "notifications.policies.quotas"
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


def build_notifications_policies_quotas(**overrides: object) -> NotificationsPoliciesQuotas:
    """Build a NotificationsPoliciesQuotas instance with optional metadata overrides."""
    return NotificationsPoliciesQuotas(metadata=dict(overrides))
