"""Handler wrapper for `telemetry.metrics`."""

from __future__ import annotations

from ..metrics import TelemetryMetrics


def handle_telemetry_metrics(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `TelemetryMetrics` with the provided execution context."""
    return TelemetryMetrics().run(context)
