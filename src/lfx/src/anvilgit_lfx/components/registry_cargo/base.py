"""Shared base descriptor for `registry_cargo` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryCargoComponentBase:
    """Metadata base for AnvilGit `registry_cargo` nodes."""

    category: str = "registry_cargo"
    display_name: str = "RegistryCargo"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
