"""Data models for HashiCorp Vault bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class VaultEventEnvelope:
    """Normalized event envelope emitted by `vault`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class VaultSyncResult:
    """Summary returned after a HashiCorp Vault sync operation."""

    bundle: str = "vault"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
