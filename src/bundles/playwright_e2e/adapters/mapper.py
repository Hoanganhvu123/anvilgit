"""Payload mapper translating Playwright E2E events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_playwright_e2e_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound Playwright E2E event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported playwright_e2e event: {event_type}")
    return {
        "bundle": "playwright_e2e",
        "category": "test",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
