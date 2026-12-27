"""notifications.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class NotificationsHandlersQueries:
    """Structured queries record for the notifications handlers subsystem."""

    key: str = "notifications.handlers.queries"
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


def build_notifications_handlers_queries(**overrides: object) -> NotificationsHandlersQueries:
    """Build a NotificationsHandlersQueries instance with optional metadata overrides."""
    return NotificationsHandlersQueries(metadata=dict(overrides))
