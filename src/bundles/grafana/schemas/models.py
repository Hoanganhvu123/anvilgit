"""Data models for Grafana bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GrafanaEventEnvelope:
    """Normalized event envelope emitted by `grafana`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class GrafanaSyncResult:
    """Summary returned after a Grafana sync operation."""

    bundle: str = "grafana"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
