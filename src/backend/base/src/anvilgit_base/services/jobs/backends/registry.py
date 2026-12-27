"""jobs.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class JobsBackendsRegistry:
    """Structured registry record for the jobs backends subsystem."""

    key: str = "jobs.backends.registry"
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


def build_jobs_backends_registry(**overrides: object) -> JobsBackendsRegistry:
    """Build a JobsBackendsRegistry instance with optional metadata overrides."""
    return JobsBackendsRegistry(metadata=dict(overrides))
