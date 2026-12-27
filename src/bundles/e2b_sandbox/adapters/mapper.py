"""Payload mapper translating E2B Sandbox events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_e2b_sandbox_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound E2B Sandbox event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported e2b_sandbox event: {event_type}")
    return {
        "bundle": "e2b_sandbox",
        "category": "sandbox",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
