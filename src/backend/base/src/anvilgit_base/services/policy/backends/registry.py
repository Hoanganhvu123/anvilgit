"""policy.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PolicyBackendsRegistry:
    """Structured registry record for the policy backends subsystem."""

    key: str = "policy.backends.registry"
    layer: str = "security"
    active: bool = True
    tags: tuple[str, ...] = ("max_depth_5", "waiver_ttl", "protected_ref")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_policy_backends_registry(**overrides: object) -> PolicyBackendsRegistry:
    """Build a PolicyBackendsRegistry instance with optional metadata overrides."""
    return PolicyBackendsRegistry(metadata=dict(overrides))
