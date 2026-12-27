"""Data models for Cloudflare Tunnel bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CloudflareTunnelEventEnvelope:
    """Normalized event envelope emitted by `cloudflare_tunnel`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class CloudflareTunnelSyncResult:
    """Summary returned after a Cloudflare Tunnel sync operation."""

    bundle: str = "cloudflare_tunnel"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
