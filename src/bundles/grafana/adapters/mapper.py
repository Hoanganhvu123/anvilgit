"""Payload mapper translating Grafana events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_grafana_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound Grafana event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported grafana event: {event_type}")
    return {
        "bundle": "grafana",
        "category": "obs",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
