"""`anvilgit_lfx.utils.time_utc.core` implementation."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class UtilsTimeUtcCore:
    """Runtime `core` unit for `utils.time_utc`."""

    unit: str = "utils.time_utc.core"
    active: bool = True
    params: dict[str, object] = field(default_factory=dict)

    def apply(self, value: dict[str, object] | None = None) -> dict[str, object]:
        merged = dict(self.params)
        if value:
            merged.update(value)
        return {"unit": self.unit, "active": self.active, "keys": sorted(merged.keys())}
