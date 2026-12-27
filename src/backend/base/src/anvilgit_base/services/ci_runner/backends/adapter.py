"""ci_runner.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiRunnerBackendsAdapter:
    """Structured adapter record for the ci_runner backends subsystem."""

    key: str = "ci_runner.backends.adapter"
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


def build_ci_runner_backends_adapter(**overrides: object) -> CiRunnerBackendsAdapter:
    """Build a CiRunnerBackendsAdapter instance with optional metadata overrides."""
    return CiRunnerBackendsAdapter(metadata=dict(overrides))
