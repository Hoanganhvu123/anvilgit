"""Data structures for AnvilGit `branch_protection`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class BranchProtectionContext:
    """Execution context carried through `branch_protection` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class BranchProtectionRecord:
    """Normalized record emitted by `branch_protection`."""

    record_id: str
    domain: str = "branch_protection"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
