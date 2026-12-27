"""`anvilgit_lfx.type_extraction.protocols.validator` implementation."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TypeExtractionProtocolsValidator:
    """Runtime `validator` unit for `type_extraction.protocols`."""

    unit: str = "type_extraction.protocols.validator"
    active: bool = True
    params: dict[str, object] = field(default_factory=dict)

    def apply(self, value: dict[str, object] | None = None) -> dict[str, object]:
        merged = dict(self.params)
        if value:
            merged.update(value)
        return {"unit": self.unit, "active": self.active, "keys": sorted(merged.keys())}
