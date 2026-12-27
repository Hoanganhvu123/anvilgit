"""`locales.en_core.audit_meta` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LocalesEnCoreAuditMeta:
    """Handles `audit_meta` responsibilities within `locales.en_core`."""

    identifier: str = "locales.en_core.audit_meta"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_locales_en_core_audit_meta(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `audit_meta` logic for `locales.en_core`."""
    return LocalesEnCoreAuditMeta().execute(item or {})
