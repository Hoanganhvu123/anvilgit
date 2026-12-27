"""`interface.vcs.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class InterfaceVcsValidator:
    """Handles `validator` responsibilities within `interface.vcs`."""

    identifier: str = "interface.vcs.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_interface_vcs_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `interface.vcs`."""
    return InterfaceVcsValidator().execute(item or {})
