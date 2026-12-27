"""registry.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryHandlersEvents:
    """Structured events record for the registry handlers subsystem."""

    key: str = "registry.handlers.events"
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


def build_registry_handlers_events(**overrides: object) -> RegistryHandlersEvents:
    """Build a RegistryHandlersEvents instance with optional metadata overrides."""
    return RegistryHandlersEvents(metadata=dict(overrides))
