"""Shared base descriptor for `registry_oci` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryOciComponentBase:
    """Metadata base for AnvilGit `registry_oci` nodes."""

    category: str = "registry_oci"
    display_name: str = "RegistryOci"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
