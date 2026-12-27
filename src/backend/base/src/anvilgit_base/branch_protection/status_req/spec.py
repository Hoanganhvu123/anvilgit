"""`branch_protection.status_req.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BranchProtectionStatusReqSpec:
    """Handles `spec` responsibilities within `branch_protection.status_req`."""

    identifier: str = "branch_protection.status_req.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_branch_protection_status_req_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `branch_protection.status_req`."""
    return BranchProtectionStatusReqSpec().execute(item or {})
