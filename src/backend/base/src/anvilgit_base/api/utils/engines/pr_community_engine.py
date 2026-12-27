"""GitHub PR lifecycle FSM, review quorum, AgentTrail/MergeTrain cross-linker, fork sync planner, release notes, and trending ranker."""

from __future__ import annotations

import hashlib
import math
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.orm import Session

from anvilgit_base.db.models import AgentTrail, DiffStack, MergeTrainCar, PullRequestRecord
from anvilgit_base.db.models_github_ai import (
    compute_trending_velocity,
    format_pr_merge_ref,
    parse_semver_tag,
)

PR_STATE_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"open", "closed"}),
    "open": frozenset({"draft", "in_review", "approved", "changes_requested", "queued", "merged", "closed"}),
    "in_review": frozenset({"approved", "changes_requested", "draft", "queued", "closed"}),
    "changes_requested": frozenset({"in_review", "open", "approved", "draft", "closed"}),
    "approved": frozenset({"queued", "merged", "in_review", "changes_requested", "closed"}),
    "queued": frozenset({"merged", "approved", "changes_requested", "open", "closed"}),
    "closed": frozenset({"open", "draft"}),
    "merged": frozenset(),
}

DISCUSSION_TRANSITIONS: dict[str, frozenset[str]] = {
    "open": frozenset({"answered", "locked", "closed"}),
    "answered": frozenset({"open", "locked", "closed"}),
    "locked": frozenset({"open", "closed"}),
    "closed": frozenset({"open"}),
}

VALID_MERGE_METHODS = frozenset({"squash", "merge_commit", "rebase", "merge_train"})
CONVENTIONAL_COMMIT_RE = re.compile(
    r"^(?P<type>feat|fix|perf|security|refactor|docs|test|chore|ci|build)(?:\((?P<scope>[^)]+)\))?(?P<bang>!)?: (?P<desc>.+)$"
)
RELEASE_SECTION_TITLES: dict[str, str] = {
    "breaking": "Breaking Changes",
    "security": "Security Hardening",
    "feat": "Features",
    "fix": "Bug Fixes",
    "perf": "Performance",
    "refactor": "Refactors",
    "docs": "Documentation",
    "other": "Other Changes",
}


class PrWorkflowError(ValueError):
    """Raised when a Pull Request or Discussion state transition violates policy."""

    def __init__(self, message: str, *, status_code: int = 409) -> None:
        super().__init__(message)
        self.status_code = status_code


def transition_pr_state(current_state: str, target_state: str) -> str:
    """Validate and return the next Pull Request lifecycle state."""
    allowed = PR_STATE_TRANSITIONS.get(current_state, frozenset())
    if target_state not in allowed:
        raise PrWorkflowError(f"Invalid PR state transition: {current_state} -> {target_state}")
    return target_state


def transition_discussion_state(current_state: str, target_state: str) -> str:
    """Validate and return the next Discussion thread lifecycle state."""
    allowed = DISCUSSION_TRANSITIONS.get(current_state, frozenset())
    if target_state not in allowed:
        raise PrWorkflowError(f"Invalid discussion state transition: {current_state} -> {target_state}")
    return target_state


def evaluate_review_quorum(
    *,
    author_login: str,
    reviews: Sequence[Mapping[str, Any]],
    required_approvals: int = 1,
    is_draft: bool = False,
    status_checks: Sequence[Mapping[str, Any]] = (),
    trail_gate_decision: str | None = None,
    trail_tamper_count: int = 0,
    merge_train_status: str | None = None,
    merge_method: str = "squash",
) -> dict[str, Any]:
    """Compute effective review decision, check rollups, AgentTrail veto, and merge eligibility."""
    if merge_method not in VALID_MERGE_METHODS:
        raise PrWorkflowError(f"Unsupported merge method: {merge_method!r}", status_code=400)

    latest_by_reviewer: dict[str, str] = {}
    self_review_ignored: list[str] = []
    for rev in reviews:
        reviewer = str(rev.get("reviewer", "")).strip()
        verdict = str(rev.get("state", "commented")).strip().lower()
        if not reviewer or verdict == "commented":
            continue
        if reviewer == author_login and verdict == "approved":
            self_review_ignored.append(reviewer)
            continue
        latest_by_reviewer[reviewer] = verdict

    approvers = sorted(r for r, v in latest_by_reviewer.items() if v == "approved")
    changes_req = sorted(r for r, v in latest_by_reviewer.items() if v == "changes_requested")
    dismissed = sorted(r for r, v in latest_by_reviewer.items() if v == "dismissed")

    blockers: list[str] = []
    if is_draft:
        blockers.append("pr_is_draft")
    if changes_req:
        review_decision = "changes_requested"
        blockers.append(f"changes_requested_by:{','.join(changes_req)}")
    elif len(approvers) >= max(0, required_approvals):
        review_decision = "approved"
    else:
        review_decision = "pending"
        blockers.append(f"approvals:{len(approvers)}/{required_approvals}")

    failed_checks: list[str] = []
    pending_checks: list[str] = []
    for chk in status_checks:
        c_name = str(chk.get("name", "unnamed"))
        c_state = str(chk.get("conclusion") or chk.get("status") or "pending").lower()
        if c_state in ("failure", "timed_out", "error", "cancelled"):
            failed_checks.append(c_name)
        elif c_state not in ("success", "pass", "skipped", "neutral"):
            pending_checks.append(c_name)
    if failed_checks:
        blockers.append(f"failed_checks:{','.join(failed_checks)}")
    if pending_checks:
        blockers.append(f"pending_checks:{','.join(pending_checks)}")

    if trail_tamper_count > 0:
        blockers.append(f"assertion_tamper_detected:{trail_tamper_count}")
    if trail_gate_decision and trail_gate_decision not in ("pass", "waived"):
        blockers.append(f"trail_gate_{trail_gate_decision}")
    if merge_train_status in ("ejected", "cancelled"):
        blockers.append(f"merge_train_{merge_train_status}")

    return {
        "mergeable": not blockers,
        "review_decision": review_decision,
        "approval_count": len(approvers),
        "change_requests_count": len(changes_req),
        "approvers": approvers,
        "changes_requested_by": changes_req,
        "dismissed_reviewers": dismissed,
        "self_review_ignored": self_review_ignored,
        "failed_checks": failed_checks,
        "pending_checks": pending_checks,
        "merge_method": merge_method,
        "blockers": blockers,
    }


def link_pr_to_trail_and_train(
    session: Session,
    pr_row: PullRequestRecord,
    *,
    trail: AgentTrail | None = None,
    car: MergeTrainCar | None = None,
    stack: DiffStack | None = None,
) -> dict[str, Any]:
    """Cross-link a PullRequestRecord with AgentTrail, MergeTrainCar, and DiffStack."""
    if trail is not None:
        pr_row.linked_trail_id = trail.id
        if not pr_row.head_sha:
            pr_row.head_sha = trail.head_sha
    if car is not None:
        pr_row.linked_merge_train_car_id = car.id
        pr_row.merge_method = "merge_train"
    if stack is not None:
        pr_row.linked_stack_id = stack.id
    session.flush()
    quorum = evaluate_review_quorum(
        author_login=pr_row.author_id or "author",
        reviews=pr_row.reviews_json or [],
        required_approvals=pr_row.required_approvals,
        is_draft=pr_row.is_draft,
        status_checks=pr_row.status_checks_json or [],
        trail_gate_decision=trail.gate_decision if trail else None,
        trail_tamper_count=trail.tamper_count if trail else 0,
        merge_train_status=car.status if car else None,
        merge_method=pr_row.merge_method,
    )
    return {
        "pr_code": pr_row.pr_code,
        "head_ref": format_pr_merge_ref(pr_row.pr_number, kind="head"),
        "merge_ref": format_pr_merge_ref(pr_row.pr_number, kind="merge"),
        "linked_trail_code": trail.trail_code if trail else None,
        "linked_train_car_code": car.car_code if car else None,
        "linked_stack_code": stack.stack_code if stack else None,
        "ship_readiness": quorum,
    }


def plan_fork_sync(
    *,
    upstream_commits: Sequence[str],
    fork_commits: Sequence[str],
    upstream_changed_files: Sequence[str] = (),
    fork_changed_files: Sequence[str] = (),
    default_branch: str = "main",
) -> dict[str, Any]:
    """Compute fork divergence status, conflict hotspots, and exact sync action plan."""
    up_set = set(upstream_commits)
    fk_set = set(fork_commits)
    behind_commits = [sha for sha in upstream_commits if sha not in fk_set]
    ahead_commits = [sha for sha in fork_commits if sha not in up_set]
    behind_by = len(behind_commits)
    ahead_by = len(ahead_commits)
    overlap_files = sorted(set(upstream_changed_files) & set(fork_changed_files))

    if behind_by == 0 and ahead_by == 0:
        sync_status = "in_sync"
        strategy = "none"
        steps = [f"Fork branch '{default_branch}' matches upstream head."]
    elif behind_by > 0 and ahead_by == 0:
        sync_status = "behind"
        strategy = "fast_forward"
        steps = [
            f"git fetch upstream {default_branch}",
            f"git merge --ff-only upstream/{default_branch}",
        ]
    elif behind_by == 0 and ahead_by > 0:
        sync_status = "ahead"
        strategy = "open_pull_request"
        steps = [
            f"Fork is {ahead_by} commit(s) ahead; open Pull Request against upstream '{default_branch}'.",
        ]
    elif overlap_files:
        sync_status = "conflict"
        strategy = "manual_conflict_intervention"
        steps = [
            f"git fetch upstream {default_branch}",
            f"git rebase upstream/{default_branch}",
            f"Resolve overlapping file conflicts: {', '.join(overlap_files[:8])}",
            "Re-run Trail Gate assertion-tamper check before force-with-lease push.",
        ]
    else:
        sync_status = "diverged"
        strategy = "rebase_clean"
        steps = [
            f"git fetch upstream {default_branch}",
            f"git rebase upstream/{default_branch}",
            f"git push --force-with-lease origin {default_branch}",
        ]

    return {
        "sync_status": sync_status,
        "ahead_by": ahead_by,
        "behind_by": behind_by,
        "overlap_files": overlap_files,
        "strategy": strategy,
        "action_steps": steps,
    }


def classify_commits_for_release(commit_subjects: Sequence[str], *, current_tag: str = "v1.0.0") -> dict[str, Any]:
    """Group Conventional Commits into changelog buckets and recommend the next SemVer release tag."""
    buckets: dict[str, list[str]] = defaultdict(list)
    has_breaking = False
    has_feat = False
    for subj in commit_subjects:
        clean = (subj or "").strip()
        if not clean:
            continue
        match = CONVENTIONAL_COMMIT_RE.fullmatch(clean)
        if not match:
            if "BREAKING CHANGE" in clean.upper():
                has_breaking = True
                buckets["breaking"].append(clean)
            else:
                buckets["other"].append(clean)
            continue
        ctype = match.group("type")
        bang = bool(match.group("bang"))
        if bang or "BREAKING CHANGE" in clean.upper():
            has_breaking = True
            buckets["breaking"].append(clean)
        elif ctype == "feat":
            has_feat = True
            buckets["feat"].append(clean)
        elif ctype in ("fix", "security", "perf", "refactor", "docs"):
            buckets[ctype].append(clean)
        else:
            buckets["other"].append(clean)

    ver = parse_semver_tag(current_tag)
    if has_breaking:
        next_tag = f"v{ver['major'] + 1}.0.0"
        bump = "major"
    elif has_feat:
        next_tag = f"v{ver['major']}.{ver['minor'] + 1}.0"
        bump = "minor"
    else:
        next_tag = f"v{ver['major']}.{ver['minor']}.{ver['patch'] + 1}"
        bump = "patch"

    return {
        "current_tag": current_tag,
        "recommended_next_tag": next_tag,
        "bump_kind": bump,
        "sections": {k: buckets[k] for k in RELEASE_SECTION_TITLES if buckets.get(k)},
    }


def build_release_notes_markdown(
    *,
    tag_name: str,
    commit_subjects: Sequence[str],
    assets: Sequence[Mapping[str, Any]] = (),
    sbom_uri: str = "",
) -> str:
    """Render deterministic Markdown release notes with SHA-256 asset verification table."""
    grouped = classify_commits_for_release(commit_subjects, current_tag=tag_name)
    lines = [f"# Release {tag_name}", ""]
    for key, title in RELEASE_SECTION_TITLES.items():
        items = grouped["sections"].get(key)
        if not items:
            continue
        lines.append(f"## {title}")
        for entry in items:
            lines.append(f"- {entry}")
        lines.append("")
    if assets:
        lines.append("## Assets & Integrity Digests")
        lines.append("| Asset | Size (bytes) | SHA-256 |")
        lines.append("| --- | ---: | --- |")
        for asset in assets:
            lines.append(f"| `{asset.get('name', 'asset')}` | {asset.get('size_bytes', 0)} | `{str(asset.get('sha256', ''))[:16]}...` |")
        lines.append("")
    if sbom_uri:
        lines.append(f"SBOM Attestation: `{sbom_uri}`")
    return "\n".join(lines).strip() + "\n"


def build_sha256sums_manifest(assets: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
    """Generate canonical SHA256SUMS manifest text and its overall SHA-256 digest."""
    rows: list[str] = []
    for asset in sorted(assets, key=lambda a: str(a.get("name", ""))):
        digest = str(asset.get("sha256", "")).strip().lower()
        name = str(asset.get("name", "")).strip()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise PrWorkflowError(f"Invalid asset SHA-256 digest for '{name}'", status_code=400)
        rows.append(f"{digest}  {name}")
    manifest = ("\n".join(rows) + ("\n" if rows else ""))
    overall = hashlib.sha256(manifest.encode("utf-8")).hexdigest()
    return manifest, overall


def compute_trending_score(
    *,
    star_timestamps: Sequence[datetime],
    fork_count: int = 0,
    recent_pr_merges: int = 0,
    recent_discussions: int = 0,
    ai_readiness_score: float = 0.0,
    days_since_release: float = 30.0,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Rank repositories using time-decayed star velocity, fork/PR momentum, AI-readiness boost, and burst dampening."""
    anchor = now or datetime.now(timezone.utc)
    raw_velocity = compute_trending_velocity(list(star_timestamps), now=anchor, half_life_days=7.0)
    last_24h = 0
    last_7d = 0
    for ts in star_timestamps:
        ts_aware = ts if ts.tzinfo is not None else ts.replace(tzinfo=timezone.utc)
        age_h = (anchor - ts_aware).total_seconds() / 3600.0
        if 0 <= age_h <= 24:
            last_24h += 1
        if 0 <= age_h <= 168:
            last_7d += 1

    # Anti-gaming burst dampening if >80% of all stars arrived inside a single hour window.
    burst_dampener = 1.0
    if len(star_timestamps) >= 10:
        one_hour_stars = sum(
            1
            for ts in star_timestamps
            if abs((anchor - (ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc))).total_seconds()) <= 3600
        )
        if one_hour_stars / len(star_timestamps) > 0.8:
            burst_dampener = 0.55

    fork_bonus = math.log1p(max(0, fork_count)) * 2.1
    pr_bonus = min(8.0, max(0, recent_pr_merges) * 0.9)
    disc_bonus = min(4.0, max(0, recent_discussions) * 0.5)
    ai_bonus = (max(0.0, min(100.0, ai_readiness_score)) / 100.0) * 3.5
    release_freshness = 2.0 * math.exp(-max(0.0, days_since_release) / 21.0)
    total = (raw_velocity * 3.0 * burst_dampener) + fork_bonus + pr_bonus + disc_bonus + ai_bonus + release_freshness
    score = float(Decimal(str(total)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return {
        "trending_score": score,
        "star_velocity_7d": raw_velocity,
        "stars_total": len(star_timestamps),
        "stars_last_24h": last_24h,
        "stars_last_7d": last_7d,
        "burst_dampened": burst_dampener < 1.0,
        "momentum_components": {
            "stars_weighted": round(raw_velocity * 3.0 * burst_dampener, 2),
            "fork_bonus": round(fork_bonus, 2),
            "pr_bonus": round(pr_bonus, 2),
            "discussion_bonus": round(disc_bonus, 2),
            "ai_readiness_bonus": round(ai_bonus, 2),
            "release_freshness": round(release_freshness, 2),
        },
    }


def rank_trending_repositories(
    repo_snapshots: Sequence[Mapping[str, Any]],
    *,
    language: str | None = None,
    limit: int = 20,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Build filtered, ranked Explore trending feed across repositories."""
    lang_filter = language.strip().lower() if language else None
    ranked: list[dict[str, Any]] = []
    for snap in repo_snapshots:
        repo_lang = str(snap.get("language", "")).lower()
        if lang_filter and repo_lang != lang_filter:
            continue
        metrics = compute_trending_score(
            star_timestamps=snap.get("star_timestamps", ()),
            fork_count=int(snap.get("fork_count", 0)),
            recent_pr_merges=int(snap.get("recent_pr_merges", 0)),
            recent_discussions=int(snap.get("recent_discussions", 0)),
            ai_readiness_score=float(snap.get("ai_readiness_score", 0.0)),
            days_since_release=float(snap.get("days_since_release", 30.0)),
            now=now,
        )
        ranked.append(
            {
                "repo_id": snap.get("repo_id"),
                "slug": snap.get("slug"),
                "name": snap.get("name"),
                "description": snap.get("description", ""),
                "language": repo_lang,
                **metrics,
            }
        )
    ranked.sort(key=lambda item: (-item["trending_score"], -item["stars_total"], str(item.get("slug", ""))))
    for pos, item in enumerate(ranked, start=1):
        item["rank"] = pos
    return ranked[: max(1, min(limit, 100))]


def score_discussion_activity(*, upvotes: int, reply_count: int, is_answered: bool, is_pinned: bool) -> float:
    """Compute hotness ranking score for GitHub Discussions threads."""
    base = max(0, upvotes) * 2.0 + max(0, reply_count) * 1.25
    if is_answered:
        base += 3.0
    if is_pinned:
        base += 10.0
    return float(Decimal(str(base)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def apply_pr_review(
    session: Session,
    pr_row: PullRequestRecord,
    *,
    reviewer_login: str,
    verdict: str,
    body: str = "",
    author_login: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Append a structured review, enforce draft/locked/self-review guards, and recompute PR quorum."""
    if pr_row.state in ("merged", "closed"):
        raise PrWorkflowError(f"Cannot review PR '{pr_row.pr_code}' in terminal state '{pr_row.state}'")
    if pr_row.is_locked:
        raise PrWorkflowError(f"PR '{pr_row.pr_code}' is locked against new reviews", status_code=403)
    norm_verdict = (verdict or "").strip().lower()
    if norm_verdict not in ("approved", "changes_requested", "commented", "dismissed"):
        raise PrWorkflowError(f"Unsupported review verdict: {verdict!r}", status_code=400)
    anchor = (now or datetime.now(timezone.utc)).isoformat()
    reviews = list(pr_row.reviews_json or [])
    reviews.append(
        {
            "reviewer": reviewer_login.strip(),
            "state": norm_verdict,
            "body": (body or "").strip()[:1000],
            "submitted_at": anchor,
        }
    )
    pr_row.reviews_json = reviews
    pr_row.comment_count = int(pr_row.comment_count or 0) + (1 if body.strip() else 0)

    trail = session.get(AgentTrail, pr_row.linked_trail_id) if pr_row.linked_trail_id else None
    car = session.get(MergeTrainCar, pr_row.linked_merge_train_car_id) if pr_row.linked_merge_train_car_id else None
    quorum = evaluate_review_quorum(
        author_login=author_login or pr_row.author_id or "",
        reviews=reviews,
        required_approvals=pr_row.required_approvals,
        is_draft=pr_row.is_draft,
        status_checks=pr_row.status_checks_json or [],
        trail_gate_decision=trail.gate_decision if trail else None,
        trail_tamper_count=trail.tamper_count if trail else 0,
        merge_train_status=car.status if car else None,
        merge_method=pr_row.merge_method,
    )
    pr_row.approval_count = quorum["approval_count"]
    pr_row.change_requests_count = quorum["change_requests_count"]
    pr_row.approvers_json = quorum["approvers"]
    pr_row.review_decision = quorum["review_decision"]
    if not pr_row.is_draft and pr_row.state in ("open", "in_review", "approved", "changes_requested"):
        if quorum["review_decision"] == "changes_requested":
            pr_row.state = "changes_requested"
        elif quorum["review_decision"] == "approved":
            pr_row.state = "approved"
        else:
            pr_row.state = "in_review"
    session.flush()
    return quorum


def execute_pr_merge(
    session: Session,
    pr_row: PullRequestRecord,
    *,
    merged_by_id: str | None = None,
    author_login: str = "",
    merge_method: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Enforce full quorum + AgentTrail tamper veto before transitioning a PR to merged."""
    if pr_row.state == "merged":
        raise PrWorkflowError(f"PR '{pr_row.pr_code}' is already merged", status_code=409)
    chosen_method = (merge_method or pr_row.merge_method or "squash").strip().lower()
    trail = session.get(AgentTrail, pr_row.linked_trail_id) if pr_row.linked_trail_id else None
    car = session.get(MergeTrainCar, pr_row.linked_merge_train_car_id) if pr_row.linked_merge_train_car_id else None
    quorum = evaluate_review_quorum(
        author_login=author_login or pr_row.author_id or "",
        reviews=pr_row.reviews_json or [],
        required_approvals=pr_row.required_approvals,
        is_draft=pr_row.is_draft,
        status_checks=pr_row.status_checks_json or [],
        trail_gate_decision=trail.gate_decision if trail else None,
        trail_tamper_count=trail.tamper_count if trail else 0,
        merge_train_status=car.status if car else None,
        merge_method=chosen_method,
    )
    if not quorum["mergeable"]:
        raise PrWorkflowError(
            f"PR '{pr_row.pr_code}' blocked from merge: {', '.join(quorum['blockers'])}",
            status_code=409,
        )
    anchor = now or datetime.now(timezone.utc)
    commit_seed = f"{pr_row.repo_id}:{pr_row.pr_code}:{chosen_method}:{pr_row.head_sha}:{anchor.isoformat()}"
    merge_sha = hashlib.sha1(commit_seed.encode("utf-8"), usedforsecurity=False).hexdigest()
    pr_row.state = transition_pr_state(pr_row.state, "merged")
    pr_row.merge_method = chosen_method
    pr_row.merge_commit_sha = merge_sha
    pr_row.merged_by_id = merged_by_id
    pr_row.merged_at = anchor
    if trail is not None:
        trail.status = "merged"
    session.flush()
    return {
        "pr_code": pr_row.pr_code,
        "state": pr_row.state,
        "merge_method": chosen_method,
        "merge_commit_sha": merge_sha,
        "commit_subject": f"{pr_row.title} (#{pr_row.pr_number})",
        "merged_at": anchor.isoformat(),
    }


def append_discussion_reply(
    session: Session,
    thread: Any,
    *,
    author_label: str,
    body: str,
    mark_as_answer: bool = False,
    answered_by_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Append a reply to a DiscussionThread and optionally mark it as the accepted Q&A answer."""
    if thread.is_locked or thread.state == "locked":
        raise PrWorkflowError(f"Discussion '{thread.discussion_code}' is locked", status_code=403)
    clean_body = (body or "").strip()
    if not clean_body:
        raise PrWorkflowError("Reply body must not be empty", status_code=400)
    anchor = now or datetime.now(timezone.utc)
    replies = list(thread.replies_json or [])
    reply_id = hashlib.sha256(f"{thread.id}:{len(replies) + 1}:{author_label}".encode("utf-8")).hexdigest()[:10]
    entry = {
        "reply_id": reply_id,
        "author": author_label.strip() or "anonymous",
        "body": clean_body[:2000],
        "is_answer": bool(mark_as_answer),
        "created_at": anchor.isoformat(),
    }
    replies.append(entry)
    thread.replies_json = replies
    thread.comment_count = len(replies)
    if mark_as_answer:
        thread.is_answered = True
        thread.answer_body = clean_body[:2000]
        thread.answered_by_id = answered_by_id
        thread.answered_at = anchor
        if thread.state == "open":
            thread.state = transition_discussion_state(thread.state, "answered")
    session.flush()
    return {
        "discussion_code": thread.discussion_code,
        "state": thread.state,
        "is_answered": thread.is_answered,
        "comment_count": thread.comment_count,
        "reply": entry,
    }


def build_repo_trending_snapshots(session: Session, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """Aggregate live ORM counts and timestamps across repositories for Explore trending ranking."""
    from sqlalchemy import select

    from anvilgit_base.db.models import (
        AgentRepoCard,
        DiscussionThread,
        ReleaseRecord,
        RepoFork,
        Repository,
        RepoStar,
    )

    anchor = now or datetime.now(timezone.utc)
    repos = session.execute(select(Repository)).scalars().all()
    snapshots: list[dict[str, Any]] = []
    for repo in repos:
        stars = session.execute(
            select(RepoStar.starred_at).where(RepoStar.repo_id == repo.id, RepoStar.is_active.is_(True))
        ).scalars().all()
        fork_cnt = len(session.execute(select(RepoFork.id).where(RepoFork.source_repo_id == repo.id)).scalars().all())
        merged_prs = len(
            session.execute(
                select(PullRequestRecord.id).where(PullRequestRecord.repo_id == repo.id, PullRequestRecord.state == "merged")
            ).scalars().all()
        )
        disc_cnt = len(session.execute(select(DiscussionThread.id).where(DiscussionThread.repo_id == repo.id)).scalars().all())
        card = session.execute(select(AgentRepoCard).where(AgentRepoCard.repo_id == repo.id)).scalar_one_or_none()
        latest_rel = session.execute(
            select(ReleaseRecord.published_at)
            .where(ReleaseRecord.repo_id == repo.id, ReleaseRecord.published_at.is_not(None))
            .order_by(ReleaseRecord.published_at.desc())
        ).scalars().first()
        days_since = 30.0
        if latest_rel is not None:
            rel_dt = latest_rel if latest_rel.tzinfo is not None else latest_rel.replace(tzinfo=timezone.utc)
            days_since = max(0.0, (anchor - rel_dt).total_seconds() / 86400.0)
        snapshots.append(
            {
                "repo_id": repo.id,
                "slug": repo.slug,
                "name": repo.name,
                "description": repo.description,
                "language": repo.language,
                "star_timestamps": list(stars),
                "fork_count": fork_cnt,
                "recent_pr_merges": merged_prs,
                "recent_discussions": disc_cnt,
                "ai_readiness_score": float(card.ai_readiness_score) if card else 0.0,
                "days_since_release": days_since,
            }
        )
    return snapshots
