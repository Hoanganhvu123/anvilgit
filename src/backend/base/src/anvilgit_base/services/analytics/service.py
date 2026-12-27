"""In-process reference implementation for the AnvilGit analytics service."""

from __future__ import annotations

from .base import AnalyticsBase
from .settings import AnalyticsSettings
from .types import SERVICE_CAPABILITIES, SERVICE_METRICS, AnalyticsSnapshot, AnalyticsState

ALLOWED_STATES: tuple[str, ...] = ("raw", "aggregating", "materialized")


class AnalyticsService(AnalyticsBase):
    """Slop trend cohorts, bisect MTTR, assertion tamper rates, and runner utilization."""

    def __init__(self, settings: AnalyticsSettings | None = None) -> None:
        self.settings = settings or AnalyticsSettings()
        self._state = AnalyticsState.RAW
        self._counters: dict[str, int] = {metric: 0 for metric in SERVICE_METRICS}
        self._items: dict[str, dict[str, object]] = {}

    def current_state(self) -> AnalyticsState:
        return self._state

    def transition(self, target: AnalyticsState) -> AnalyticsState:
        if target.value not in ALLOWED_STATES:
            raise ValueError(f"Unsupported analytics state: {target.value}")
        self._state = target
        return self._state

    def register_item(self, item_id: str, payload: dict[str, object]) -> dict[str, object]:
        key = item_id.strip()
        if not key:
            raise ValueError("analytics item_id must be non-empty")
        stored = {"id": key, "service": "analytics", "layer": "review", **payload}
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

    def snapshot(self) -> AnalyticsSnapshot:
        return AnalyticsSnapshot(
            service=self.name,
            layer=self.layer,
            state=self._state,
            active_items=len(self._items),
            counters=dict(self._counters),
        )
