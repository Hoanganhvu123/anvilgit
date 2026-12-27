"""Data models for OpenTelemetry bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class OpentelemetryEventEnvelope:
    """Normalized event envelope emitted by `opentelemetry`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class OpentelemetrySyncResult:
    """Summary returned after a OpenTelemetry sync operation."""

    bundle: str = "opentelemetry"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
