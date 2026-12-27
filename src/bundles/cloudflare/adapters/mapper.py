"""Payload mapper translating Cloudflare events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_cloudflare_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound Cloudflare event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported cloudflare event: {event_type}")
    return {
        "bundle": "cloudflare",
        "category": "cloud",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
