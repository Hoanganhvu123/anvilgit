"""`io.digests.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class IoDigestsValidator:
    """Handles `validator` responsibilities within `io.digests`."""

    identifier: str = "io.digests.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_io_digests_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `io.digests`."""
    return IoDigestsValidator().execute(item or {})
