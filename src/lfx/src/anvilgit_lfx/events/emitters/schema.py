"""`anvilgit_lfx.events.emitters.schema` implementation."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsEmittersSchema:
    """Runtime `schema` unit for `events.emitters`."""

    unit: str = "events.emitters.schema"
    active: bool = True
    params: dict[str, object] = field(default_factory=dict)

    def apply(self, value: dict[str, object] | None = None) -> dict[str, object]:
        merged = dict(self.params)
        if value:
            merged.update(value)
        return {"unit": self.unit, "active": self.active, "keys": sorted(merged.keys())}
