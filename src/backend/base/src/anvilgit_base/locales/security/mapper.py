"""`locales.security.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LocalesSecurityMapper:
    """Handles `mapper` responsibilities within `locales.security`."""

    identifier: str = "locales.security.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_locales_security_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `locales.security`."""
    return LocalesSecurityMapper().execute(item or {})
