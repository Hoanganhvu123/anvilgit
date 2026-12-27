"""Handler wrapper for `telemetry.spans`."""

from __future__ import annotations

from ..spans import TelemetrySpans


def handle_telemetry_spans(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `TelemetrySpans` with the provided execution context."""
    return TelemetrySpans().run(context)
