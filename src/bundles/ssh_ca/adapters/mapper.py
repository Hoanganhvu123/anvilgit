"""Payload mapper translating SSH CA events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_ssh_ca_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound SSH CA event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported ssh_ca event: {event_type}")
    return {
        "bundle": "ssh_ca",
        "category": "security",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
