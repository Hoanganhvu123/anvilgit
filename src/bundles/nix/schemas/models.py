"""Data models for Nix Flakes bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class NixEventEnvelope:
    """Normalized event envelope emitted by `nix`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class NixSyncResult:
    """Summary returned after a Nix Flakes sync operation."""

    bundle: str = "nix"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
