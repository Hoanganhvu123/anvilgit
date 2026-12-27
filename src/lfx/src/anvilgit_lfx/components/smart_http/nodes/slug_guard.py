"""AnvilGit component node `smart_http.slug_guard`."""

from __future__ import annotations

from ..base import SmartHttpComponentBase


class SmartHttpSlugGuardNode(SmartHttpComponentBase):
    """Implements the `slug_guard` workflow node in category `smart_http`."""

    node_id: str = "smart_http.slug_guard"
    display_name: str = "SlugGuard"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
