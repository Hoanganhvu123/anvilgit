"""registry.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryBackendsHealth:
    """Structured health record for the registry backends subsystem."""

    key: str = "registry.backends.health"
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


def build_registry_backends_health(**overrides: object) -> RegistryBackendsHealth:
    """Build a RegistryBackendsHealth instance with optional metadata overrides."""
    return RegistryBackendsHealth(metadata=dict(overrides))
