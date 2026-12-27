"""Handler wrapper for `telemetry.redact`."""

from __future__ import annotations

from ..redact import TelemetryRedact


def handle_telemetry_redact(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `TelemetryRedact` with the provided execution context."""
    return TelemetryRedact().run(context)
