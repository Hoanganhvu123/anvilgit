"""jobs.policies.rules: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class JobsPoliciesRules:
    """Structured rules record for the jobs policies subsystem."""

    key: str = "jobs.policies.rules"
    layer: str = "async"
    active: bool = True
    tags: tuple[str, ...] = ("idempotent_key", "retry_backoff", "dead_letter")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_jobs_policies_rules(**overrides: object) -> JobsPoliciesRules:
    """Build a JobsPoliciesRules instance with optional metadata overrides."""
    return JobsPoliciesRules(metadata=dict(overrides))
