"""Payload mapper translating PagerDuty events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_pagerduty_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound PagerDuty event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported pagerduty event: {event_type}")
    return {
        "bundle": "pagerduty",
        "category": "notify",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
