"""`anvilgit_lfx.upgrade.versions.adapter` implementation."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class UpgradeVersionsAdapter:
    """Runtime `adapter` unit for `upgrade.versions`."""

    unit: str = "upgrade.versions.adapter"
    active: bool = True
    params: dict[str, object] = field(default_factory=dict)

    def apply(self, value: dict[str, object] | None = None) -> dict[str, object]:
        merged = dict(self.params)
        if value:
            merged.update(value)
        return {"unit": self.unit, "active": self.active, "keys": sorted(merged.keys())}
