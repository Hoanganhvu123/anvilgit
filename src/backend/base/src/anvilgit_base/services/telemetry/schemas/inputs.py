"""telemetry.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TelemetrySchemasInputs:
    """Structured inputs record for the telemetry schemas subsystem."""

    key: str = "telemetry.schemas.inputs"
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


def build_telemetry_schemas_inputs(**overrides: object) -> TelemetrySchemasInputs:
    """Build a TelemetrySchemasInputs instance with optional metadata overrides."""
    return TelemetrySchemasInputs(metadata=dict(overrides))
