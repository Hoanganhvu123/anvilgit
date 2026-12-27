"""Shared base descriptor for `smart_http` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SmartHttpComponentBase:
    """Metadata base for AnvilGit `smart_http` nodes."""

    category: str = "smart_http"
    display_name: str = "SmartHttp"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
