"""registry.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryHandlersDispatch:
    """Structured dispatch record for the registry handlers subsystem."""

    key: str = "registry.handlers.dispatch"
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


def build_registry_handlers_dispatch(**overrides: object) -> RegistryHandlersDispatch:
    """Build a RegistryHandlersDispatch instance with optional metadata overrides."""
    return RegistryHandlersDispatch(metadata=dict(overrides))
