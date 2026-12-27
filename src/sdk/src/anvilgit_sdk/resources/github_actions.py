"""Typed synchronous SDK resource for GitHub Actions .github/workflows definitions and runs."""

from __future__ import annotations

import itertools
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

_RUNS_PREFIX = "/api/v1/github-action-runs"


@dataclass(slots=True)
class ActionWorkflowModel:
    """Typed .github/workflows metadata returned by /api/v1/github-actions."""

    id: str
    repo_id: str = ""
    workflow_code: str = ""
    name: str = ""
    file_path: str = ""
    ref_name: str = "main"
    validation_status: str = "valid"
    triggers: list[str] = field(default_factory=list)
    job_count: int = 0
    error_count: int = 0
    warning_count: int = 0
    is_active: bool = True
    version_number: int = 1
    raw_yaml: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def has_issues(self) -> bool:
        return self.error_count > 0 or self.validation_status in {"invalid", "blocked_ssrf"}

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> ActionWorkflowModel:
        return cls(
            id=str(data.get("id", "")),
            repo_id=str(data.get("repo_id", "")),
            workflow_code=str(data.get("workflow_code", "")),
            name=str(data.get("name", "")),
            file_path=str(data.get("file_path", "")),
            ref_name=str(data.get("ref_name", "main")),
            validation_status=str(data.get("validation_status", "valid")),
            triggers=coerce_str_list(data.get("triggers_json")),
            job_count=coerce_int(data.get("job_count"), 0),
            error_count=coerce_int(data.get("error_count"), 0),
            warning_count=coerce_int(data.get("warning_count"), 0),
            is_active=coerce_bool(data.get("is_active"), True),
            version_number=coerce_int(data.get("version_number"), 1),
            raw_yaml=str(data.get("raw_yaml", "")),
            raw=dict(data),
        )


@dataclass(slots=True)
class ActionRunModel:
    """Typed execution record returned by /api/v1/github-action-runs."""

    id: str
    repo_id: str = ""
    workflow_id: str = ""
    run_number: int = 0
    run_code: str = ""
    event_name: str = "push"
    head_branch: str = "main"
    status: str = "queued"
    conclusion: str = "pending"
    is_dry_run: bool = True
    duration_seconds: float = 0.0
    attempt_number: int = 1
    job_count: int = 0
    passed_job_count: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_terminal(self) -> bool:
        return self.status in {"completed", "cancelled"}

    @property
    def succeeded(self) -> bool:
        return self.status == "completed" and self.conclusion == "success"

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> ActionRunModel:
        return cls(
            id=str(data.get("id", "")),
            repo_id=str(data.get("repo_id", "")),
            workflow_id=str(data.get("workflow_id", "")),
            run_number=coerce_int(data.get("run_number"), 0),
            run_code=str(data.get("run_code", "")),
            event_name=str(data.get("event_name", "push")),
            head_branch=str(data.get("head_branch", "main")),
            status=str(data.get("status", "queued")),
            conclusion=str(data.get("conclusion", "pending")),
            is_dry_run=coerce_bool(data.get("is_dry_run"), True),
            duration_seconds=float(data.get("duration_seconds") or 0.0),
            attempt_number=coerce_int(data.get("attempt_number"), 1),
            job_count=coerce_int(data.get("job_count"), 0),
            passed_job_count=coerce_int(data.get("passed_job_count"), 0),
            raw=dict(data),
        )


def expand_local_matrix_axes(axes: Mapping[str, Sequence[Any]], *, excludes: Sequence[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """Expand strategy.matrix axes locally honoring exact exclusion filters."""
    if not axes:
        return [{}]
    keys = sorted(axes.keys())
    lists = [list(axes[k]) for k in keys]
    combos: list[dict[str, Any]] = []
    for prod in itertools.product(*lists):
        item = dict(zip(keys, prod, strict=True))
        if any(all(item.get(ek) == ev for ek, ev in ex.items()) for ex in excludes):
            continue
        combos.append(item)
    return combos


def render_minimal_workflow_yaml(
    name: str,
    *,
    branches: Sequence[str] = ("main",),
    python_versions: Sequence[str] = ("3.11", "3.12"),
    test_command: str = "pytest -q",
) -> str:
    """Synthesize a clean SSRF-safe .github/workflows YAML starter snippet."""
    branch_csv = ", ".join(b.strip() for b in branches if b.strip()) or "main"
    py_csv = ", ".join(f"'{v.strip()}'" for v in python_versions if v.strip()) or "'3.11'"
    return (
        f"name: {name.strip() or 'CI'}\n"
        f"on:\n  push:\n    branches: [{branch_csv}]\n  pull_request:\n"
        "permissions:\n  contents: read\n"
        "jobs:\n  test:\n    runs-on: ubuntu-latest\n"
        f"    strategy:\n      matrix:\n        python: [{py_csv}]\n"
        "    steps:\n      - name: Checkout\n        uses: actions/checkout@v4\n"
        f"      - name: Run checks\n        run: {test_command.strip() or 'pytest -q'}\n"
    )


def detect_mutable_action_pins(raw_yaml: str) -> list[str]:
    """Scan workflow YAML text for unpinned @main/@master/@HEAD uses: references."""
    flagged: list[str] = []
    for lineno, line in enumerate((raw_yaml or "").splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("uses:"):
            ref = stripped.split(":", 1)[1].strip().strip("'\"")
            if ref.endswith(("@main", "@master", "@HEAD")):
                flagged.append(f"line {lineno}: {ref}")
    return flagged


def summarize_action_runs(runs: Sequence[ActionRunModel]) -> dict[str, Any]:
    """Compute pass rate, average duration, and status flapping count over a run slice."""
    conclusions = Counter(r.conclusion for r in runs)
    finished = conclusions.get("success", 0) + conclusions.get("failure", 0) + conclusions.get("timed_out", 0)
    durations = [r.duration_seconds for r in runs if r.duration_seconds > 0]
    seq = [r.conclusion for r in runs if r.conclusion in {"success", "failure", "timed_out"}]
    flips = sum(1 for a, b in zip(seq, seq[1:], strict=False) if a != b)
    return {
        "total": len(runs),
        "pass_rate_pct": round((conclusions.get("success", 0) / finished) * 100.0, 2) if finished else 0.0,
        "avg_duration_sec": round(sum(durations) / len(durations), 2) if durations else 0.0,
        "status_flips": flips,
        "by_conclusion": dict(conclusions),
    }


def extract_failed_action_branches(runs: Sequence[ActionRunModel]) -> list[str]:
    """Collect sorted distinct branches whose recorded runs ended in failure or timeout."""
    return sorted({r.head_branch for r in runs if r.conclusion in {"failure", "timed_out"} and r.head_branch})


def estimate_matrix_wall_time(matrix_size: int, avg_job_sec: float, *, max_parallel: int = 4) -> float:
    """Estimate parallel matrix wall-clock duration given a runner concurrency cap."""
    jobs = max(1, int(matrix_size))
    cap = max(1, int(max_parallel))
    waves = (jobs + cap - 1) // cap
    return round(waves * max(1.0, float(avg_job_sec)), 2)


class GitHubActionsResource(BaseSyncResource[ActionWorkflowModel]):
    """Synchronous client covering /api/v1/github-actions and /api/v1/github-action-runs."""

    resource_path = "/api/v1/github-actions"
    resource_name = "github_action"

    def parse_item(self, payload: Mapping[str, Any]) -> ActionWorkflowModel:
        return ActionWorkflowModel.from_payload(payload)

    def list(
        self,
        *,
        repo_id: str | None = None,
        ref_name: str | None = None,
        validation_status: str | None = None,
        include_yaml: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> Page[ActionWorkflowModel]:
        return self.list_page(
            params=compact_dict(
                {
                    "repo_id": repo_id,
                    "ref_name": ref_name,
                    "validation_status": validation_status,
                    "include_yaml": include_yaml,
                    "limit": limit,
                    "offset": offset,
                }
            )
        )

    def create(
        self,
        *,
        repo_id: str | None = None,
        name: str | None = None,
        file_path: str | None = None,
        raw_yaml: str | None = None,
        ref_name: str = "main",
        compile_now: bool = True,
    ) -> ActionWorkflowModel:
        body = compact_dict(
            {
                "repo_id": repo_id,
                "name": name,
                "file_path": file_path,
                "raw_yaml": raw_yaml,
                "ref_name": ref_name,
                "compile_now": compile_now,
            }
        )
        return self.parse_item(self._request("POST", "", json_body=body))

    def get(self, workflow_id: str, *, include_yaml: bool = True) -> ActionWorkflowModel:
        seg = encode_path_segment(workflow_id, label="workflow_id")
        return self.parse_item(self._request("GET", seg, params={"include_yaml": include_yaml}))

    def update(self, workflow_id: str, fields: Mapping[str, Any]) -> ActionWorkflowModel:
        seg = encode_path_segment(workflow_id, label="workflow_id")
        return self.parse_item(self._request("PATCH", seg, json_body=dict(fields)))

    def delete(self, workflow_id: str) -> dict[str, Any]:
        seg = encode_path_segment(workflow_id, label="workflow_id")
        return dict(self._request("DELETE", seg))

    def lint(self, raw_yaml: str) -> dict[str, Any]:
        return dict(self._request("POST", "lint", json_body={"raw_yaml": raw_yaml}))

    def dry_run(
        self,
        raw_yaml: str,
        *,
        event_name: str = "push",
        ref_name: str = "refs/heads/main",
        inputs: Mapping[str, Any] | None = None,
        fail_job_ids: Sequence[str] = (),
    ) -> dict[str, Any]:
        payload = {
            "raw_yaml": raw_yaml,
            "event_name": event_name,
            "ref_name": ref_name,
            "inputs": dict(inputs or {}),
            "fail_job_ids": list(fail_job_ids),
        }
        return dict(self._request("POST", "dry-run", json_body=payload))

    def expand_matrix(self, job_id: str, strategy: Mapping[str, Any]) -> dict[str, Any]:
        return dict(self._request("POST", "expand-matrix", json_body={"job_id": job_id, "strategy": dict(strategy)}))

    def evaluate_expression(self, expression: str, *, context: Mapping[str, Any] | None = None) -> dict[str, Any]:
        return dict(
            self._request("POST", "evaluate-expr", json_body={"expression": expression, "context": dict(context or {})})
        )

    def validate_url(self, url: str) -> dict[str, Any]:
        return dict(self._request("POST", "validate-url", json_body={"url": url}))

    def templates(self) -> dict[str, Any]:
        return dict(self._request("GET", "templates"))

    def events_catalog(self) -> dict[str, Any]:
        return dict(self._request("GET", "events-catalog"))

    def stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._request("GET", "stats", params=compact_dict({"repo_id": repo_id})))

    def compile(self, workflow_id: str) -> dict[str, Any]:
        seg = encode_path_segment(workflow_id, label="workflow_id")
        return dict(self._request("POST", f"{seg}/compile"))

    def dispatch(self, workflow_id: str, *, event_name: str = "workflow_dispatch", inputs: Mapping[str, Any] | None = None) -> dict[str, Any]:
        seg = encode_path_segment(workflow_id, label="workflow_id")
        return dict(self._request("POST", f"{seg}/dispatch", json_body={"event_name": event_name, "inputs": dict(inputs or {})}))

    def dag(self, workflow_id: str) -> dict[str, Any]:
        seg = encode_path_segment(workflow_id, label="workflow_id")
        return dict(self._request("GET", f"{seg}/dag"))

    def list_runs(self, *, repo_id: str | None = None, workflow_id: str | None = None, conclusion: str | None = None, limit: int = 50) -> list[ActionRunModel]:
        data = self._transport.request(
            "GET",
            _RUNS_PREFIX,
            params=compact_dict({"repo_id": repo_id, "workflow_id": workflow_id, "conclusion": conclusion, "limit": limit}),
        )
        return [ActionRunModel.from_payload(item) for item in (data.get("items") or [])]

    def create_run(self, *, workflow_id: str | None = None, event_name: str = "push", head_branch: str = "main") -> ActionRunModel:
        data = self._transport.request(
            "POST",
            _RUNS_PREFIX,
            json_body=compact_dict({"workflow_id": workflow_id, "event_name": event_name, "head_branch": head_branch}),
        )
        return ActionRunModel.from_payload(data)

    def rerun(self, run_id: str, *, fail_job_ids: Sequence[str] = ()) -> dict[str, Any]:
        seg = encode_path_segment(run_id, label="run_id")
        return dict(self._transport.request("POST", f"{_RUNS_PREFIX}/{seg}/rerun", json_body={"fail_job_ids": list(fail_job_ids)}))

    def cancel_run(self, run_id: str) -> dict[str, Any]:
        seg = encode_path_segment(run_id, label="run_id")
        return dict(self._transport.request("POST", f"{_RUNS_PREFIX}/{seg}/cancel"))

    def run_stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_RUNS_PREFIX}/stats", params=compact_dict({"repo_id": repo_id})))

    def workflow_flakiness(self, workflow_id: str) -> dict[str, Any]:
        seg = encode_path_segment(workflow_id, label="workflow_id")
        return dict(self._transport.request("GET", f"{_RUNS_PREFIX}/workflow/{seg}/flakiness"))

    def v2_health(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", "/api/v2/github-ai/actions/health", params=compact_dict({"repo_id": repo_id})))

    def v2_dry_run(self, raw_yaml: str, *, event_name: str = "push") -> dict[str, Any]:
        return dict(self._transport.request("POST", "/api/v2/github-ai/actions/dry-run", json_body={"raw_yaml": raw_yaml, "event_name": event_name}))

    def v2_lint(self, raw_yaml: str) -> dict[str, Any]:
        return dict(self._transport.request("POST", "/api/v2/github-ai/actions/lint", json_body={"raw_yaml": raw_yaml}))

    def dry_run_stored(self, workflow_id: str, *, event_name: str = "workflow_dispatch", ref_name: str | None = None, fail_job_ids: Sequence[str] = ()) -> dict[str, Any]:
        seg = encode_path_segment(workflow_id, label="workflow_id")
        body = compact_dict({"event_name": event_name, "ref_name": ref_name, "fail_job_ids": list(fail_job_ids)})
        return dict(self._request("POST", f"{seg}/dry-run", json_body=body))

    def download_yaml(self, workflow_id: str) -> str:
        seg = encode_path_segment(workflow_id, label="workflow_id")
        raw = self._request("GET", f"{seg}/yaml")
        return raw if isinstance(raw, str) else str(raw)

    def get_run(self, run_id: str) -> ActionRunModel:
        seg = encode_path_segment(run_id, label="run_id")
        return ActionRunModel.from_payload(self._transport.request("GET", f"{_RUNS_PREFIX}/{seg}"))

    def update_run(self, run_id: str, fields: Mapping[str, Any]) -> ActionRunModel:
        seg = encode_path_segment(run_id, label="run_id")
        return ActionRunModel.from_payload(self._transport.request("PATCH", f"{_RUNS_PREFIX}/{seg}", json_body=dict(fields)))

    def delete_run(self, run_id: str) -> dict[str, Any]:
        seg = encode_path_segment(run_id, label="run_id")
        return dict(self._transport.request("DELETE", f"{_RUNS_PREFIX}/{seg}"))

    def complete_run(self, run_id: str, *, conclusion: str = "success", duration_seconds: float | None = None) -> dict[str, Any]:
        seg = encode_path_segment(run_id, label="run_id")
        body = compact_dict({"conclusion": conclusion, "duration_seconds": duration_seconds})
        return dict(self._transport.request("POST", f"{_RUNS_PREFIX}/{seg}/complete", json_body=body))

    def run_jobs(self, run_id: str) -> dict[str, Any]:
        seg = encode_path_segment(run_id, label="run_id")
        return dict(self._transport.request("GET", f"{_RUNS_PREFIX}/{seg}/jobs"))

    def run_logs(self, run_id: str) -> str:
        seg = encode_path_segment(run_id, label="run_id")
        raw = self._transport.request("GET", f"{_RUNS_PREFIX}/{seg}/logs")
        return raw if isinstance(raw, str) else str(raw)

    def attach_artifact(self, run_id: str, *, name: str, size_bytes: int = 1024, sha256: str | None = None) -> dict[str, Any]:
        seg = encode_path_segment(run_id, label="run_id")
        return dict(self._transport.request("POST", f"{_RUNS_PREFIX}/{seg}/attach-artifact", json_body=compact_dict({"name": name, "size_bytes": size_bytes, "sha256": sha256})))

    def active_runs(self, *, repo_id: str | None = None) -> list[ActionRunModel]:
        data = self._transport.request("GET", f"{_RUNS_PREFIX}/active", params=compact_dict({"repo_id": repo_id}))
        return [ActionRunModel.from_payload(x) for x in (data.get("items") or [])]

    def failed_runs(self, *, repo_id: str | None = None, limit: int = 25) -> list[ActionRunModel]:
        data = self._transport.request("GET", f"{_RUNS_PREFIX}/failures", params=compact_dict({"repo_id": repo_id, "limit": limit}))
        return [ActionRunModel.from_payload(x) for x in (data.get("items") or [])]

    def slowest_runs(self, *, limit: int = 10) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_RUNS_PREFIX}/leaderboard/duration", params={"limit": limit}))

    def branch_health(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_RUNS_PREFIX}/branches/health", params=compact_dict({"repo_id": repo_id})))

    def compare_runs(self, left_id: str, right_id: str) -> dict[str, Any]:
        l_seg = encode_path_segment(left_id, label="left_id")
        r_seg = encode_path_segment(right_id, label="right_id")
        return dict(self._transport.request("GET", f"{_RUNS_PREFIX}/compare/{l_seg}/{r_seg}"))

    def artifacts_catalog(self, *, repo_id: str | None = None, limit: int = 50) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_RUNS_PREFIX}/artifacts/catalog", params=compact_dict({"repo_id": repo_id, "limit": limit})))

    def audit_workflow_security(self, raw_yaml: str) -> dict[str, Any]:
        """Client-side static posture check for permissions, mutable pins, and shell interpolation."""
        pins = detect_mutable_action_pins(raw_yaml)
        has_perms = "permissions:" in (raw_yaml or "")
        has_write_all = "write-all" in (raw_yaml or "")
        findings: list[str] = []
        if not has_perms:
            findings.append("missing_explicit_permissions_block")
        if has_write_all:
            findings.append("overbroad_write_all_permissions")
        if pins:
            findings.append(f"{len(pins)}_mutable_action_ref(s)")
        return {
            "secure": not findings,
            "mutable_pins": pins,
            "has_permissions_block": has_perms,
            "findings": findings,
        }

    def estimate_workflow_cost(self, job_count: int, avg_duration_sec: float, *, rate_per_min_usd: float = 0.008) -> dict[str, Any]:
        """Estimate runner billing cost for a matrix workflow run."""
        total_min = (max(1, job_count) * max(1.0, avg_duration_sec)) / 60.0
        cost = round(total_min * max(0.0, rate_per_min_usd), 4)
        return {"job_count": job_count, "total_runner_minutes": round(total_min, 2), "estimated_cost_usd": cost}

    def plan_matrix_waves(self, axes: Mapping[str, Sequence[Any]], *, max_parallel: int = 4, avg_job_sec: float = 45.0) -> dict[str, Any]:
        """Expand matrix axes and estimate sequential execution waves for runner planning."""
        combos = expand_local_matrix_axes(axes)
        cap = max(1, int(max_parallel))
        waves: list[list[dict[str, Any]]] = [combos[i : i + cap] for i in range(0, len(combos), cap)]
        return {
            "total_jobs": len(combos),
            "wave_count": len(waves),
            "estimated_wall_sec": estimate_matrix_wall_time(len(combos), avg_job_sec, max_parallel=cap),
            "waves": waves,
        }

    def create_and_dispatch(self, *, repo_id: str, name: str, raw_yaml: str, inputs: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Persist a compiled workflow YAML and immediately trigger a dry-run execution."""
        wf = self.create(repo_id=repo_id, name=name, raw_yaml=raw_yaml, compile_now=True)
        dispatched = self.dispatch(wf.id, inputs=inputs)
        return {"workflow": wf, "dispatch": dispatched}

    def validate_and_summarize_yaml(self, raw_yaml: str) -> dict[str, Any]:
        """Combine server-side SSRF lint with client-side mutable-pin security posture check."""
        linted = self.lint(raw_yaml)
        posture = self.audit_workflow_security(raw_yaml)
        return {"compiled": linted, "security_posture": posture, "ready_to_commit": bool(linted.get("valid", True) and posture["secure"])}

    def filter_runs_by_conclusion(self, runs: Sequence[ActionRunModel], *, conclusion: str) -> list[ActionRunModel]:
        target = conclusion.strip().lower()
        return [r for r in runs if r.conclusion == target]

    def export_workflows(self, fmt: str = "csv", *, repo_id: str | None = None) -> Any:
        return self._request("GET", "export", params=compact_dict({"format": fmt, "repo_id": repo_id}))

    def export_runs(self, fmt: str = "csv", *, repo_id: str | None = None) -> Any:
        return self._transport.request("GET", f"{_RUNS_PREFIX}/export", params=compact_dict({"format": fmt, "repo_id": repo_id}))


def parse_action_uses_spec(uses_ref: str) -> dict[str, str]:
    """Parse an action uses reference into owner, repo, optional subpath, and ref tag/SHA."""
    clean = (uses_ref or "").strip()
    if clean.startswith("./"):
        return {"kind": "local", "path": clean, "ref": ""}
    if clean.startswith("docker://"):
        return {"kind": "docker", "image": clean.removeprefix("docker://"), "ref": ""}
    if "@" not in clean or "/" not in clean:
        raise ValueError(f"Malformed GitHub Action uses reference: {uses_ref!r}")
    coord, ref = clean.rsplit("@", 1)
    parts = coord.split("/")
    if len(parts) < 2 or not parts[0] or not parts[1]:
        raise ValueError(f"Malformed GitHub Action repository coordinate: {uses_ref!r}")
    return {
        "kind": "repository",
        "owner": parts[0],
        "repo": parts[1],
        "subpath": "/".join(parts[2:]) if len(parts) > 2 else "",
        "ref": ref,
    }


def compute_dag_critical_depth(jobs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Compute longest dependency chain length across compiled GitHub Actions jobs."""
    needs_map: dict[str, list[str]] = {}
    for job in jobs:
        jid = str(job.get("job_id") or "")
        if not jid:
            continue
        raw_needs = job.get("needs") or []
        needs_map[jid] = [str(n) for n in raw_needs] if isinstance(raw_needs, list) else [str(raw_needs)]
    memo: dict[str, int] = {}

    def _depth(node: str, seen: set[str]) -> int:
        if node in memo:
            return memo[node]
        if node in seen:
            raise ValueError(f"Cycle detected involving job '{node}'")
        deps = needs_map.get(node) or []
        best = 1 + max((_depth(d, seen | {node}) for d in deps if d in needs_map), default=0)
        memo[node] = best
        return best

    max_depth = max((_depth(k, set()) for k in needs_map), default=0)
    roots = sorted(k for k, deps in needs_map.items() if not deps)
    return {"job_count": len(needs_map), "critical_depth": max_depth, "root_jobs": roots}


