"""`anvilgit_stepflow.executor.async_pool` module."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ExecutorAsyncPool:
    """StepFlow `async_pool` component under `executor`."""

    name: str = "executor.async_pool"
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
