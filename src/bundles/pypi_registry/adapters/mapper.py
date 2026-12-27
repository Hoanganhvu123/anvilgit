"""Payload mapper translating PyPI Registry events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_pypi_registry_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound PyPI Registry event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported pypi_registry event: {event_type}")
    return {
        "bundle": "pypi_registry",
        "category": "registry",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
