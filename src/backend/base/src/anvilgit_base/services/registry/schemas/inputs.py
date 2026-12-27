"""registry.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistrySchemasInputs:
    """Structured inputs record for the registry schemas subsystem."""

    key: str = "registry.schemas.inputs"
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


def build_registry_schemas_inputs(**overrides: object) -> RegistrySchemasInputs:
    """Build a RegistrySchemasInputs instance with optional metadata overrides."""
    return RegistrySchemasInputs(metadata=dict(overrides))
