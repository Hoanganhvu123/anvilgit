"""Shared base descriptor for `registry_npm` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryNpmComponentBase:
    """Metadata base for AnvilGit `registry_npm` nodes."""

    category: str = "registry_npm"
    display_name: str = "RegistryNpm"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
