"""variable.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class VariableBackendsLimits:
    """Structured limits record for the variable backends subsystem."""

    key: str = "variable.backends.limits"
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


def build_variable_backends_limits(**overrides: object) -> VariableBackendsLimits:
    """Build a VariableBackendsLimits instance with optional metadata overrides."""
    return VariableBackendsLimits(metadata=dict(overrides))
