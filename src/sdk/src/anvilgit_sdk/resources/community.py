"""Typed synchronous SDK resource for repository Stars, Forks, Releases, and Discussions."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ..pagination import Page
from .base import (
    BaseSyncResource,
    coerce_bool,
    coerce_int,
    coerce_str_list,
    compact_dict,
    encode_path_segment,
)

_FORKS_PREFIX = "/api/v1/repo-forks"
_RELEASES_PREFIX = "/api/v1/releases"
_DISCUSSIONS_PREFIX = "/api/v1/discussions"
_SEMVER_RE = re.compile(r"^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?$")


@dataclass(slots=True)
class RepoStarModel:
    """Typed star event returned by /api/v1/repo-stars."""

    id: str
    repo_id: str = ""
    actor_login: str = ""
    source_surface: str = "repo_header"
    list_bucket: str = ""
    is_active: bool = True
    starred_at: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> RepoStarModel:
        return cls(
            id=str(data.get("id", "")),
            repo_id=str(data.get("repo_id", "")),
            actor_login=str(data.get("actor_login", "")),
            source_surface=str(data.get("source_surface", "repo_header")),
            list_bucket=str(data.get("list_bucket", "")),
            is_active=coerce_bool(data.get("is_active"), True),
            starred_at=str(data.get("starred_at") or ""),
            raw=dict(data),
        )


@dataclass(slots=True)
class RepoForkModel:
    """Typed fork relationship returned by /api/v1/repo-forks."""

    id: str
    source_repo_id: str = ""
    fork_repo_id: str = ""
    fork_code: str = ""
    default_branch: str = "main"
    sync_status: str = "in_sync"
    ahead_by: int = 0
    behind_by: int = 0
    auto_sync_enabled: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_diverged(self) -> bool:
        return self.sync_status in {"behind", "ahead", "diverged", "conflict"}

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> RepoForkModel:
        return cls(
            id=str(data.get("id", "")),
            source_repo_id=str(data.get("source_repo_id", "")),
            fork_repo_id=str(data.get("fork_repo_id", "")),
            fork_code=str(data.get("fork_code", "")),
            default_branch=str(data.get("default_branch", "main")),
            sync_status=str(data.get("sync_status", "in_sync")),
            ahead_by=coerce_int(data.get("ahead_by"), 0),
            behind_by=coerce_int(data.get("behind_by"), 0),
            auto_sync_enabled=coerce_bool(data.get("auto_sync_enabled"), False),
            raw=dict(data),
        )


@dataclass(slots=True)
class ReleaseModel:
    """Typed SemVer release returned by /api/v1/releases."""

    id: str
    repo_id: str = ""
    release_code: str = ""
    tag_name: str = ""
    semver: str = ""
    name: str = ""
    status: str = "draft"
    is_draft: bool = True
    is_prerelease: bool = False
    is_latest: bool = False
    asset_count: int = 0
    download_count: int = 0
    sbom_uri: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> ReleaseModel:
        return cls(
            id=str(data.get("id", "")),
            repo_id=str(data.get("repo_id", "")),
            release_code=str(data.get("release_code", "")),
            tag_name=str(data.get("tag_name", "")),
            semver=str(data.get("semver", "")),
            name=str(data.get("name", "")),
            status=str(data.get("status", "draft")),
            is_draft=coerce_bool(data.get("is_draft"), True),
            is_prerelease=coerce_bool(data.get("is_prerelease"), False),
            is_latest=coerce_bool(data.get("is_latest"), False),
            asset_count=coerce_int(data.get("asset_count"), 0),
            download_count=coerce_int(data.get("download_count"), 0),
            sbom_uri=str(data.get("sbom_uri", "")),
            raw=dict(data),
        )


@dataclass(slots=True)
class DiscussionModel:
    """Typed community discussion returned by /api/v1/discussions."""

    id: str
    repo_id: str = ""
    discussion_number: int = 0
    discussion_code: str = ""
    category: str = "q_and_a"
    title: str = ""
    state: str = "open"
    is_pinned: bool = False
    is_locked: bool = False
    is_answered: bool = False
    upvote_count: int = 0
    comment_count: int = 0
    hotness_score: float = 0.0
    labels: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> DiscussionModel:
        return cls(
            id=str(data.get("id", "")),
            repo_id=str(data.get("repo_id", "")),
            discussion_number=coerce_int(data.get("discussion_number"), 0),
            discussion_code=str(data.get("discussion_code", "")),
            category=str(data.get("category", "q_and_a")),
            title=str(data.get("title", "")),
            state=str(data.get("state", "open")),
            is_pinned=coerce_bool(data.get("is_pinned"), False),
            is_locked=coerce_bool(data.get("is_locked"), False),
            is_answered=coerce_bool(data.get("is_answered"), False),
            upvote_count=coerce_int(data.get("upvote_count"), 0),
            comment_count=coerce_int(data.get("comment_count"), 0),
            hotness_score=float(data.get("hotness_score") or 0.0),
            labels=coerce_str_list(data.get("labels_json")),
            raw=dict(data),
        )


def compute_local_trending_boost(stars_7d: int, forks: int, readiness_score: float) -> float:
    """Estimate Explore trending momentum from stars, forks, and AI-readiness."""
    star_term = max(0, stars_7d) * 1.8
    fork_term = math.log1p(max(0, forks)) * 2.1
    card_term = (max(0.0, min(100.0, readiness_score)) / 100.0) * 3.5
    return round(star_term + fork_term + card_term, 2)


def recommend_next_semver_tag(current_tag: str, commit_subjects: Sequence[str]) -> str:
    """Suggest the next SemVer tag from Conventional Commit subjects."""
    match = _SEMVER_RE.fullmatch((current_tag or "v1.0.0").strip())
    if not match:
        raise ValueError(f"Invalid SemVer tag: {current_tag!r}")
    major, minor, patch = int(match.group(1)), int(match.group(2)), int(match.group(3))
    breaking = any("BREAKING CHANGE" in s.upper() or "!:" in s for s in commit_subjects)
    feat = any(s.strip().startswith("feat") for s in commit_subjects)
    if breaking:
        return f"v{major + 1}.0.0"
    if feat:
        return f"v{major}.{minor + 1}.0"
    return f"v{major}.{minor}.{patch + 1}"


def summarize_community_pulse(
    forks: Sequence[RepoForkModel],
    releases: Sequence[ReleaseModel],
    discussions: Sequence[DiscussionModel],
) -> dict[str, Any]:
    """Summarize community adoption, Q&A answer rate, and fork drift client-side."""
    qa = [d for d in discussions if d.category in {"q_and_a", "agent_evals"}]
    answered = sum(1 for d in qa if d.is_answered)
    fork_states = Counter(f.sync_status for f in forks)
    return {
        "forks_total": len(forks),
        "forks_diverged": sum(1 for f in forks if f.is_diverged),
        "fork_states": dict(fork_states),
        "releases_published": sum(1 for r in releases if r.status == "published"),
        "releases_downloads": sum(r.download_count for r in releases),
        "discussions_total": len(discussions),
        "qa_answer_rate_pct": round((answered / len(qa)) * 100.0, 2) if qa else 0.0,
    }


def classify_fork_health(fork: RepoForkModel) -> str:
    """Return human-readable health tier for a fork's divergence posture."""
    if fork.sync_status == "conflict":
        return "critical_conflict"
    if fork.behind_by > 20 or fork.ahead_by > 40:
        return "high_drift"
    if fork.behind_by > 0 or fork.ahead_by > 0:
        return "mild_drift"
    return "clean"


class CommunityResource(BaseSyncResource[RepoStarModel]):
    """Synchronous client covering Stars, Forks, Releases, Discussions, and Explore Trending."""

    resource_path = "/api/v1/repo-stars"
    resource_name = "repo_star"

    def parse_item(self, payload: Mapping[str, Any]) -> RepoStarModel:
        return RepoStarModel.from_payload(payload)

    def list_stars(self, *, repo_id: str | None = None, limit: int = 50, offset: int = 0) -> Page[RepoStarModel]:
        return self.list_page(params=compact_dict({"repo_id": repo_id, "limit": limit, "offset": offset}))

    def toggle_star(
        self,
        *,
        repo_id: str | None = None,
        actor_login: str = "sdk-user",
        source_surface: str = "sdk",
        list_bucket: str = "",
    ) -> dict[str, Any]:
        body = compact_dict(
            {
                "repo_id": repo_id,
                "actor_login": actor_login,
                "source_surface": source_surface,
                "list_bucket": list_bucket,
            }
        )
        return dict(self._request("POST", "toggle", json_body=body))

    def trending_stars(self, *, language: str | None = None, limit: int = 15) -> dict[str, Any]:
        return dict(self._request("GET", "trending", params=compact_dict({"language": language, "limit": limit})))

    def star_velocity(self, repo_id: str, *, days: int = 14) -> dict[str, Any]:
        seg = encode_path_segment(repo_id, label="repo_id")
        return dict(self._request("GET", f"repo/{seg}/velocity", params={"days": days}))

    def star_stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._request("GET", "stats", params=compact_dict({"repo_id": repo_id})))

    def list_forks(self, *, source_repo_id: str | None = None, sync_status: str | None = None, limit: int = 50) -> list[RepoForkModel]:
        data = self._transport.request("GET", _FORKS_PREFIX, params=compact_dict({"source_repo_id": source_repo_id, "sync_status": sync_status, "limit": limit}))
        return [RepoForkModel.from_payload(item) for item in (data.get("items") or [])]

    def create_fork(self, *, source_repo_id: str | None = None, auto_sync_enabled: bool = False) -> RepoForkModel:
        data = self._transport.request("POST", _FORKS_PREFIX, json_body=compact_dict({"source_repo_id": source_repo_id, "auto_sync_enabled": auto_sync_enabled}))
        return RepoForkModel.from_payload(data)

    def plan_fork_sync(self, fork_id: str, *, upstream_commits: Sequence[str] = (), fork_commits: Sequence[str] = ()) -> dict[str, Any]:
        seg = encode_path_segment(fork_id, label="fork_id")
        return dict(
            self._transport.request(
                "POST",
                f"{_FORKS_PREFIX}/{seg}/plan-sync",
                json_body={"upstream_commits": list(upstream_commits), "fork_commits": list(fork_commits)},
            )
        )

    def mark_fork_synced(self, fork_id: str, *, head_sha: str = "") -> dict[str, Any]:
        seg = encode_path_segment(fork_id, label="fork_id")
        return dict(self._transport.request("POST", f"{_FORKS_PREFIX}/{seg}/mark-synced", json_body=compact_dict({"head_sha": head_sha or None})))

    def fork_network(self, repo_id: str) -> dict[str, Any]:
        seg = encode_path_segment(repo_id, label="repo_id")
        return dict(self._transport.request("GET", f"{_FORKS_PREFIX}/network/{seg}"))

    def fork_stats(self, *, source_repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_FORKS_PREFIX}/stats", params=compact_dict({"source_repo_id": source_repo_id})))

    def list_releases(self, *, repo_id: str | None = None, status: str | None = None, limit: int = 50) -> list[ReleaseModel]:
        data = self._transport.request("GET", _RELEASES_PREFIX, params=compact_dict({"repo_id": repo_id, "status": status, "limit": limit}))
        return [ReleaseModel.from_payload(item) for item in (data.get("items") or [])]

    def create_release(self, *, repo_id: str | None = None, tag_name: str | None = None, name: str | None = None, body_markdown: str = "", is_draft: bool = True) -> ReleaseModel:
        body = compact_dict({"repo_id": repo_id, "tag_name": tag_name, "name": name, "body_markdown": body_markdown, "is_draft": is_draft})
        return ReleaseModel.from_payload(self._transport.request("POST", _RELEASES_PREFIX, json_body=body))

    def publish_release(self, release_id: str, *, is_prerelease: bool = False) -> dict[str, Any]:
        seg = encode_path_segment(release_id, label="release_id")
        return dict(self._transport.request("POST", f"{_RELEASES_PREFIX}/{seg}/publish", json_body={"is_prerelease": is_prerelease}))

    def generate_release_notes(self, tag_name: str, commit_subjects: Sequence[str], *, sbom_uri: str = "") -> dict[str, Any]:
        return dict(
            self._transport.request(
                "POST",
                f"{_RELEASES_PREFIX}/generate-notes",
                json_body={"tag_name": tag_name, "commit_subjects": list(commit_subjects), "sbom_uri": sbom_uri},
            )
        )

    def latest_release(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_RELEASES_PREFIX}/latest", params=compact_dict({"repo_id": repo_id})))

    def list_discussions(self, *, repo_id: str | None = None, category: str | None = None, limit: int = 50) -> list[DiscussionModel]:
        data = self._transport.request("GET", _DISCUSSIONS_PREFIX, params=compact_dict({"repo_id": repo_id, "category": category, "limit": limit}))
        return [DiscussionModel.from_payload(item) for item in (data.get("items") or [])]

    def create_discussion(self, *, repo_id: str | None = None, category: str = "q_and_a", title: str = "New Discussion", body_markdown: str = "") -> DiscussionModel:
        body = compact_dict({"repo_id": repo_id, "category": category, "title": title, "body_markdown": body_markdown})
        return DiscussionModel.from_payload(self._transport.request("POST", _DISCUSSIONS_PREFIX, json_body=body))

    def reply_discussion(self, discussion_id: str, *, author_label: str, body: str, mark_as_answer: bool = False) -> dict[str, Any]:
        seg = encode_path_segment(discussion_id, label="discussion_id")
        return dict(
            self._transport.request(
                "POST",
                f"{_DISCUSSIONS_PREFIX}/{seg}/replies",
                json_body={"author_label": author_label, "body": body, "mark_as_answer": mark_as_answer},
            )
        )

    def upvote_discussion(self, discussion_id: str, *, delta: int = 1) -> dict[str, Any]:
        seg = encode_path_segment(discussion_id, label="discussion_id")
        return dict(self._transport.request("POST", f"{_DISCUSSIONS_PREFIX}/{seg}/upvote", json_body={"delta": delta}))

    def hot_discussions(self, *, repo_id: str | None = None, limit: int = 15) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_DISCUSSIONS_PREFIX}/hot", params=compact_dict({"repo_id": repo_id, "limit": limit})))

    def v2_explore_trending(self, *, language: str | None = None, min_grade: str | None = None, limit: int = 20) -> dict[str, Any]:
        return dict(self._transport.request("GET", "/api/v2/github-ai/explore/trending", params=compact_dict({"language": language, "min_grade": min_grade, "limit": limit})))

    def v2_community_pulse(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", "/api/v2/github-ai/community/pulse", params=compact_dict({"repo_id": repo_id})))

    def v2_explore_repo(self, repo_id: str) -> dict[str, Any]:
        seg = encode_path_segment(repo_id, label="repo_id")
        return dict(self._transport.request("GET", f"/api/v2/github-ai/explore/repo/{seg}"))

    def release_stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_RELEASES_PREFIX}/stats", params=compact_dict({"repo_id": repo_id})))

    def discussion_stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_DISCUSSIONS_PREFIX}/stats", params=compact_dict({"repo_id": repo_id})))

    def star_buckets(self, *, actor_login: str | None = None) -> dict[str, Any]:
        return dict(self._request("GET", "buckets", params=compact_dict({"actor_login": actor_login})))

    def top_starred_repos(self, *, limit: int = 10) -> dict[str, Any]:
        return dict(self._request("GET", "top-repos/summary", params={"limit": limit}))

    def star_anti_gaming(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._request("GET", "health/anti-gaming", params=compact_dict({"repo_id": repo_id})))

    def actor_starred_repos(self, actor_login: str) -> dict[str, Any]:
        seg = encode_path_segment(actor_login, label="actor_login")
        return dict(self._request("GET", f"actor/{seg}/repos"))

    def weekly_star_growth(self, *, weeks: int = 8, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._request("GET", "growth/weekly", params=compact_dict({"weeks": weeks, "repo_id": repo_id})))

    def diverged_forks(self, *, source_repo_id: str | None = None) -> list[RepoForkModel]:
        resp = self._transport.request("GET", f"{_FORKS_PREFIX}/diverged", params=compact_dict({"source_repo_id": source_repo_id}))
        return [RepoForkModel.from_payload(x) for x in (resp.get("items") or [])]

    def batch_plan_fork_sync(self, *, source_repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("POST", f"{_FORKS_PREFIX}/batch-plan-sync", json_body=compact_dict({"source_repo_id": source_repo_id})))

    def fork_pr_draft(self, fork_id: str) -> dict[str, Any]:
        seg = encode_path_segment(fork_id, label="fork_id")
        return dict(self._transport.request("GET", f"{_FORKS_PREFIX}/{seg}/pr-draft"))

    def fork_cli_commands(self, fork_id: str) -> dict[str, Any]:
        seg = encode_path_segment(fork_id, label="fork_id")
        return dict(self._transport.request("GET", f"{_FORKS_PREFIX}/compare/{seg}/commands"))

    def fork_divergence_budget(self, *, max_behind: int = 10, max_ahead: int = 25) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_FORKS_PREFIX}/policy/divergence-budget", params={"max_behind": max_behind, "max_ahead": max_ahead}))

    def toggle_fork_auto_sync(self, fork_id: str) -> dict[str, Any]:
        seg = encode_path_segment(fork_id, label="fork_id")
        return dict(self._transport.request("POST", f"{_FORKS_PREFIX}/{seg}/toggle-auto-sync"))

    def compare_tags(self, left: str, right: str) -> dict[str, Any]:
        return dict(self._transport.request("POST", f"{_RELEASES_PREFIX}/compare-tags", json_body={"left": left, "right": right}))

    def yank_release(self, release_id: str, *, reason: str = "Advisory") -> dict[str, Any]:
        seg = encode_path_segment(release_id, label="release_id")
        return dict(self._transport.request("POST", f"{_RELEASES_PREFIX}/{seg}/yank", json_body={"reason": reason}))

    def promote_release(self, release_id: str) -> dict[str, Any]:
        seg = encode_path_segment(release_id, label="release_id")
        return dict(self._transport.request("POST", f"{_RELEASES_PREFIX}/{seg}/promote"))

    def attach_release_asset(self, release_id: str, *, name: str, size_bytes: int = 1024, sha256: str | None = None) -> dict[str, Any]:
        seg = encode_path_segment(release_id, label="release_id")
        return dict(self._transport.request("POST", f"{_RELEASES_PREFIX}/{seg}/assets", json_body=compact_dict({"name": name, "size_bytes": size_bytes, "sha256": sha256})))

    def release_checksums(self, release_id: str) -> dict[str, Any]:
        seg = encode_path_segment(release_id, label="release_id")
        return dict(self._transport.request("GET", f"{_RELEASES_PREFIX}/{seg}/checksums"))

    def verify_release_manifest(self, release_id: str, *, expected_sha256: str | None = None) -> dict[str, Any]:
        seg = encode_path_segment(release_id, label="release_id")
        return dict(self._transport.request("POST", f"{_RELEASES_PREFIX}/{seg}/verify-manifest", json_body=compact_dict({"expected_sha256": expected_sha256})))

    def record_release_download(self, release_id: str) -> dict[str, Any]:
        seg = encode_path_segment(release_id, label="release_id")
        return dict(self._transport.request("POST", f"{_RELEASES_PREFIX}/{seg}/record-download"))

    def release_timeline(self, *, repo_id: str | None = None, limit: int = 20) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_RELEASES_PREFIX}/feed/timeline", params=compact_dict({"repo_id": repo_id, "limit": limit})))

    def releases_missing_sbom(self) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_RELEASES_PREFIX}/audit/missing-sbom"))

    def unanswered_discussions(self, *, repo_id: str | None = None) -> list[DiscussionModel]:
        resp = self._transport.request("GET", f"{_DISCUSSIONS_PREFIX}/unanswered", params=compact_dict({"repo_id": repo_id}))
        return [DiscussionModel.from_payload(x) for x in (resp.get("items") or [])]

    def discussion_categories(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_DISCUSSIONS_PREFIX}/categories", params=compact_dict({"repo_id": repo_id})))

    def discussion_contributors(self, *, repo_id: str | None = None, limit: int = 10) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_DISCUSSIONS_PREFIX}/activity/contributors", params=compact_dict({"repo_id": repo_id, "limit": limit})))

    def lock_discussion(self, discussion_id: str, *, locked: bool = True) -> dict[str, Any]:
        seg = encode_path_segment(discussion_id, label="discussion_id")
        return dict(self._transport.request("POST", f"{_DISCUSSIONS_PREFIX}/{seg}/lock", json_body={"locked": locked}))

    def pin_discussion(self, discussion_id: str, *, pinned: bool = True) -> dict[str, Any]:
        seg = encode_path_segment(discussion_id, label="discussion_id")
        return dict(self._transport.request("POST", f"{_DISCUSSIONS_PREFIX}/{seg}/pin", json_body={"pinned": pinned}))

    def mark_discussion_answered(self, discussion_id: str, *, answer_body: str) -> dict[str, Any]:
        seg = encode_path_segment(discussion_id, label="discussion_id")
        return dict(self._transport.request("POST", f"{_DISCUSSIONS_PREFIX}/{seg}/mark-answered", json_body={"answer_body": answer_body}))

    def discussion_label_cloud(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_DISCUSSIONS_PREFIX}/labels/cloud", params=compact_dict({"repo_id": repo_id})))

    def group_discussions_by_category(self, items: Sequence[DiscussionModel]) -> dict[str, list[DiscussionModel]]:
        grouped: dict[str, list[DiscussionModel]] = {}
        for disc in items:
            grouped.setdefault(disc.category, []).append(disc)
        return grouped

    def rank_releases_by_downloads(self, items: Sequence[ReleaseModel]) -> list[ReleaseModel]:
        return sorted(items, key=lambda r: (-r.download_count, r.tag_name))

    def filter_healthy_forks(self, items: Sequence[RepoForkModel]) -> list[RepoForkModel]:
        return [f for f in items if classify_fork_health(f) == "clean"]

    def build_sha256_manifest_text(self, assets: Sequence[Mapping[str, Any]]) -> str:
        """Format canonical SHA256SUMS lines from release asset descriptors."""
        lines: list[str] = []
        for entry in sorted(assets, key=lambda item: str(item.get("name", ""))):
            name = str(entry.get("name") or "").strip()
            digest = str(entry.get("sha256") or "").strip().lower()
            if len(digest) != 64 or not all(ch in "0123456789abcdef" for ch in digest):
                raise ValueError(f"Invalid SHA-256 digest for asset '{name}'")
            if not name:
                raise ValueError("Asset name must be non-empty")
            lines.append(f"{digest}  {name}")
        return ("\n".join(lines) + "\n") if lines else ""

    def compare_repo_momentum(
        self,
        left: Mapping[str, Any],
        right: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Compare trending momentum between two repository snapshots."""
        l_score = compute_local_trending_boost(
            int(left.get("stars_7d", 0)),
            int(left.get("forks", 0)),
            float(left.get("ai_readiness_score", 0.0)),
        )
        r_score = compute_local_trending_boost(
            int(right.get("stars_7d", 0)),
            int(right.get("forks", 0)),
            float(right.get("ai_readiness_score", 0.0)),
        )
        winner = str(left.get("slug", "left")) if l_score > r_score else (str(right.get("slug", "right")) if r_score > l_score else "tie")
        return {
            "winner": winner,
            "left_score": l_score,
            "right_score": r_score,
            "delta": round(l_score - r_score, 2),
        }

    def render_discussion_digest(self, threads: Sequence[DiscussionModel], *, limit: int = 10) -> str:
        """Render a concise Markdown digest of the hottest community discussions."""
        ranked = sorted(threads, key=lambda d: (-d.hotness_score, -d.upvote_count, d.discussion_code))[: max(1, limit)]
        lines = ["## Hot Community Discussions", ""]
        for item in ranked:
            status_tag = "ANSWERED" if item.is_answered else ("LOCKED" if item.is_locked else item.state.upper())
            lines.append(
                f"- **#{item.discussion_number}** [{item.category}] {item.title} "
                f"(`{status_tag}`, {item.upvote_count} upvotes, {item.comment_count} replies)"
            )
        return "\n".join(lines) + "\n"

    def find_unanswered_by_label(self, threads: Sequence[DiscussionModel], label: str) -> list[DiscussionModel]:
        needle = label.strip().lower()
        return [t for t in threads if not t.is_answered and needle in {x.lower() for x in t.labels}]

    def total_release_downloads(self, releases: Sequence[ReleaseModel]) -> int:
        return sum(max(0, r.download_count) for r in releases)


