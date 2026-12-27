"""`anvilgit_stepflow.executor.runner` module."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ExecutorRunner:
    """StepFlow `runner` component under `executor`."""

    name: str = "executor.runner"
    enabled: bool = True
    config: dict[str, object] = field(default_factory=dict)

    def run(self, context: dict[str, object] | None = None) -> dict[str, object]:
        ctx = dict(context or {})
        return {
            "component": self.name,
            "enabled": self.enabled,
            "status": "ok",
            "context_keys": sorted(ctx.keys()),
        }
