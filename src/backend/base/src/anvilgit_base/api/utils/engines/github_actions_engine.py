"""GitHub Actions .github/workflows/*.yml parser, matrix compiler, expression evaluator, SSRF guard, and dry-run executor."""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import re
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.gitlab_ci_parser_engine import (
    GitLabCiCycleError,
    GitLabCiParseError,
    _deep_merge,
    expand_variables,
    parse_gitlab_ci_yaml,
    validate_remote_include_url,
)
from anvilgit_base.db.models import GitHubActionWorkflow

MAX_GHA_MATRIX_JOBS = 128
MAX_EXPR_TOKENS = 256
SUPPORTED_EVENTS = frozenset({
    "push", "pull_request", "pull_request_target", "workflow_dispatch",
    "workflow_call", "schedule", "release", "issues",
    "discussion", "repository_dispatch", "merge_group", "create", "delete",
})
ALLOWED_PERMISSION_SCOPES = frozenset({
    "actions", "checks", "contents", "deployments", "discussions", "id-token",
    "issues", "packages", "pages", "pull-requests", "security-events", "statuses",
})
ACTION_REF_RE = re.compile(r"^(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+)(?:/(?P<path>[A-Za-z0-9_./-]+))?@(?P<ref>.+)$")
EXPR_WRAP_RE = re.compile(r"\$\{\{\s*(.*?)\s*\}\}", re.DOTALL)
CRON_FIELD_RE = re.compile(r"^[\d*/,L?W#-]+$")
SHA_REF_RE = re.compile(r"^[0-9a-f]{40}$")
URL_EXTRACT_RE = re.compile(r"(?:https?|file|gopher|ftp|dict|ldap|ldaps)://[^\s'\"<>]+", re.IGNORECASE)
SECRET_NAME_RE = re.compile(r"(?:TOKEN|SECRET|PASSWORD|API_KEY|PRIVATE_KEY|WEBHOOK)", re.IGNORECASE)
TOKEN_RE = re.compile(
    r"""\s*(?:
        (?P<LP>\()|
        (?P<RP>\))|
        (?P<COMMA>,)|
        (?P<OP>==|!=|<=|>=|&&|\|\||!|<|>)|
        (?P<STR>'(?:''|[^'])*')|
        (?P<NUM>-?\d+(?:\.\d+)?)|
        (?P<IDENT>[A-Za-z_][A-Za-z0-9_.-]*)
    )""",
    re.VERBOSE,
)


class WorkflowValidationError(ValueError):
    """Raised when a GitHub Actions workflow violates schema or matrix rules."""


@dataclass(frozen=True)
class CompiledActionJob:
    job_id: str
    base_job_id: str
    display_name: str
    runs_on: list[str]
    needs: list[str]
    if_expr: str
    matrix: dict[str, Any]
    fail_fast: bool
    max_parallel: int
    continue_on_error: bool
    timeout_minutes: int
    env: dict[str, str]
    steps: list[dict[str, Any]]
    outputs: dict[str, str]
    uses_workflow: str = ""
    estimated_seconds: float = 30.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CompiledWorkflow:
    name: str
    content_sha256: str
    triggers: list[str]
    trigger_config: dict[str, Any]
    permissions: dict[str, str]
    env: dict[str, str]
    jobs: list[dict[str, Any]]
    dag_layers: list[list[str]]
    topological_order: list[str]
    critical_path: list[str]
    matrix_summary: dict[str, int]
    estimated_serial_seconds: float
    estimated_parallel_seconds: float
    validation_status: str
    errors: list[str]
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class _ExprParser:
    """Safe recursive-descent evaluator for GitHub Actions expressions (zero eval)."""

    def __init__(self, tokens: list[tuple[str, str]], ctx: Mapping[str, Any], default_status: str = "success") -> None:
        self.tokens = tokens
        self.pos = 0
        self.ctx = ctx
        self.default_status = default_status

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def consume(self, expected_kind: str | None = None) -> tuple[str, str]:
        tok = self.peek()
        if tok is None:
            raise WorkflowValidationError("Unexpected end of workflow expression")
        if expected_kind and tok[0] != expected_kind:
            raise WorkflowValidationError(f"Expected {expected_kind}, got {tok[0]} ({tok[1]!r})")
        self.pos += 1
        return tok

    def parse(self) -> Any:
        if not self.tokens:
            return False
        value = self.parse_or()
        if self.pos != len(self.tokens):
            raise WorkflowValidationError(f"Unexpected trailing token in expression: {self.tokens[self.pos][1]!r}")
        return value

    def parse_or(self) -> Any:
        left = self.parse_and()
        while (tok := self.peek()) and tok == ("OP", "||"):
            self.consume()
            right = self.parse_and()
            left = left if _gh_truthy(left) else right
        return left

    def parse_and(self) -> Any:
        left = self.parse_equality()
        while (tok := self.peek()) and tok == ("OP", "&&"):
            self.consume()
            right = self.parse_equality()
            left = right if _gh_truthy(left) else left
        return left

    def parse_equality(self) -> Any:
        left = self.parse_compare()
        while (tok := self.peek()) and tok[0] == "OP" and tok[1] in ("==", "!="):
            op = self.consume()[1]
            right = self.parse_compare()
            eq = _gh_equals(left, right)
            left = eq if op == "==" else not eq
        return left

    def parse_compare(self) -> Any:
        left = self.parse_unary()
        while (tok := self.peek()) and tok[0] == "OP" and tok[1] in ("<", "<=", ">", ">="):
            op = self.consume()[1]
            right = self.parse_unary()
            ln, rn = _to_number(left), _to_number(right)
            if op == "<":
                left = ln < rn
            elif op == "<=":
                left = ln <= rn
            elif op == ">":
                left = ln > rn
            else:
                left = ln >= rn
        return left

    def parse_unary(self) -> Any:
        tok = self.peek()
        if tok == ("OP", "!"):
            self.consume()
            return not _gh_truthy(self.parse_unary())
        return self.parse_primary()

    def parse_primary(self) -> Any:
        tok = self.consume()
        kind, text = tok
        if kind == "LP":
            val = self.parse_or()
            self.consume("RP")
            return val
        if kind == "STR":
            return text[1:-1].replace("''", "'")
        if kind == "NUM":
            return float(text) if "." in text else int(text)
        if kind == "IDENT":
            if self.peek() == ("LP", "("):
                return self._call_func(text.lower())
            lower = text.lower()
            if lower == "true":
                return True
            if lower == "false":
                return False
            if lower == "null":
                return None
            return _resolve_dotted(self.ctx, text)
        raise WorkflowValidationError(f"Unexpected token in workflow expression: {text!r}")

    def _call_func(self, fn_name: str) -> Any:
        self.consume("LP")
        args: list[Any] = []
        if self.peek() != ("RP", ")"):
            while True:
                args.append(self.parse_or())
                if self.peek() == ("COMMA", ","):
                    self.consume()
                else:
                    break
        self.consume("RP")
        if fn_name == "success":
            return self.default_status == "success"
        if fn_name == "failure":
            return self.default_status == "failure"
        if fn_name == "cancelled":
            return self.default_status == "cancelled"
        if fn_name == "always":
            return True
        if fn_name == "contains" and len(args) == 2:
            haystack, needle = args[0], args[1]
            if isinstance(haystack, (list, tuple, set)):
                return any(_gh_equals(item, needle) for item in haystack)
            return str(needle).lower() in str(haystack or "").lower()
        if fn_name == "startswith" and len(args) == 2:
            return str(args[0] or "").lower().startswith(str(args[1] or "").lower())
        if fn_name == "endswith" and len(args) == 2:
            return str(args[0] or "").lower().endswith(str(args[1] or "").lower())
        if fn_name == "join" and len(args) >= 1:
            sep = str(args[1]) if len(args) > 1 else ", "
            seq = args[0] if isinstance(args[0], (list, tuple)) else [args[0]]
            return sep.join(str(x) for x in seq)
        if fn_name == "format" and len(args) >= 1:
            template = str(args[0])
            for idx, val in enumerate(args[1:]):
                template = template.replace(f"{{{idx}}}", str(val))
            return template
        if fn_name == "tojson" and len(args) == 1:
            return json.dumps(args[0], sort_keys=True)
        if fn_name == "fromjson" and len(args) == 1:
            return json.loads(str(args[0]))
        if fn_name == "hashfiles" and len(args) >= 1:
            return hashlib.sha256("|".join(str(a) for a in args).encode("utf-8")).hexdigest()
        raise WorkflowValidationError(f"Unsupported or invalid expression function: {fn_name}({len(args)} args)")


def _gh_truthy(val: Any) -> bool:
    if val is None or val is False:
        return False
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        return len(val) > 0
    return True


def _to_number(val: Any) -> float:
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float)):
        return float(val)
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val))
    except ValueError:
        return 0.0


def _gh_equals(left: Any, right: Any) -> bool:
    if isinstance(left, str) and isinstance(right, str):
        return left.lower() == right.lower()
    if isinstance(left, bool) or isinstance(right, bool):
        return _gh_truthy(left) == _gh_truthy(right)
    if left is None or right is None:
        return left is None and right is None
    if isinstance(left, (int, float)) or isinstance(right, (int, float)):
        return _to_number(left) == _to_number(right)
    return left == right


def _resolve_dotted(ctx: Mapping[str, Any], path: str) -> Any:
    current: Any = ctx
    for segment in path.split("."):
        if isinstance(current, Mapping):
            matched_key = next((k for k in current if str(k).lower() == segment.lower()), None)
            if matched_key is None:
                return ""
            current = current[matched_key]
        else:
            return ""
    return current


def evaluate_expression(expr: str, context: Mapping[str, Any], *, default_status: str = "success") -> Any:
    """Safely evaluate a GitHub Actions `if:` or `${{ ... }}` expression."""
    cleaned = expr.strip()
    wrapped = EXPR_WRAP_RE.fullmatch(cleaned)
    inner = wrapped.group(1).strip() if wrapped else cleaned
    tokens: list[tuple[str, str]] = []
    pos = 0
    while pos < len(inner):
        match = TOKEN_RE.match(inner, pos)
        if not match:
            raise WorkflowValidationError(f"Illegal syntax in expression near: {inner[pos : pos + 24]!r}")
        if match.end() == pos:
            break
        pos = match.end()
        if len(tokens) >= MAX_EXPR_TOKENS:
            raise WorkflowValidationError("Expression token limit exceeded")
        for kind, val in match.groupdict().items():
            if val is not None:
                tokens.append((kind, val))
                break
    return _ExprParser(tokens, context, default_status=default_status).parse()


def interpolate_expressions(template: str, context: Mapping[str, Any]) -> str:
    """Replace embedded `${{ ... }}` markers in step/env strings."""
    def _sub(match: re.Match[str]) -> str:
        val = evaluate_expression(match.group(1), context)
        return "" if val is None else str(val)
    return EXPR_WRAP_RE.sub(_sub, template)


def parse_workflow_triggers(raw_on: Any, warnings: list[str]) -> tuple[list[str], dict[str, Any]]:
    """Normalize string, list, or mapping `on:` workflow trigger blocks."""
    if raw_on is None:
        raise WorkflowValidationError("Workflow must declare an 'on' trigger block")
    if isinstance(raw_on, str):
        events = [raw_on.strip()]
        cfg: dict[str, Any] = {events[0]: {}}
    elif isinstance(raw_on, list):
        events = [str(e).strip() for e in raw_on if str(e).strip()]
        cfg = {ev: {} for ev in events}
    elif isinstance(raw_on, Mapping):
        events = [str(k).strip() for k in raw_on.keys()]
        cfg = {str(k).strip(): copy.deepcopy(v) if v is not None else {} for k, v in raw_on.items()}
    else:
        raise WorkflowValidationError("Invalid 'on' trigger definition type")

    for ev in events:
        if ev not in SUPPORTED_EVENTS:
            warnings.append(f"Unrecognized trigger event '{ev}'.")
    schedule_cfg = cfg.get("schedule")
    if isinstance(schedule_cfg, list):
        for entry in schedule_cfg:
            cron = str(entry.get("cron", "")).strip() if isinstance(entry, Mapping) else ""
            fields = cron.split()
            if len(fields) != 5 or not all(CRON_FIELD_RE.fullmatch(f) for f in fields):
                raise WorkflowValidationError(f"Invalid 5-field cron expression in schedule: {cron!r}")
    return sorted(set(events)), cfg


def normalize_permissions(raw_perms: Any, warnings: list[str]) -> dict[str, str]:
    """Validate GitHub Actions `permissions:` block and warn on overly broad grants."""
    if raw_perms is None:
        return {"contents": "read"}
    if isinstance(raw_perms, str):
        mode = raw_perms.strip().lower()
        if mode == "write-all":
            warnings.append("Workflow grants 'permissions: write-all'; prefer least-privilege scopes.")
            return {"all": "write"}
        if mode == "read-all":
            return {"all": "read"}
        raise WorkflowValidationError(f"Unknown permissions shorthand: {raw_perms!r}")
    if isinstance(raw_perms, Mapping):
        out: dict[str, str] = {}
        for scope, level in raw_perms.items():
            s_name = str(scope).strip().lower()
            s_level = str(level).strip().lower()
            if s_name not in ALLOWED_PERMISSION_SCOPES:
                warnings.append(f"Non-standard permission scope '{s_name}'.")
            if s_level not in ("read", "write", "none"):
                raise WorkflowValidationError(f"Invalid permission level '{s_level}' for '{s_name}'")
            out[s_name] = s_level
        return out
    raise WorkflowValidationError("Invalid 'permissions' field type")


def _audit_urls_in_value(value: Any, *, field_label: str) -> None:
    """Enforce SSRF HTTP 400 checks on any remote URL embedded in action/webhook fields."""
    if isinstance(value, str):
        for url in URL_EXTRACT_RE.findall(value):
            validate_remote_include_url(url)
    elif isinstance(value, Mapping):
        for key, item in value.items():
            if str(key).lower() in ("webhook", "webhook_url", "callback_url", "action_url", "remote_url", "url"):
                if isinstance(item, str) and item.strip():
                    validate_remote_include_url(item.strip())
            _audit_urls_in_value(item, field_label=field_label)
    elif isinstance(value, list):
        for entry in value:
            _audit_urls_in_value(entry, field_label=field_label)


def validate_action_uses_ref(uses_ref: str, warnings: list[str]) -> dict[str, str]:
    """Validate `uses:` action or reusable workflow reference with SSRF HTTP 400 protection."""
    ref = (uses_ref or "").strip()
    if not ref:
        raise WorkflowValidationError("Empty 'uses' action reference")
    if ref.startswith(("http://", "https://", "ftp://", "file://", "gopher://")):
        validate_remote_include_url(ref)
        return {"kind": "remote_url", "ref": ref}
    if ref.startswith("./"):
        if ".." in ref.split("/"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Path traversal in local action: {ref!r}")
        return {"kind": "local", "ref": ref}
    if ref.startswith("docker://"):
        image = ref[9:]
        if "://" in image or image.startswith(("127.", "169.254.", "localhost", "10.")):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Blocked unsafe docker action ref: {ref!r}")
        return {"kind": "docker", "ref": ref}
    match = ACTION_REF_RE.fullmatch(ref)
    if not match:
        raise WorkflowValidationError(f"Malformed GitHub Action uses reference: {ref!r}")
    tag_or_sha = match.group("ref")
    if tag_or_sha in ("main", "master", "HEAD") or not SHA_REF_RE.fullmatch(tag_or_sha):
        if tag_or_sha in ("main", "master", "HEAD"):
            warnings.append(f"Action '{ref}' is pinned to mutable branch '{tag_or_sha}'; pin to commit SHA.")
    return {
        "kind": "repository",
        "owner": match.group("owner"),
        "repo": match.group("repo"),
        "path": match.group("path") or "",
        "ref": tag_or_sha,
    }


def _keys_subset_match(base_combo: Mapping[str, Any], candidate: Mapping[str, Any], shared_keys: set[str]) -> bool:
    for key in shared_keys:
        if key in candidate and candidate[key] != base_combo.get(key):
            return False
    return True


def expand_strategy_matrix(job_id: str, strategy: Mapping[str, Any] | None) -> tuple[list[dict[str, Any]], bool, int]:
    """Expand GitHub Actions `strategy.matrix` honoring exclude hard-errors and include merge/append rules."""
    if not isinstance(strategy, Mapping):
        return [{}], True, 4
    fail_fast = bool(strategy.get("fail-fast", True))
    raw_max_p = strategy.get("max-parallel", 4)
    max_parallel = max(1, min(int(raw_max_p) if isinstance(raw_max_p, int) else 4, 20))
    raw_matrix = strategy.get("matrix")
    if not isinstance(raw_matrix, Mapping) or not raw_matrix:
        return [{}], fail_fast, max_parallel

    matrix_copy = copy.deepcopy(dict(raw_matrix))
    includes = matrix_copy.pop("include", []) or []
    excludes = matrix_copy.pop("exclude", []) or []
    axis_keys = set(matrix_copy.keys())

    for excl in excludes:
        if not isinstance(excl, Mapping):
            raise WorkflowValidationError(f"Job '{job_id}' matrix.exclude items must be mappings")
        for key in excl.keys():
            if key not in axis_keys:
                raise WorkflowValidationError(
                    f"Matrix exclude key '{key}' in job '{job_id}' does not match any matrix axis"
                )

    combos: list[dict[str, Any]] = []
    if axis_keys:
        ordered_keys = sorted(axis_keys)
        value_lists = [
            matrix_copy[k] if isinstance(matrix_copy[k], list) else [matrix_copy[k]]
            for k in ordered_keys
        ]
        for prod in itertools.product(*value_lists):
            combo = dict(zip(ordered_keys, prod, strict=True))
            if any(all(combo.get(k) == v for k, v in excl.items()) for excl in excludes):
                continue
            combos.append(combo)
            if len(combos) > MAX_GHA_MATRIX_JOBS:
                raise WorkflowValidationError(f"Job '{job_id}' matrix exceeds {MAX_GHA_MATRIX_JOBS} jobs")

    for inc in includes:
        if not isinstance(inc, Mapping):
            continue
        matched = False
        for combo in combos:
            if axis_keys and _keys_subset_match(combo, inc, axis_keys):
                matched = True
                for ik, iv in inc.items():
                    combo[ik] = copy.deepcopy(iv)
        if not matched:
            combos.append(dict(inc))
            if len(combos) > MAX_GHA_MATRIX_JOBS:
                raise WorkflowValidationError(f"Job '{job_id}' matrix exceeds {MAX_GHA_MATRIX_JOBS} jobs")

    return (combos or [{}]), fail_fast, max_parallel


def _schedule_job_dag(jobs: Sequence[CompiledActionJob]) -> tuple[list[list[str]], list[str], list[str], float, float]:
    by_id = {j.job_id: j for j in jobs}
    indegree = {j.job_id: 0 for j in jobs}
    adj: dict[str, list[str]] = defaultdict(list)
    for job in jobs:
        for dep in job.needs:
            if dep == job.job_id:
                raise GitLabCiCycleError(f"Action job '{job.job_id}' depends on itself")
            if dep not in by_id:
                raise WorkflowValidationError(f"Action job '{job.job_id}' needs unknown job '{dep}'")
            adj[dep].append(job.job_id)
            indegree[job.job_id] += 1

    queue = deque(sorted(jid for jid, deg in indegree.items() if deg == 0))
    layers: list[list[str]] = []
    topo: list[str] = []
    while queue:
        layer = list(queue)
        queue.clear()
        layers.append(layer)
        nxt: list[str] = []
        for cur in layer:
            topo.append(cur)
            for child in adj[cur]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    nxt.append(child)
        queue.extend(sorted(nxt))
    if len(topo) != len(jobs):
        cyclic = sorted(jid for jid in by_id if jid not in topo)
        raise GitLabCiCycleError(f"Circular needs graph in GitHub workflow: {', '.join(cyclic)}")

    ends: dict[str, float] = {}
    prev: dict[str, str | None] = {}
    for jid in topo:
        job = by_id[jid]
        best = 0.0
        parent: str | None = None
        for dep in job.needs:
            if ends[dep] > best:
                best = ends[dep]
                parent = dep
        ends[jid] = best + job.estimated_seconds
        prev[jid] = parent
    if not topo:
        return [], [], [], 0.0, 0.0
    tail = max(topo, key=lambda n: ends[n])
    crit: list[str] = []
    cur_node: str | None = tail
    while cur_node is not None:
        crit.append(cur_node)
        cur_node = prev[cur_node]
    crit.reverse()
    serial = round(sum(j.estimated_seconds for j in jobs), 2)
    parallel = round(ends[tail], 2)
    return layers, topo, crit, serial, parallel


def compile_workflow_yaml(raw_yaml: str) -> CompiledWorkflow:
    """Parse, SSRF-validate, expand strategy.matrix, and build DAG for a GitHub Actions workflow."""
    digest = hashlib.sha256((raw_yaml or "").encode("utf-8")).hexdigest()
    try:
        doc = parse_gitlab_ci_yaml(raw_yaml)
    except GitLabCiParseError as exc:
        raise WorkflowValidationError(str(exc)) from exc

    errors: list[str] = []
    warnings: list[str] = []
    raw_on = doc.get("on") if "on" in doc else doc.get(True)
    triggers, trigger_cfg = parse_workflow_triggers(raw_on, warnings)
    permissions = normalize_permissions(doc.get("permissions"), warnings)
    wf_env = {str(k): str(v) for k, v in (doc.get("env") or {}).items()} if isinstance(doc.get("env"), Mapping) else {}
    _audit_urls_in_value(trigger_cfg, field_label="on")
    _audit_urls_in_value(wf_env, field_label="env")

    raw_jobs = doc.get("jobs")
    if not isinstance(raw_jobs, Mapping) or not raw_jobs:
        raise WorkflowValidationError("Workflow must define a non-empty 'jobs' mapping")

    compiled: list[CompiledActionJob] = []
    base_variants: dict[str, list[str]] = defaultdict(list)
    matrix_summary: dict[str, int] = {}

    for base_id in sorted(raw_jobs.keys()):
        jdef = raw_jobs[base_id]
        if not isinstance(jdef, Mapping):
            errors.append(f"Job '{base_id}' definition must be a mapping")
            continue
        _audit_urls_in_value(jdef, field_label=f"jobs.{base_id}")
        raw_runs_on = jdef.get("runs-on", ["ubuntu-latest"])
        runs_on = [str(r) for r in raw_runs_on] if isinstance(raw_runs_on, list) else [str(raw_runs_on)]
        raw_needs = jdef.get("needs")
        needs_base = [str(n) for n in raw_needs] if isinstance(raw_needs, list) else ([str(raw_needs)] if raw_needs else [])
        combos, fail_fast, max_parallel = expand_strategy_matrix(base_id, jdef.get("strategy"))
        matrix_summary[base_id] = len(combos)

        uses_wf = str(jdef.get("uses", "")).strip()
        if uses_wf:
            validate_action_uses_ref(uses_wf, warnings)

        raw_steps = jdef.get("steps") or []
        norm_steps: list[dict[str, Any]] = []
        if not uses_wf and not raw_steps:
            errors.append(f"Job '{base_id}' must declare either 'steps' or reusable workflow 'uses'")
        for s_idx, step in enumerate(raw_steps, start=1):
            if not isinstance(step, Mapping):
                continue
            step_uses = str(step.get("uses", "")).strip()
            if step_uses:
                validate_action_uses_ref(step_uses, warnings)
            step_with = dict(step.get("with") or {}) if isinstance(step.get("with"), Mapping) else {}
            _audit_urls_in_value(step_with, field_label=f"jobs.{base_id}.steps[{s_idx}].with")
            norm_steps.append(
                {
                    "id": str(step.get("id", f"step_{s_idx}")),
                    "name": str(step.get("name", step_uses or f"Step {s_idx}")),
                    "uses": step_uses,
                    "run": str(step.get("run", "")),
                    "if": str(step.get("if", "")),
                    "with": step_with,
                    "env": {str(k): str(v) for k, v in (step.get("env") or {}).items()} if isinstance(step.get("env"), Mapping) else {},
                    "continue_on_error": bool(step.get("continue-on-error", False)),
                }
            )

        job_env = _deep_merge(wf_env, dict(jdef.get("env") or {}) if isinstance(jdef.get("env"), Mapping) else {})
        outputs = {str(k): str(v) for k, v in (jdef.get("outputs") or {}).items()} if isinstance(jdef.get("outputs"), Mapping) else {}
        timeout_min = max(1, min(360, int(jdef.get("timeout-minutes", 60))))
        est_sec = round(max(12.0, 15.0 + len(norm_steps) * 16.0), 2)

        for combo in combos:
            if combo:
                label = ", ".join(f"{v}" for _, v in sorted(combo.items()))
                expanded_id = f"{base_id} ({label})"
            else:
                expanded_id = base_id
            compiled.append(
                CompiledActionJob(
                    job_id=expanded_id,
                    base_job_id=base_id,
                    display_name=str(jdef.get("name", expanded_id)),
                    runs_on=runs_on,
                    needs=needs_base,
                    if_expr=str(jdef.get("if", "")),
                    matrix=combo,
                    fail_fast=fail_fast,
                    max_parallel=max_parallel,
                    continue_on_error=bool(jdef.get("continue-on-error", False)),
                    timeout_minutes=timeout_min,
                    env={str(k): str(v) for k, v in job_env.items()},
                    steps=copy.deepcopy(norm_steps),
                    outputs=outputs,
                    uses_workflow=uses_wf,
                    estimated_seconds=est_sec,
                )
            )
            base_variants[base_id].append(expanded_id)

    final_jobs: list[CompiledActionJob] = []
    for job in compiled:
        resolved_needs: list[str] = []
        for dep in job.needs:
            if dep in base_variants:
                resolved_needs.extend(base_variants[dep])
            else:
                resolved_needs.append(dep)
        final_jobs.append(CompiledActionJob(**{**asdict(job), "needs": sorted(set(resolved_needs))}))

    layers, topo, crit, serial, parallel = _schedule_job_dag(final_jobs)
    val_status = "invalid" if errors else ("warning" if warnings else "valid")
    return CompiledWorkflow(
        name=str(doc.get("name", "Untitled Workflow")),
        content_sha256=digest,
        triggers=triggers,
        trigger_config=trigger_cfg,
        permissions=permissions,
        env=wf_env,
        jobs=[j.to_dict() for j in final_jobs],
        dag_layers=layers,
        topological_order=topo,
        critical_path=crit,
        matrix_summary=matrix_summary,
        estimated_serial_seconds=serial,
        estimated_parallel_seconds=parallel,
        validation_status=val_status,
        errors=errors,
        warnings=warnings,
    )


def _mask_secret_env(env_map: Mapping[str, str]) -> dict[str, str]:
    return {k: ("***" if SECRET_NAME_RE.search(k) else v) for k, v in env_map.items()}


def simulate_workflow_dry_run(
    raw_yaml: str,
    *,
    event_name: str = "push",
    ref_name: str = "refs/heads/main",
    actor: str = "anvil-agent",
    repository: str = "anvil-labs/anvil-core",
    inputs: Mapping[str, Any] | None = None,
    secrets: Mapping[str, str] | None = None,
    fail_job_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """Simulate GitHub Actions execution honoring `if:` expressions, needs DAG, fail-fast, and secret masking."""
    compiled = compile_workflow_yaml(raw_yaml)
    by_id = {j["job_id"]: j for j in compiled.jobs}
    failed_set = set(fail_job_ids)
    needs_ctx: dict[str, dict[str, Any]] = {}
    job_results: list[dict[str, Any]] = []
    aborted_bases: set[str] = set()
    overall_conclusion = "success"

    for layer in compiled.dag_layers:
        for jid in layer:
            job = by_id[jid]
            base_id = job["base_job_id"]
            dep_results = [needs_ctx.get(dep, {}).get("result", "success") for dep in job["needs"]]
            upstream_status = "failure" if "failure" in dep_results else ("cancelled" if "cancelled" in dep_results else "success")
            eval_ctx = {
                "github": {
                    "event_name": event_name,
                    "ref": ref_name,
                    "actor": actor,
                    "repository": repository,
                },
                "runner": {"os": "Linux", "arch": "X64"},
                "matrix": job["matrix"],
                "env": job["env"],
                "inputs": dict(inputs or {}),
                "secrets": dict(secrets or {}),
                "needs": needs_ctx,
            }
            if base_id in aborted_bases:
                needs_ctx[jid] = {"result": "cancelled", "outputs": {}}
                job_results.append({"job_id": jid, "status": "completed", "conclusion": "cancelled", "reason": "matrix_fail_fast", "steps": []})
                continue

            should_run = True
            if job["if_expr"]:
                should_run = _gh_truthy(evaluate_expression(job["if_expr"], eval_ctx, default_status=upstream_status))
            elif upstream_status != "success":
                should_run = False

            if not should_run:
                needs_ctx[jid] = {"result": "skipped", "outputs": {}}
                job_results.append({"job_id": jid, "status": "completed", "conclusion": "skipped", "reason": "if_condition", "steps": []})
                continue

            step_logs: list[dict[str, Any]] = []
            job_failed = jid in failed_set or base_id in failed_set
            for step in job["steps"]:
                s_if = step.get("if", "")
                if s_if and not _gh_truthy(evaluate_expression(s_if, eval_ctx, default_status="success")):
                    step_logs.append({"name": step["name"], "conclusion": "skipped"})
                    continue
                rendered_run = expand_variables(interpolate_expressions(step["run"], eval_ctx), job["env"]) if step["run"] else ""
                step_logs.append(
                    {
                        "name": step["name"],
                        "uses": step["uses"],
                        "command": rendered_run[:240],
                        "conclusion": "failure" if (job_failed and not step["continue_on_error"]) else "success",
                    }
                )
            conclusion = "failure" if (job_failed and not job["continue_on_error"]) else "success"
            if conclusion == "failure":
                overall_conclusion = "failure"
                if job["fail_fast"] and job["matrix"]:
                    aborted_bases.add(base_id)
            needs_ctx[jid] = {"result": conclusion, "outputs": dict(job["outputs"])}
            job_results.append(
                {
                    "job_id": jid,
                    "status": "completed",
                    "conclusion": conclusion,
                    "env": _mask_secret_env(job["env"]),
                    "matrix": job["matrix"],
                    "duration_seconds": job["estimated_seconds"],
                    "steps": step_logs,
                }
            )

    return {
        "workflow_name": compiled.name,
        "event_name": event_name,
        "is_dry_run": True,
        "conclusion": overall_conclusion,
        "dag_layers": compiled.dag_layers,
        "critical_path": compiled.critical_path,
        "estimated_parallel_seconds": compiled.estimated_parallel_seconds,
        "job_results": job_results,
    }


def compile_and_store_action_workflow(
    session: Session,
    *,
    org_id: str,
    repo_id: str,
    workflow_code: str,
    file_path: str,
    raw_yaml: str,
    ref_name: str = "main",
    created_by_id: str | None = None,
) -> GitHubActionWorkflow:
    """Compile and upsert a GitHubActionWorkflow row in SQLAlchemy."""
    compiled = compile_workflow_yaml(raw_yaml)
    existing = session.execute(
        select(GitHubActionWorkflow).where(
            GitHubActionWorkflow.repo_id == repo_id,
            GitHubActionWorkflow.workflow_code == workflow_code,
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.name = compiled.name
        existing.raw_yaml = raw_yaml
        existing.content_sha256 = compiled.content_sha256
        existing.triggers_json = compiled.triggers
        existing.permissions_json = compiled.permissions
        existing.env_json = compiled.env
        existing.jobs_json = compiled.jobs
        existing.matrix_summary_json = compiled.matrix_summary
        existing.compiled_dag_json = compiled.to_dict()
        existing.validation_status = compiled.validation_status
        existing.validation_errors_json = compiled.errors
        existing.validation_warnings_json = compiled.warnings
        existing.job_count = len(compiled.jobs)
        existing.version_number += 1
        session.flush()
        return existing

    row = GitHubActionWorkflow(
        org_id=org_id,
        repo_id=repo_id,
        created_by_id=created_by_id,
        workflow_code=workflow_code,
        name=compiled.name,
        file_path=file_path,
        ref_name=ref_name,
        raw_yaml=raw_yaml,
        content_sha256=compiled.content_sha256,
        triggers_json=compiled.triggers,
        permissions_json=compiled.permissions,
        env_json=compiled.env,
        jobs_json=compiled.jobs,
        matrix_summary_json=compiled.matrix_summary,
        compiled_dag_json=compiled.to_dict(),
        validation_status=compiled.validation_status,
        validation_errors_json=compiled.errors,
        validation_warnings_json=compiled.warnings,
        job_count=len(compiled.jobs),
        is_active=True,
        version_number=1,
    )
    session.add(row)
    session.flush()
    return row
