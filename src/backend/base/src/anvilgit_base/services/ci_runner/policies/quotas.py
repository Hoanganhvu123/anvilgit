"""ci_runner.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiRunnerPoliciesQuotas:
    """Structured quotas record for the ci_runner policies subsystem."""

    key: str = "ci_runner.policies.quotas"
    layer: str = "ci"
    active: bool = True
    tags: tuple[str, ...] = ("stack_fast", "queue_full", "lease_renew")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_ci_runner_policies_quotas(**overrides: object) -> CiRunnerPoliciesQuotas:
    """Build a CiRunnerPoliciesQuotas instance with optional metadata overrides."""
    return CiRunnerPoliciesQuotas(metadata=dict(overrides))
