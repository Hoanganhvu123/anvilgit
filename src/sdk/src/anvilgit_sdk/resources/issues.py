"""Typed synchronous SDK resource for AnvilGit /api/v1/issues and planning siblings."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from ..pagination import Page
from .base import (
    BaseSyncResource,
    BulkOperationReport,
    ExportArtifact,
    FilterBuilder,
    ValidationReport,
    coerce_bool,
    coerce_float,
    coerce_int,
    coerce_str_list,
    compact_dict,
    encode_path_segment,
    normalize_query_params,
)

IssueType = Literal["issue", "incident", "task", "test_case", "objective"]
IssueState = Literal["opened", "in_progress", "in_review", "blocked", "closed"]
IssuePriority = Literal["low", "medium", "high", "critical"]
EpicStatus = Literal["open", "in_progress", "blocked", "closed"]
MilestoneState = Literal["active", "closed", "planned"]

_BOARDS_PREFIX = "/api/v1/issue-boards"
_EPICS_PREFIX = "/api/v1/epics"
_MILESTONES_PREFIX = "/api/v1/project-milestones"

ISSUE_TRANSITIONS: dict[str, frozenset[str]] = {
    "opened": frozenset({"in_progress", "in_review", "blocked", "closed"}),
    "in_progress": frozenset({"opened", "in_review", "blocked", "closed"}),
    "in_review": frozenset({"in_progress", "blocked", "closed"}),
    "blocked": frozenset({"opened", "in_progress", "closed"}),
    "closed": frozenset({"opened"}),
}
EPIC_TRANSITIONS: dict[str, frozenset[str]] = {
    "open": frozenset({"in_progress", "blocked", "closed"}),
    "in_progress": frozenset({"open", "blocked", "closed"}),
    "blocked": frozenset({"open", "in_progress", "closed"}),
    "closed": frozenset({"open"}),
}
MILESTONE_TRANSITIONS: dict[str, frozenset[str]] = {
    "planned": frozenset({"active", "closed"}),
    "active": frozenset({"closed", "planned"}),
    "closed": frozenset({"active"}),
}
_PRIORITY_MULTIPLIERS: dict[str, int] = {"low": 1, "medium": 2, "high": 4, "critical": 8}
_INCIDENT_TERMS = frozenset({"outage", "sev0", "sev1", "incident", "panic", "crash", "downtime", "regression"})
_SECURITY_TERMS = frozenset({"cve", "ssrf", "xss", "sqli", "auth", "token", "secret", "vulnerability", "idor"})
_PERF_TERMS = frozenset({"latency", "timeout", "memory", "leak", "slow", "bottleneck", "cpu", "deadlock"})
_DOCS_TERMS = frozenset({"docs", "readme", "changelog", "guide", "typo", "tutorial", "spec"})


@dataclass(slots=True)
class IssueRecord:
    """Typed planning issue mapped from /api/v1/issues responses."""

    id: str
    issue_code: str = ""
    issue_iid: int = 0
    repo_id: str = ""
    board_id: str = ""
    epic_id: str = ""
    milestone_id: str = ""
    linked_trail_id: str = ""
    title: str = ""
    issue_type: str = "issue"
    state: str = "opened"
    board_column: str = "backlog"
    priority: str = "medium"
    severity: str = "medium"
    weight: int = 1
    priority_score: int = 2
    labels: list[str] = field(default_factory=list)
    blocked_by_codes: list[str] = field(default_factory=list)
    is_blocked: bool = False
    triage_confidence: float = 0.0
    time_estimate_sec: int = 0
    time_spent_sec: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_open(self) -> bool:
        return self.state != "closed"

    @property
    def time_overrun_sec(self) -> int:
        return max(0, self.time_spent_sec - self.time_estimate_sec) if self.time_estimate_sec > 0 else 0

    @property
    def next_states(self) -> tuple[str, ...]:
        return tuple(sorted(ISSUE_TRANSITIONS.get(self.state, frozenset())))

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> IssueRecord:
        weight = coerce_int(data.get("weight"), 1)
        priority = str(data.get("priority") or "medium")
        blocked_codes = coerce_str_list(data.get("blocked_by_codes_json"))
        return cls(
            id=str(data.get("id") or ""),
            issue_code=str(data.get("issue_code") or ""),
            issue_iid=coerce_int(data.get("issue_iid"), 0),
            repo_id=str(data.get("repo_id") or ""),
            board_id=str(data.get("board_id") or ""),
            epic_id=str(data.get("epic_id") or ""),
            milestone_id=str(data.get("milestone_id") or ""),
            linked_trail_id=str(data.get("linked_trail_id") or ""),
            title=str(data.get("title") or ""),
            issue_type=str(data.get("issue_type") or "issue"),
            state=str(data.get("state") or "opened"),
            board_column=str(data.get("board_column") or "backlog"),
            priority=priority,
            severity=str(data.get("severity") or "medium"),
            weight=weight,
            priority_score=coerce_int(data.get("priority_score"), compute_issue_priority_score(priority, weight)),
            labels=coerce_str_list(data.get("labels_json")),
            blocked_by_codes=blocked_codes,
            is_blocked=coerce_bool(data.get("is_blocked"), bool(blocked_codes)),
            triage_confidence=coerce_float(data.get("triage_confidence"), 0.0),
            time_estimate_sec=coerce_int(data.get("time_estimate_sec"), 0),
            time_spent_sec=coerce_int(data.get("time_spent_sec"), 0),
            raw=dict(data),
        )


@dataclass(slots=True)
class IssueBoardRecord:
    """Typed Kanban board definition from /api/v1/issue-boards."""

    id: str
    board_code: str = ""
    repo_id: str = ""
    milestone_id: str = ""
    name: str = ""
    columns: list[str] = field(default_factory=list)
    wip_limits: dict[str, int] = field(default_factory=dict)
    is_default: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def total_wip_cap(self) -> int:
        return sum(max(0, int(v)) for v in self.wip_limits.values())

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> IssueBoardRecord:
        raw_limits = data.get("wip_limits_json")
        limits = {str(k): coerce_int(v, 0) for k, v in raw_limits.items()} if isinstance(raw_limits, Mapping) else {}
        return cls(
            id=str(data.get("id") or ""),
            board_code=str(data.get("board_code") or ""),
            repo_id=str(data.get("repo_id") or ""),
            milestone_id=str(data.get("milestone_id") or ""),
            name=str(data.get("name") or ""),
            columns=coerce_str_list(data.get("columns_json")),
            wip_limits=limits,
            is_default=coerce_bool(data.get("is_default"), False),
            raw=dict(data),
        )


@dataclass(slots=True)
class EpicRecordModel:
    """Typed Epic rollup model from /api/v1/epics."""

    id: str
    epic_code: str = ""
    parent_epic_id: str = ""
    title: str = ""
    status: str = "open"
    weight_total: int = 0
    completed_weight: int = 0
    issue_count: int = 0
    closed_issue_count: int = 0
    progress_pct: float = 0.0
    overdue: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def remaining_weight(self) -> int:
        return max(0, self.weight_total - self.completed_weight)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> EpicRecordModel:
        total_w = coerce_int(data.get("weight_total"), 0)
        done_w = coerce_int(data.get("completed_weight"), 0)
        pct = coerce_float(data.get("progress_pct"), _decimal_pct(done_w, total_w))
        return cls(
            id=str(data.get("id") or ""),
            epic_code=str(data.get("epic_code") or ""),
            parent_epic_id=str(data.get("parent_epic_id") or ""),
            title=str(data.get("title") or ""),
            status=str(data.get("status") or "open"),
            weight_total=total_w,
            completed_weight=done_w,
            issue_count=coerce_int(data.get("issue_count"), 0),
            closed_issue_count=coerce_int(data.get("closed_issue_count"), 0),
            progress_pct=pct,
            overdue=coerce_bool(data.get("overdue"), False),
            raw=dict(data),
        )


@dataclass(slots=True)
class MilestoneRecordModel:
    """Typed milestone delivery tracker from /api/v1/project-milestones."""

    id: str
    milestone_code: str = ""
    repo_id: str = ""
    title: str = ""
    state: str = "active"
    total_issues: int = 0
    closed_issues: int = 0
    total_weight: int = 0
    completed_weight: int = 0
    days_remaining: int | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def weight_progress_pct(self) -> float:
        return _decimal_pct(self.completed_weight, self.total_weight)

    @property
    def issue_progress_pct(self) -> float:
        return _decimal_pct(self.closed_issues, self.total_issues)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> MilestoneRecordModel:
        days_raw = data.get("days_remaining")
        return cls(
            id=str(data.get("id") or ""),
            milestone_code=str(data.get("milestone_code") or ""),
            repo_id=str(data.get("repo_id") or ""),
            title=str(data.get("title") or ""),
            state=str(data.get("state") or "active"),
            total_issues=coerce_int(data.get("total_issues"), 0),
            closed_issues=coerce_int(data.get("closed_issues"), 0),
            total_weight=coerce_int(data.get("total_weight"), 0),
            completed_weight=coerce_int(data.get("completed_weight"), 0),
            days_remaining=coerce_int(days_raw) if days_raw is not None else None,
            raw=dict(data),
        )


def _decimal_pct(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    ratio = (Decimal(max(0, numerator)) * Decimal(100)) / Decimal(denominator)
    return float(ratio.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def compute_issue_priority_score(priority: str, weight: int) -> int:
    """Calculate scheduling weight multiplied by priority severity tier."""
    return max(0, int(weight)) * _PRIORITY_MULTIPLIERS.get(priority.lower().strip(), 2)


def can_move_issue_state(current: str, target: str) -> bool:
    """Check whether IssueItem FSM permits transitioning current -> target."""
    return current == target or target in ISSUE_TRANSITIONS.get(current, frozenset())


def can_move_epic_status(current: str, target: str) -> bool:
    """Check whether EpicRecord FSM permits transitioning current -> target."""
    return current == target or target in EPIC_TRANSITIONS.get(current, frozenset())


def can_move_milestone_state(current: str, target: str) -> bool:
    """Check whether ProjectMilestone FSM permits transitioning current -> target."""
    return current == target or target in MILESTONE_TRANSITIONS.get(current, frozenset())


def detect_local_blocker_cycles(issues: Sequence[IssueRecord]) -> list[list[str]]:
    """Find directed blocker dependency cycles across issue codes using DFS coloring."""
    graph: dict[str, list[str]] = defaultdict(list)
    known = {item.issue_code for item in issues if item.issue_code}
    for item in issues:
        if item.issue_code:
            graph[item.issue_code] = [dep for dep in item.blocked_by_codes if dep in known]
    state: dict[str, int] = {}
    stack: list[str] = []
    cycles: list[list[str]] = []
    for node in sorted(known):
        if state.get(node, 0) != 0:
            continue
        _dfs_blocker(node, graph, state, stack, cycles)
    return cycles


def _dfs_blocker(
    node: str,
    graph: Mapping[str, list[str]],
    state: dict[str, int],
    stack: list[str],
    cycles: list[list[str]],
) -> None:
    state[node] = 1
    stack.append(node)
    for nxt in graph.get(node, ()):
        color = state.get(nxt, 0)
        if color == 0:
            _dfs_blocker(nxt, graph, state, stack, cycles)
        elif color == 1 and nxt in stack:
            start = stack.index(nxt)
            cycles.append(stack[start:] + [nxt])
    stack.pop()
    state[node] = 2


def evaluate_board_wip_overflow(board: IssueBoardRecord, issues: Sequence[IssueRecord]) -> dict[str, Any]:
    """Compute column occupancy and WIP limit violations for a Kanban board."""
    counts: Counter[str] = Counter()
    weights: Counter[str] = Counter()
    for issue in issues:
        if issue.state != "closed":
            counts[issue.board_column] += 1
            weights[issue.board_column] += issue.weight
    warnings: list[dict[str, Any]] = []
    columns_summary: list[dict[str, Any]] = []
    for col in board.columns or sorted(counts.keys()):
        limit = board.wip_limits.get(col, 0)
        occupied = counts.get(col, 0)
        exceeded = limit > 0 and occupied > limit
        if exceeded:
            warnings.append({"column": col, "count": occupied, "wip_limit": limit, "overflow": occupied - limit})
        columns_summary.append({"column": col, "count": occupied, "weight": weights.get(col, 0), "wip_limit": limit, "exceeded": exceeded})
    return {"board_id": board.id, "columns": columns_summary, "overflow_warnings": warnings, "healthy": not warnings}


def rollup_epic_weights(epics: Sequence[EpicRecordModel], issues: Sequence[IssueRecord]) -> dict[str, dict[str, Any]]:
    """Aggregate issue weights recursively across parent-child epic trees safely."""
    children: dict[str, list[str]] = defaultdict(list)
    direct: dict[str, list[IssueRecord]] = defaultdict(list)
    epic_ids = {ep.id for ep in epics}
    for ep in epics:
        if ep.parent_epic_id in epic_ids and ep.parent_epic_id != ep.id:
            children[ep.parent_epic_id].append(ep.id)
    for item in issues:
        if item.epic_id in epic_ids:
            direct[item.epic_id].append(item)
    output: dict[str, dict[str, Any]] = {}
    for ep in epics:
        seen: set[str] = set()
        queue = deque([ep.id])
        total_w = done_w = count = closed = 0
        while queue:
            curr = queue.popleft()
            if curr in seen:
                continue
            seen.add(curr)
            for row in direct.get(curr, ()):
                total_w += row.weight
                count += 1
                if row.state == "closed":
                    done_w += row.weight
                    closed += 1
            queue.extend(children.get(curr, ()))
        output[ep.id] = {
            "epic_code": ep.epic_code,
            "total_weight": total_w,
            "completed_weight": done_w,
            "issue_count": count,
            "closed_issue_count": closed,
            "progress_pct": _decimal_pct(done_w, total_w),
        }
    return output


def compute_milestone_burndown_curve(total_weight: int, completed_weight: int, *, sprint_days: int = 10) -> list[dict[str, Any]]:
    """Generate ideal vs remaining weight curve points for sprint burndown charts."""
    days = max(2, min(60, int(sprint_days)))
    total_d = Decimal(max(0, total_weight))
    remaining_now = max(0, total_weight - completed_weight)
    curve: list[dict[str, Any]] = []
    for day in range(days + 1):
        ideal = total_d * Decimal(days - day) / Decimal(days)
        projected = Decimal(total_weight) - (Decimal(completed_weight) * Decimal(day) / Decimal(days))
        curve.append(
            {
                "day": day,
                "ideal_remaining": float(ideal.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)),
                "projected_remaining": float(max(Decimal(0), projected).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)),
                "current_remaining": remaining_now if day == days else None,
            }
        )
    return curve


def classify_issue_triage_heuristic(title: str, description: str = "") -> dict[str, Any]:
    """Predict issue type, priority, labels, and confidence locally before server triage."""
    tokens = set(f"{title} {description}".lower().replace("-", " ").replace("_", " ").split())
    labels: list[str] = []
    issue_type = "issue"
    priority = "medium"
    hits = 0
    if tokens & _INCIDENT_TERMS:
        issue_type, priority = "incident", "critical"
        labels.append("incident")
        hits += len(tokens & _INCIDENT_TERMS)
    if tokens & _SECURITY_TERMS:
        labels.append("security")
        priority = "critical" if priority == "critical" else "high"
        hits += len(tokens & _SECURITY_TERMS)
    if tokens & _PERF_TERMS:
        labels.append("performance")
        priority = "high" if priority == "medium" else priority
        hits += len(tokens & _PERF_TERMS)
    if tokens & _DOCS_TERMS and not labels:
        issue_type, priority = "task", "low"
        labels.append("documentation")
        hits += len(tokens & _DOCS_TERMS)
    confidence = min(0.95, round(0.45 + hits * 0.12, 2))
    return {"issue_type": issue_type, "priority": priority, "labels": sorted(set(labels)), "confidence": confidence}


def _planning_paging_params(page: int, page_size: int, extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    safe_size = max(1, min(200, int(page_size)))
    safe_page = max(1, int(page))
    merged = FilterBuilder(extra).paginate(page=safe_page, page_size=safe_size).build()
    merged["limit"] = safe_size
    merged["offset"] = (safe_page - 1) * safe_size
    return merged


def _build_sibling_url(prefix: str, item_id: str | None = None, action: str = "") -> str:
    base = prefix.rstrip("/")
    if item_id is None:
        return f"{base}/{action.lstrip('/')}" if action else base
    seg = encode_path_segment(item_id, label="planning_id")
    tail = f"/{action.lstrip('/')}" if action else ""
    return f"{base}/{seg}{tail}"


class IssuesResource(BaseSyncResource[IssueRecord]):
    """Synchronous client for /api/v1/issues plus boards, epics, and project milestones."""

    resource_path = "/api/v1/issues"
    resource_name = "issue"
    model_factory = staticmethod(IssueRecord.from_payload)

    def _sibling_call(
        self,
        method: Literal["GET", "POST", "PATCH", "DELETE"],
        prefix: str,
        *,
        item_id: str | None = None,
        action: str = "",
        params: Mapping[str, Any] | None = None,
        body: Mapping[str, Any] | None = None,
    ) -> Any:
        url = _build_sibling_url(prefix, item_id=item_id, action=action)
        return self._transport.request(
            method,
            url,
            params=normalize_query_params(params),
            json_body=dict(body) if body is not None else None,
        )

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        board_id: str | None = None,
        epic_id: str | None = None,
        milestone_id: str | None = None,
        state: str | None = None,
        priority: str | None = None,
        issue_type: str | None = None,
        board_column: str | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List issues with filtering by repo, board, epic, milestone, state, or priority."""
        params = _planning_paging_params(
            page,
            page_size,
            FilterBuilder()
            .eq("repo_id", repo_id)
            .eq("board_id", board_id)
            .eq("epic_id", epic_id)
            .eq("milestone_id", milestone_id)
            .eq("state", state)
            .eq("priority", priority)
            .eq("issue_type", issue_type)
            .eq("board_column", board_column)
            .search(query)
            .build(),
        )
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def iter_all(self, *, page_size: int = 100, repo_id: str | None = None, state: str | None = None) -> list[IssueRecord]:
        """Iterate all matching issues and return typed IssueRecord instances."""
        filters = compact_dict({"repo_id": repo_id, "state": state})
        return [IssueRecord.from_payload(row) for row in self._iter_raw_all(page_size=page_size, params=filters)]

    def get(self, issue_id: str) -> dict[str, Any]:
        """Fetch raw issue payload by UUID."""
        return self._expect_dict(self._get_item(issue_id))

    def get_typed(self, issue_id: str) -> IssueRecord:
        """Fetch issue decoded into IssueRecord."""
        return IssueRecord.from_payload(self.get(issue_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Create an issue (minimal {} supported)."""
        return self._expect_dict(self._post("", body=dict(payload or {})))

    def update(self, issue_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable fields on an issue."""
        return self._expect_dict(self._patch_item(issue_id, "", body=dict(changes)))

    def delete(self, issue_id: str) -> dict[str, Any]:
        """Delete an issue record by UUID."""
        return self._expect_dict(self._delete_item(issue_id))

    def stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Retrieve aggregate issue counts and weight totals."""
        return self._expect_dict(self._get("stats", params=compact_dict({"repo_id": repo_id})))

    def export(self, *, fmt: Literal["csv", "json", "jsonl"] = "csv", repo_id: str | None = None) -> ExportArtifact:
        """Download OWASP-safe CSV or JSON issue export."""
        return self._export_artifact("export", fmt=fmt, params=compact_dict({"format": fmt, "repo_id": repo_id}))

    def bulk_state(
        self,
        issue_ids: Sequence[str],
        target_state: IssueState,
        *,
        dry_run: bool = False,
        force: bool = False,
    ) -> BulkOperationReport:
        """Transition multiple issues simultaneously via /api/v1/issues/bulk-state."""
        body = {"issue_ids": list(issue_ids), "target_state": target_state, "dry_run": dry_run, "force": force}
        return self._bulk_post("bulk-state", "issue_bulk_state", body, requested_count=len(issue_ids))

    def validate_blocker_cycles(self, *, repo_id: str | None = None) -> ValidationReport:
        """Detect cyclic blocked_by dependencies on the server."""
        raw = self._expect_dict(self._get("validate-blocker-cycles", params=compact_dict({"repo_id": repo_id})))
        return ValidationReport.from_payload("issue_blockers", raw)

    def stale(self, *, days: int = 14, repo_id: str | None = None) -> dict[str, Any]:
        """Fetch open issues inactive beyond the specified threshold in days."""
        return self._expect_dict(self._get("stale", params=compact_dict({"days": max(1, days), "repo_id": repo_id})))

    def triage(
        self,
        issue_id: str,
        *,
        title: str = "",
        description: str = "",
        existing_labels: Sequence[str] = (),
        apply_changes: bool = False,
    ) -> dict[str, Any]:
        """Run AI auto-triage classification on an issue."""
        body = {"title": title, "description": description, "existing_labels": list(existing_labels), "apply_changes": apply_changes}
        return self._expect_dict(self._post_item(issue_id, "triage", body=body))

    def move_board(
        self,
        issue_id: str,
        target_column: str,
        *,
        board_id: str | None = None,
        allow_wip_override: bool = False,
    ) -> dict[str, Any]:
        """Move an issue across Kanban board columns with WIP limit enforcement."""
        body = compact_dict({"board_id": board_id, "target_column": target_column, "allow_wip_override": allow_wip_override})
        return self._expect_dict(self._post_item(issue_id, "move-board", body=body))

    def transition(
        self,
        issue_id: str,
        target_state: IssueState,
        *,
        current_state: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """Advance an issue through the strict IssueState lifecycle."""
        if current_state and not force and not can_move_issue_state(current_state, target_state):
            raise ValueError(f"Illegal issue transition: {current_state!r} -> {target_state!r}")
        return self._expect_dict(self._post_item(issue_id, "transition", body={"target_state": target_state, "state": target_state, "force": force}))

    def close(self, issue_id: str) -> dict[str, Any]:
        """Close an issue via /api/v1/issues/{id}/close."""
        return self._expect_dict(self._post_item(issue_id, "close", body={}))

    def reopen(self, issue_id: str) -> dict[str, Any]:
        """Reopen a closed issue via /api/v1/issues/{id}/reopen."""
        return self._expect_dict(self._post_item(issue_id, "reopen", body={}))

    def list_boards(self, *, repo_id: str | None = None, page: int = 1, page_size: int = 50) -> dict[str, Any]:
        """List Kanban issue boards from /api/v1/issue-boards."""
        return self._expect_dict(self._sibling_call("GET", _BOARDS_PREFIX, params=_planning_paging_params(page, page_size, {"repo_id": repo_id})))

    def get_board(self, board_id: str) -> IssueBoardRecord:
        """Fetch an IssueBoard decoded as IssueBoardRecord."""
        return IssueBoardRecord.from_payload(self._expect_dict(self._sibling_call("GET", _BOARDS_PREFIX, item_id=board_id)))

    def create_board(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Create a Kanban issue board."""
        return self._expect_dict(self._sibling_call("POST", _BOARDS_PREFIX, body=dict(payload or {})))

    def update_board(self, board_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable fields on an issue board."""
        return self._expect_dict(self._sibling_call("PATCH", _BOARDS_PREFIX, item_id=board_id, body=dict(changes)))

    def delete_board(self, board_id: str) -> dict[str, Any]:
        """Delete a Kanban issue board."""
        return self._expect_dict(self._sibling_call("DELETE", _BOARDS_PREFIX, item_id=board_id))

    def boards_stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Retrieve aggregate board metrics."""
        return self._expect_dict(self._sibling_call("GET", _BOARDS_PREFIX, action="stats", params=compact_dict({"repo_id": repo_id})))

    def export_boards(self, *, fmt: Literal["csv", "json"] = "csv") -> Any:
        """Export issue boards via /api/v1/issue-boards/export."""
        return self._sibling_call("GET", _BOARDS_PREFIX, action="export", params={"format": fmt})

    def get_board_kanban(self, board_id: str) -> dict[str, Any]:
        """Fetch column-grouped Kanban snapshot with WIP overflow warnings."""
        return self._expect_dict(self._sibling_call("GET", _BOARDS_PREFIX, item_id=board_id, action="kanban"))

    def move_on_board(self, board_id: str, issue_id: str, target_column: str, *, allow_wip_override: bool = False) -> dict[str, Any]:
        """Move an issue onto a target column within the specified board."""
        body = {"issue_id": issue_id, "target_column": target_column, "allow_wip_override": allow_wip_override}
        return self._expect_dict(self._sibling_call("POST", _BOARDS_PREFIX, item_id=board_id, action="move", body=body))

    def check_board_wip(self, board_id: str, target_column: str, *, allow_wip_override: bool = False) -> dict[str, Any]:
        """Dry-check whether inserting another issue exceeds the column WIP cap."""
        body = {"target_column": target_column, "allow_wip_override": allow_wip_override}
        return self._expect_dict(self._sibling_call("POST", _BOARDS_PREFIX, item_id=board_id, action="wip-check", body=body))

    def board_labels_rollup(self, board_id: str) -> dict[str, Any]:
        """Fetch label and weight rollup metrics across a board."""
        return self._expect_dict(self._sibling_call("GET", _BOARDS_PREFIX, item_id=board_id, action="labels-rollup"))

    def list_epics(self, *, org_id: str | None = None, status: str | None = None, page: int = 1, page_size: int = 50) -> dict[str, Any]:
        """List epics from /api/v1/epics."""
        extra = compact_dict({"org_id": org_id, "status": status})
        return self._expect_dict(self._sibling_call("GET", _EPICS_PREFIX, params=_planning_paging_params(page, page_size, extra)))

    def get_epic(self, epic_id: str) -> EpicRecordModel:
        """Fetch an epic decoded as EpicRecordModel."""
        return EpicRecordModel.from_payload(self._expect_dict(self._sibling_call("GET", _EPICS_PREFIX, item_id=epic_id)))

    def create_epic(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Create an epic record."""
        return self._expect_dict(self._sibling_call("POST", _EPICS_PREFIX, body=dict(payload or {})))

    def update_epic(self, epic_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable fields on an epic."""
        return self._expect_dict(self._sibling_call("PATCH", _EPICS_PREFIX, item_id=epic_id, body=dict(changes)))

    def delete_epic(self, epic_id: str) -> dict[str, Any]:
        """Delete an epic record."""
        return self._expect_dict(self._sibling_call("DELETE", _EPICS_PREFIX, item_id=epic_id))

    def epics_stats(self, *, org_id: str | None = None) -> dict[str, Any]:
        """Fetch aggregate epic metrics."""
        return self._expect_dict(self._sibling_call("GET", _EPICS_PREFIX, action="stats", params=compact_dict({"org_id": org_id})))

    def export_epics(self, *, fmt: Literal["csv", "json"] = "csv") -> Any:
        """Export epics via /api/v1/epics/export."""
        return self._sibling_call("GET", _EPICS_PREFIX, action="export", params={"format": fmt})

    def epic_rollup(self, epic_id: str) -> dict[str, Any]:
        """Recompute weight and issue completion rollup for an epic subtree."""
        return self._expect_dict(self._sibling_call("GET", _EPICS_PREFIX, item_id=epic_id, action="rollup"))

    def epic_issues(self, epic_id: str) -> dict[str, Any]:
        """List issues directly linked to an epic."""
        return self._expect_dict(self._sibling_call("GET", _EPICS_PREFIX, item_id=epic_id, action="issues"))

    def epic_tree(self, epic_id: str) -> dict[str, Any]:
        """Fetch nested parent-child epic hierarchy tree."""
        return self._expect_dict(self._sibling_call("GET", _EPICS_PREFIX, item_id=epic_id, action="tree"))

    def transition_epic(self, epic_id: str, target_status: EpicStatus, *, current_status: str | None = None, force: bool = False) -> dict[str, Any]:
        """Advance an epic through EpicStatus FSM."""
        if current_status and not force and not can_move_epic_status(current_status, target_status):
            raise ValueError(f"Illegal epic transition: {current_status!r} -> {target_status!r}")
        return self._expect_dict(self._sibling_call("POST", _EPICS_PREFIX, item_id=epic_id, action="transition", body={"status": target_status, "target_status": target_status, "force": force}))

    def list_milestones(self, *, repo_id: str | None = None, state: str | None = None, page: int = 1, page_size: int = 50) -> dict[str, Any]:
        """List project milestones from /api/v1/project-milestones."""
        extra = compact_dict({"repo_id": repo_id, "state": state})
        return self._expect_dict(self._sibling_call("GET", _MILESTONES_PREFIX, params=_planning_paging_params(page, page_size, extra)))

    def get_milestone(self, milestone_id: str) -> MilestoneRecordModel:
        """Fetch a milestone decoded as MilestoneRecordModel."""
        return MilestoneRecordModel.from_payload(self._expect_dict(self._sibling_call("GET", _MILESTONES_PREFIX, item_id=milestone_id)))

    def create_milestone(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Create a project milestone."""
        return self._expect_dict(self._sibling_call("POST", _MILESTONES_PREFIX, body=dict(payload or {})))

    def update_milestone(self, milestone_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable fields on a project milestone."""
        return self._expect_dict(self._sibling_call("PATCH", _MILESTONES_PREFIX, item_id=milestone_id, body=dict(changes)))

    def delete_milestone(self, milestone_id: str) -> dict[str, Any]:
        """Delete a project milestone."""
        return self._expect_dict(self._sibling_call("DELETE", _MILESTONES_PREFIX, item_id=milestone_id))

    def milestones_stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Fetch aggregate milestone metrics."""
        return self._expect_dict(self._sibling_call("GET", _MILESTONES_PREFIX, action="stats", params=compact_dict({"repo_id": repo_id})))

    def export_milestones(self, *, fmt: Literal["csv", "json"] = "csv") -> Any:
        """Export project milestones via /api/v1/project-milestones/export."""
        return self._sibling_call("GET", _MILESTONES_PREFIX, action="export", params={"format": fmt})

    def milestone_burndown(self, milestone_id: str) -> dict[str, Any]:
        """Compute ideal vs actual burndown metrics for a milestone."""
        return self._expect_dict(self._sibling_call("GET", _MILESTONES_PREFIX, item_id=milestone_id, action="burndown"))

    def milestone_issues(self, milestone_id: str) -> dict[str, Any]:
        """Fetch issues assigned to a milestone."""
        return self._expect_dict(self._sibling_call("GET", _MILESTONES_PREFIX, item_id=milestone_id, action="issues"))

    def transition_milestone(self, milestone_id: str, target_state: MilestoneState, *, current_state: str | None = None, force: bool = False) -> dict[str, Any]:
        """Transition a project milestone across planned/active/closed states."""
        if current_state and not force and not can_move_milestone_state(current_state, target_state):
            raise ValueError(f"Illegal milestone transition: {current_state!r} -> {target_state!r}")
        return self._expect_dict(self._sibling_call("POST", _MILESTONES_PREFIX, item_id=milestone_id, action="transition", body={"state": target_state, "target_state": target_state, "force": force}))


__all__ = [
    "EPIC_TRANSITIONS",
    "ISSUE_TRANSITIONS",
    "MILESTONE_TRANSITIONS",
    "EpicRecordModel",
    "EpicStatus",
    "IssueBoardRecord",
    "IssuePriority",
    "IssueRecord",
    "IssueState",
    "IssueType",
    "IssuesResource",
    "MilestoneRecordModel",
    "MilestoneState",
    "can_move_epic_status",
    "can_move_issue_state",
    "can_move_milestone_state",
    "classify_issue_triage_heuristic",
    "compute_issue_priority_score",
    "compute_milestone_burndown_curve",
    "detect_local_blocker_cycles",
    "evaluate_board_wip_overflow",
    "rollup_epic_weights",
]
