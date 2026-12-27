"""Typed dataclass models matching AnvilGit core domain payloads."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _str(data: dict[str, Any], key: str, default: str = "") -> str:
    val = data.get(key, default)
    return "" if val is None else str(val)


@dataclass(slots=True)
class RepositoryModel:
    id: str
    org_slug: str = "anvil-labs"
    slug: str = ""
    default_branch: str = "main"
    visibility: str = "private"
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RepositoryModel:
        return cls(
            id=_str(data, "id"),
            org_slug=_str(data, "org_slug", "anvil-labs"),
            slug=_str(data, "slug"),
            default_branch=_str(data, "default_branch", "main"),
            visibility=_str(data, "visibility", "private"),
            raw=dict(data),
        )


@dataclass(slots=True)
class AgentTrailModel:
    id: str
    title: str = ""
    status: str = "draft"
    rubric_score: float = 0.0
    tamper_count: int = 0
    edit_radius_tier: str = "low"
    change_id: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AgentTrailModel:
        return cls(
            id=_str(data, "id"),
            title=_str(data, "title"),
            status=_str(data, "status", "draft"),
            rubric_score=float(data.get("rubric_score") or 0.0),
            tamper_count=int(data.get("tamper_count") or 0),
            edit_radius_tier=_str(data, "edit_radius_tier", "low"),
            change_id=_str(data, "change_id"),
            raw=dict(data),
        )


@dataclass(slots=True)
class DiffStackModel:
    id: str
    name: str = ""
    depth: int = 0
    max_depth: int = 5
    status: str = "active"
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DiffStackModel:
        return cls(
            id=_str(data, "id"),
            name=_str(data, "name"),
            depth=int(data.get("depth") or 0),
            max_depth=int(data.get("max_depth") or 5),
            status=_str(data, "status", "active"),
            raw=dict(data),
        )


@dataclass(slots=True)
class MergeBatchModel:
    id: str
    status: str = "waiting"
    lane: str = "default"
    item_count: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MergeBatchModel:
        return cls(
            id=_str(data, "id"),
            status=_str(data, "status", "waiting"),
            lane=_str(data, "lane", "default"),
            item_count=int(data.get("item_count") or 0),
            raw=dict(data),
        )


@dataclass(slots=True)
class BisectRunModel:
    id: str
    batch_id: str = ""
    status: str = "queued"
    culprit_trail_id: str | None = None
    steps_taken: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BisectRunModel:
        culprit = data.get("culprit_trail_id")
        return cls(
            id=_str(data, "id"),
            batch_id=_str(data, "batch_id"),
            status=_str(data, "status", "queued"),
            culprit_trail_id=str(culprit) if culprit is not None else None,
            steps_taken=int(data.get("steps_taken") or 0),
            raw=dict(data),
        )


@dataclass(slots=True)
class PipelineRunModel:
    id: str
    tier: str = "stack-fast"
    status: str = "queued"
    commit_sha: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PipelineRunModel:
        return cls(
            id=_str(data, "id"),
            tier=_str(data, "tier", "stack-fast"),
            status=_str(data, "status", "queued"),
            commit_sha=_str(data, "commit_sha"),
            raw=dict(data),
        )


@dataclass(slots=True)
class AuditChainStatus:
    valid: bool
    checked_count: int = 0
    head_hash: str = ""
    broken_at_id: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AuditChainStatus:
        broken = data.get("broken_at_id")
        return cls(
            valid=bool(data.get("valid", False)),
            checked_count=int(data.get("checked_count") or 0),
            head_hash=_str(data, "head_hash"),
            broken_at_id=str(broken) if broken is not None else None,
        )
