"""Typed synchronous SDK resource for AnvilGit /api/v1/pull-requests and review quorum helpers."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from ..pagination import Page
from .base import (
    BaseSyncResource,
    ExportArtifact,
    coerce_bool,
    coerce_int,
    coerce_str_list,
    compact_dict,
    encode_path_segment,
)

PrState = Literal["draft", "open", "in_review", "approved", "changes_requested", "queued", "merged", "closed"]
PrMergeMethod = Literal["squash", "merge_commit", "rebase", "merge_train"]
ReviewVerdict = Literal["approved", "changes_requested", "commented", "dismissed"]

PR_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"open", "closed"}),
    "open": frozenset({"draft", "in_review", "approved", "changes_requested", "queued", "merged", "closed"}),
    "in_review": frozenset({"approved", "changes_requested", "draft", "queued", "closed"}),
    "changes_requested": frozenset({"in_review", "open", "approved", "draft", "closed"}),
    "approved": frozenset({"queued", "merged", "in_review", "changes_requested", "closed"}),
    "queued": frozenset({"merged", "approved", "changes_requested", "open", "closed"}),
    "closed": frozenset({"open", "draft"}),
    "merged": frozenset(),
}

_SIZE_BAND_LIMITS: tuple[tuple[int, str], ...] = (
    (20, "xs"),
    (100, "sm"),
    (350, "md"),
    (800, "lg"),
)


@dataclass(slots=True)
class PullRequestModel:
    """Typed pull request DTO returned by /api/v1/pull-requests."""

    id: str
    repo_id: str = ""
    pr_number: int = 0
    pr_code: str = ""
    title: str = ""
    body: str = ""
    state: str = "open"
    review_decision: str = "pending"
    merge_method: str = "squash"
    source_branch: str = ""
    target_branch: str = "main"
    head_ref: str = ""
    merge_ref: str = ""
    linked_trail_id: str = ""
    linked_merge_train_car_id: str = ""
    linked_stack_id: str = ""
    linked_issue_id: str = ""
    is_draft: bool = False
    is_locked: bool = False
    is_cross_fork: bool = False
    required_approvals: int = 1
    approval_count: int = 0
    change_requests_count: int = 0
    additions: int = 0
    deletions: int = 0
    changed_files_count: int = 0
    labels: list[str] = field(default_factory=list)
    approvers: list[str] = field(default_factory=list)
    reviews: list[dict[str, Any]] = field(default_factory=list)
    status_checks: list[dict[str, Any]] = field(default_factory=list)
    auto_merge_enabled: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def total_churn(self) -> int:
        return max(0, self.additions) + max(0, self.deletions)

    @property
    def size_band(self) -> str:
        churn = self.total_churn
        for ceiling, label in _SIZE_BAND_LIMITS:
            if churn < ceiling:
                return label
        return "xl"

    @property
    def is_open(self) -> bool:
        return self.state not in {"merged", "closed"}

    @property
    def next_states(self) -> tuple[str, ...]:
        return tuple(sorted(PR_TRANSITIONS.get(self.state, frozenset())))

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> PullRequestModel:
        return cls(
            id=str(data.get("id", "")),
            repo_id=str(data.get("repo_id", "")),
            pr_number=coerce_int(data.get("pr_number"), 0),
            pr_code=str(data.get("pr_code", "")),
            title=str(data.get("title", "")),
            body=str(data.get("body", "")),
            state=str(data.get("state", "open")),
            review_decision=str(data.get("review_decision", "pending")),
            merge_method=str(data.get("merge_method", "squash")),
            source_branch=str(data.get("source_branch", "")),
            target_branch=str(data.get("target_branch", "main")),
            head_ref=str(data.get("head_ref", "")),
            merge_ref=str(data.get("merge_ref", "")),
            linked_trail_id=str(data.get("linked_trail_id") or ""),
            linked_merge_train_car_id=str(data.get("linked_merge_train_car_id") or ""),
            linked_stack_id=str(data.get("linked_stack_id") or ""),
            linked_issue_id=str(data.get("linked_issue_id") or ""),
            is_draft=coerce_bool(data.get("is_draft"), False),
            is_locked=coerce_bool(data.get("is_locked"), False),
            is_cross_fork=coerce_bool(data.get("is_cross_fork"), False),
            required_approvals=coerce_int(data.get("required_approvals"), 1),
            approval_count=coerce_int(data.get("approval_count"), 0),
            change_requests_count=coerce_int(data.get("change_requests_count"), 0),
            additions=coerce_int(data.get("additions"), 0),
            deletions=coerce_int(data.get("deletions"), 0),
            changed_files_count=coerce_int(data.get("changed_files_count"), 0),
            labels=coerce_str_list(data.get("labels_json")),
            approvers=coerce_str_list(data.get("approvers_json")),
            reviews=list(data.get("reviews_json") or []),
            status_checks=list(data.get("status_checks_json") or []),
            auto_merge_enabled=coerce_bool(data.get("auto_merge_enabled"), False),
            raw=dict(data),
        )


@dataclass(slots=True)
class PrQuorumVerdict:
    """Client-side or server-side pull request mergeability assessment."""

    mergeable: bool
    review_decision: str
    approval_count: int
    change_requests_count: int
    approvers: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    failed_checks: list[str] = field(default_factory=list)
    pending_checks: list[str] = field(default_factory=list)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> PrQuorumVerdict:
        return cls(
            mergeable=coerce_bool(data.get("mergeable"), False),
            review_decision=str(data.get("review_decision", "pending")),
            approval_count=coerce_int(data.get("approval_count"), 0),
            change_requests_count=coerce_int(data.get("change_requests_count"), 0),
            approvers=coerce_str_list(data.get("approvers")),
            blockers=coerce_str_list(data.get("blockers")),
            failed_checks=coerce_str_list(data.get("failed_checks")),
            pending_checks=coerce_str_list(data.get("pending_checks")),
        )


@dataclass(slots=True)
class PrReviewPlan:
    """Summary recommending reviewer assignment and merge strategy for a PR."""

    pr_code: str
    size_band: str
    recommended_method: str
    needs_security_review: bool
    trail_linked: bool
    train_linked: bool
    warnings: list[str] = field(default_factory=list)


def can_move_pr_state(current: str, target: str) -> bool:
    """Validate whether a Pull Request FSM transition is legal."""
    if current == target:
        return True
    return target in PR_TRANSITIONS.get(current, frozenset())


def compute_local_pr_quorum(
    pr: PullRequestModel,
    *,
    author_login: str = "",
    trail_gate_decision: str | None = None,
    trail_tamper_count: int = 0,
) -> PrQuorumVerdict:
    """Evaluate PR review quorum and Trail Gate vetoes locally before merge calls."""
    latest: dict[str, str] = {}
    for rev in pr.reviews:
        who = str(rev.get("reviewer") or "").strip()
        state = str(rev.get("state") or "commented").strip().lower()
        if not who or state == "commented":
            continue
        if author_login and who == author_login and state == "approved":
            continue
        latest[who] = state
    approvers = sorted(k for k, v in latest.items() if v == "approved")
    changes_req = sorted(k for k, v in latest.items() if v == "changes_requested")
    blockers: list[str] = []
    if pr.is_draft:
        blockers.append("pr_is_draft")
    if changes_req:
        decision = "changes_requested"
        blockers.append(f"changes_requested:{','.join(changes_req)}")
    elif len(approvers) >= max(0, pr.required_approvals):
        decision = "approved"
    else:
        decision = "pending"
        blockers.append(f"needs_{max(0, pr.required_approvals) - len(approvers)}_approval")
    failed = [str(c.get("name", "check")) for c in pr.status_checks if str(c.get("status", "")).lower() in {"failure", "error"}]
    pending = [str(c.get("name", "check")) for c in pr.status_checks if str(c.get("status", "")).lower() in {"queued", "pending", "in_progress"}]
    if failed:
        blockers.append("failed_checks")
    if pending:
        blockers.append("pending_checks")
    if trail_tamper_count > 0:
        blockers.append("trail_assertion_tamper_detected")
    if trail_gate_decision and trail_gate_decision.lower() in {"blocked", "reject", "fail"}:
        blockers.append(f"trail_gate_{trail_gate_decision.lower()}")
    return PrQuorumVerdict(
        mergeable=not blockers,
        review_decision=decision,
        approval_count=len(approvers),
        change_requests_count=len(changes_req),
        approvers=approvers,
        blockers=blockers,
        failed_checks=failed,
        pending_checks=pending,
    )


def summarize_pr_portfolio(prs: Sequence[PullRequestModel]) -> dict[str, Any]:
    """Aggregate churn, review decisions, size bands, and Trail linkage across PRs."""
    states = Counter(p.state for p in prs)
    decisions = Counter(p.review_decision for p in prs)
    bands = Counter(p.size_band for p in prs)
    linked_trails = sum(1 for p in prs if p.linked_trail_id)
    linked_trains = sum(1 for p in prs if p.linked_merge_train_car_id)
    total_churn = sum(p.total_churn for p in prs)
    return {
        "count": len(prs),
        "open_count": sum(1 for p in prs if p.is_open),
        "draft_count": sum(1 for p in prs if p.is_draft),
        "cross_fork_count": sum(1 for p in prs if p.is_cross_fork),
        "total_churn": total_churn,
        "avg_churn": round(total_churn / len(prs), 1) if prs else 0.0,
        "linked_trail_pct": round((linked_trails / len(prs)) * 100.0, 2) if prs else 0.0,
        "linked_train_pct": round((linked_trains / len(prs)) * 100.0, 2) if prs else 0.0,
        "by_state": dict(states),
        "by_decision": dict(decisions),
        "by_size_band": dict(bands),
    }


def build_pr_review_plan(pr: PullRequestModel, *, changed_paths: Sequence[str] = ()) -> PrReviewPlan:
    """Recommend merge method and security sign-off rules based on PR churn and file paths."""
    risky_tokens = ("auth", "ssrf", "crypto", "ssh", "secret", "migration", "security")
    needs_sec = any(any(tok in p.lower() for tok in risky_tokens) for p in changed_paths)
    if any(lbl in {"security", "ssrf", "auth"} for lbl in pr.labels):
        needs_sec = True
    warnings: list[str] = []
    if pr.total_churn > 800:
        warnings.append("PR exceeds 800 changed lines; consider splitting into a DiffStack.")
    if not pr.linked_trail_id:
        warnings.append("No AgentTrail linked; assertion-tamper gate will not run automatically.")
    if pr.is_draft:
        warnings.append("PR is still marked draft.")
    if pr.linked_merge_train_car_id:
        method = "merge_train"
    elif pr.size_band in {"xs", "sm"}:
        method = "rebase"
    else:
        method = "squash"
    return PrReviewPlan(
        pr_code=pr.pr_code,
        size_band=pr.size_band,
        recommended_method=method,
        needs_security_review=needs_sec,
        trail_linked=bool(pr.linked_trail_id),
        train_linked=bool(pr.linked_merge_train_car_id),
        warnings=warnings,
    )


def format_pr_git_fetch_command(pr_number: int, *, remote: str = "origin", local_branch: str | None = None) -> str:
    """Build a safe local git command fetching refs/pull/{n}/head for offline review."""
    if pr_number < 1:
        raise ValueError("pr_number must be >= 1")
    target = local_branch.strip() if local_branch else f"pr-{pr_number}"
    return f"git fetch {remote.strip()} pull/{pr_number}/head:{target}"


def filter_prs_by_labels(
    prs: Sequence[PullRequestModel],
    *,
    required_labels: Sequence[str] = (),
    excluded_labels: Sequence[str] = (),
) -> list[PullRequestModel]:
    """Filter PR records requiring all included labels and excluding blocked labels."""
    req = {tok.strip().lower() for tok in required_labels if tok.strip()}
    exc = {tok.strip().lower() for tok in excluded_labels if tok.strip()}
    matched: list[PullRequestModel] = []
    for pr in prs:
        own = {lbl.strip().lower() for lbl in pr.labels}
        if req and not req.issubset(own):
            continue
        if exc and (own & exc):
            continue
        matched.append(pr)
    return matched


class PullRequestsResource(BaseSyncResource[PullRequestModel]):
    """Synchronous client for /api/v1/pull-requests and v2 PR-Trail-Train rollup."""

    resource_path = "/api/v1/pull-requests"
    resource_name = "pull_request"

    def parse_item(self, payload: Mapping[str, Any]) -> PullRequestModel:
        return PullRequestModel.from_payload(payload)

    def list(
        self,
        *,
        org_id: str | None = None,
        repo_id: str | None = None,
        state: str | None = None,
        review_decision: str | None = None,
        is_draft: bool | None = None,
        label: str | None = None,
        search: str | None = None,
        sort_by: str = "updated_desc",
        limit: int = 50,
        offset: int = 0,
    ) -> Page[PullRequestModel]:
        params = compact_dict(
            {
                "org_id": org_id,
                "repo_id": repo_id,
                "state": state,
                "review_decision": review_decision,
                "is_draft": is_draft,
                "label": label,
                "search": search,
                "sort_by": sort_by,
                "limit": max(1, min(200, limit)),
                "offset": max(0, offset),
            }
        )
        return self.list_page(params=params)

    def create(
        self,
        *,
        repo_id: str | None = None,
        title: str | None = None,
        body: str | None = None,
        source_branch: str | None = None,
        target_branch: str | None = None,
        linked_trail_id: str | None = None,
        linked_merge_train_car_id: str | None = None,
        is_draft: bool | None = None,
        required_approvals: int | None = None,
        labels: Sequence[str] | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> PullRequestModel:
        payload = compact_dict(
            {
                "repo_id": repo_id,
                "title": title,
                "body": body,
                "source_branch": source_branch,
                "target_branch": target_branch,
                "linked_trail_id": linked_trail_id,
                "linked_merge_train_car_id": linked_merge_train_car_id,
                "is_draft": is_draft,
                "required_approvals": required_approvals,
                "labels_json": list(labels) if labels is not None else None,
                **(dict(extra) if extra else {}),
            }
        )
        data = self._request("POST", "", json_body=payload)
        return self.parse_item(data)

    def get(self, pr_id: str) -> PullRequestModel:
        seg = encode_path_segment(pr_id, label="pr_id")
        return self.parse_item(self._request("GET", seg))

    def update(self, pr_id: str, fields: Mapping[str, Any]) -> PullRequestModel:
        seg = encode_path_segment(pr_id, label="pr_id")
        return self.parse_item(self._request("PATCH", seg, json_body=dict(fields)))

    def delete(self, pr_id: str) -> dict[str, Any]:
        seg = encode_path_segment(pr_id, label="pr_id")
        return dict(self._request("DELETE", seg))

    def stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._request("GET", "stats", params=compact_dict({"repo_id": repo_id})))

    def open_prs(self, *, repo_id: str | None = None, limit: int = 50) -> list[PullRequestModel]:
        resp = self._request("GET", "open", params=compact_dict({"repo_id": repo_id, "limit": limit}))
        return [self.parse_item(x) for x in (resp.get("items") or [])]

    def mergeable(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._request("GET", "mergeable", params=compact_dict({"repo_id": repo_id})))

    def submit_review(
        self,
        pr_id: str,
        *,
        reviewer_login: str,
        verdict: ReviewVerdict,
        body: str = "",
        author_login: str = "",
    ) -> dict[str, Any]:
        seg = encode_path_segment(pr_id, label="pr_id")
        payload = {
            "reviewer_login": reviewer_login.strip(),
            "verdict": verdict,
            "body": body,
            "author_login": author_login,
        }
        return dict(self._request("POST", f"{seg}/reviews", json_body=payload))

    def quorum(self, pr_id: str) -> PrQuorumVerdict:
        seg = encode_path_segment(pr_id, label="pr_id")
        resp = self._request("GET", f"{seg}/quorum")
        return PrQuorumVerdict.from_payload(resp.get("quorum") or resp)

    def merge(
        self,
        pr_id: str,
        *,
        merge_method: PrMergeMethod | None = None,
        author_login: str = "",
    ) -> dict[str, Any]:
        seg = encode_path_segment(pr_id, label="pr_id")
        body = compact_dict({"merge_method": merge_method, "author_login": author_login or None})
        return dict(self._request("POST", f"{seg}/merge", json_body=body))

    def link(
        self,
        pr_id: str,
        *,
        trail_id: str | None = None,
        train_car_id: str | None = None,
        stack_id: str | None = None,
        issue_id: str | None = None,
    ) -> dict[str, Any]:
        seg = encode_path_segment(pr_id, label="pr_id")
        body = compact_dict(
            {
                "linked_trail_id": trail_id,
                "linked_merge_train_car_id": train_car_id,
                "linked_stack_id": stack_id,
                "linked_issue_id": issue_id,
            }
        )
        return dict(self._request("POST", f"{seg}/link", json_body=body))

    def transition(self, pr_id: str, target_state: PrState) -> dict[str, Any]:
        seg = encode_path_segment(pr_id, label="pr_id")
        return dict(self._request("POST", f"{seg}/transition", json_body={"target_state": target_state}))

    def close(self, pr_id: str) -> dict[str, Any]:
        seg = encode_path_segment(pr_id, label="pr_id")
        return dict(self._request("POST", f"{seg}/close"))

    def reopen(self, pr_id: str) -> dict[str, Any]:
        seg = encode_path_segment(pr_id, label="pr_id")
        return dict(self._request("POST", f"{seg}/reopen"))

    def diff_summary(self, pr_id: str) -> dict[str, Any]:
        seg = encode_path_segment(pr_id, label="pr_id")
        return dict(self._request("GET", f"{seg}/diff-summary"))

    def bulk_state(self, pr_ids: Sequence[str], target_state: PrState, *, dry_run: bool = False) -> dict[str, Any]:
        payload = {"pr_ids": list(pr_ids), "target_state": target_state, "dry_run": dry_run}
        return dict(self._request("POST", "bulk-state", json_body=payload))

    def export(self, fmt: Literal["json", "csv", "jsonl"] = "csv", *, repo_id: str | None = None) -> ExportArtifact:
        return self._export_artifact("export", fmt=fmt, params=compact_dict({"format": fmt, "repo_id": repo_id}))

    def v2_trail_train_rollup(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Query the v2 cross-domain PR <-> AgentTrail <-> MergeTrain rollup."""
        return dict(
            self._transport.request(
                "GET",
                "/api/v2/github-ai/pr-trail-train/rollup",
                params=compact_dict({"repo_id": repo_id}),
            )
        )

    def wait_for_mergeable(self, pr_id: str, *, max_polls: int = 3) -> PrQuorumVerdict:
        last = self.quorum(pr_id)
        for _ in range(max(0, max_polls - 1)):
            if last.mergeable:
                return last
            last = self.quorum(pr_id)
        return last

    def create_draft_and_link_trail(
        self,
        *,
        repo_id: str,
        title: str,
        source_branch: str,
        trail_id: str,
        target_branch: str = "main",
    ) -> dict[str, Any]:
        pr = self.create(
            repo_id=repo_id,
            title=title,
            source_branch=source_branch,
            target_branch=target_branch,
            is_draft=True,
        )
        linked = self.link(pr.id, trail_id=trail_id)
        return {"pull_request": pr, "link": linked}
