"""`anvilgit_lfx.templates.pkg_publish.schema` implementation."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TemplatesPkgPublishSchema:
    """Runtime `schema` unit for `templates.pkg_publish`."""

    unit: str = "templates.pkg_publish.schema"
    active: bool = True
    params: dict[str, object] = field(default_factory=dict)

    def apply(self, value: dict[str, object] | None = None) -> dict[str, object]:
        merged = dict(self.params)
        if value:
            merged.update(value)
        return {"unit": self.unit, "active": self.active, "keys": sorted(merged.keys())}
