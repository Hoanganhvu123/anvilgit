"""Data models for Semgrep bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SemgrepEventEnvelope:
    """Normalized event envelope emitted by `semgrep`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class SemgrepSyncResult:
    """Summary returned after a Semgrep sync operation."""

    bundle: str = "semgrep"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
