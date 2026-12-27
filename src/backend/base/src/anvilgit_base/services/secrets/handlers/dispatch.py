"""secrets.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SecretsHandlersDispatch:
    """Structured dispatch record for the secrets handlers subsystem."""

    key: str = "secrets.handlers.dispatch"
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


def build_secrets_handlers_dispatch(**overrides: object) -> SecretsHandlersDispatch:
    """Build a SecretsHandlersDispatch instance with optional metadata overrides."""
    return SecretsHandlersDispatch(metadata=dict(overrides))
