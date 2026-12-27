"""Payload mapper translating Kubernetes Runner events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_k8s_runner_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound Kubernetes Runner event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported k8s_runner event: {event_type}")
    return {
        "bundle": "k8s_runner",
        "category": "sandbox",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
