"""ci_runner.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiRunnerHandlersDispatch:
    """Structured dispatch record for the ci_runner handlers subsystem."""

    key: str = "ci_runner.handlers.dispatch"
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


def build_ci_runner_handlers_dispatch(**overrides: object) -> CiRunnerHandlersDispatch:
    """Build a CiRunnerHandlersDispatch instance with optional metadata overrides."""
    return CiRunnerHandlersDispatch(metadata=dict(overrides))
