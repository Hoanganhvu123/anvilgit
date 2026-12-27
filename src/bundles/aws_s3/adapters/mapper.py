"""Payload mapper translating AWS S3 events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_aws_s3_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound AWS S3 event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported aws_s3 event: {event_type}")
    return {
        "bundle": "aws_s3",
        "category": "storage",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
