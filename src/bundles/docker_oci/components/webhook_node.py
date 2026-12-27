"""Workflow trigger node for inbound Docker OCI webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_docker_oci_event


class DockerOciWebhookNode:
    """Validates and normalizes Docker OCI webhook deliveries."""

    node_id = "bundle.docker_oci.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_docker_oci_event(event_type, payload)
