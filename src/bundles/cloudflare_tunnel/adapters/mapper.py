"""Payload mapper translating Cloudflare Tunnel events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_cloudflare_tunnel_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound Cloudflare Tunnel event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported cloudflare_tunnel event: {event_type}")
    return {
        "bundle": "cloudflare_tunnel",
        "category": "network",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
