"""Data models for Prometheus bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PrometheusEventEnvelope:
    """Normalized event envelope emitted by `prometheus`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class PrometheusSyncResult:
    """Summary returned after a Prometheus sync operation."""

    bundle: str = "prometheus"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
