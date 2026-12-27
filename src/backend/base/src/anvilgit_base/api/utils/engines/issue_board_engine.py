"""GitLab Issue Board WIP enforcement, Epic rollup, Milestone burndown, dependency graph, and AI auto-triage engine."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.db.models import EpicRecord, IssueBoard, IssueItem, ProjectMilestone
from anvilgit_base.db.models_gitlab import compute_progress_percentage

DEFAULT_BOARD_COLUMNS: tuple[str, ...] = ("backlog", "ready", "in_progress", "in_review", "done")

COLUMN_TO_STATE: dict[str, str] = {
    "backlog": "opened",
    "ready": "opened",
    "in_progress": "in_progress",
    "in_review": "in_review",
    "blocked": "blocked",
    "done": "closed",
}

ISSUE_COLUMN_FSM: dict[str, frozenset[str]] = {
    "backlog": frozenset({"ready", "in_progress", "blocked", "done"}),
    "ready": frozenset({"backlog", "in_progress", "blocked", "done"}),
    "in_progress": frozenset({"ready", "in_review", "blocked", "done"}),
    "in_review": frozenset({"in_progress", "blocked", "done"}),
    "blocked": frozenset({"backlog", "ready", "in_progress", "in_review"}),
    "done": frozenset({"ready", "in_progress", "in_review"}),
}

TRIAGE_SIGNAL_RULES: tuple[tuple[str, tuple[str, ...], str, str, str, int, tuple[str, ...]], ...] = (
    ("security", ("ssrf", "cve", "xss", "sqli", "injection", "secret", "auth bypass", "jwt", "csrf", "tamper"), "incident", "critical", "critical", 5, ("security", "urgent")),
    ("outage", ("outage", "crash", "500", "panic", "deadlock", "data loss", "corrupt", "regression", "downtime"), "incident", "critical", "high", 5, ("incident", "bug")),
    ("performance", ("slow", "latency", "timeout", "memory leak", "n+1", "cpu", "bottleneck", "cache miss"), "issue", "high", "medium", 3, ("performance", "backend")),
    ("bug", ("error", "fail", "broken", "bug", "exception", "traceback", "mismatch", "null", "404"), "issue", "high", "medium", 2, ("bug",)),
    ("ci_devops", ("gitlab-ci", "pipeline", "runner", "merge train", "rebase", "helm", "oci", "docker", "migration", "alembic"), "task", "medium", "medium", 3, ("ci/cd", "infra")),
    ("frontend", ("ui", "ux", "react", "css", "layout", "modal", "kanban", "drawer", "responsive", "tooltip"), "issue", "medium", "low", 2, ("frontend", "ux")),
    ("docs", ("docs", "readme", "wiki", "runbook", "guide", "typo", "changelog", "openapi"), "task", "low", "low", 1, ("documentation",)),
    ("ai_agent", ("agent", "duo", "mcp", "trail", "eval", "prompt", "worktree", "triage"), "objective", "high", "medium", 5, ("ai-agent", "automation")),
)

PRIORITY_WEIGHT: dict[str, int] = {"critical": 4, "high": 3, "medium": 2, "low": 1}


class BoardWipLimitError(ValueError):
    """Raised when moving an issue violates a column WIP limit without override."""


@dataclass(frozen=True)
class WipEvaluation:
    """Result of checking a board column's WIP limit before placing an issue."""

    column: str
    current_count: int
    projected_count: int
    limit: int | None
    allowed: bool
    overridden: bool
    utilization_pct: float
    message: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AutoTriagePrediction:
    """Deterministic multi-signal triage recommendation for an issue."""

    issue_type: str
    priority: str
    severity: str
    suggested_labels: list[str]
    estimated_weight: int
    suggested_board_column: str
    confidence: float
    rationale: str
    matched_signals: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EpicRollupSummary:
    """Aggregated progress snapshot across an epic and its descendant sub-epics."""

    epic_id: str
    epic_code: str
    direct_issue_count: int
    total_issue_count: int
    closed_issue_count: int
    weight_total: int
    completed_weight: int
    progress_pct: float
    child_epic_ids: list[str]
    has_cycle: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _q2(val: Decimal | float | int) -> float:
    return float(Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def check_wip_limit(
    board: IssueBoard,
    target_column: str,
    issues_in_column: int,
    *,
    allow_override: bool = False,
) -> WipEvaluation:
    """Enforce Kanban column WIP cap defined in board.wip_limits_json."""
    col = target_column.strip().lower()
    limits = board.wip_limits_json or {}
    raw_limit = limits.get(col)
    projected = max(0, issues_in_column) + 1
    if raw_limit is None or int(raw_limit) <= 0:
        return WipEvaluation(col, issues_in_column, projected, None, True, False, 0.0, f"Column '{col}' has no WIP cap.")
    limit = int(raw_limit)
    util = _q2((Decimal(projected) * Decimal("100")) / Decimal(limit))
    if projected <= limit:
        return WipEvaluation(col, issues_in_column, projected, limit, True, False, util, f"Within WIP limit ({projected}/{limit}).")
    if allow_override:
        return WipEvaluation(col, issues_in_column, projected, limit, True, True, util, f"WIP limit exceeded ({projected}/{limit}); override accepted.")
    return WipEvaluation(col, issues_in_column, projected, limit, False, False, util, f"Column '{col}' exceeds WIP limit ({projected}/{limit}).")


def validate_board_move(current_column: str, target_column: str, board_columns: Sequence[str] | None = None) -> None:
    """Validate that a column transition respects allowed columns and FSM rules."""
    cols = tuple(c.strip().lower() for c in (board_columns or DEFAULT_BOARD_COLUMNS))
    src = (current_column or "backlog").strip().lower()
    dst = (target_column or "").strip().lower()
    if dst not in cols:
        raise BoardWipLimitError(f"Column '{dst}' is not defined on board {list(cols)}")
    if src == dst:
        return
    allowed = ISSUE_COLUMN_FSM.get(src)
    if allowed is not None and dst not in allowed:
        raise BoardWipLimitError(f"Illegal board column move: '{src}' -> '{dst}'")


def auto_triage_issue(
    title: str,
    description: str = "",
    existing_labels: Sequence[str] = (),
) -> AutoTriagePrediction:
    """Classify issue type, priority, severity, labels, weight, and column from content signals."""
    text = f"{title or ''}\n{description or ''}".lower()
    matched_rules: list[str] = []
    matched_tokens: list[str] = []
    label_set = {lbl.strip().lower() for lbl in existing_labels if lbl and lbl.strip()}
    best_priority = "low"
    best_severity = "low"
    best_type = "issue"
    max_weight = 1

    for rule_name, keywords, i_type, prio, sev, weight, labels in TRIAGE_SIGNAL_RULES:
        hits = [kw for kw in keywords if re.search(rf"\b{re.escape(kw)}\b", text)]
        if not hits:
            continue
        matched_rules.append(rule_name)
        matched_tokens.extend(hits[:3])
        label_set.update(labels)
        if PRIORITY_WEIGHT[prio] > PRIORITY_WEIGHT[best_priority]:
            best_priority = prio
            best_type = i_type
        if PRIORITY_WEIGHT[sev] > PRIORITY_WEIGHT[best_severity]:
            best_severity = sev
        max_weight = max(max_weight, weight)

    if len(description or "") > 400:
        max_weight = min(13, max_weight + 2)
    elif "refactor" in text or "architecture" in text:
        max_weight = min(13, max_weight + 3)

    if not matched_rules:
        return AutoTriagePrediction(
            issue_type="issue",
            priority="medium",
            severity="low",
            suggested_labels=sorted(label_set or {"needs-triage"}),
            estimated_weight=2,
            suggested_board_column="backlog",
            confidence=0.42,
            rationale="No high-signal domain keywords detected; routed to backlog for human triage.",
            matched_signals=[],
        )

    confidence = min(0.96, round(0.54 + 0.08 * len(matched_rules) + 0.04 * len(matched_tokens), 2))
    suggested_col = "ready" if best_priority in ("critical", "high") else "backlog"
    if "blocked" in text:
        suggested_col = "blocked"
    rationale = (
        f"Matched {len(matched_rules)} rule(s) [{', '.join(matched_rules)}] via signals "
        f"[{', '.join(sorted(set(matched_tokens)))}]; assigned priority={best_priority}, weight={max_weight}."
    )
    return AutoTriagePrediction(
        issue_type=best_type,
        priority=best_priority,
        severity=best_severity,
        suggested_labels=sorted(label_set),
        estimated_weight=max_weight,
        suggested_board_column=suggested_col,
        confidence=confidence,
        rationale=rationale,
        matched_signals=sorted(set(matched_tokens)),
    )


def compute_epic_tree_rollup(
    epic_id: str,
    epics: Sequence[EpicRecord],
    issues: Sequence[IssueItem],
) -> EpicRollupSummary:
    """Compute cycle-safe hierarchical weight and issue completion across sub-epics."""
    epic_map = {e.id: e for e in epics}
    if epic_id not in epic_map:
        raise KeyError(f"Epic not found: {epic_id}")
    children_map: dict[str, list[str]] = defaultdict(list)
    for ep in epics:
        if ep.parent_epic_id:
            children_map[ep.parent_epic_id].append(ep.id)

    visited: set[str] = set()
    has_cycle = False
    stack = [epic_id]
    while stack:
        current = stack.pop()
        if current in visited:
            has_cycle = True
            continue
        visited.add(current)
        for child_id in children_map.get(current, ()):
            if child_id in visited:
                has_cycle = True
            else:
                stack.append(child_id)

    direct_issues = [i for i in issues if i.epic_id == epic_id]
    scoped_issues = [i for i in issues if i.epic_id in visited]
    closed_issues = [i for i in scoped_issues if i.state == "closed" or i.board_column == "done"]
    weight_total = sum(max(0, int(i.weight or 0)) for i in scoped_issues)
    completed_weight = sum(max(0, int(i.weight or 0)) for i in closed_issues)
    pct = compute_progress_percentage(completed_weight, weight_total) if weight_total > 0 else compute_progress_percentage(len(closed_issues), len(scoped_issues))
    target = epic_map[epic_id]
    return EpicRollupSummary(
        epic_id=target.id,
        epic_code=target.epic_code,
        direct_issue_count=len(direct_issues),
        total_issue_count=len(scoped_issues),
        closed_issue_count=len(closed_issues),
        weight_total=weight_total,
        completed_weight=completed_weight,
        progress_pct=pct,
        child_epic_ids=sorted(children_map.get(epic_id, ())),
        has_cycle=has_cycle,
    )


def build_milestone_burndown(
    milestone: ProjectMilestone,
    issues: Sequence[IssueItem],
    *,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    """Generate ideal vs actual daily burndown series, velocity, and risk assessment."""
    now = as_of or datetime.now(timezone.utc)
    start = milestone.start_date or (now - timedelta(days=14))
    end = milestone.due_date or (start + timedelta(days=14))
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    total_days = max(1, (end.date() - start.date()).days)

    total_issues = len(issues)
    closed_issues = [i for i in issues if i.state == "closed" or i.board_column == "done"]
    total_weight = sum(max(0, int(i.weight or 0)) for i in issues)
    completed_weight = sum(max(0, int(i.weight or 0)) for i in closed_issues)
    remaining_weight = max(0, total_weight - completed_weight)

    closed_by_day: Counter[Any] = Counter()
    scope_added_after_start = 0
    for issue in issues:
        if issue.created_at is not None:
            c_dt = issue.created_at if issue.created_at.tzinfo else issue.created_at.replace(tzinfo=timezone.utc)
            if c_dt.date() > start.date():
                scope_added_after_start += max(0, int(issue.weight or 0))
        if issue.closed_at is not None:
            cl_dt = issue.closed_at if issue.closed_at.tzinfo else issue.closed_at.replace(tzinfo=timezone.utc)
            closed_by_day[cl_dt.date()] += max(0, int(issue.weight or 0))

    series: list[dict[str, Any]] = []
    cum_closed = 0
    for day_idx in range(total_days + 1):
        cursor_date = (start + timedelta(days=day_idx)).date()
        ideal_dec = Decimal(total_weight) * (Decimal(total_days - day_idx) / Decimal(total_days))
        ideal = float(ideal_dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        actual: float | None = None
        if cursor_date <= now.date():
            cum_closed += sum(v for d, v in closed_by_day.items() if (day_idx == 0 and d <= cursor_date) or (day_idx > 0 and d == cursor_date))
            actual = float(max(0, total_weight - cum_closed))
        series.append(
            {
                "day": day_idx,
                "date": cursor_date.isoformat(),
                "ideal_remaining_weight": ideal,
                "actual_remaining_weight": actual,
            }
        )

    elapsed_days = max(1, min(total_days, (now.date() - start.date()).days))
    velocity = _q2(Decimal(completed_weight) / Decimal(elapsed_days))
    days_left = max(0, (end.date() - now.date()).days)
    projected_days_to_done = float((Decimal(remaining_weight) / Decimal(str(velocity))).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if velocity > 0 else None
    at_risk = (remaining_weight > 0 and days_left == 0) or (projected_days_to_done is not None and projected_days_to_done > days_left)

    return {
        "milestone_id": milestone.id,
        "milestone_code": milestone.milestone_code,
        "total_issues": total_issues,
        "closed_issues": len(closed_issues),
        "total_weight": total_weight,
        "completed_weight": completed_weight,
        "remaining_weight": remaining_weight,
        "scope_creep_weight": scope_added_after_start,
        "progress_pct": compute_progress_percentage(completed_weight, total_weight),
        "velocity_weight_per_day": velocity,
        "days_remaining": days_left,
        "projected_days_to_complete": projected_days_to_done,
        "at_risk": at_risk,
        "series": series,
    }


def compute_label_and_weight_rollups(issues: Sequence[IssueItem]) -> dict[str, Any]:
    """Aggregate issue counts and weights by label, column, priority, type, and assignee."""
    by_label: dict[str, dict[str, int]] = {}
    by_column: dict[str, dict[str, int]] = {}
    by_priority: dict[str, int] = {}
    by_type: dict[str, int] = {}
    by_assignee: dict[str, dict[str, int]] = {}

    for issue in issues:
        w = max(0, int(issue.weight or 0))
        col = issue.board_column or "backlog"
        by_column.setdefault(col, {"count": 0, "weight": 0})
        by_column[col]["count"] += 1
        by_column[col]["weight"] += w
        by_priority[issue.priority] = by_priority.get(issue.priority, 0) + 1
        by_type[issue.issue_type] = by_type.get(issue.issue_type, 0) + 1
        assignee_key = issue.assignee_id or "unassigned"
        by_assignee.setdefault(assignee_key, {"count": 0, "weight": 0})
        by_assignee[assignee_key]["count"] += 1
        by_assignee[assignee_key]["weight"] += w
        for label in issue.labels_json or []:
            key = str(label).strip().lower()
            if not key:
                continue
            by_label.setdefault(key, {"count": 0, "weight": 0})
            by_label[key]["count"] += 1
            by_label[key]["weight"] += w

    return {
        "total_issues": len(issues),
        "total_weight": sum(max(0, int(i.weight or 0)) for i in issues),
        "by_label": by_label,
        "by_column": by_column,
        "by_priority": by_priority,
        "by_type": by_type,
        "by_assignee": by_assignee,
    }


def detect_blocker_cycles(issues: Sequence[IssueItem]) -> list[list[str]]:
    """Detect circular `blocked_by_codes_json` dependencies among issues."""
    graph: dict[str, list[str]] = {i.issue_code: list(i.blocked_by_codes_json or []) for i in issues}
    visiting: set[str] = set()
    visited: set[str] = set()
    cycles: list[list[str]] = []

    def _dfs(node: str, trail: list[str]) -> None:
        visiting.add(node)
        for dep in graph.get(node, ()):
            if dep not in graph:
                continue
            if dep in visiting:
                idx = trail.index(dep) if dep in trail else 0
                cycles.append([*trail[idx:], dep])
            elif dep not in visited:
                _dfs(dep, [*trail, dep])
        visiting.discard(node)
        visited.add(node)

    for code in sorted(graph.keys()):
        if code not in visited:
            _dfs(code, [code])
    return cycles


def find_stale_issues(issues: Sequence[IssueItem], *, stale_after_days: int = 14, now: datetime | None = None) -> list[dict[str, Any]]:
    """Identify open issues exceeding inactivity SLA threshold."""
    ref_time = now or datetime.now(timezone.utc)
    cutoff = ref_time - timedelta(days=max(1, stale_after_days))
    stale: list[dict[str, Any]] = []
    for issue in issues:
        if issue.state == "closed" or issue.board_column == "done":
            continue
        updated = issue.updated_at or issue.created_at or ref_time
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        if updated < cutoff:
            age_days = (ref_time - updated).days
            stale.append({"issue_code": issue.issue_code, "title": issue.title, "board_column": issue.board_column, "age_days": age_days, "priority": issue.priority})
    return sorted(stale, key=lambda r: r["age_days"], reverse=True)


def move_issue_on_board(
    session: Session,
    *,
    board_id: str,
    issue_id: str,
    target_column: str,
    allow_wip_override: bool = False,
) -> tuple[IssueItem, WipEvaluation]:
    """Move an issue across Kanban columns enforcing FSM transitions and WIP caps."""
    board = session.get(IssueBoard, board_id)
    if board is None:
        raise KeyError(f"IssueBoard not found: {board_id}")
    issue = session.get(IssueItem, issue_id)
    if issue is None:
        raise KeyError(f"IssueItem not found: {issue_id}")
    dst = target_column.strip().lower()
    validate_board_move(issue.board_column, dst, board.columns_json)
    if issue.board_column == dst:
        current_count = int(
            session.execute(
                select(IssueItem).where(IssueItem.board_id == board.id, IssueItem.board_column == dst)
            ).scalars().all().__len__()
        )
        return issue, WipEvaluation(dst, current_count, current_count, (board.wip_limits_json or {}).get(dst), True, False, 0.0, "No column change.")

    in_col = list(
        session.execute(
            select(IssueItem).where(IssueItem.board_id == board.id, IssueItem.board_column == dst, IssueItem.id != issue.id)
        ).scalars().all()
    )
    verdict = check_wip_limit(board, dst, len(in_col), allow_override=allow_wip_override)
    if not verdict.allowed:
        raise BoardWipLimitError(verdict.message)

    issue.board_id = board.id
    issue.board_column = dst
    issue.state = COLUMN_TO_STATE.get(dst, issue.state)
    issue.closed_at = datetime.now(timezone.utc) if dst == "done" else None
    session.flush()
    return issue, verdict


def recompute_epic_rollup(session: Session, epic_id: str) -> EpicRollupSummary:
    """Recompute and persist rollup counters on an EpicRecord from live issues."""
    epic = session.get(EpicRecord, epic_id)
    if epic is None:
        raise KeyError(f"EpicRecord not found: {epic_id}")
    all_epics = list(session.execute(select(EpicRecord).where(EpicRecord.org_id == epic.org_id)).scalars().all())
    all_issues = list(session.execute(select(IssueItem).where(IssueItem.org_id == epic.org_id)).scalars().all())
    summary = compute_epic_tree_rollup(epic_id, all_epics, all_issues)
    epic.issue_count = summary.total_issue_count
    epic.closed_issue_count = summary.closed_issue_count
    epic.weight_total = summary.weight_total
    epic.completed_weight = summary.completed_weight
    epic.progress_pct = summary.progress_pct
    session.flush()
    return summary


def compute_milestone_burndown(session: Session, milestone_id: str, *, persist_snapshot: bool = True) -> dict[str, Any]:
    """Load milestone issues, compute burndown metrics, and optionally persist snapshot."""
    milestone = session.get(ProjectMilestone, milestone_id)
    if milestone is None:
        raise KeyError(f"ProjectMilestone not found: {milestone_id}")
    issues = list(session.execute(select(IssueItem).where(IssueItem.milestone_id == milestone.id)).scalars().all())
    report = build_milestone_burndown(milestone, issues)
    if persist_snapshot:
        milestone.total_issues = report["total_issues"]
        milestone.closed_issues = report["closed_issues"]
        milestone.total_weight = report["total_weight"]
        milestone.completed_weight = report["completed_weight"]
        milestone.burndown_snapshot_json = report["series"]
        session.flush()
    return report


def triage_and_update_issue(session: Session, issue_id: str, *, apply_changes: bool = True) -> AutoTriagePrediction:
    """Execute deterministic AI auto-triage on an IssueItem and persist prediction metadata."""
    issue = session.get(IssueItem, issue_id)
    if issue is None:
        raise KeyError(f"IssueItem not found: {issue_id}")
    prediction = auto_triage_issue(issue.title, issue.description, issue.labels_json or [])
    if apply_changes:
        issue.issue_type = prediction.issue_type
        issue.priority = prediction.priority
        issue.severity = prediction.severity
        issue.labels_json = prediction.suggested_labels
        issue.weight = prediction.estimated_weight
        issue.triage_confidence = prediction.confidence
        issue.triage_rationale = prediction.rationale
        if issue.board_column == "backlog" and prediction.suggested_board_column != "backlog":
            issue.board_column = prediction.suggested_board_column
        session.flush()
    return prediction
