"""Data models for Trivy bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TrivyEventEnvelope:
    """Normalized event envelope emitted by `trivy`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class TrivySyncResult:
    """Summary returned after a Trivy sync operation."""

    bundle: str = "trivy"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
