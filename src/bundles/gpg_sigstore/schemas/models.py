"""Data models for GPG Sigstore bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GpgSigstoreEventEnvelope:
    """Normalized event envelope emitted by `gpg_sigstore`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class GpgSigstoreSyncResult:
    """Summary returned after a GPG Sigstore sync operation."""

    bundle: str = "gpg_sigstore"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
