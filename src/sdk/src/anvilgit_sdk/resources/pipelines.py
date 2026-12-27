"""Typed synchronous SDK resource for AnvilGit /api/v1/pipelines endpoints."""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from ..pagination import Page
from .base import (
    BaseSyncResource,
    BulkOperationReport,
    ExportArtifact,
    FilterBuilder,
    coerce_float,
    coerce_int,
    compact_dict,
)

PipelineTier = Literal["stack-fast", "merge-queue", "nightly"]
PipelineState = Literal["queued", "running", "passed", "failed", "cancelled", "retried"]


@dataclass(slots=True)
class PipelineRunRecord:
    """Typed model representing a selective DAG CI pipeline execution."""

    id: str
    repo_id: str = ""
    tier: str = "stack-fast"
    status: str = "queued"
    commit_sha: str = ""
    branch_name: str = ""
    duration_seconds: float = 0.0
    estimated_cost_usd: float = 0.0
    stage_count: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_terminal(self) -> bool:
        return self.status in {"passed", "failed", "cancelled"}

    @property
    def is_fast_tier(self) -> bool:
        return self.tier == "stack-fast"

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> PipelineRunRecord:
        return cls(
            id=str(data.get("id") or ""),
            repo_id=str(data.get("repo_id") or ""),
            tier=str(data.get("tier") or data.get("mode") or "stack-fast"),
            status=str(data.get("status") or "queued"),
            commit_sha=str(data.get("commit_sha") or ""),
            branch_name=str(data.get("branch_name") or ""),
            duration_seconds=coerce_float(data.get("duration_seconds", data.get("duration")), 0.0),
            estimated_cost_usd=coerce_float(data.get("estimated_cost_usd", data.get("cost_usd")), 0.0),
            stage_count=coerce_int(data.get("stage_count"), 0),
            raw=dict(data),
        )


def classify_selective_tier(changed_files: Sequence[str]) -> str:
    """Classify local changed paths into 'stack-fast' vs 'merge-queue' CI tier."""
    high_risk_prefixes = (
        "migrations/",
        "infra/",
        "security/",
        "auth/",
        "src/backend/base/src/anvilgit_base/db/",
        "src/backend/base/src/anvilgit_base/security",
    )
    high_risk_names = ("pyproject.toml", "package.json", "alembic.ini", "dockerfile", "lock")
    for raw_path in changed_files:
        norm = str(raw_path).replace("\\", "/").lstrip("./").lower()
        if any(norm.startswith(pfx.lower()) for pfx in high_risk_prefixes):
            return "merge-queue"
        base = norm.rsplit("/", 1)[-1]
        if any(marker in base for marker in high_risk_names):
            return "merge-queue"
    return "stack-fast"


def validate_dag_acyclic(nodes: Sequence[str], edges: Sequence[tuple[str, str]]) -> tuple[bool, list[list[str]]]:
    """Compute Kahn topological layers locally to detect DAG cycles before submission."""
    node_set = list(dict.fromkeys(nodes))
    valid_nodes = set(node_set)
    indegree: dict[str, int] = {n: 0 for n in node_set}
    children: dict[str, list[str]] = {n: [] for n in node_set}
    for src, dst in edges:
        if src not in valid_nodes or dst not in valid_nodes:
            return False, []
        children[src].append(dst)
        indegree[dst] += 1
    queue: deque[str] = deque(sorted(n for n, deg in indegree.items() if deg == 0))
    layers: list[list[str]] = []
    seen = 0
    while queue:
        wave = list(queue)
        queue.clear()
        layers.append(wave)
        seen += len(wave)
        next_ready: list[str] = []
        for item in wave:
            for nxt in children[item]:
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    next_ready.append(nxt)
        queue.extend(sorted(next_ready))
    return seen == len(valid_nodes), layers if seen == len(valid_nodes) else []


def estimate_critical_path_seconds(
    durations: Mapping[str, float],
    edges: Sequence[tuple[str, str]],
) -> float:
    """Compute longest weighted dependency path duration in seconds."""
    ok, layers = validate_dag_acyclic(list(durations.keys()), edges)
    if not ok:
        raise ValueError("Cannot compute critical path on cyclic DAG")
    parents: dict[str, list[str]] = {n: [] for n in durations}
    for src, dst in edges:
        parents[dst].append(src)
    earliest_finish: dict[str, float] = {}
    for wave in layers:
        for node in wave:
            start = max((earliest_finish[p] for p in parents[node]), default=0.0)
            earliest_finish[node] = start + max(0.0, float(durations[node]))
    return round(max(earliest_finish.values(), default=0.0), 2)


class PipelinesResource(BaseSyncResource[PipelineRunRecord]):
    """Typed client for selective CI pipelines, DAG validation, telemetry, and cost tracking."""

    resource_path = "/api/v1/pipelines"
    resource_name = "pipeline_run"
    model_factory = staticmethod(PipelineRunRecord.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        status: str | None = None,
        tier: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List pipeline runs with repo, status, and tier filters."""
        params = FilterBuilder().eq("repo_id", repo_id).eq("status", status).eq("tier", tier).build()
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def active(self) -> list[dict[str, Any]]:
        """Fetch currently queued or running pipeline runs."""
        return self._expect_list(self._get("active"))

    def failures(self) -> list[dict[str, Any]]:
        """Fetch recent failed pipeline runs."""
        return self._expect_list(self._get("failures"))

    def modes(self) -> dict[str, Any]:
        """Fetch supported selective CI modes/tiers."""
        return self._expect_dict(self._get("modes"))

    def duration_metrics(self) -> dict[str, Any]:
        """Fetch pipeline P50/P95 duration aggregates."""
        return self._expect_dict(self._get("duration-metrics"))

    def get(self, run_id: str) -> dict[str, Any]:
        """Fetch raw pipeline run payload by UUID."""
        return self._expect_dict(self._get_item(run_id))

    def get_typed(self, run_id: str) -> PipelineRunRecord:
        """Fetch typed PipelineRunRecord by UUID."""
        return PipelineRunRecord.from_payload(self.get(run_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Trigger a new CI pipeline run."""
        return self._expect_dict(self._post("", body=dict(payload or {})))

    def update(self, run_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable metadata on a pipeline run."""
        return self._expect_dict(self._patch_item(run_id, "", body=dict(changes)))

    def delete(self, run_id: str) -> dict[str, Any]:
        """Delete a pipeline run record."""
        return self._expect_dict(self._delete_item(run_id))

    def stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Fetch aggregate CI pipeline counts and pass rates."""
        return self._expect_dict(self._get("stats", params=compact_dict({"repo_id": repo_id})))

    def classify_mode(self, changed_files: Sequence[str]) -> dict[str, Any]:
        """Classify changed paths server-side into stack-fast or merge-queue tier."""
        return self._expect_dict(self._post("classify-mode", body={"changed_files": list(changed_files)}))

    def simulate(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Dry-run selective CI scheduling and duration estimates."""
        return self._expect_dict(self._post("simulate", body=dict(payload)))

    def validate_dag(self, nodes: Sequence[str], edges: Sequence[Sequence[str]]) -> dict[str, Any]:
        """Validate a pipeline stage DAG for acyclicity on the server."""
        body = {"nodes": list(nodes), "edges": [list(e) for e in edges]}
        return self._expect_dict(self._post("validate-dag", body=body))

    def stages(self, run_id: str) -> list[dict[str, Any]]:
        """List stages attached to a pipeline run."""
        return self._expect_list(self._get_item(run_id, "stages"))

    def telemetry(self, run_id: str) -> dict[str, Any]:
        """Fetch execution telemetry and resource metrics for a pipeline run."""
        return self._expect_dict(self._get_item(run_id, "telemetry"))

    def cost(self, run_id: str) -> dict[str, Any]:
        """Fetch computed compute-cost attribution for a pipeline run."""
        return self._expect_dict(self._get_item(run_id, "cost"))

    def audit(self, run_id: str) -> list[dict[str, Any]]:
        """Fetch audit trail entries for a pipeline run."""
        return self._expect_list(self._get_item(run_id, "audit"))

    def promote(self, run_id: str, *, target_tier: PipelineTier = "merge-queue") -> dict[str, Any]:
        """Promote a stack-fast run to merge-queue full verification."""
        return self._expect_dict(self._post_item(run_id, "promote", body={"tier": target_tier}))

    def retry(self, run_id: str, *, failed_only: bool = True) -> dict[str, Any]:
        """Retry a failed or cancelled pipeline run."""
        return self._expect_dict(self._post_item(run_id, "retry", body={"failed_only": failed_only}))

    def fail(self, run_id: str, *, reason: str = "step_failure") -> dict[str, Any]:
        """Mark a pipeline run failed with structured reason."""
        return self._expect_dict(self._post_item(run_id, "fail", body={"reason": reason}))

    def cancel(self, run_id: str, *, reason: str = "user_cancelled") -> dict[str, Any]:
        """Cancel a queued or running pipeline run."""
        return self._expect_dict(self._post_item(run_id, "cancel", body={"reason": reason}))

    def bulk_retry(self, run_ids: Sequence[str]) -> BulkOperationReport:
        """Retry multiple failed pipeline runs in batch."""
        return self._bulk_post("bulk-retry", "pipeline_bulk_retry", {"run_ids": list(run_ids)}, requested_count=len(run_ids))

    def bulk_cancel(self, run_ids: Sequence[str], *, reason: str = "bulk_cancel") -> BulkOperationReport:
        """Cancel multiple pipeline runs in batch."""
        body = {"run_ids": list(run_ids), "reason": reason}
        return self._bulk_post("bulk-cancel", "pipeline_bulk_cancel", body, requested_count=len(run_ids))

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        """Export pipelines via /api/v1/pipelines/export."""
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        """Download OWASP-safe CSV export of pipeline runs."""
        return self._export_artifact("export.csv", fmt="csv")

    def plan_local_pipeline(
        self,
        changed_files: Sequence[str],
        stage_durations: Mapping[str, float],
        edges: Sequence[tuple[str, str]],
    ) -> dict[str, Any]:
        """Combine local tier classification, cycle validation, and CPM critical path."""
        tier = classify_selective_tier(changed_files)
        acyclic, layers = validate_dag_acyclic(list(stage_durations.keys()), edges)
        cpm = estimate_critical_path_seconds(stage_durations, edges) if acyclic else None
        return {
            "recommended_tier": tier,
            "acyclic": acyclic,
            "layers": layers,
            "critical_path_seconds": cpm,
            "changed_file_count": len(changed_files),
        }


def compute_full_cpm_schedule(
    durations: Mapping[str, float],
    edges: Sequence[tuple[str, str]],
) -> dict[str, Any]:
    ok, layers = validate_dag_acyclic(list(durations.keys()), edges)
    if not ok:
        raise ValueError("Cycle detected while computing CPM schedule")
    parents: dict[str, list[str]] = {n: [] for n in durations}
    children: dict[str, list[str]] = {n: [] for n in durations}
    for src, dst in edges:
        parents[dst].append(src)
        children[src].append(dst)
    es: dict[str, float] = {}
    ef: dict[str, float] = {}
    for wave in layers:
        for node in wave:
            start = max((ef[p] for p in parents[node]), default=0.0)
            es[node] = start
            ef[node] = start + max(0.0, float(durations[node]))
    makespan = max(ef.values(), default=0.0)
    ls: dict[str, float] = {}
    lf: dict[str, float] = {}
    for wave in reversed(layers):
        for node in wave:
            finish = min((ls[c] for c in children[node]), default=makespan)
            lf[node] = finish
            ls[node] = finish - max(0.0, float(durations[node]))
    slack = {n: round(max(0.0, ls[n] - es[n]), 2) for n in durations}
    critical_nodes = sorted(n for n, sl in slack.items() if sl == 0.0)
    return {
        "makespan_seconds": round(makespan, 2),
        "layers": layers,
        "slack_seconds": slack,
        "critical_nodes": critical_nodes,
        "schedule": {n: {"es": round(es[n], 2), "ef": round(ef[n], 2), "ls": round(ls[n], 2), "lf": round(lf[n], 2)} for n in durations},
    }


def prune_unaffected_stages(
    stage_paths: Mapping[str, Sequence[str]],
    edges: Sequence[tuple[str, str]],
    changed_files: Sequence[str],
) -> list[str]:
    norm_changed = [str(f).replace("\\", "/").lstrip("./") for f in changed_files]
    directly_hit: set[str] = set()
    for stage, globs in stage_paths.items():
        if not globs:
            directly_hit.add(stage)
            continue
        for ch_file in norm_changed:
            if any(ch_file.startswith(g.rstrip("*").lstrip("./")) for g in globs):
                directly_hit.add(stage)
                break
    children: dict[str, list[str]] = {}
    for src, dst in edges:
        children.setdefault(src, []).append(dst)
    selected = set(directly_hit)
    queue: deque[str] = deque(directly_hit)
    while queue:
        curr = queue.popleft()
        for child in children.get(curr, []):
            if child not in selected:
                selected.add(child)
                queue.append(child)
    return sorted(selected)


def estimate_pipeline_cost_usd(
    durations: Mapping[str, float],
    *,
    hourly_rate_usd: float = 0.24,
    tier: PipelineTier = "stack-fast",
) -> dict[str, float]:
    total_sec = sum(max(0.0, float(v)) for v in durations.values())
    multiplier = {"stack-fast": 1.0, "merge-queue": 1.35, "nightly": 1.15}.get(tier, 1.0)
    usd = (total_sec / 3600.0) * hourly_rate_usd * multiplier
    return {
        "total_compute_seconds": round(total_sec, 2),
        "tier_multiplier": multiplier,
        "estimated_cost_usd": round(usd, 6),
    }


def detect_redundant_edges(edges: Sequence[tuple[str, str]]) -> list[tuple[str, str]]:
    adj: dict[str, set[str]] = {}
    for src, dst in edges:
        adj.setdefault(src, set()).add(dst)
    redundant: list[tuple[str, str]] = []
    for src, dst in edges:
        stack = [mid for mid in adj.get(src, set()) if mid != dst]
        visited: set[str] = set()
        found_alt = False
        while stack:
            cur = stack.pop()
            if cur == dst:
                found_alt = True
                break
            if cur in visited:
                continue
            visited.add(cur)
            stack.extend(adj.get(cur, set()))
        if found_alt:
            redundant.append((src, dst))
    return redundant


def summarize_pipeline_runs(runs: Sequence[PipelineRunRecord]) -> dict[str, Any]:
    if not runs:
        return {"total": 0, "pass_rate": 0.0, "avg_duration_s": 0.0, "total_cost_usd": 0.0, "by_tier": {}, "by_status": {}}
    by_tier: dict[str, int] = {}
    by_status: dict[str, int] = {}
    total_dur = 0.0
    total_cost = 0.0
    passed = 0
    for run in runs:
        by_tier[run.tier] = by_tier.get(run.tier, 0) + 1
        by_status[run.status] = by_status.get(run.status, 0) + 1
        total_dur += run.duration_seconds
        total_cost += run.estimated_cost_usd
        if run.status == "passed":
            passed += 1
    return {
        "total": len(runs),
        "pass_rate": round(passed / len(runs), 4),
        "avg_duration_s": round(total_dur / len(runs), 2),
        "total_cost_usd": round(total_cost, 4),
        "by_tier": by_tier,
        "by_status": by_status,
    }


def render_pipeline_mermaid(edges: Sequence[tuple[str, str]], *, direction: str = "LR") -> str:
    lines = [f"flowchart {direction}"]
    for src, dst in edges:
        s_id = src.replace("-", "_").replace(".", "_")
        d_id = dst.replace("-", "_").replace(".", "_")
        lines.append(f'    {s_id}["{src}"] --> {d_id}["{dst}"]')
    return "\n".join(lines)


def expand_job_matrix(axes: Mapping[str, Sequence[str]], *, max_combos: int = 32) -> list[dict[str, str]]:
    combos: list[dict[str, str]] = [{}]
    for key, values in axes.items():
        next_combos: list[dict[str, str]] = []
        for existing in combos:
            for val in values:
                merged = dict(existing)
                merged[key] = str(val)
                next_combos.append(merged)
                if len(next_combos) >= max(1, max_combos):
                    break
            if len(next_combos) >= max(1, max_combos):
                break
        combos = next_combos
    return combos


def decide_retry_budget(run: PipelineRunRecord, *, max_fast_retries: int = 2, max_queue_retries: int = 1) -> dict[str, Any]:
    cap = max_fast_retries if run.is_fast_tier else max_queue_retries
    return {
        "run_id": run.id,
        "tier": run.tier,
        "eligible_for_retry": run.status in {"failed", "cancelled"},
        "max_retries": cap,
    }


def build_tier_escalation_report(changed_files: Sequence[str]) -> dict[str, Any]:
    tier = classify_selective_tier(changed_files)
    triggers = [
        f for f in changed_files
        if classify_selective_tier([f]) == "merge-queue"
    ]
    return {
        "tier": tier,
        "escalated": tier == "merge-queue",
        "trigger_files": triggers,
        "total_changed": len(changed_files),
    }


def compute_stage_parallelism_factor(
    durations: Mapping[str, float],
    edges: Sequence[tuple[str, str]],
) -> dict[str, Any]:
    total_work = sum(max(0.0, float(v)) for v in durations.values())
    cpm = compute_full_cpm_schedule(durations, edges)
    makespan = cpm["makespan_seconds"]
    factor = round(total_work / makespan, 3) if makespan > 0 else 1.0
    max_width = max((len(layer) for layer in cpm["layers"]), default=0)
    return {
        "total_work_seconds": round(total_work, 2),
        "makespan_seconds": makespan,
        "parallelism_factor": factor,
        "max_concurrent_stages": max_width,
        "wave_count": len(cpm["layers"]),
    }


def detect_orphan_stages(
    nodes: Sequence[str],
    edges: Sequence[tuple[str, str]],
) -> list[str]:
    connected: set[str] = set()
    for src, dst in edges:
        connected.add(src)
        connected.add(dst)
    if len(nodes) <= 1:
        return []
    return sorted(n for n in nodes if n not in connected)


def build_stage_skip_matrix(
    stage_paths: Mapping[str, Sequence[str]],
    edges: Sequence[tuple[str, str]],
    changed_files: Sequence[str],
) -> dict[str, str]:
    selected = set(prune_unaffected_stages(stage_paths, edges, changed_files))
    return {stage: ("run" if stage in selected else "skip") for stage in sorted(stage_paths.keys())}


def estimate_flaky_retry_overhead(
    durations: Mapping[str, float],
    flake_rates: Mapping[str, float],
) -> dict[str, float]:
    base_s = sum(max(0.0, float(v)) for v in durations.values())
    extra_s = 0.0
    for stage, dur in durations.items():
        rate = max(0.0, min(0.8, float(flake_rates.get(stage, 0.0))))
        expected_retries = rate / max(0.2, 1.0 - rate)
        extra_s += max(0.0, float(dur)) * expected_retries
    return {
        "base_seconds": round(base_s, 2),
        "expected_retry_seconds": round(extra_s, 2),
        "total_expected_seconds": round(base_s + extra_s, 2),
    }


def filter_runs_by_tier(runs: Sequence[PipelineRunRecord], tier: PipelineTier) -> list[PipelineRunRecord]:
    return [r for r in runs if r.tier == tier]


def compute_branch_ci_health(runs: Sequence[PipelineRunRecord]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[PipelineRunRecord]] = {}
    for run in runs:
        grouped.setdefault(run.branch_name or "unknown", []).append(run)
    summary: dict[str, dict[str, Any]] = {}
    for branch, b_runs in sorted(grouped.items()):
        passed = sum(1 for r in b_runs if r.status == "passed")
        failed = sum(1 for r in b_runs if r.status == "failed")
        summary[branch] = {
            "runs": len(b_runs),
            "passed": passed,
            "failed": failed,
            "pass_rate": round(passed / len(b_runs), 4) if b_runs else 0.0,
            "total_cost_usd": round(sum(r.estimated_cost_usd for r in b_runs), 4),
        }
    return summary


def validate_pipeline_trigger_spec(payload: Mapping[str, Any]) -> list[str]:
    issues: list[str] = []
    if "tier" in payload and str(payload["tier"]) not in {"stack-fast", "merge-queue", "nightly"}:
        issues.append(f"Invalid CI tier: {payload['tier']!r}")
    if "status" in payload and str(payload["status"]) not in {"queued", "running", "passed", "failed", "cancelled", "retried"}:
        issues.append(f"Invalid pipeline status: {payload['status']!r}")
    if "duration_seconds" in payload and coerce_float(payload["duration_seconds"], -1.0) < 0.0:
        issues.append("duration_seconds must be non-negative")
    return issues
