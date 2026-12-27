"""registry.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryBackendsRegistry:
    """Structured registry record for the registry backends subsystem."""

    key: str = "registry.backends.registry"
    layer: str = "artifacts"
    active: bool = True
    tags: tuple[str, ...] = ("pypi_simple", "npm_tarball", "oci_manifest")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_registry_backends_registry(**overrides: object) -> RegistryBackendsRegistry:
    """Build a RegistryBackendsRegistry instance with optional metadata overrides."""
    return RegistryBackendsRegistry(metadata=dict(overrides))
