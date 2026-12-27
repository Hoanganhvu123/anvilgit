"""Shared base descriptor for `webhooks` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WebhooksComponentBase:
    """Metadata base for AnvilGit `webhooks` nodes."""

    category: str = "webhooks"
    display_name: str = "Webhooks"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
