"""variable.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class VariableBackendsHealth:
    """Structured health record for the variable backends subsystem."""

    key: str = "variable.backends.health"
    layer: str = "infra"
    active: bool = True
    tags: tuple[str, ...] = ("env_merge", "prefix_guard", "freeze_tag")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_variable_backends_health(**overrides: object) -> VariableBackendsHealth:
    """Build a VariableBackendsHealth instance with optional metadata overrides."""
    return VariableBackendsHealth(metadata=dict(overrides))
