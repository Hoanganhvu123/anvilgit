"""Shared base descriptor for `audit_chain` components."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuditChainComponentBase:
    """Metadata base for AnvilGit `audit_chain` nodes."""

    category: str = "audit_chain"
    display_name: str = "AuditChain"
    icon: str = "git-branch"
    inputs: tuple[str, ...] = ("payload",)
    outputs: tuple[str, ...] = ("result",)
    config: dict[str, object] = field(default_factory=dict)
