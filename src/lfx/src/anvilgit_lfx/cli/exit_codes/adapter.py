"""`anvilgit_lfx.cli.exit_codes.adapter` implementation."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CliExitCodesAdapter:
    """Runtime `adapter` unit for `cli.exit_codes`."""

    unit: str = "cli.exit_codes.adapter"
    active: bool = True
    params: dict[str, object] = field(default_factory=dict)

    def apply(self, value: dict[str, object] | None = None) -> dict[str, object]:
        merged = dict(self.params)
        if value:
            merged.update(value)
        return {"unit": self.unit, "active": self.active, "keys": sorted(merged.keys())}
