"""Data models for SAML 2.0 bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SamlEventEnvelope:
    """Normalized event envelope emitted by `saml`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class SamlSyncResult:
    """Summary returned after a SAML 2.0 sync operation."""

    bundle: str = "saml"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
