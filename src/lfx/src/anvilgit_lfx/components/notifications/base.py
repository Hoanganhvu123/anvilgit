"""Shared base descriptor for `notifications` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class NotificationsComponentBase:
    """Metadata base for AnvilGit `notifications` nodes."""

    category: str = "notifications"
    display_name: str = "Notifications"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
