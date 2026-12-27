"""Typed synchronous SDK resource for AnvilGit /api/v1/commit-records endpoints."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from ..pagination import Page
from .base import (
    BaseSyncResource,
    BulkOperationReport,
    ExportArtifact,
    FilterBuilder,
    coerce_bool,
    coerce_int,
    compact_dict,
    is_valid_hex_sha,
)

_CHANGE_ID_TRAILER_RE = re.compile(r"^Change-Id:\s*(I[0-9a-fA-F]{16,64}|chg_[A-Za-z0-9_-]+)\s*$", re.MULTILINE)
_CONVENTIONAL_RE = re.compile(r"^(feat|fix|refactor|perf|docs|test|chore|ci|build)(?:\(([^)]+)\))?(!)?:\s+(.+)$")


@dataclass(slots=True)
class CommitRecordModel:
    """Typed AnvilGit commit ledger row with trailer and churn helpers."""

    id: str
    repo_id: str = ""
    sha: str = ""
    parent_shas: list[str] = field(default_factory=list)
    author_name: str = ""
    author_email: str = ""
    message: str = ""
    change_id: str = ""
    additions: int = 0
    deletions: int = 0
    files_changed: int = 0
    signed: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def total_churn(self) -> int:
        return self.additions + self.deletions

    @property
    def subject(self) -> str:
        return self.message.splitlines()[0].strip() if self.message else ""

    @property
    def is_merge_commit(self) -> bool:
        return len(self.parent_shas) >= 2

    @property
    def churn_tier(self) -> str:
        churn = self.total_churn
        if churn >= 800:
            return "critical"
        if churn >= 300:
            return "high"
        if churn >= 80:
            return "medium"
        return "low"

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> CommitRecordModel:
        parents = data.get("parent_shas") or []
        if isinstance(parents, str):
            parent_list = [p.strip() for p in parents.split(",") if p.strip()]
        else:
            parent_list = [str(p).strip() for p in parents if str(p).strip()]
        return cls(
            id=str(data.get("id") or ""),
            repo_id=str(data.get("repo_id") or ""),
            sha=str(data.get("sha") or data.get("commit_sha") or ""),
            parent_shas=parent_list,
            author_name=str(data.get("author_name") or ""),
            author_email=str(data.get("author_email") or ""),
            message=str(data.get("message") or ""),
            change_id=str(data.get("change_id") or ""),
            additions=coerce_int(data.get("additions", data.get("lines_added")), 0),
            deletions=coerce_int(data.get("deletions", data.get("lines_deleted")), 0),
            files_changed=coerce_int(data.get("files_changed"), 0),
            signed=coerce_bool(data.get("signed", data.get("is_signed")), False),
            raw=dict(data),
        )


@dataclass(slots=True)
class SignatureAuditSummary:
    """Summary of commit signature verification coverage across a repository."""

    total_commits: int = 0
    signed_count: int = 0
    unsigned_count: int = 0
    coverage_ratio: float = 0.0
    unsigned_shas: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_compliant(self) -> bool:
        return self.unsigned_count == 0 and self.total_commits >= 0

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> SignatureAuditSummary:
        total = coerce_int(data.get("total_commits", data.get("total")), 0)
        signed = coerce_int(data.get("signed_count", data.get("signed")), 0)
        unsigned = coerce_int(data.get("unsigned_count", data.get("unsigned")), max(0, total - signed))
        ratio = float(data["coverage_ratio"]) if "coverage_ratio" in data else (round(signed / total, 4) if total else 0.0)
        return cls(
            total_commits=total,
            signed_count=signed,
            unsigned_count=unsigned,
            coverage_ratio=ratio,
            unsigned_shas=[str(s) for s in (data.get("unsigned_shas") or [])],
            raw=dict(data),
        )


@dataclass(slots=True)
class ChurnHeatmapEntry:
    """Aggregated churn intensity entry for a file path or directory."""

    path: str
    touches: int = 0
    additions: int = 0
    deletions: int = 0

    @property
    def score(self) -> int:
        return (self.touches * 10) + self.additions + self.deletions


def parse_conventional_subject(message: str) -> dict[str, Any]:
    """Parse a Conventional Commits subject line into structured fields."""
    subject = str(message).splitlines()[0].strip() if message else ""
    match = _CONVENTIONAL_RE.match(subject)
    if not match:
        return {"conventional": False, "type": "other", "scope": None, "breaking": False, "description": subject}
    return {
        "conventional": True,
        "type": match.group(1),
        "scope": match.group(2),
        "breaking": bool(match.group(3)),
        "description": match.group(4).strip(),
    }


def extract_change_id_from_message(message: str) -> str | None:
    """Extract jj/Gerrit-style Change-Id trailer from commit body text."""
    match = _CHANGE_ID_TRAILER_RE.search(str(message or ""))
    return match.group(1) if match else None


def tally_commit_types(commits: Sequence[CommitRecordModel]) -> dict[str, int]:
    """Count commits grouped by Conventional Commit type."""
    counts: Counter[str] = Counter()
    for commit in commits:
        parsed = parse_conventional_subject(commit.message)
        counts[str(parsed["type"])] += 1
    return dict(counts.most_common())


def compute_author_share(commits: Sequence[CommitRecordModel]) -> list[dict[str, Any]]:
    """Compute author commit and churn breakdown sorted by total churn descending."""
    buckets: dict[str, dict[str, Any]] = {}
    for commit in commits:
        key = commit.author_email or commit.author_name or "unknown"
        slot = buckets.setdefault(
            key,
            {"author": key, "commits": 0, "additions": 0, "deletions": 0, "signed": 0},
        )
        slot["commits"] += 1
        slot["additions"] += commit.additions
        slot["deletions"] += commit.deletions
        if commit.signed:
            slot["signed"] += 1
    ranked = list(buckets.values())
    for row in ranked:
        row["total_churn"] = row["additions"] + row["deletions"]
        row["sign_ratio"] = round(row["signed"] / row["commits"], 4) if row["commits"] else 0.0
    ranked.sort(key=lambda r: (-r["total_churn"], -r["commits"], r["author"]))
    return ranked


class CommitsResource(BaseSyncResource[CommitRecordModel]):
    """Typed client for commit ledger, ancestry walks, churn heatmaps, and signatures."""

    resource_path = "/api/v1/commit-records"
    resource_name = "commit_record"
    model_factory = staticmethod(CommitRecordModel.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        author_email: str | None = None,
        change_id: str | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List commit records with repo, author, change-id, and search filters."""
        params = (
            FilterBuilder()
            .eq("repo_id", repo_id)
            .eq("author_email", author_email)
            .eq("change_id", change_id)
            .search(query)
            .build()
        )
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def get(self, commit_id: str) -> dict[str, Any]:
        """Fetch raw commit record payload by UUID."""
        return self._expect_dict(self._get_item(commit_id))

    def get_typed(self, commit_id: str) -> CommitRecordModel:
        """Fetch commit record decoded as CommitRecordModel."""
        return CommitRecordModel.from_payload(self.get(commit_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Insert a commit record after optional local SHA syntax check."""
        body = dict(payload or {})
        sha_val = body.get("sha") or body.get("commit_sha")
        if sha_val and not is_valid_hex_sha(str(sha_val)):
            raise ValueError(f"Invalid commit SHA syntax: {sha_val!r}")
        if not body.get("change_id") and body.get("message"):
            extracted = extract_change_id_from_message(str(body["message"]))
            if extracted:
                body["change_id"] = extracted
        return self._expect_dict(self._post("", body=body))

    def update(self, commit_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable metadata on a commit record."""
        return self._expect_dict(self._patch_item(commit_id, "", body=dict(changes)))

    def delete(self, commit_id: str) -> dict[str, Any]:
        """Delete a commit record (may return 409 if referenced by tag/protected ref)."""
        return self._expect_dict(self._delete_item(commit_id))

    def stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Fetch commit aggregate counts and churn totals."""
        return self._expect_dict(self._get("stats", params=compact_dict({"repo_id": repo_id})))

    def enums(self) -> dict[str, Any]:
        """Fetch commit record enum metadata."""
        return self._expect_dict(self._get("enums"))

    def author_velocity(self, *, repo_id: str | None = None, days: int = 30) -> dict[str, Any]:
        """Retrieve author commit velocity metrics."""
        return self._expect_dict(self._get("author-velocity", params=compact_dict({"repo_id": repo_id, "days": days})))

    def change_id_map(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Retrieve Change-Id -> commit lineage mappings."""
        return self._expect_dict(self._get("change-id-map", params=compact_dict({"repo_id": repo_id})))

    def churn_heatmap(self, *, repo_id: str | None = None, limit: int = 25) -> dict[str, Any]:
        """Fetch hotspot churn heatmap buckets."""
        return self._expect_dict(self._get("churn-heatmap", params=compact_dict({"repo_id": repo_id, "limit": limit})))

    def diff_stats(self, patch_text: str) -> dict[str, Any]:
        """Compute server-side additions/deletions/files stats for a unified diff."""
        return self._expect_dict(self._post("diff-stats", body={"diff": patch_text}))

    def signature_audit(self, *, repo_id: str | None = None) -> SignatureAuditSummary:
        """Audit commit signing coverage across a repo or entire forge."""
        return SignatureAuditSummary.from_payload(
            self._expect_dict(self._get("signature-audit", params=compact_dict({"repo_id": repo_id})))
        )

    def ancestry(self, commit_id: str, *, max_depth: int = 32) -> dict[str, Any]:
        """Walk commit DAG ancestry parents up to max_depth."""
        return self._expect_dict(self._get_item(commit_id, "ancestry", params={"max_depth": max(1, max_depth)}))

    def change_history(self, commit_id: str) -> dict[str, Any]:
        """Fetch rewrite/amend history for a commit's Change-Id lineage."""
        return self._expect_dict(self._get_item(commit_id, "change-history"))

    def diff_summary(self, commit_id: str) -> dict[str, Any]:
        """Fetch per-commit diff summary metadata."""
        return self._expect_dict(self._get_item(commit_id, "diff-summary"))

    def verify_signature(self, commit_id: str) -> dict[str, Any]:
        """Verify cryptographic signature attached to a commit."""
        return self._expect_dict(self._post_item(commit_id, "verify-signature", body={}))

    def bulk_create(self, records: Sequence[Mapping[str, Any]]) -> BulkOperationReport:
        """Bulk-ingest multiple commit records."""
        return self._bulk_post("bulk-create", "commit_bulk_create", {"items": [dict(r) for r in records]}, requested_count=len(records))

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        """Export commit records via /api/v1/commit-records/export."""
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        """Download OWASP-safe CSV commit ledger."""
        return self._export_artifact("export/csv", fmt="csv")

    def export_json(self) -> ExportArtifact:
        """Download JSON commit ledger."""
        return self._export_artifact("export/json", fmt="json")

    def analyze_recent(self, *, repo_id: str | None = None, limit: int = 100) -> dict[str, Any]:
        """Summarize commit types, author shares, and high-churn outliers client-side."""
        page = self.list(page=1, page_size=min(200, max(1, limit)), repo_id=repo_id)
        models = [CommitRecordModel.from_payload(row) for row in page.items]
        high_churn = [m.sha[:10] for m in models if m.churn_tier in {"high", "critical"}]
        signed = sum(1 for m in models if m.signed)
        return {
            "sample_count": len(models),
            "conventional_breakdown": tally_commit_types(models),
            "authors": compute_author_share(models),
            "high_churn_commits": high_churn,
            "signed_ratio": round(signed / len(models), 4) if models else 0.0,
        }

    def collect_unsigned_commits(self, *, repo_id: str | None = None, page_size: int = 100) -> list[CommitRecordModel]:
        """Scan paginated commit ledger and return unsigned CommitRecordModel entries."""
        unsigned: list[CommitRecordModel] = []
        for row in self._iter_raw_all(page_size=page_size, params=compact_dict({"repo_id": repo_id})):
            rec = CommitRecordModel.from_payload(row)
            if not rec.signed:
                unsigned.append(rec)
        return unsigned


def extract_commit_trailers(message: str) -> dict[str, list[str]]:
    trailers: dict[str, list[str]] = {}
    lines = [ln.rstrip() for ln in str(message or "").splitlines()]
    trailer_re = re.compile(r"^([A-Za-z][A-Za-z0-9-]{1,40}):\s+(.+)$")
    for line in reversed(lines):
        stripped = line.strip()
        if not stripped:
            if trailers:
                break
            continue
        match = trailer_re.match(stripped)
        if not match:
            break
        key = match.group(1).strip()
        val = match.group(2).strip()
        trailers.setdefault(key, []).insert(0, val)
    return trailers


def detect_commit_risk_flags(commit: CommitRecordModel) -> list[str]:
    flags: list[str] = []
    parsed = parse_conventional_subject(commit.message)
    if parsed["breaking"]:
        flags.append("breaking_change")
    if commit.churn_tier in {"high", "critical"}:
        flags.append(f"churn_{commit.churn_tier}")
    if not commit.signed:
        flags.append("unsigned_commit")
    if commit.files_changed >= 25:
        flags.append("wide_blast_radius")
    if not commit.change_id:
        flags.append("missing_change_id")
    if not parsed["conventional"]:
        flags.append("non_conventional_subject")
    return flags


def build_commit_dag_edges(commits: Sequence[CommitRecordModel]) -> dict[str, list[str]]:
    known = {c.sha for c in commits if c.sha}
    adjacency: dict[str, list[str]] = {}
    for commit in commits:
        if not commit.sha:
            continue
        adjacency[commit.sha] = [p for p in commit.parent_shas if not known or p in known]
    return adjacency


def find_root_commits(commits: Sequence[CommitRecordModel]) -> list[str]:
    known = {c.sha for c in commits if c.sha}
    roots: list[str] = []
    for commit in commits:
        if not commit.parent_shas or all(p not in known for p in commit.parent_shas):
            roots.append(commit.sha)
    return roots


def compute_churn_percentiles(commits: Sequence[CommitRecordModel]) -> dict[str, float]:
    values = sorted(float(c.total_churn) for c in commits)
    if not values:
        return {"p50": 0.0, "p75": 0.0, "p90": 0.0, "p99": 0.0, "max": 0.0}
    n = len(values) - 1
    return {
        "p50": round(values[int(n * 0.50)], 2),
        "p75": round(values[int(n * 0.75)], 2),
        "p90": round(values[int(n * 0.90)], 2),
        "p99": round(values[int(n * 0.99)], 2),
        "max": round(values[-1], 2),
    }


def group_commits_by_change_id(commits: Sequence[CommitRecordModel]) -> dict[str, list[CommitRecordModel]]:
    grouped: dict[str, list[CommitRecordModel]] = {}
    for commit in commits:
        cid = commit.change_id or extract_change_id_from_message(commit.message) or f"sha:{commit.sha[:12]}"
        grouped.setdefault(cid, []).append(commit)
    return grouped


def generate_markdown_changelog(commits: Sequence[CommitRecordModel], *, heading: str = "Unreleased") -> str:
    sections: dict[str, list[str]] = {"Breaking Changes": [], "Features": [], "Fixes": [], "Other": []}
    for commit in commits:
        parsed = parse_conventional_subject(commit.message)
        short = commit.sha[:8] if commit.sha else commit.id[:8]
        scope = f"**{parsed['scope']}**: " if parsed["scope"] else ""
        bullet = f"- {scope}{parsed['description']} (`{short}`)"
        if parsed["breaking"]:
            sections["Breaking Changes"].append(bullet)
        elif parsed["type"] == "feat":
            sections["Features"].append(bullet)
        elif parsed["type"] == "fix":
            sections["Fixes"].append(bullet)
        else:
            sections["Other"].append(bullet)
    lines = [f"## {heading}"]
    for title, items in sections.items():
        if items:
            lines.append("")
            lines.append(f"### {title}")
            lines.extend(items)
    return "\n".join(lines)


def filter_commits_by_risk(
    commits: Sequence[CommitRecordModel],
    *,
    required_flag: str | None = None,
    min_churn: int = 0,
    signed_only: bool = False,
) -> list[dict[str, Any]]:
    matched: list[dict[str, Any]] = []
    for commit in commits:
        if commit.total_churn < min_churn:
            continue
        if signed_only and not commit.signed:
            continue
        flags = detect_commit_risk_flags(commit)
        if required_flag and required_flag not in flags:
            continue
        matched.append({"sha": commit.sha, "subject": commit.subject, "churn": commit.total_churn, "flags": flags})
    return matched


def summarize_merge_ratio(commits: Sequence[CommitRecordModel]) -> dict[str, Any]:
    total = len(commits)
    merges = sum(1 for c in commits if c.is_merge_commit)
    linear = total - merges
    return {
        "total_commits": total,
        "merge_commits": merges,
        "linear_commits": linear,
        "linear_ratio": round(linear / total, 4) if total else 1.0,
        "churn_percentiles": compute_churn_percentiles(commits),
    }


def validate_commit_message_policy(
    message: str,
    *,
    require_conventional: bool = True,
    require_change_id: bool = False,
    max_subject_len: int = 72,
) -> dict[str, Any]:
    issues: list[str] = []
    subject = str(message or "").splitlines()[0].strip() if message else ""
    if not subject:
        issues.append("Commit subject cannot be empty")
    elif len(subject) > max_subject_len:
        issues.append(f"Subject length {len(subject)} exceeds {max_subject_len}")
    parsed = parse_conventional_subject(message)
    if require_conventional and not parsed["conventional"]:
        issues.append("Subject must follow Conventional Commits format")
    cid = extract_change_id_from_message(message)
    if require_change_id and not cid:
        issues.append("Missing required Change-Id trailer")
    return {"valid": not issues, "issues": issues, "parsed": parsed, "change_id": cid}


def compute_author_bus_factor(commits: Sequence[CommitRecordModel], *, share_threshold: float = 0.5) -> dict[str, Any]:
    ranked = compute_author_share(commits)
    total_churn = sum(row["total_churn"] for row in ranked)
    if total_churn <= 0:
        return {"bus_factor": 0, "dominant_author": None, "author_count": len(ranked)}
    cumulative = 0.0
    factor = 0
    for row in ranked:
        cumulative += row["total_churn"] / total_churn
        factor += 1
        if cumulative >= share_threshold:
            break
    return {
        "bus_factor": factor,
        "dominant_author": ranked[0]["author"] if ranked else None,
        "dominant_share": round(ranked[0]["total_churn"] / total_churn, 4) if ranked else 0.0,
        "author_count": len(ranked),
    }


def detect_revert_commits(commits: Sequence[CommitRecordModel]) -> list[str]:
    reverted: list[str] = []
    for commit in commits:
        low = commit.subject.lower()
        if low.startswith("revert ") or low.startswith("revert:"):
            reverted.append(commit.sha)
    return reverted


def compute_signature_compliance_by_author(commits: Sequence[CommitRecordModel]) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, int]] = {}
    for commit in commits:
        key = commit.author_email or commit.author_name or "unknown"
        slot = stats.setdefault(key, {"total": 0, "signed": 0})
        slot["total"] += 1
        if commit.signed:
            slot["signed"] += 1
    out: dict[str, dict[str, Any]] = {}
    for author, counts in sorted(stats.items()):
        total = counts["total"]
        signed = counts["signed"]
        out[author] = {"total": total, "signed": signed, "ratio": round(signed / total, 4) if total else 0.0}
    return out
