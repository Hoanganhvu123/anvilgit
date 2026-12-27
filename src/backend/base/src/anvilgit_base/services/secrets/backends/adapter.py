"""secrets.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SecretsBackendsAdapter:
    """Structured adapter record for the secrets backends subsystem."""

    key: str = "secrets.backends.adapter"
    layer: str = "security"
    active: bool = True
    tags: tuple[str, ...] = ("envelope_ref", "entropy_scan", "scope_mask")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_secrets_backends_adapter(**overrides: object) -> SecretsBackendsAdapter:
    """Build a SecretsBackendsAdapter instance with optional metadata overrides."""
    return SecretsBackendsAdapter(metadata=dict(overrides))
