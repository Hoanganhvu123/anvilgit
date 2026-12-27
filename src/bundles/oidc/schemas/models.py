"""Data models for OIDC Provider bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class OidcEventEnvelope:
    """Normalized event envelope emitted by `oidc`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class OidcSyncResult:
    """Summary returned after a OIDC Provider sync operation."""

    bundle: str = "oidc"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
