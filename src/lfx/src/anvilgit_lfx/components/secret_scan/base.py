"""Shared base descriptor for `secret_scan` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SecretScanComponentBase:
    """Metadata base for AnvilGit `secret_scan` nodes."""

    category: str = "secret_scan"
    display_name: str = "SecretScan"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
