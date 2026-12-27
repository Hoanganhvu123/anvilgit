"""Shared base descriptor for `tamper_guard` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TamperGuardComponentBase:
    """Metadata base for AnvilGit `tamper_guard` nodes."""

    category: str = "tamper_guard"
    display_name: str = "TamperGuard"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
