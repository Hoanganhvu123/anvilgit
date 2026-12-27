"""`anvilgit_stepflow.steps.merge_batch` module."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StepsMergeBatch:
    """StepFlow `merge_batch` component under `steps`."""

    name: str = "steps.merge_batch"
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
