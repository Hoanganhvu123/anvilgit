"""Data structures for AnvilGit `inputs`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class InputsContext:
    """Execution context carried through `inputs` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class InputsRecord:
    """Normalized record emitted by `inputs`."""

    record_id: str
    domain: str = "inputs"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
