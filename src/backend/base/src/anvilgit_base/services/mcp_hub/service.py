"""In-process reference implementation for the AnvilGit mcp_hub service."""

from __future__ import annotations

from .base import McpHubBase
from .settings import McpHubSettings
from .types import SERVICE_CAPABILITIES, SERVICE_METRICS, McpHubSnapshot, McpHubState

ALLOWED_STATES: tuple[str, ...] = ("registered", "invoking", "completed", "rejected")


class McpHubService(McpHubBase):
    """Native Model Context Protocol tool registry, invocation ledger, and guardrails."""

    def __init__(self, settings: McpHubSettings | None = None) -> None:
        self.settings = settings or McpHubSettings()
        self._state = McpHubState.REGISTERED
        self._counters: dict[str, int] = {metric: 0 for metric in SERVICE_METRICS}
        self._items: dict[str, dict[str, object]] = {}

    def current_state(self) -> McpHubState:
        return self._state

    def transition(self, target: McpHubState) -> McpHubState:
        if target.value not in ALLOWED_STATES:
            raise ValueError(f"Unsupported mcp_hub state: {target.value}")
        self._state = target
        return self._state

    def register_item(self, item_id: str, payload: dict[str, object]) -> dict[str, object]:
        key = item_id.strip()
        if not key:
            raise ValueError("mcp_hub item_id must be non-empty")
        stored = {"id": key, "service": "mcp_hub", "layer": "agent", **payload}
        self._items[key] = stored
        self.record_metric(SERVICE_METRICS[0], 1)
        return dict(stored)

    def get_item(self, item_id: str) -> dict[str, object] | None:
        row = self._items.get(item_id.strip())
        return dict(row) if row is not None else None

    def capabilities(self) -> tuple[str, ...]:
        return SERVICE_CAPABILITIES

    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        next_val = self._counters.get(metric_name, 0) + int(delta)
        self._counters[metric_name] = max(0, next_val)
        return self._counters[metric_name]

    def snapshot(self) -> McpHubSnapshot:
        return McpHubSnapshot(
            service=self.name,
            layer=self.layer,
            state=self._state,
            active_items=len(self._items),
            counters=dict(self._counters),
        )
