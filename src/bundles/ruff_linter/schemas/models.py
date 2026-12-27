"""Data models for Ruff Linter bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RuffLinterEventEnvelope:
    """Normalized event envelope emitted by `ruff_linter`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class RuffLinterSyncResult:
    """Summary returned after a Ruff Linter sync operation."""

    bundle: str = "ruff_linter"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
