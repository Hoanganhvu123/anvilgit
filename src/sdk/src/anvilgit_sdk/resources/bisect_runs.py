"""Typed synchronous SDK resource for AnvilGit /api/v1/bisect-runs endpoints."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from ..exceptions import AnvilGitBisectError
from ..pagination import Page
from .base import (
    BaseSyncResource,
    BulkOperationReport,
    ExportArtifact,
    FilterBuilder,
    coerce_int,
    compact_dict,
)

BisectState = Literal["queued", "running", "culprit_found", "inconclusive", "aborted"]


@dataclass(slots=True)
class BisectStepEntry:
    """Single recorded step within a binary bisection run."""

    step: int
    left: list[str] = field(default_factory=list)
    right: list[str] = field(default_factory=list)
    left_ok: bool | None = None
    right_ok: bool | None = None

    @classmethod
    def from_payload(cls, idx: int, data: Mapping[str, Any]) -> BisectStepEntry:
        raw_left = data.get("left")
        raw_right = data.get("right")
        left_list = [str(x) for x in raw_left] if isinstance(raw_left, list) else ([str(raw_left)] if raw_left is not None else [])
        right_list = [str(x) for x in raw_right] if isinstance(raw_right, list) else ([str(raw_right)] if raw_right is not None else [])
        return cls(
            step=coerce_int(data.get("step"), idx),
            left=left_list,
            right=right_list,
            left_ok=data.get("left_ok") if isinstance(data.get("left_ok"), bool) else None,
            right_ok=data.get("right_ok") if isinstance(data.get("right_ok"), bool) else None,
        )


@dataclass(slots=True)
class BisectRunRecord:
    """Typed model representing a speculative batch binary bisection run."""

    id: str
    batch_id: str = ""
    status: str = "queued"
    culprit_item_id: str | None = None
    steps_taken: int = 0
    candidate_ids: list[str] = field(default_factory=list)
    steps: list[BisectStepEntry] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_resolved(self) -> bool:
        return self.status == "culprit_found" and self.culprit_item_id is not None

    @property
    def theoretical_max_steps(self) -> int:
        n = len(self.candidate_ids)
        return math.ceil(math.log2(n)) if n > 1 else 0

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> BisectRunRecord:
        culprit = data.get("culprit_item_id") or data.get("culprit_trail_id") or data.get("culprit_id")
        cands = [str(c) for c in (data.get("candidate_ids") or data.get("candidates") or [])]
        raw_steps = data.get("steps_json") or data.get("steps") or []
        steps = [
            BisectStepEntry.from_payload(idx + 1, item)
            for idx, item in enumerate(raw_steps)
            if isinstance(item, Mapping)
        ]
        return cls(
            id=str(data.get("id") or ""),
            batch_id=str(data.get("batch_id") or ""),
            status=str(data.get("status") or "queued"),
            culprit_item_id=str(culprit) if culprit is not None else None,
            steps_taken=coerce_int(data.get("steps_taken"), len(steps)),
            candidate_ids=cands,
            steps=steps,
            raw=dict(data),
        )


def split_midpoint_window(candidates: Sequence[str]) -> tuple[list[str], list[str]]:
    """Split an ordered candidate list into balanced [left, right] halves."""
    items = list(candidates)
    if len(items) <= 1:
        return items, []
    mid = (len(items) + 1) // 2
    return items[:mid], items[mid:]


def run_local_binary_bisect(
    candidates: Sequence[str],
    oracle: Callable[[Sequence[str]], bool],
) -> dict[str, Any]:
    """Execute deterministic client-side binary bisection using a pass/fail oracle."""
    window = list(candidates)
    if not window:
        raise AnvilGitBisectError("Cannot bisect an empty candidate list", code="EMPTY_BISECT_WINDOW")
    trace: list[dict[str, Any]] = []
    step_num = 0
    while len(window) > 1:
        step_num += 1
        left, right = split_midpoint_window(window)
        left_ok = bool(oracle(left))
        right_ok = bool(oracle(right))
        trace.append(
            {
                "step": step_num,
                "left": left,
                "right": right,
                "left_ok": left_ok,
                "right_ok": right_ok,
            }
        )
        if not left_ok and right_ok:
            window = left
        elif left_ok and not right_ok:
            window = right
        elif not left_ok and not right_ok:
            window = left
        else:
            return {
                "status": "inconclusive",
                "culprit": None,
                "steps_taken": step_num,
                "trace": trace,
            }
    return {
        "status": "culprit_found",
        "culprit": window[0],
        "steps_taken": step_num,
        "trace": trace,
    }


def compute_bisect_efficiency(total_candidates: int, steps_taken: int) -> dict[str, Any]:
    """Compare realized step count against linear scan and log2 optimal bound."""
    n = max(1, int(total_candidates))
    optimal = math.ceil(math.log2(n)) if n > 1 else 0
    saved = max(0, n - steps_taken)
    ratio = round(steps_taken / n, 4) if n else 0.0
    return {
        "candidates": n,
        "steps_taken": steps_taken,
        "optimal_log2_steps": optimal,
        "runs_saved_vs_linear": saved,
        "step_ratio": ratio,
    }


class BisectRunsResource(BaseSyncResource[BisectRunRecord]):
    """Typed client for speculative merge batch binary bisection and culprit isolation."""

    resource_path = "/api/v1/bisect-runs"
    resource_name = "bisect_run"
    model_factory = staticmethod(BisectRunRecord.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        batch_id: str | None = None,
        status: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List bisect runs filtered by batch ID or FSM status."""
        params = FilterBuilder().eq("batch_id", batch_id).eq("status", status).build()
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def active(self) -> list[dict[str, Any]]:
        """Fetch currently executing bisect runs."""
        return self._expect_list(self._get("active"))

    def culprits(self) -> list[dict[str, Any]]:
        """Fetch isolated culprits discovered across bisect runs."""
        return self._expect_list(self._get("culprits"))

    def efficiency(self) -> dict[str, Any]:
        """Fetch bisect efficiency KPIs comparing log2 vs linear scans."""
        return self._expect_dict(self._get("efficiency"))

    def get(self, bisect_id: str) -> dict[str, Any]:
        """Fetch raw bisect run payload by UUID."""
        return self._expect_dict(self._get_item(bisect_id))

    def get_typed(self, bisect_id: str) -> BisectRunRecord:
        """Fetch typed BisectRunRecord by UUID."""
        return BisectRunRecord.from_payload(self.get(bisect_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Create a new binary bisection run."""
        return self._expect_dict(self._post("", body=dict(payload or {})))

    def update(self, bisect_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable metadata on a bisect run."""
        return self._expect_dict(self._patch_item(bisect_id, "", body=dict(changes)))

    def delete(self, bisect_id: str) -> dict[str, Any]:
        """Delete a bisect run record."""
        return self._expect_dict(self._delete_item(bisect_id))

    def stats(self) -> dict[str, Any]:
        """Fetch aggregate bisect metrics."""
        return self._expect_dict(self._get("stats"))

    def auto_run(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Create and automatically drive a bisection run to completion."""
        return self._expect_dict(self._post("auto-run", body=dict(payload)))

    def compute_midpoint(self, candidates: Sequence[str] | int) -> dict[str, Any]:
        """Ask the server for the next [left, right] midpoint split."""
        body: dict[str, Any] = {"candidates": list(candidates)} if not isinstance(candidates, int) else {"size": candidates}
        return self._expect_dict(self._post("compute-midpoint", body=body))

    def simulate(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Simulate a single-culprit binary bisection."""
        return self._expect_dict(self._post("simulate", body=dict(payload)))

    def simulate_multi(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Simulate multi-culprit bisection isolation."""
        return self._expect_dict(self._post("simulate-multi", body=dict(payload)))

    def step(
        self,
        bisect_id: str,
        *,
        left_ok: bool | None = None,
        right_ok: bool | None = None,
        verdict: str | None = None,
    ) -> dict[str, Any]:
        """Advance a running bisect by submitting the next oracle probe outcome."""
        body = compact_dict({"left_ok": left_ok, "right_ok": right_ok, "verdict": verdict})
        return self._expect_dict(self._post_item(bisect_id, "step", body=body))

    def auto_complete(self, bisect_id: str, *, culprit_index: int | None = None) -> dict[str, Any]:
        """Auto-complete remaining bisect steps to isolate the culprit."""
        return self._expect_dict(
            self._post_item(bisect_id, "auto-complete", body=compact_dict({"culprit_index": culprit_index}))
        )

    def eject_culprit(self, bisect_id: str, *, reason: str = "bisect_isolated") -> dict[str, Any]:
        """Eject the isolated culprit item from its merge batch."""
        return self._expect_dict(self._post_item(bisect_id, "eject-culprit", body={"reason": reason}))

    def mark_inconclusive(self, bisect_id: str, *, reason: str = "flaky_signal") -> dict[str, Any]:
        """Transition a bisect run to inconclusive when signals flake."""
        return self._expect_dict(self._post_item(bisect_id, "mark-inconclusive", body={"reason": reason}))

    def abort(self, bisect_id: str, *, reason: str = "operator_abort") -> dict[str, Any]:
        """Abort an in-progress bisect run."""
        return self._expect_dict(self._post_item(bisect_id, "abort", body={"reason": reason}))

    def audit(self, bisect_id: str) -> list[dict[str, Any]]:
        """Retrieve audit log events for a bisect run."""
        return self._expect_list(self._get_item(bisect_id, "audit"))

    def candidates(self, bisect_id: str) -> dict[str, Any]:
        """Retrieve remaining suspect candidate entries."""
        return self._expect_dict(self._get_item(bisect_id, "candidates"))

    def trace(self, bisect_id: str) -> dict[str, Any]:
        """Retrieve full step-by-step bisect decision trace."""
        return self._expect_dict(self._get_item(bisect_id, "trace"))

    def bulk_abort(self, bisect_ids: Sequence[str], *, reason: str = "bulk_abort") -> BulkOperationReport:
        """Abort multiple bisect runs in one call."""
        body = {"bisect_ids": list(bisect_ids), "reason": reason}
        return self._bulk_post("bulk-abort", "bisect_bulk_abort", body, requested_count=len(bisect_ids))

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        """Export bisect runs via /api/v1/bisect-runs/export."""
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        """Download OWASP-safe CSV export of bisect runs."""
        return self._export_artifact("export.csv", fmt="csv")

    def summarize_trace(self, bisect_id: str) -> dict[str, Any]:
        """Inspect a persisted run and report realized vs theoretical log2 step count."""
        run = self.get_typed(bisect_id)
        eff = compute_bisect_efficiency(len(run.candidate_ids) or max(1, run.steps_taken), run.steps_taken)
        return {
            "bisect_id": run.id,
            "status": run.status,
            "culprit_item_id": run.culprit_item_id,
            "step_count": len(run.steps),
            **eff,
        }


def reconstruct_remaining_window(run: BisectRunRecord) -> list[str]:
    window = list(run.candidate_ids)
    for step in run.steps:
        if step.left_ok is False and step.right_ok is True and step.left:
            window = list(step.left)
        elif step.left_ok is True and step.right_ok is False and step.right:
            window = list(step.right)
        elif step.left_ok is False and step.right_ok is False and step.left:
            window = list(step.left)
    return window


def run_multi_culprit_bisect(
    candidates: Sequence[str],
    oracle: Callable[[Sequence[str]], bool],
    *,
    max_culprits: int = 3,
) -> dict[str, Any]:
    remaining = list(candidates)
    culprits: list[str] = []
    total_steps = 0
    while remaining and len(culprits) < max(1, int(max_culprits)):
        if oracle(remaining):
            break
        res = run_local_binary_bisect(remaining, oracle)
        total_steps += int(res["steps_taken"])
        if res["status"] != "culprit_found" or res["culprit"] is None:
            return {
                "culprits": culprits,
                "clean_candidates": remaining,
                "total_steps": total_steps,
                "stopped_reason": "inconclusive",
            }
        bad = str(res["culprit"])
        culprits.append(bad)
        remaining = [c for c in remaining if c != bad]
    return {
        "culprits": culprits,
        "clean_candidates": remaining,
        "total_steps": total_steps,
        "stopped_reason": "isolated_all" if not culprits or (remaining and oracle(remaining)) else "limit_reached",
    }


def evaluate_flaky_bisect_confidence(
    replications: Sequence[bool],
    *,
    min_trials: int = 3,
) -> dict[str, Any]:
    trials = list(replications)
    if not trials:
        return {"confidence": 0.0, "verdict": "unknown", "flaky": False, "trials": 0}
    pass_count = sum(1 for t in trials if t)
    fail_count = len(trials) - pass_count
    majority = max(pass_count, fail_count)
    confidence = round(majority / len(trials), 4)
    flaky = pass_count > 0 and fail_count > 0
    if len(trials) < min_trials:
        verdict = "insufficient_trials"
    elif pass_count == len(trials):
        verdict = "stable_pass"
    elif fail_count == len(trials):
        verdict = "stable_fail"
    else:
        verdict = "flaky"
    return {
        "confidence": confidence,
        "verdict": verdict,
        "flaky": flaky,
        "trials": len(trials),
        "pass_count": pass_count,
        "fail_count": fail_count,
    }


def compare_bisect_strategies(batch_sizes: Sequence[int]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for size in batch_sizes:
        n = max(1, int(size))
        bisect_steps = math.ceil(math.log2(n)) if n > 1 else 0
        linear_avg = round((n + 1) / 2.0, 2)
        rows.append(
            {
                "batch_size": n,
                "binary_worst_steps": bisect_steps,
                "linear_avg_steps": linear_avg,
                "speedup_factor": round(linear_avg / max(1, bisect_steps), 2) if bisect_steps else 1.0,
            }
        )
    return rows


def format_bisect_trace_markdown(run: BisectRunRecord) -> str:
    lines = [
        f"### Bisect Run `{run.id}` (`{run.status}`)",
        f"- Batch: `{run.batch_id}` | Candidates: {len(run.candidate_ids)} | Steps: {run.steps_taken}",
    ]
    if run.culprit_item_id:
        lines.append(f"- Culprit: `{run.culprit_item_id}`")
    for step in run.steps:
        l_mark = "PASS" if step.left_ok else ("FAIL" if step.left_ok is False else "?")
        r_mark = "PASS" if step.right_ok else ("FAIL" if step.right_ok is False else "?")
        lines.append(f"  - Step {step.step}: left({len(step.left)})={l_mark} | right({len(step.right)})={r_mark}")
    return "\n".join(lines)


def classify_bisect_outcome_metrics(runs: Sequence[BisectRunRecord]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    step_totals: list[int] = []
    for run in runs:
        counts[run.status] = counts.get(run.status, 0) + 1
        step_totals.append(run.steps_taken)
    avg_steps = round(sum(step_totals) / len(step_totals), 2) if step_totals else 0.0
    found = counts.get("culprit_found", 0)
    return {
        "total_runs": len(runs),
        "by_status": counts,
        "resolution_rate": round(found / len(runs), 4) if runs else 0.0,
        "avg_steps_taken": avg_steps,
        "max_steps_taken": max(step_totals, default=0),
    }


def validate_bisect_candidates(candidates: Sequence[str]) -> tuple[bool, list[str]]:
    errs: list[str] = []
    cleaned = [str(c).strip() for c in candidates if str(c).strip()]
    if len(cleaned) < 2:
        errs.append("At least 2 candidate IDs are required for bisection")
    if len(cleaned) != len(set(cleaned)):
        errs.append("Duplicate candidate IDs detected in bisect window")
    return (not errs, errs)


def build_culprit_ejection_plan(run: BisectRunRecord) -> dict[str, Any]:
    if not run.is_resolved or not run.culprit_item_id:
        return {"ready": False, "reason": "no_isolated_culprit", "requeue_ids": []}
    requeue = [cid for cid in run.candidate_ids if cid != run.culprit_item_id]
    return {
        "ready": True,
        "batch_id": run.batch_id,
        "eject_id": run.culprit_item_id,
        "requeue_ids": requeue,
        "steps_used": run.steps_taken,
    }


def detect_stalled_bisect_runs(runs: Sequence[BisectRunRecord]) -> list[str]:
    stalled: list[str] = []
    for run in runs:
        cap = max(1, run.theoretical_max_steps + 2) if run.candidate_ids else 10
        if run.status in {"queued", "running"} and run.steps_taken >= cap:
            stalled.append(run.id)
    return stalled


def suggest_next_probe_halves(run: BisectRunRecord) -> dict[str, list[str]]:
    remaining = reconstruct_remaining_window(run)
    left, right = split_midpoint_window(remaining)
    return {"remaining": remaining, "left": left, "right": right}


def simulate_bisect_ci_savings(
    batch_sizes: Sequence[int],
    *,
    minutes_per_run: float = 4.0,
) -> dict[str, Any]:
    linear_minutes = 0.0
    binary_minutes = 0.0
    details: list[dict[str, Any]] = []
    for size in batch_sizes:
        n = max(1, int(size))
        lin_runs = n
        bin_runs = math.ceil(math.log2(n)) * 2 if n > 1 else 1
        linear_minutes += lin_runs * minutes_per_run
        binary_minutes += bin_runs * minutes_per_run
        details.append({"batch_size": n, "linear_runs": lin_runs, "binary_runs": bin_runs})
    saved = max(0.0, linear_minutes - binary_minutes)
    return {
        "batches": len(details),
        "linear_total_minutes": round(linear_minutes, 1),
        "binary_total_minutes": round(binary_minutes, 1),
        "minutes_saved": round(saved, 1),
        "savings_pct": round((saved / linear_minutes) * 100.0, 2) if linear_minutes else 0.0,
        "details": details,
    }


def validate_step_probe_outcome(left_ok: bool | None, right_ok: bool | None) -> tuple[bool, str]:
    if left_ok is None and right_ok is None:
        return False, "At least one half verdict (left_ok or right_ok) is required"
    if left_ok is True and right_ok is True:
        return True, "both_pass_possible_flake_or_interaction"
    if left_ok is False and right_ok is False:
        return True, "both_fail_multiple_culprits"
    if left_ok is False or right_ok is False:
        return True, "single_half_isolated"
    return True, "partial_signal"


def rank_repeat_culprits(runs: Sequence[BisectRunRecord]) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for run in runs:
        if run.culprit_item_id:
            counts[run.culprit_item_id] = counts.get(run.culprit_item_id, 0) + 1
    rows = [{"culprit_item_id": cid, "occurrences": cnt} for cid, cnt in counts.items()]
    rows.sort(key=lambda r: (-r["occurrences"], r["culprit_item_id"]))
    return rows


def build_bisect_summary_card(run: BisectRunRecord) -> dict[str, Any]:
    remaining = reconstruct_remaining_window(run)
    eff = compute_bisect_efficiency(len(run.candidate_ids) or 1, run.steps_taken)
    return {
        "bisect_id": run.id,
        "batch_id": run.batch_id,
        "status": run.status,
        "culprit_item_id": run.culprit_item_id,
        "remaining_candidates": remaining,
        "efficiency": eff,
        "is_terminal": run.status in {"culprit_found", "inconclusive", "aborted"},
    }


def partition_runs_by_outcome(runs: Sequence[BisectRunRecord]) -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = {"resolved": [], "active": [], "inconclusive": [], "aborted": []}
    for run in runs:
        if run.status == "culprit_found":
            buckets["resolved"].append(run.id)
        elif run.status in {"queued", "running"}:
            buckets["active"].append(run.id)
        elif run.status == "inconclusive":
            buckets["inconclusive"].append(run.id)
        else:
            buckets["aborted"].append(run.id)
    return buckets


def compute_window_shrink_ratios(run: BisectRunRecord) -> list[float]:
    ratios: list[float] = []
    prev_size = max(1, len(run.candidate_ids))
    for step in run.steps:
        next_size = len(step.left) if step.left_ok is False else (len(step.right) if step.right_ok is False else prev_size)
        ratios.append(round(next_size / max(1, prev_size), 4))
        prev_size = max(1, next_size)
    return ratios


def generate_bisect_audit_digest(run: BisectRunRecord) -> str:
    import hashlib
    import json

    canonical = json.dumps(
        {
            "id": run.id,
            "batch_id": run.batch_id,
            "status": run.status,
            "culprit": run.culprit_item_id,
            "steps_taken": run.steps_taken,
            "candidates": run.candidate_ids,
        },
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()
