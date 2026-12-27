"""ci_runner.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiRunnerBackendsHealth:
    """Structured health record for the ci_runner backends subsystem."""

    key: str = "ci_runner.backends.health"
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


def build_ci_runner_backends_health(**overrides: object) -> CiRunnerBackendsHealth:
    """Build a CiRunnerBackendsHealth instance with optional metadata overrides."""
    return CiRunnerBackendsHealth(metadata=dict(overrides))
