"""telemetry.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TelemetrySchemasModels:
    """Structured models record for the telemetry schemas subsystem."""

    key: str = "telemetry.schemas.models"
    layer: str = "obs"
    active: bool = True
    tags: tuple[str, ...] = ("counter_vec", "histogram", "label_guard")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_telemetry_schemas_models(**overrides: object) -> TelemetrySchemasModels:
    """Build a TelemetrySchemasModels instance with optional metadata overrides."""
    return TelemetrySchemasModels(metadata=dict(overrides))
