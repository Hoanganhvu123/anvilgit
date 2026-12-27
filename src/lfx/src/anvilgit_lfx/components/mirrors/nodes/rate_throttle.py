"""AnvilGit component node `mirrors.rate_throttle`."""

from __future__ import annotations

from ..base import MirrorsComponentBase


class MirrorsRateThrottleNode(MirrorsComponentBase):
    """Implements the `rate_throttle` workflow node in category `mirrors`."""

    node_id: str = "mirrors.rate_throttle"
    display_name: str = "RateThrottle"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
