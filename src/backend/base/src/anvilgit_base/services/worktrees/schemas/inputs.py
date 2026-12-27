"""worktrees.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class WorktreesSchemasInputs:
    """Structured inputs record for the worktrees schemas subsystem."""

    key: str = "worktrees.schemas.inputs"
    layer: str = "vcs"
    active: bool = True
    tags: tuple[str, ...] = ("agent_lease", "conflict_probe", "auto_prune")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_worktrees_schemas_inputs(**overrides: object) -> WorktreesSchemasInputs:
    """Build a WorktreesSchemasInputs instance with optional metadata overrides."""
    return WorktreesSchemasInputs(metadata=dict(overrides))
