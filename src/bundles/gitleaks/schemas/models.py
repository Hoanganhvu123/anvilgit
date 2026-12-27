"""Data models for Gitleaks bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GitleaksEventEnvelope:
    """Normalized event envelope emitted by `gitleaks`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class GitleaksSyncResult:
    """Summary returned after a Gitleaks sync operation."""

    bundle: str = "gitleaks"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
