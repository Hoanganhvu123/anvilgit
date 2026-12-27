"""`anvilgit_stepflow.dag.topology` module."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DagTopology:
    """StepFlow `topology` component under `dag`."""

    name: str = "dag.topology"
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
