"""`inputs.refs.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class InputsRefsRunner:
    """Handles `runner` responsibilities within `inputs.refs`."""

    identifier: str = "inputs.refs.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_inputs_refs_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `inputs.refs`."""
    return InputsRefsRunner().execute(item or {})
