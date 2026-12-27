"""registry.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryHandlersErrors:
    """Structured errors record for the registry handlers subsystem."""

    key: str = "registry.handlers.errors"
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


def build_registry_handlers_errors(**overrides: object) -> RegistryHandlersErrors:
    """Build a RegistryHandlersErrors instance with optional metadata overrides."""
    return RegistryHandlersErrors(metadata=dict(overrides))
