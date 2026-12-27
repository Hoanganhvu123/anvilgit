"""Workflow trigger node for inbound Kubernetes Runner webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_k8s_runner_event


class K8sRunnerWebhookNode:
    """Validates and normalizes Kubernetes Runner webhook deliveries."""

    node_id = "bundle.k8s_runner.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_k8s_runner_event(event_type, payload)
