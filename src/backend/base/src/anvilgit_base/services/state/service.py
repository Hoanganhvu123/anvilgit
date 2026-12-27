"""In-process reference implementation for the AnvilGit state service."""

from __future__ import annotations

from .base import StateBase
from .settings import StateSettings
from .types import SERVICE_CAPABILITIES, SERVICE_METRICS, StateSnapshot, StateState

ALLOWED_STATES: tuple[str, ...] = ("free", "held", "expiring", "released")


class StateService(StateBase):
    """Ephemeral coordination state for leader leases, bisect midpoints, and locks."""

    def __init__(self, settings: StateSettings | None = None) -> None:
        self.settings = settings or StateSettings()
        self._state = StateState.FREE
        self._counters: dict[str, int] = {metric: 0 for metric in SERVICE_METRICS}
        self._items: dict[str, dict[str, object]] = {}

    def current_state(self) -> StateState:
        return self._state

    def transition(self, target: StateState) -> StateState:
        if target.value not in ALLOWED_STATES:
            raise ValueError(f"Unsupported state state: {target.value}")
        self._state = target
        return self._state

    def register_item(self, item_id: str, payload: dict[str, object]) -> dict[str, object]:
        key = item_id.strip()
        if not key:
            raise ValueError("state item_id must be non-empty")
        stored = {"id": key, "service": "state", "layer": "infra", **payload}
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

    def snapshot(self) -> StateSnapshot:
        return StateSnapshot(
            service=self.name,
            layer=self.layer,
            state=self._state,
            active_items=len(self._items),
            counters=dict(self._counters),
        )
