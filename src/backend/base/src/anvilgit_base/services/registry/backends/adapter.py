"""registry.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryBackendsAdapter:
    """Structured adapter record for the registry backends subsystem."""

    key: str = "registry.backends.adapter"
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


def build_registry_backends_adapter(**overrides: object) -> RegistryBackendsAdapter:
    """Build a RegistryBackendsAdapter instance with optional metadata overrides."""
    return RegistryBackendsAdapter(metadata=dict(overrides))
