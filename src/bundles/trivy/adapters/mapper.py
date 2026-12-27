"""Payload mapper translating Trivy events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_trivy_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound Trivy event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported trivy event: {event_type}")
    return {
        "bundle": "trivy",
        "category": "security",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
