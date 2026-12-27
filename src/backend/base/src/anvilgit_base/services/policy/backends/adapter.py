"""policy.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PolicyBackendsAdapter:
    """Structured adapter record for the policy backends subsystem."""

    key: str = "policy.backends.adapter"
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


def build_policy_backends_adapter(**overrides: object) -> PolicyBackendsAdapter:
    """Build a PolicyBackendsAdapter instance with optional metadata overrides."""
    return PolicyBackendsAdapter(metadata=dict(overrides))
