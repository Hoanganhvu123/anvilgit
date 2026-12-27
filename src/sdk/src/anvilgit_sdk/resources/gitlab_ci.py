"""Typed synchronous SDK resource for AnvilGit /api/v1/gitlab-ci compiler endpoints."""

from __future__ import annotations

import ipaddress
import re
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatch
from itertools import product
from typing import Any, Literal
from urllib.parse import urlparse

from ..pagination import Page
from .base import (
    BaseSyncResource,
    ExportArtifact,
    FilterBuilder,
    ValidationReport,
    coerce_bool,
    coerce_int,
    coerce_str_list,
    compact_dict,
)

CiValidationStatus = Literal["valid", "warning", "invalid", "blocked_ssrf"]

_RESERVED_CI_KEYS: frozenset[str] = frozenset(
    {"stages", "variables", "default", "include", "workflow", "image", "services", "before_script", "after_script", "cache"}
)
_SAFE_CI_PATH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,240}\.ya?ml$")
_REMOTE_INCLUDE_RE = re.compile(r"remote\s*:\s*['\"]?([^\s'\"#]+)", re.IGNORECASE)
_ALLOWED_SCHEMES: frozenset[str] = frozenset({"http", "https"})
_BLOCKED_HOSTS: frozenset[str] = frozenset({"localhost", "metadata.google.internal", "metadata.aws.internal"})


@dataclass(slots=True)
class GitLabCiConfigRecord:
    """Typed .gitlab-ci.yml configuration record matching map_ci_config DTO."""

    id: str
    config_code: str = ""
    repo_id: str = ""
    pipeline_run_id: str = ""
    ref_name: str = "main"
    file_path: str = ".gitlab-ci.yml"
    raw_yaml: str = ""
    content_sha256: str = ""
    stages: list[str] = field(default_factory=list)
    variables: dict[str, Any] = field(default_factory=dict)
    includes: list[Any] = field(default_factory=list)
    compiled_dag: dict[str, Any] = field(default_factory=dict)
    validation_status: str = "valid"
    validation_errors: list[str] = field(default_factory=list)
    validation_warnings: list[str] = field(default_factory=list)
    job_count: int = 0
    version_number: int = 1
    is_active: bool = True
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def has_ssrf_block(self) -> bool:
        return self.validation_status == "blocked_ssrf"

    @property
    def is_runnable(self) -> bool:
        return self.validation_status in {"valid", "warning"} and not self.validation_errors

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> GitLabCiConfigRecord:
        vars_raw = data.get("variables_json")
        dag_raw = data.get("compiled_dag_json")
        includes_raw = data.get("includes_json")
        return cls(
            id=str(data.get("id") or ""),
            config_code=str(data.get("config_code") or ""),
            repo_id=str(data.get("repo_id") or ""),
            pipeline_run_id=str(data.get("pipeline_run_id") or ""),
            ref_name=str(data.get("ref_name") or "main"),
            file_path=str(data.get("file_path") or ".gitlab-ci.yml"),
            raw_yaml=str(data.get("raw_yaml") or ""),
            content_sha256=str(data.get("content_sha256") or ""),
            stages=coerce_str_list(data.get("stages_json")),
            variables=dict(vars_raw) if isinstance(vars_raw, Mapping) else {},
            includes=list(includes_raw) if isinstance(includes_raw, list) else [],
            compiled_dag=dict(dag_raw) if isinstance(dag_raw, Mapping) else {},
            validation_status=str(data.get("validation_status") or "valid"),
            validation_errors=coerce_str_list(data.get("validation_errors_json")),
            validation_warnings=coerce_str_list(data.get("validation_warnings_json")),
            job_count=coerce_int(data.get("job_count"), 0),
            version_number=coerce_int(data.get("version_number"), 1),
            is_active=coerce_bool(data.get("is_active"), True),
            raw=dict(data),
        )


@dataclass(slots=True)
class CiLintReport:
    """Outcome returned by /api/v1/gitlab-ci/lint or /dry-run."""

    valid: bool
    status: str = "valid"
    stages: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    job_count: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def ssrf_blocked(self) -> bool:
        return self.status == "blocked_ssrf" or any("ssrf" in err.lower() for err in self.errors)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> CiLintReport:
        errors = coerce_str_list(data.get("errors") or data.get("validation_errors"))
        warnings = coerce_str_list(data.get("warnings") or data.get("validation_warnings"))
        status_text = str(data.get("validation_status") or data.get("status") or ("valid" if not errors else "invalid"))
        return cls(
            valid=coerce_bool(data.get("valid"), status_text in {"valid", "warning"} and not errors),
            status=status_text,
            stages=coerce_str_list(data.get("stages")),
            errors=errors,
            warnings=warnings,
            job_count=coerce_int(data.get("job_count"), 0),
            raw=dict(data),
        )


@dataclass(slots=True)
class CiDagStageSummary:
    """Compiled stage grouping summarizing parallel execution width."""

    stage: str
    jobs: list[str] = field(default_factory=list)
    needs_edges: int = 0

    @property
    def width(self) -> int:
        return len(self.jobs)


def validate_ci_file_path(file_path: str) -> str:
    """Ensure repository CI config paths stay relative and end with .yml/.yaml."""
    candidate = str(file_path or "").strip()
    if not candidate or ".." in candidate or candidate.startswith("/") or not _SAFE_CI_PATH_RE.fullmatch(candidate):
        raise ValueError(f"Unsafe CI config file_path: {file_path!r}")
    return candidate


def extract_remote_include_urls(raw_yaml: str) -> list[str]:
    """Scan .gitlab-ci.yml text for declared remote include URLs without external YAML deps."""
    urls: list[str] = []
    seen: set[str] = set()
    for match in _REMOTE_INCLUDE_RE.finditer(raw_yaml or ""):
        candidate = match.group(1).strip()
        if candidate and candidate not in seen:
            seen.add(candidate)
            urls.append(candidate)
    return urls


def inspect_include_url_safety(url: str) -> dict[str, Any]:
    """Run local SSRF heuristics against a remote CI include URL before sending requests."""
    raw = str(url or "").strip()
    reasons: list[str] = []
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
        reasons.append(f"disallowed_scheme:{parsed.scheme or 'empty'}")
    if parsed.username or parsed.password:
        reasons.append("userinfo_not_permitted")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        reasons.append("missing_hostname")
    elif host in _BLOCKED_HOSTS or host.endswith(".local") or host.endswith(".internal"):
        reasons.append(f"blocked_hostname:{host}")
    else:
        try:
            addr = ipaddress.ip_address(host)
            if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_reserved or addr.is_unspecified:
                reasons.append(f"blocked_ip_scope:{addr}")
        except ValueError:
            pass
    return {"url": raw, "host": host, "safe": not reasons, "reasons": reasons}


def extract_ci_stages_and_jobs(raw_yaml: str) -> dict[str, Any]:
    """Parse top-level stages, jobs, stage assignments, and needs dependencies lightly."""
    stages: list[str] = []
    jobs: dict[str, dict[str, Any]] = {}
    section: str | None = None
    in_needs = False
    for raw_line in (raw_yaml or "").splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        stripped = raw_line.strip()
        if indent == 0 and stripped.endswith(":"):
            section = stripped[:-1].strip()
            in_needs = False
            if section not in _RESERVED_CI_KEYS and not section.startswith("."):
                jobs.setdefault(section, {"stage": "test", "needs": []})
        elif section == "stages" and stripped.startswith("- "):
            stages.append(stripped[2:].strip().strip("'\""))
        elif section in jobs:
            if stripped.startswith("stage:"):
                jobs[section]["stage"] = stripped.split(":", 1)[1].strip().strip("'\"")
                in_needs = False
            elif stripped.startswith("needs:"):
                inline = stripped.split(":", 1)[1].strip()
                if inline.startswith("[") and inline.endswith("]"):
                    jobs[section]["needs"] = [tok.strip().strip("'\"") for tok in inline[1:-1].split(",") if tok.strip()]
                    in_needs = False
                else:
                    in_needs = True
            elif in_needs and stripped.startswith("- "):
                jobs[section]["needs"].append(stripped[2:].strip().strip("'\""))
            elif indent <= 2 and not stripped.startswith("- "):
                in_needs = False
    return {"stages": stages or ["build", "test", "deploy"], "jobs": jobs}


def detect_needs_dag_cycles(jobs_map: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Return job names trapped inside circular `needs:` dependencies via Kahn's algorithm."""
    indegree: dict[str, int] = {name: 0 for name in jobs_map}
    edges: dict[str, list[str]] = defaultdict(list)
    for job_name, meta in jobs_map.items():
        for dep in coerce_str_list(meta.get("needs")):
            if dep in jobs_map:
                edges[dep].append(job_name)
                indegree[job_name] += 1
    queue = deque(sorted(name for name, deg in indegree.items() if deg == 0))
    visited = 0
    while queue:
        current = queue.popleft()
        visited += 1
        for nxt in edges.get(current, ()):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    if visited == len(jobs_map):
        return []
    return sorted(name for name, deg in indegree.items() if deg > 0)


def topological_job_batches(jobs_map: Mapping[str, Mapping[str, Any]]) -> list[list[str]]:
    """Compute wave-by-wave parallel execution batches from a cycle-free job DAG."""
    if detect_needs_dag_cycles(jobs_map):
        raise ValueError("Cannot schedule DAG batches while circular needs dependencies exist")
    indegree: dict[str, int] = {name: 0 for name in jobs_map}
    dependents: dict[str, list[str]] = defaultdict(list)
    for job_name, meta in jobs_map.items():
        for dep in coerce_str_list(meta.get("needs")):
            if dep in jobs_map:
                dependents[dep].append(job_name)
                indegree[job_name] += 1
    frontier = sorted(name for name, deg in indegree.items() if deg == 0)
    batches: list[list[str]] = []
    while frontier:
        batches.append(frontier)
        nxt_frontier: list[str] = []
        for done_job in frontier:
            for child in dependents.get(done_job, ()):
                indegree[child] -= 1
                if indegree[child] == 0:
                    nxt_frontier.append(child)
        frontier = sorted(nxt_frontier)
    return batches


def estimate_pipeline_critical_path(
    jobs_map: Mapping[str, Mapping[str, Any]],
    *,
    default_job_seconds: int = 45,
) -> dict[str, Any]:
    """Estimate longest sequential runtime path across a DAG using topological DP."""
    batches = topological_job_batches(jobs_map)
    dist: dict[str, int] = {}
    for batch in batches:
        for job in batch:
            dur = max(1, coerce_int(jobs_map[job].get("duration_seconds"), default_job_seconds))
            deps = [dep for dep in coerce_str_list(jobs_map[job].get("needs")) if dep in dist]
            best_prev = max((dist[dep] for dep in deps), default=0)
            dist[job] = best_prev + dur
    critical_seconds = max(dist.values(), default=0)
    bottleneck = max(dist.items(), key=lambda pair: pair[1])[0] if dist else ""
    return {"wave_count": len(batches), "batches": batches, "critical_path_seconds": critical_seconds, "bottleneck_job": bottleneck}


def expand_matrix_combinations(matrix_spec: Mapping[str, Sequence[Any]], *, max_jobs: int = 64) -> list[dict[str, Any]]:
    """Expand GitLab parallel:matrix axes into concrete job variable dictionaries."""
    if not matrix_spec:
        return []
    keys = list(matrix_spec.keys())
    value_lists = [list(matrix_spec[k]) for k in keys]
    expanded: list[dict[str, Any]] = []
    for combo in product(*value_lists):
        if len(expanded) >= max(1, int(max_jobs)):
            break
        expanded.append(dict(zip(keys, combo, strict=True)))
    return expanded


def diff_ci_configs(before: GitLabCiConfigRecord, after: GitLabCiConfigRecord) -> dict[str, Any]:
    """Compare two versions of a repository's CI configuration."""
    return {
        "config_id": after.id,
        "yaml_changed": before.content_sha256 != after.content_sha256,
        "added_stages": [s for s in after.stages if s not in before.stages],
        "removed_stages": [s for s in before.stages if s not in after.stages],
        "job_count_delta": after.job_count - before.job_count,
        "status_change": f"{before.validation_status} -> {after.validation_status}",
        "version_delta": after.version_number - before.version_number,
    }


def compute_ci_health_summary(configs: Sequence[GitLabCiConfigRecord]) -> dict[str, Any]:
    """Compute portfolio distribution of valid, warning, invalid, and SSRF-blocked configs."""
    counts = {"valid": 0, "warning": 0, "invalid": 0, "blocked_ssrf": 0}
    active = 0
    total_jobs = 0
    for cfg in configs:
        counts[cfg.validation_status] = counts.get(cfg.validation_status, 0) + 1
        active += 1 if cfg.is_active else 0
        total_jobs += cfg.job_count
    return {"total": len(configs), "active": active, "total_jobs": total_jobs, "by_status": counts}


def validate_stage_ordering_against_needs(
    stages: Sequence[str],
    jobs_map: Mapping[str, Mapping[str, Any]],
) -> dict[str, list[str]]:
    """Validate that `needs:` references exist and flag forward-stage dependency inversions."""
    stage_index = {name: idx for idx, name in enumerate(stages)}
    errors: list[str] = []
    warnings: list[str] = []
    for job_name, meta in sorted(jobs_map.items()):
        job_stage = str(meta.get("stage") or "test")
        if job_stage not in stage_index:
            errors.append(f"unknown_stage:{job_name}:{job_stage}")
            continue
        for dep in coerce_str_list(meta.get("needs")):
            if dep not in jobs_map:
                errors.append(f"missing_need:{job_name}->{dep}")
                continue
            dep_stage = str(jobs_map[dep].get("stage") or "test")
            if dep_stage in stage_index and stage_index[dep_stage] > stage_index[job_stage]:
                warnings.append(f"stage_inversion:{job_name}({job_stage})->needs->{dep}({dep_stage})")
    return {"errors": errors, "warnings": warnings}


def evaluate_ci_job_rules(
    rules: Sequence[Mapping[str, Any]],
    *,
    ref_name: str = "main",
    changed_files: Sequence[str] = (),
    variables: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Evaluate GitLab CI `rules:` clauses locally using branch equality and `changes:` globs."""
    env = {"CI_COMMIT_BRANCH": ref_name, "CI_COMMIT_REF_NAME": ref_name, **dict(variables or {})}
    if not rules:
        return {"run": True, "when": "on_success", "matched_index": None}
    for idx, rule in enumerate(rules):
        cond = str(rule.get("if") or "").strip()
        if cond and not _match_rule_condition(cond, env):
            continue
        globs = coerce_str_list(rule.get("changes"))
        if globs and not any(fnmatch(path, pattern) for path in changed_files for pattern in globs):
            continue
        when_value = str(rule.get("when") or "on_success").strip().lower()
        return {"run": when_value != "never", "when": when_value, "matched_index": idx}
    return {"run": False, "when": "never", "matched_index": None}


def _match_rule_condition(expr: str, env: Mapping[str, str]) -> bool:
    for op in ("==", "!="):
        if op not in expr:
            continue
        lhs, rhs = expr.split(op, 1)
        left_val = env.get(lhs.strip().lstrip("$"), lhs.strip().strip("'\""))
        right_val = env.get(rhs.strip().lstrip("$"), rhs.strip().strip("'\""))
        return left_val == right_val if op == "==" else left_val != right_val
    key = expr.lstrip("$").strip()
    return bool(env.get(key))


def render_dag_mermaid(stages: Sequence[str], jobs_map: Mapping[str, Mapping[str, Any]]) -> str:
    """Render a safe Mermaid flowchart LR representation of stages, jobs, and needs edges."""
    lines = ["flowchart LR"]
    node_ids: dict[str, str] = {}
    for idx, job_name in enumerate(sorted(jobs_map.keys()), start=1):
        safe_id = f"job_{idx}"
        node_ids[job_name] = safe_id
        stage_label = str(jobs_map[job_name].get("stage") or "test")
        safe_label = job_name.replace('"', "'")
        safe_stage = stage_label.replace('"', "'")
        lines.append(f'    {safe_id}["{safe_label} ({safe_stage})"]')
    for job_name, meta in sorted(jobs_map.items()):
        for dep in coerce_str_list(meta.get("needs")):
            if dep in node_ids:
                lines.append(f"    {node_ids[dep]} --> {node_ids[job_name]}")
    if not jobs_map and stages:
        for idx, stage in enumerate(stages, start=1):
            lines.append(f'    stg_{idx}["{stage.replace(chr(34), chr(39))}"]')
    return "\n".join(lines)


class GitLabCiResource(BaseSyncResource[GitLabCiConfigRecord]):
    """Synchronous client for /api/v1/gitlab-ci parsing, linting, DAG, and SSRF validation."""

    resource_path = "/api/v1/gitlab-ci"
    resource_name = "gitlab_ci_config"
    model_factory = staticmethod(GitLabCiConfigRecord.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        ref_name: str | None = None,
        validation_status: str | None = None,
        is_active: bool | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List stored .gitlab-ci.yml configurations."""
        size = max(1, min(200, int(page_size)))
        current = max(1, int(page))
        params = (
            FilterBuilder()
            .eq("repo_id", repo_id)
            .eq("ref_name", ref_name)
            .eq("validation_status", validation_status)
            .flag("is_active", is_active)
            .eq("limit", size)
            .eq("offset", (current - 1) * size)
            .search(query)
            .build()
        )
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def iter_all(self, *, page_size: int = 100, repo_id: str | None = None) -> list[GitLabCiConfigRecord]:
        """Enumerate all stored CI configs as typed GitLabCiConfigRecord items."""
        rows = self._iter_raw_all(page_size=page_size, params=compact_dict({"repo_id": repo_id}))
        return [GitLabCiConfigRecord.from_payload(row) for row in rows]

    def get(self, config_id: str) -> dict[str, Any]:
        """Fetch raw CI configuration record by UUID."""
        return self._expect_dict(self._get_item(config_id))

    def get_typed(self, config_id: str) -> GitLabCiConfigRecord:
        """Fetch CI configuration decoded as GitLabCiConfigRecord."""
        return GitLabCiConfigRecord.from_payload(self.get(config_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Create and optionally compile a .gitlab-ci.yml config (minimal {} supported)."""
        data = dict(payload or {})
        if "file_path" in data and data["file_path"] is not None:
            data["file_path"] = validate_ci_file_path(str(data["file_path"]))
        return self._expect_dict(self._post("", body=data))

    def update(self, config_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable CI config fields and trigger optional recompilation."""
        data = dict(changes)
        if data.get("file_path") is not None:
            data["file_path"] = validate_ci_file_path(str(data["file_path"]))
        return self._expect_dict(self._patch_item(config_id, "", body=data))

    def delete(self, config_id: str) -> dict[str, Any]:
        """Delete a CI configuration record."""
        return self._expect_dict(self._delete_item(config_id))

    def stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Fetch CI configuration validation and job count aggregates."""
        return self._expect_dict(self._get("stats", params=compact_dict({"repo_id": repo_id})))

    def export(self, *, fmt: Literal["csv", "json", "jsonl"] = "csv", repo_id: str | None = None) -> ExportArtifact:
        """Download OWASP-safe CSV or JSON CI config export."""
        return self._export_artifact("export", fmt=fmt, params=compact_dict({"format": fmt, "repo_id": repo_id}))

    def templates(self) -> dict[str, Any]:
        """Fetch built-in starter .gitlab-ci.yml templates."""
        return self._expect_dict(self._get("templates"))

    def lint(
        self,
        raw_yaml: str,
        *,
        ref_name: str = "main",
        changed_files: Sequence[str] = (),
        existing_files: Sequence[str] = (),
        branches: Sequence[str] = ("main", "feat/demo"),
        local_files: Mapping[str, str] | None = None,
    ) -> CiLintReport:
        """Lint and validate raw .gitlab-ci.yml content against compiler and SSRF rules."""
        body = {
            "raw_yaml": raw_yaml,
            "ref_name": ref_name,
            "changed_files": list(changed_files),
            "existing_files": list(existing_files),
            "branches": list(branches),
            "local_files": dict(local_files or {}),
        }
        return CiLintReport.from_payload(self._expect_dict(self._post("lint", body=body)))

    def dry_run(
        self,
        raw_yaml: str,
        *,
        ref_name: str = "main",
        changed_files: Sequence[str] = (),
        branches: Sequence[str] = ("main",),
    ) -> dict[str, Any]:
        """Simulate job evaluation and rules matching without persisting a config."""
        body = {"raw_yaml": raw_yaml, "ref_name": ref_name, "changed_files": list(changed_files), "branches": list(branches)}
        return self._expect_dict(self._post("dry-run", body=body))

    def validate_include(self, *, url: str = "", raw_yaml: str = "") -> ValidationReport:
        """Verify remote include URLs on the server (raises AnvilGitSSRFError on HTTP 400)."""
        raw = self._expect_dict(self._post("validate-include", body={"url": url, "raw_yaml": raw_yaml}))
        return ValidationReport.from_payload("gitlab_ci_include", raw)

    def compile(self, config_id: str) -> dict[str, Any]:
        """Recompile a stored CI config and refresh its DAG snapshot."""
        return self._expect_dict(self._post_item(config_id, "compile", body={}))

    def dag(self, config_id: str) -> dict[str, Any]:
        """Fetch compiled stage/job dependency DAG for a stored CI config."""
        return self._expect_dict(self._get_item(config_id, "dag"))

    def dry_run_config(
        self,
        config_id: str,
        *,
        ref_name: str = "main",
        changed_files: Sequence[str] = (),
    ) -> dict[str, Any]:
        """Simulate rule evaluation against a persisted CI configuration."""
        body = {"ref_name": ref_name, "changed_files": list(changed_files)}
        return self._expect_dict(self._post_item(config_id, "dry-run", body=body))

    def activate(self, config_id: str) -> dict[str, Any]:
        """Mark a stored CI config as active for its repository/ref."""
        return self._expect_dict(self._post_item(config_id, "activate", body={}))

    def lint_and_validate_includes(self, raw_yaml: str, *, ref_name: str = "main") -> dict[str, Any]:
        """Run local URL safety inspection alongside server lint and include checks."""
        remote_urls = extract_remote_include_urls(raw_yaml)
        local_checks = [inspect_include_url_safety(url) for url in remote_urls]
        parsed = extract_ci_stages_and_jobs(raw_yaml)
        cycles = detect_needs_dag_cycles(parsed["jobs"])
        lint_result = self.lint(raw_yaml, ref_name=ref_name)
        return {
            "lint": lint_result.raw,
            "valid": lint_result.valid and not cycles and all(c["safe"] for c in local_checks),
            "remote_includes": local_checks,
            "local_cycles": cycles,
            "local_stages": parsed["stages"],
        }

    def dry_run_with_rules(
        self,
        raw_yaml: str,
        *,
        ref_name: str = "main",
        changed_files: Sequence[str] = (),
        job_rules: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
    ) -> dict[str, Any]:
        """Combine server dry-run output with local stage-order checks and Mermaid DAG."""
        parsed = extract_ci_stages_and_jobs(raw_yaml)
        ordering = validate_stage_ordering_against_needs(parsed["stages"], parsed["jobs"])
        rule_decisions = {
            job: evaluate_ci_job_rules(rules, ref_name=ref_name, changed_files=changed_files)
            for job, rules in (job_rules or {}).items()
        }
        server_preview = self.dry_run(raw_yaml, ref_name=ref_name, changed_files=changed_files)
        return {
            "server_preview": server_preview,
            "ordering_errors": ordering["errors"],
            "ordering_warnings": ordering["warnings"],
            "rule_decisions": rule_decisions,
            "mermaid_dag": render_dag_mermaid(parsed["stages"], parsed["jobs"]),
        }


__all__ = [
    "CiDagStageSummary",
    "CiLintReport",
    "CiValidationStatus",
    "GitLabCiConfigRecord",
    "GitLabCiResource",
    "compute_ci_health_summary",
    "detect_needs_dag_cycles",
    "diff_ci_configs",
    "estimate_pipeline_critical_path",
    "evaluate_ci_job_rules",
    "expand_matrix_combinations",
    "extract_ci_stages_and_jobs",
    "extract_remote_include_urls",
    "inspect_include_url_safety",
    "render_dag_mermaid",
    "topological_job_batches",
    "validate_ci_file_path",
    "validate_stage_ordering_against_needs",
]
