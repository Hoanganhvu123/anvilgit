"""ci_runner.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiRunnerHandlersErrors:
    """Structured errors record for the ci_runner handlers subsystem."""

    key: str = "ci_runner.handlers.errors"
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


def build_ci_runner_handlers_errors(**overrides: object) -> CiRunnerHandlersErrors:
    """Build a CiRunnerHandlersErrors instance with optional metadata overrides."""
    return CiRunnerHandlersErrors(metadata=dict(overrides))
