"""Payload mapper translating Forgejo events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_forgejo_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound Forgejo event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported forgejo event: {event_type}")
    return {
        "bundle": "forgejo",
        "category": "scm",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
