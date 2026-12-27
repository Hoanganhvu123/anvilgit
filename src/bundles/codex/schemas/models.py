"""Data models for Codex CLI bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CodexEventEnvelope:
    """Normalized event envelope emitted by `codex`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class CodexSyncResult:
    """Summary returned after a Codex CLI sync operation."""

    bundle: str = "codex"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
