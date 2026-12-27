"""Handler wrapper for `telemetry.reporters`."""

from __future__ import annotations

from ..reporters import TelemetryReporters


def handle_telemetry_reporters(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `TelemetryReporters` with the provided execution context."""
    return TelemetryReporters().run(context)
