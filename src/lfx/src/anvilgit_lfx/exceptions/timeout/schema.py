"""`anvilgit_lfx.exceptions.timeout.schema` implementation."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ExceptionsTimeoutSchema:
    """Runtime `schema` unit for `exceptions.timeout`."""

    unit: str = "exceptions.timeout.schema"
    active: bool = True
    params: dict[str, object] = field(default_factory=dict)

    def apply(self, value: dict[str, object] | None = None) -> dict[str, object]:
        merged = dict(self.params)
        if value:
            merged.update(value)
        return {"unit": self.unit, "active": self.active, "keys": sorted(merged.keys())}
