"""registry.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RegistryPoliciesWaivers:
    """Structured waivers record for the registry policies subsystem."""

    key: str = "registry.policies.waivers"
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


def build_registry_policies_waivers(**overrides: object) -> RegistryPoliciesWaivers:
    """Build a RegistryPoliciesWaivers instance with optional metadata overrides."""
    return RegistryPoliciesWaivers(metadata=dict(overrides))
