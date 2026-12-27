"""`anvilgit_stepflow.telemetry.spans` module."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TelemetrySpans:
    """StepFlow `spans` component under `telemetry`."""

    name: str = "telemetry.spans"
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
