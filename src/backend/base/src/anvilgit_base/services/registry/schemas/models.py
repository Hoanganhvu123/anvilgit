"""registry.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistrySchemasModels:
    """Structured models record for the registry schemas subsystem."""

    key: str = "registry.schemas.models"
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


def build_registry_schemas_models(**overrides: object) -> RegistrySchemasModels:
    """Build a RegistrySchemasModels instance with optional metadata overrides."""
    return RegistrySchemasModels(metadata=dict(overrides))
