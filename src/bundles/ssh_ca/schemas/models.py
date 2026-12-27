"""Data models for SSH CA bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SshCaEventEnvelope:
    """Normalized event envelope emitted by `ssh_ca`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class SshCaSyncResult:
    """Summary returned after a SSH CA sync operation."""

    bundle: str = "ssh_ca"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
