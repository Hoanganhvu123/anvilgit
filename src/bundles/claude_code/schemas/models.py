"""Data models for Claude Code bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ClaudeCodeEventEnvelope:
    """Normalized event envelope emitted by `claude_code`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class ClaudeCodeSyncResult:
    """Summary returned after a Claude Code sync operation."""

    bundle: str = "claude_code"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
