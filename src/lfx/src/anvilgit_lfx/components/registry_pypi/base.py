"""Shared base descriptor for `registry_pypi` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryPypiComponentBase:
    """Metadata base for AnvilGit `registry_pypi` nodes."""

    category: str = "registry_pypi"
    display_name: str = "RegistryPypi"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
