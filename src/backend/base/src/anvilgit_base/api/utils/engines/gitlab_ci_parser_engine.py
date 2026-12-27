"""GitLab .gitlab-ci.yml safe parser, include/SSRF validator, extends/rules/matrix compiler, and dry-run simulator."""

from __future__ import annotations

import copy
import fnmatch
import hashlib
import itertools
import re
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.webhooks_ssrf_engine import audit_outbound_url
from anvilgit_base.db.models import GitLabCiConfig
from anvilgit_base.db.models_gitlab import compute_content_digest
from anvilgit_base.security import validate_ssrf_url

MAX_YAML_DEPTH = 20
MAX_INCLUDE_DEPTH = 8
MAX_ALIAS_EXPANSIONS = 64
MAX_MATRIX_JOBS = 128
MAX_YAML_BYTES = 262_144

DEFAULT_STAGES: tuple[str, ...] = (".pre", "build", "test", "deploy", ".post")
RESERVED_TOP_KEYS = frozenset(
    {
        "stages",
        "variables",
        "include",
        "workflow",
        "default",
        "image",
        "services",
        "before_script",
        "after_script",
        "cache",
        "pages",
        "spec",
    }
)
ALLOWED_WHEN_VALUES = frozenset({"on_success", "on_failure", "always", "manual", "delayed", "never"})
ALLOWED_ARTIFACT_WHEN = frozenset({"on_success", "on_failure", "always"})
UNSAFE_TAG_RE = re.compile(r"^\s*!!(?:python|ruby|perl|java|js|binary|exec)", re.IGNORECASE)
VAR_REF_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
SECRET_VAR_NAME_RE = re.compile(r"(?:TOKEN|SECRET|PASSWORD|PRIVATE_KEY|API_KEY|ACCESS_KEY|CREDENTIAL)", re.IGNORECASE)
RULE_CLAUSE_OR_RE = re.compile(r"\s*\|\|\s*")
RULE_CLAUSE_AND_RE = re.compile(r"\s*&&\s*")
RULE_CMP_RE = re.compile(r"^\s*(.+?)\s*(==|!=|=~|!~)\s*(.+?)\s*$")
ANCHOR_DEF_RE = re.compile(r"^&([A-Za-z0-9_.-]+)\s*(.*)$")
ALIAS_REF_RE = re.compile(r"^\*([A-Za-z0-9_.-]+)$")

BUILTIN_CI_TEMPLATES: dict[str, dict[str, Any]] = {
    "Security/SAST.gitlab-ci.yml": {
        "stages": ["test"],
        "sast_scan": {
            "stage": "test",
            "image": "registry.anvilgit.internal/security/sast:v2",
            "script": ["anvil-sast --format sarif --output gl-sast-report.json"],
            "artifacts": {"reports": {"sast": "gl-sast-report.json"}, "when": "always", "expire_in": "14 days"},
            "rules": [{"if": "$CI_PIPELINE_SOURCE == 'merge_request_event'"}, {"if": "$CI_COMMIT_BRANCH == 'main'"}],
        },
    },
    "Security/Secret-Detection.gitlab-ci.yml": {
        "stages": ["test"],
        "secret_detection": {
            "stage": "test",
            "image": "registry.anvilgit.internal/security/secrets:v2",
            "script": ["anvil-secrets scan --fail-on high"],
            "artifacts": {"when": "always", "expire_in": "30 days", "paths": ["secret-report.json"]},
        },
    },
    "Jobs/Code-Quality.gitlab-ci.yml": {
        "stages": ["test"],
        "code_quality": {
            "stage": "test",
            "script": ["ruff check src", "mypy src"],
            "allow_failure": True,
            "artifacts": {"paths": ["code-quality.json"], "expire_in": "7 days"},
        },
    },
    "Templates/Python.gitlab-ci.yml": {
        "stages": ["build", "test"],
        "python_test": {
            "stage": "test",
            "image": "python:3.12-slim",
            "cache": {"key": "pip-$CI_COMMIT_REF_SLUG", "paths": [".cache/pip"], "policy": "pull-push"},
            "script": ["pytest --import-mode=importlib"],
        },
    },
}


class GitLabCiParseError(ValueError):
    """Raised when .gitlab-ci.yml syntax, safety limits, or tags violate policy."""


class GitLabCiCycleError(ValueError):
    """Raised when include, extends, or needs references form a dependency cycle."""


@dataclass(frozen=True)
class IncludeDirective:
    """Normalized representation of one .gitlab-ci.yml include entry."""

    kind: str
    location: str
    ref: str = ""
    project: str = ""
    rules: list[dict[str, Any]] = field(default_factory=list)
    integrity: str = ""


@dataclass(frozen=True)
class CompiledJobSpec:
    """Resolved CI job after extends, defaults, variables, rules, and matrix expansion."""

    name: str
    stage: str
    stage_index: int
    script: list[str]
    needs: list[str]
    dependencies: list[str]
    variables: dict[str, str]
    masked_variables: list[str]
    cache: dict[str, Any]
    artifacts: dict[str, Any]
    rules_matched: bool
    when: str
    allow_failure: bool
    interruptible: bool
    timeout_minutes: int
    tags: list[str]
    matrix_values: dict[str, str]
    estimated_seconds: float
    cache_key: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CompiledCiPipeline:
    """Validated, expanded, and DAG-scheduled representation of a .gitlab-ci.yml file."""

    valid: bool
    validation_status: str
    content_sha256: str
    stages: list[str]
    variables: dict[str, str]
    includes: list[dict[str, Any]]
    jobs: list[dict[str, Any]]
    skipped_jobs: list[str]
    dag_layers: list[list[str]]
    topological_order: list[str]
    critical_path: list[str]
    estimated_serial_seconds: float
    estimated_parallel_seconds: float
    speedup_factor: float
    errors: list[str]
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _strip_yaml_comment(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def _split_top_level(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    in_single = False
    in_double = False
    escaped = False
    for ch in text:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_double:
            buf.append(ch)
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if ch in "[{":
                depth += 1
            elif ch in "]}":
                depth = max(0, depth - 1)
            elif ch == sep and depth == 0:
                parts.append("".join(buf).strip())
                buf = []
                continue
        buf.append(ch)
    tail = "".join(buf).strip()
    if tail or parts:
        parts.append(tail)
    return parts


def _parse_scalar(raw: str, anchors: dict[str, Any], expansions: list[int]) -> Any:
    token = raw.strip()
    if UNSAFE_TAG_RE.match(token):
        raise GitLabCiParseError(f"Unsafe YAML tag rejected: {token[:48]}")
    if token.startswith("!reference"):
        inner = token[len("!reference") :].strip()
        return {"__gitlab_reference__": _parse_scalar(inner, anchors, expansions)}
    alias_match = ALIAS_REF_RE.match(token)
    if alias_match:
        name = alias_match.group(1)
        if name not in anchors:
            raise GitLabCiParseError(f"Unknown YAML alias '*{name}'")
        expansions[0] += 1
        if expansions[0] > MAX_ALIAS_EXPANSIONS:
            raise GitLabCiParseError("YAML alias expansion limit exceeded (possible anchor bomb)")
        return copy.deepcopy(anchors[name])
    if token in ("", "null", "Null", "NULL", "~"):
        return None
    if token in ("true", "True", "TRUE"):
        return True
    if token in ("false", "False", "FALSE"):
        return False
    if len(token) >= 2 and token[0] == "'" and token[-1] == "'":
        return token[1:-1].replace("''", "'")
    if len(token) >= 2 and token[0] == '"' and token[-1] == '"':
        body = token[1:-1]
        return body.replace('\\"', '"').replace("\\n", "\n").replace("\\t", "\t").replace("\\\\", "\\")
    if token.startswith("[") and token.endswith("]"):
        inner = token[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(item, anchors, expansions) for item in _split_top_level(inner, ",") if item != ""]
    if token.startswith("{") and token.endswith("}"):
        inner = token[1:-1].strip()
        if not inner:
            return {}
        out: dict[str, Any] = {}
        for pair in _split_top_level(inner, ","):
            if ":" not in pair:
                continue
            k_raw, v_raw = pair.split(":", 1)
            key = str(_parse_scalar(k_raw, anchors, expansions))
            out[key] = _parse_scalar(v_raw, anchors, expansions)
        return out
    if re.fullmatch(r"-?\d+", token):
        return int(token)
    if re.fullmatch(r"-?\d+\.\d+", token):
        return float(token)
    return token


def _find_mapping_colon(text: str) -> int:
    in_single = False
    in_double = False
    for idx, ch in enumerate(text):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == ":" and not in_single and not in_double:
            if idx + 1 == len(text) or text[idx + 1].isspace():
                return idx
    return -1


class _SafeYamlParser:
    """Zero-dependency safe YAML subset parser tailored for .gitlab-ci.yml."""

    def __init__(self, source: str) -> None:
        raw_lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        self.lines: list[tuple[int, str, str]] = []
        for raw in raw_lines:
            stripped_comment = _strip_yaml_comment(raw)
            if not stripped_comment.strip() or stripped_comment.strip() in ("---", "..."):
                continue
            indent = len(raw) - len(raw.lstrip(" "))
            if "\t" in raw[:indent]:
                raise GitLabCiParseError("Tabs are not allowed for YAML indentation")
            self.lines.append((indent, stripped_comment.strip(), raw))
        self.anchors: dict[str, Any] = {}
        self.expansions: list[int] = [0]

    def parse(self) -> dict[str, Any]:
        if not self.lines:
            return {}
        node, _ = self._parse_node(0, self.lines[0][0], depth=0)
        if not isinstance(node, dict):
            raise GitLabCiParseError("Top-level .gitlab-ci.yml document must be a mapping")
        return node

    def _collect_block_scalar(self, start_idx: int, parent_indent: int, style: str) -> tuple[str, int]:
        chunks: list[str] = []
        idx = start_idx
        block_indent: int | None = None
        while idx < len(self.lines):
            indent, _, raw = self.lines[idx]
            if indent <= parent_indent:
                break
            if block_indent is None:
                block_indent = indent
            chunks.append(raw[block_indent:].rstrip())
            idx += 1
        joiner = "\n" if style.startswith("|") else " "
        return joiner.join(chunks).strip("\n"), idx

    def _parse_node(self, idx: int, base_indent: int, *, depth: int) -> tuple[Any, int]:
        if depth > MAX_YAML_DEPTH:
            raise GitLabCiParseError(f"YAML nesting depth exceeds {MAX_YAML_DEPTH}")
        if idx >= len(self.lines):
            return None, idx
        _, content, _ = self.lines[idx]
        if content == "-" or content.startswith("- "):
            return self._parse_sequence(idx, base_indent, depth=depth)
        if _find_mapping_colon(content) >= 0:
            return self._parse_mapping(idx, base_indent, depth=depth)
        return _parse_scalar(content, self.anchors, self.expansions), idx + 1

    def _parse_sequence(self, idx: int, base_indent: int, *, depth: int) -> tuple[list[Any], int]:
        items: list[Any] = []
        while idx < len(self.lines):
            indent, content, _ = self.lines[idx]
            if indent < base_indent:
                break
            if indent > base_indent:
                raise GitLabCiParseError(f"Unexpected indentation in sequence near: {content[:40]}")
            if not (content == "-" or content.startswith("- ")):
                break
            rest = content[1:].strip()
            anchor_name: str | None = None
            if rest.startswith("&"):
                am = ANCHOR_DEF_RE.match(rest)
                if am:
                    anchor_name, rest = am.group(1), am.group(2).strip()
            if not rest:
                idx += 1
                if idx < len(self.lines) and self.lines[idx][0] > base_indent:
                    val, idx = self._parse_node(idx, self.lines[idx][0], depth=depth + 1)
                else:
                    val = None
            elif rest in ("|", "|-", "|+", ">", ">-", ">+"):
                val, idx = self._collect_block_scalar(idx + 1, base_indent, rest)
            elif _find_mapping_colon(rest) >= 0 and not rest.startswith(("{", "'", '"')):
                val, idx = self._parse_inline_sequence_map(rest, idx + 1, base_indent, depth=depth + 1)
            else:
                val = _parse_scalar(rest, self.anchors, self.expansions)
                idx += 1
            if anchor_name:
                self.anchors[anchor_name] = copy.deepcopy(val)
            items.append(val)
        return items, idx

    def _parse_inline_sequence_map(self, first_entry: str, next_idx: int, list_indent: int, *, depth: int) -> tuple[dict[str, Any], int]:
        colon = _find_mapping_colon(first_entry)
        key = str(_parse_scalar(first_entry[:colon].strip(), self.anchors, self.expansions))
        raw_val = first_entry[colon + 1 :].strip()
        item: dict[str, Any] = {}
        idx = next_idx
        if not raw_val:
            if idx < len(self.lines) and self.lines[idx][0] > list_indent:
                item[key], idx = self._parse_node(idx, self.lines[idx][0], depth=depth + 1)
            else:
                item[key] = None
        else:
            item[key] = _parse_scalar(raw_val, self.anchors, self.expansions)
        if idx < len(self.lines) and self.lines[idx][0] > list_indent:
            child_indent = self.lines[idx][0]
            tail, idx = self._parse_mapping(idx, child_indent, depth=depth + 1)
            item.update(tail)
        return item, idx

    def _parse_mapping(self, idx: int, base_indent: int, *, depth: int) -> tuple[dict[str, Any], int]:
        mapping: dict[str, Any] = {}
        while idx < len(self.lines):
            indent, content, _ = self.lines[idx]
            if indent < base_indent:
                break
            if indent > base_indent:
                raise GitLabCiParseError(f"Unexpected indentation in mapping near: {content[:40]}")
            if content == "-" or content.startswith("- "):
                break
            colon = _find_mapping_colon(content)
            if colon < 0:
                raise GitLabCiParseError(f"Expected key:value mapping entry near: {content[:40]}")
            key_token = content[:colon].strip()
            val_token = content[colon + 1 :].strip()
            key = str(_parse_scalar(key_token, self.anchors, self.expansions))
            anchor_name: str | None = None
            if val_token.startswith("&"):
                am = ANCHOR_DEF_RE.match(val_token)
                if am:
                    anchor_name, val_token = am.group(1), am.group(2).strip()
            if val_token in ("|", "|-", "|+", ">", ">-", ">+"):
                val, idx = self._collect_block_scalar(idx + 1, base_indent, val_token)
            elif not val_token:
                idx += 1
                if idx < len(self.lines) and self.lines[idx][0] > base_indent:
                    val, idx = self._parse_node(idx, self.lines[idx][0], depth=depth + 1)
                else:
                    val = None
            else:
                val = _parse_scalar(val_token, self.anchors, self.expansions)
                idx += 1
            if anchor_name:
                self.anchors[anchor_name] = copy.deepcopy(val)
            if key == "<<":
                sources = val if isinstance(val, list) else [val]
                for src in sources:
                    if isinstance(src, Mapping):
                        for sk, sv in src.items():
                            if sk not in mapping:
                                mapping[sk] = copy.deepcopy(sv)
            else:
                mapping[key] = val
        return mapping, idx


def parse_gitlab_ci_yaml(raw_yaml: str) -> dict[str, Any]:
    """Parse a .gitlab-ci.yml string safely with zero external YAML dependency."""
    if not isinstance(raw_yaml, str) or not raw_yaml.strip():
        raise GitLabCiParseError("CI YAML content must be non-empty")
    if len(raw_yaml.encode("utf-8")) > MAX_YAML_BYTES:
        raise GitLabCiParseError(f"CI YAML exceeds maximum size ({MAX_YAML_BYTES} bytes)")
    return _SafeYamlParser(raw_yaml).parse()


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(dict(base))
    for key, val in override.items():
        if key in merged and isinstance(merged[key], Mapping) and isinstance(val, Mapping):
            merged[key] = _deep_merge(merged[key], val)
        else:
            merged[key] = copy.deepcopy(val)
    return merged


def normalize_includes(raw_include: Any) -> list[IncludeDirective]:
    """Normalize string, dict, or list .gitlab-ci.yml include declarations."""
    if raw_include is None:
        return []
    entries = raw_include if isinstance(raw_include, list) else [raw_include]
    directives: list[IncludeDirective] = []
    for entry in entries:
        if isinstance(entry, str):
            loc = entry.strip()
            kind = "remote" if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", loc) else "local"
            directives.append(IncludeDirective(kind=kind, location=loc))
        elif isinstance(entry, Mapping):
            rules = [dict(r) for r in (entry.get("rules") or []) if isinstance(r, Mapping)]
            integrity = str(entry.get("integrity", "")).strip()
            if "remote" in entry:
                directives.append(IncludeDirective(kind="remote", location=str(entry["remote"]).strip(), rules=rules, integrity=integrity))
            elif "local" in entry:
                directives.append(IncludeDirective(kind="local", location=str(entry["local"]).strip(), rules=rules))
            elif "template" in entry:
                directives.append(IncludeDirective(kind="template", location=str(entry["template"]).strip(), rules=rules))
            elif "project" in entry:
                files = entry.get("file") or []
                file_list = files if isinstance(files, list) else [files]
                for fpath in file_list:
                    directives.append(
                        IncludeDirective(
                            kind="project",
                            location=str(fpath).strip(),
                            project=str(entry["project"]).strip(),
                            ref=str(entry.get("ref", "main")).strip(),
                            rules=rules,
                        )
                    )
            else:
                raise GitLabCiParseError(f"Unsupported include directive keys: {sorted(entry.keys())}")
        else:
            raise GitLabCiParseError("Each include directive must be a string or mapping")
    return directives


def validate_remote_include_url(url: str) -> str:
    """Block unsafe remote CI include URLs with HTTP 400 (SSRF defense-in-depth)."""
    cleaned = validate_ssrf_url(url, allow_http=False)
    verdict = audit_outbound_url(cleaned, allow_http=False)
    if not verdict.allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Blocked unsafe remote CI include URL ({verdict.threat_class}): {verdict.reason}",
        )
    return cleaned


def _validate_local_include_path(path: str) -> str:
    norm = path.replace("\\", "/").strip()
    if not norm or norm.startswith("/") or ".." in norm.split("/") or "\x00" in norm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid local CI include path (path traversal rejected): {path!r}",
        )
    return norm


def resolve_ci_includes(
    config: Mapping[str, Any],
    *,
    local_files: Mapping[str, str] | None = None,
    remote_fetcher_map: Mapping[str, str] | None = None,
    include_stack: tuple[str, ...] = ("root:.gitlab-ci.yml",),
    depth: int = 0,
    warnings: list[str] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Recursively expand include directives with SSRF HTTP 400 enforcement and cycle detection."""
    if depth > MAX_INCLUDE_DEPTH:
        raise GitLabCiCycleError(f"CI include nesting exceeds MAX_INCLUDE_DEPTH={MAX_INCLUDE_DEPTH}")
    warn_list = warnings if warnings is not None else []
    directives = normalize_includes(config.get("include"))
    if not directives:
        cleaned = {k: copy.deepcopy(v) for k, v in config.items() if k != "include"}
        return cleaned, []

    merged: dict[str, Any] = {}
    resolved_meta: list[dict[str, Any]] = []
    local_map = dict(local_files or {})
    remote_map = dict(remote_fetcher_map or {})

    for directive in directives:
        key_id = f"{directive.kind}:{directive.project}:{directive.location}"
        if key_id in include_stack:
            raise GitLabCiCycleError(f"Circular CI include detected: {' -> '.join((*include_stack, key_id))}")
        sub_doc: dict[str, Any] = {}
        status_label = "resolved"
        if directive.kind == "remote":
            safe_url = validate_remote_include_url(directive.location)
            if safe_url in remote_map:
                sub_doc = parse_gitlab_ci_yaml(remote_map[safe_url])
            else:
                status_label = "validated_remote_stub"
                warn_list.append(f"Remote include '{safe_url}' passed SSRF validation; inline content skipped in offline compile.")
            resolved_meta.append({"kind": "remote", "location": safe_url, "status": status_label})
        elif directive.kind == "local":
            safe_path = _validate_local_include_path(directive.location)
            if safe_path in local_map:
                sub_doc = parse_gitlab_ci_yaml(local_map[safe_path])
            else:
                status_label = "missing_local"
                warn_list.append(f"Local include '{safe_path}' not present in supplied file map.")
            resolved_meta.append({"kind": "local", "location": safe_path, "status": status_label})
        elif directive.kind == "template":
            if directive.location in BUILTIN_CI_TEMPLATES:
                sub_doc = copy.deepcopy(BUILTIN_CI_TEMPLATES[directive.location])
            else:
                status_label = "unknown_template"
                warn_list.append(f"Template '{directive.location}' not found in builtin catalog.")
            resolved_meta.append({"kind": "template", "location": directive.location, "status": status_label})
        elif directive.kind == "project":
            safe_path = _validate_local_include_path(directive.location)
            composite = f"{directive.project}:{safe_path}"
            if composite in local_map:
                sub_doc = parse_gitlab_ci_yaml(local_map[composite])
            else:
                status_label = "external_project_ref"
                warn_list.append(f"Project include '{composite}@{directive.ref}' recorded without remote checkout.")
            resolved_meta.append({"kind": "project", "project": directive.project, "ref": directive.ref, "location": safe_path, "status": status_label})

        if sub_doc:
            expanded_sub, sub_meta = resolve_ci_includes(
                sub_doc,
                local_files=local_map,
                remote_fetcher_map=remote_map,
                include_stack=(*include_stack, key_id),
                depth=depth + 1,
                warnings=warn_list,
            )
            resolved_meta.extend(sub_meta)
            merged = _deep_merge(merged, expanded_sub)

    inline = {k: copy.deepcopy(v) for k, v in config.items() if k != "include"}
    merged = _deep_merge(merged, inline)
    return merged, resolved_meta


def resolve_extends(job_name: str, all_defs: Mapping[str, Mapping[str, Any]], _seen: tuple[str, ...] = ()) -> dict[str, Any]:
    """Resolve single or multi-parent GitLab `extends:` inheritance with cycle guard."""
    if job_name in _seen:
        raise GitLabCiCycleError(f"Circular extends chain detected: {' -> '.join((*_seen, job_name))}")
    raw_job = all_defs.get(job_name)
    if not isinstance(raw_job, Mapping):
        raise GitLabCiParseError(f"Unknown extends target '{job_name}'")
    extends_val = raw_job.get("extends")
    merged: dict[str, Any] = {}
    if extends_val:
        parents = extends_val if isinstance(extends_val, list) else [extends_val]
        for parent in parents:
            parent_name = str(parent).strip()
            if parent_name not in all_defs:
                raise GitLabCiParseError(f"Job '{job_name}' extends missing template '{parent_name}'")
            parent_resolved = resolve_extends(parent_name, all_defs, (*_seen, job_name))
            merged = _deep_merge(merged, parent_resolved)
    own = {k: copy.deepcopy(v) for k, v in raw_job.items() if k != "extends"}
    return _deep_merge(merged, own)


def expand_variables(text: str, variables: Mapping[str, str]) -> str:
    """Substitute $VAR and ${VAR} references safely without shell execution."""
    def _replace(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2) or ""
        return str(variables.get(name, match.group(0)))
    return VAR_REF_RE.sub(_replace, text)


def _eval_rule_expression(expr: str, variables: Mapping[str, str]) -> bool:
    for or_branch in RULE_CLAUSE_OR_RE.split(expr.strip()):
        and_terms = RULE_CLAUSE_AND_RE.split(or_branch.strip())
        if all(_eval_single_clause(term, variables) for term in and_terms if term.strip()):
            return True
    return False


def _eval_single_clause(term: str, variables: Mapping[str, str]) -> bool:
    cleaned = term.strip()
    if cleaned.startswith("(") and cleaned.endswith(")"):
        return _eval_rule_expression(cleaned[1:-1], variables)
    cmp_match = RULE_CMP_RE.match(cleaned)
    if not cmp_match:
        return bool(expand_variables(cleaned, variables).strip().strip("'\""))
    lhs_raw, op_tok, rhs_raw = cmp_match.groups()
    lhs = expand_variables(lhs_raw, variables).strip().strip("'\"")
    rhs = expand_variables(rhs_raw, variables).strip()
    if op_tok == "==":
        return lhs == rhs.strip("'\"")
    if op_tok == "!=":
        return lhs != rhs.strip("'\"")
    pattern = rhs.strip("/") if rhs.startswith("/") and rhs.endswith("/") else rhs.strip("'\"")
    try:
        matched = re.search(pattern, lhs) is not None
    except re.error:
        return False
    return matched if op_tok == "=~" else not matched


def evaluate_job_rules(
    rules: Sequence[Mapping[str, Any]] | None,
    *,
    variables: Mapping[str, str],
    changed_files: Sequence[str] = (),
    existing_files: Sequence[str] = (),
    default_when: str = "on_success",
) -> tuple[bool, str, bool, dict[str, str]]:
    """Evaluate GitLab `rules:` list returning (enabled, when, allow_failure, overrides)."""
    if not rules:
        return True, default_when, False, {}
    for rule in rules:
        if_expr = rule.get("if")
        if if_expr is not None and not _eval_rule_expression(str(if_expr), variables):
            continue
        changes = rule.get("changes")
        if isinstance(changes, list) and changes:
            if not any(fnmatch.fnmatch(f, str(pat)) for f in changed_files for pat in changes):
                continue
        exists = rule.get("exists")
        if isinstance(exists, list) and exists:
            if not any(fnmatch.fnmatch(f, str(pat)) for f in existing_files for pat in exists):
                continue
        when_val = str(rule.get("when", default_when)).strip()
        if when_val not in ALLOWED_WHEN_VALUES:
            when_val = "on_success"
        allow_fail = bool(rule.get("allow_failure", False))
        rule_vars = {str(k): str(v) for k, v in (rule.get("variables") or {}).items()} if isinstance(rule.get("variables"), Mapping) else {}
        return when_val != "never", when_val, allow_fail, rule_vars
    return False, "never", False, {}


def expand_parallel_matrix(job_name: str, job_def: Mapping[str, Any]) -> list[tuple[str, dict[str, str]]]:
    """Expand GitLab `parallel: matrix:` entries with Cartesian explosion guard."""
    parallel = job_def.get("parallel")
    if not isinstance(parallel, Mapping):
        return [(job_name, {})]
    matrix_spec = parallel.get("matrix")
    if not isinstance(matrix_spec, list) or not matrix_spec:
        count = parallel.get("total")
        if isinstance(count, int) and count > 1:
            capped = min(count, MAX_MATRIX_JOBS)
            return [(f"{job_name} {idx}/{capped}", {"CI_NODE_INDEX": str(idx), "CI_NODE_TOTAL": str(capped)}) for idx in range(1, capped + 1)]
        return [(job_name, {})]

    variants: list[tuple[str, dict[str, str]]] = []
    for block in matrix_spec:
        if not isinstance(block, Mapping):
            continue
        keys = list(block.keys())
        value_lists = [v if isinstance(v, list) else [v] for v in block.values()]
        for combo in itertools.product(*value_lists):
            combo_map = {str(k): str(v) for k, v in zip(keys, combo, strict=True)}
            suffix = ", ".join(combo_map.values())
            variants.append((f"{job_name}: [{suffix}]", combo_map))
            if len(variants) > MAX_MATRIX_JOBS:
                raise GitLabCiParseError(f"Matrix expansion for '{job_name}' exceeds MAX_MATRIX_JOBS={MAX_MATRIX_JOBS}")
    return variants or [(job_name, {})]


def _normalize_cache(raw_cache: Any, variables: Mapping[str, str]) -> dict[str, Any]:
    if not raw_cache:
        return {}
    entry = raw_cache[0] if isinstance(raw_cache, list) and raw_cache else raw_cache
    if not isinstance(entry, Mapping):
        return {}
    raw_key = entry.get("key", "default")
    if isinstance(raw_key, Mapping):
        files = [str(f) for f in (raw_key.get("files") or [])]
        key_str = "files-" + hashlib.sha256(":".join(sorted(files)).encode("utf-8")).hexdigest()[:12]
    else:
        key_str = expand_variables(str(raw_key), variables)
    policy = str(entry.get("policy", "pull-push"))
    if policy not in ("pull", "push", "pull-push"):
        policy = "pull-push"
    return {"key": key_str, "paths": [str(p) for p in (entry.get("paths") or [])], "policy": policy}


def _normalize_artifacts(raw_artifacts: Any, warnings: list[str], job_name: str) -> dict[str, Any]:
    if not isinstance(raw_artifacts, Mapping):
        return {}
    when_val = str(raw_artifacts.get("when", "on_success"))
    if when_val not in ALLOWED_ARTIFACT_WHEN:
        warnings.append(f"Job '{job_name}' uses unknown artifacts.when='{when_val}', defaulting to 'on_success'.")
        when_val = "on_success"
    return {
        "paths": [str(p) for p in (raw_artifacts.get("paths") or [])],
        "reports": dict(raw_artifacts.get("reports") or {}) if isinstance(raw_artifacts.get("reports"), Mapping) else {},
        "when": when_val,
        "expire_in": str(raw_artifacts.get("expire_in", "30 days")),
    }


def _compute_needs_dag(jobs: Sequence[CompiledJobSpec]) -> tuple[list[list[str]], list[str], list[str], float, float]:
    by_name = {j.name: j for j in jobs}
    indegree: dict[str, int] = {j.name: 0 for j in jobs}
    children: dict[str, list[str]] = defaultdict(list)

    for job in jobs:
        for dep in job.needs:
            if dep == job.name:
                raise GitLabCiCycleError(f"Job '{job.name}' declares a self-dependency in needs")
            if dep not in by_name:
                continue
            children[dep].append(job.name)
            indegree[job.name] += 1

    frontier = deque(sorted(name for name, deg in indegree.items() if deg == 0))
    layers: list[list[str]] = []
    topo: list[str] = []
    while frontier:
        layer = list(frontier)
        frontier.clear()
        layers.append(layer)
        nxt: list[str] = []
        for node in layer:
            topo.append(node)
            for child in children[node]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    nxt.append(child)
        frontier.extend(sorted(nxt))

    if len(topo) != len(jobs):
        stuck = sorted(name for name in by_name if name not in topo)
        raise GitLabCiCycleError(f"Circular needs dependency detected among jobs: {', '.join(stuck)}")

    finish_time: dict[str, float] = {}
    predecessor: dict[str, str | None] = {}
    for name in topo:
        job = by_name[name]
        best_start = 0.0
        best_prev: str | None = None
        for dep in job.needs:
            if dep in finish_time and finish_time[dep] > best_start:
                best_start = finish_time[dep]
                best_prev = dep
        finish_time[name] = best_start + job.estimated_seconds
        predecessor[name] = best_prev

    if not topo:
        return [], [], [], 0.0, 0.0
    end_node = max(topo, key=lambda n: finish_time[n])
    crit: list[str] = []
    cur: str | None = end_node
    while cur is not None:
        crit.append(cur)
        cur = predecessor[cur]
    crit.reverse()
    serial = round(sum(j.estimated_seconds for j in jobs), 2)
    parallel = round(finish_time[end_node], 2)
    return layers, topo, crit, serial, parallel


def compile_gitlab_ci(
    raw_yaml: str,
    *,
    context_vars: Mapping[str, str] | None = None,
    changed_files: Sequence[str] = (),
    existing_files: Sequence[str] = (),
    local_files: Mapping[str, str] | None = None,
    remote_fetcher_map: Mapping[str, str] | None = None,
) -> CompiledCiPipeline:
    """Parse, SSRF-check includes, resolve extends/rules/matrix, and build DAG execution plan."""
    digest = compute_content_digest(raw_yaml)
    errors: list[str] = []
    warnings: list[str] = []

    parsed = parse_gitlab_ci_yaml(raw_yaml)
    expanded, includes_meta = resolve_ci_includes(
        parsed,
        local_files=local_files,
        remote_fetcher_map=remote_fetcher_map,
        warnings=warnings,
    )

    stages_raw = expanded.get("stages")
    stages = [str(s) for s in stages_raw] if isinstance(stages_raw, list) and stages_raw else list(DEFAULT_STAGES)
    stage_idx_map = {name: idx for idx, name in enumerate(stages)}
    global_vars = {str(k): str(v) for k, v in (expanded.get("variables") or {}).items()} if isinstance(expanded.get("variables"), Mapping) else {}
    runtime_vars = {
        "CI_PIPELINE_SOURCE": "push",
        "CI_COMMIT_BRANCH": "main",
        "CI_COMMIT_REF_SLUG": "main",
        **global_vars,
        **{str(k): str(v) for k, v in (context_vars or {}).items()},
    }
    defaults = expanded.get("default") if isinstance(expanded.get("default"), Mapping) else {}

    all_job_defs: dict[str, Mapping[str, Any]] = {
        k: v for k, v in expanded.items() if k not in RESERVED_TOP_KEYS and isinstance(v, Mapping)
    }

    compiled_jobs: list[CompiledJobSpec] = []
    skipped_jobs: list[str] = []
    active_by_base: dict[str, list[str]] = defaultdict(list)

    for raw_name in sorted(all_job_defs.keys()):
        if raw_name.startswith("."):
            continue
        merged_def = _deep_merge(defaults, resolve_extends(raw_name, all_job_defs))
        stage_name = str(merged_def.get("stage", "test"))
        if stage_name not in stage_idx_map:
            errors.append(f"Job '{raw_name}' references undeclared stage '{stage_name}'")
            stage_pos = len(stages)
        else:
            stage_pos = stage_idx_map[stage_name]

        script_raw = merged_def.get("script")
        scripts = [str(s) for s in script_raw] if isinstance(script_raw, list) else ([str(script_raw)] if script_raw else [])
        if not scripts:
            errors.append(f"Job '{raw_name}' is missing required 'script' commands")

        for variant_name, matrix_vals in expand_parallel_matrix(raw_name, merged_def):
            job_vars_raw = merged_def.get("variables") if isinstance(merged_def.get("variables"), Mapping) else {}
            merged_vars = {**runtime_vars, **{str(k): str(v) for k, v in job_vars_raw.items()}, **matrix_vals}
            rules_raw = merged_def.get("rules")
            enabled, when_val, allow_fail, rule_vars = evaluate_job_rules(
                rules_raw if isinstance(rules_raw, list) else None,
                variables=merged_vars,
                changed_files=changed_files,
                existing_files=existing_files,
                default_when=str(merged_def.get("when", "on_success")),
            )
            if not enabled:
                skipped_jobs.append(variant_name)
                continue
            merged_vars.update(rule_vars)
            masked = sorted(k for k in merged_vars if SECRET_VAR_NAME_RE.search(k))
            needs_raw = merged_def.get("needs")
            needs_list: list[str] = []
            if isinstance(needs_raw, list):
                for entry in needs_raw:
                    if isinstance(entry, Mapping):
                        target = str(entry.get("job", "")).strip()
                    else:
                        target = str(entry).strip()
                    if target:
                        needs_list.append(target)
            deps_list = [str(d) for d in (merged_def.get("dependencies") or [])] if isinstance(merged_def.get("dependencies"), list) else []
            cache_cfg = _normalize_cache(merged_def.get("cache"), merged_vars)
            art_cfg = _normalize_artifacts(merged_def.get("artifacts"), warnings, variant_name)
            timeout_min = max(1, min(1440, int(merged_def.get("timeout_minutes", 60))))
            est_sec = round(max(10.0, 20.0 + len(scripts) * 14.0 + len(art_cfg.get("paths", [])) * 4.0), 2)
            cache_key = cache_cfg.get("key") or hashlib.sha256(f"{variant_name}:{stage_name}".encode("utf-8")).hexdigest()[:12]
            compiled_jobs.append(
                CompiledJobSpec(
                    name=variant_name,
                    stage=stage_name,
                    stage_index=stage_pos,
                    script=scripts,
                    needs=needs_list,
                    dependencies=deps_list,
                    variables={k: ("***MASKED***" if k in masked else v) for k, v in merged_vars.items() if k in job_vars_raw or k in matrix_vals or k in rule_vars},
                    masked_variables=masked,
                    cache=cache_cfg,
                    artifacts=art_cfg,
                    rules_matched=bool(rules_raw),
                    when=when_val,
                    allow_failure=bool(merged_def.get("allow_failure", allow_fail)),
                    interruptible=bool(merged_def.get("interruptible", True)),
                    timeout_minutes=timeout_min,
                    tags=[str(t) for t in (merged_def.get("tags") or [])] if isinstance(merged_def.get("tags"), list) else [],
                    matrix_values=matrix_vals,
                    estimated_seconds=est_sec,
                    cache_key=cache_key,
                )
            )
            active_by_base[raw_name].append(variant_name)

    resolved_jobs: list[CompiledJobSpec] = []
    for job in compiled_jobs:
        expanded_needs: list[str] = []
        for dep in job.needs:
            if dep in active_by_base:
                expanded_needs.extend(active_by_base[dep])
            elif dep in {j.name for j in compiled_jobs}:
                expanded_needs.append(dep)
            else:
                warnings.append(f"Job '{job.name}' needs '{dep}' which is absent or skipped by rules.")
        resolved_jobs.append(
            CompiledJobSpec(**{**asdict(job), "needs": sorted(set(expanded_needs))})
        )

    layers, topo, crit, serial, parallel = _compute_needs_dag(resolved_jobs)
    speedup = round(serial / parallel, 2) if parallel > 0 else 1.0
    if errors:
        val_status = "invalid"
    elif warnings:
        val_status = "warning"
    else:
        val_status = "valid"

    return CompiledCiPipeline(
        valid=not errors,
        validation_status=val_status,
        content_sha256=digest,
        stages=stages,
        variables=global_vars,
        includes=includes_meta,
        jobs=[j.to_dict() for j in resolved_jobs],
        skipped_jobs=skipped_jobs,
        dag_layers=layers,
        topological_order=topo,
        critical_path=crit,
        estimated_serial_seconds=serial,
        estimated_parallel_seconds=parallel,
        speedup_factor=speedup,
        errors=errors,
        warnings=warnings,
    )


def simulate_ci_dry_run(
    raw_yaml: str,
    *,
    branches: Sequence[str] = ("main", "feature/demo"),
    changed_files: Sequence[str] = ("src/app.py",),
    local_files: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run dry-run matrix simulations across multiple branch contexts."""
    scenarios: list[dict[str, Any]] = []
    for branch in branches:
        source = "merge_request_event" if branch.startswith(("mr/", "feature/")) else "push"
        compiled = compile_gitlab_ci(
            raw_yaml,
            context_vars={"CI_COMMIT_BRANCH": branch, "CI_COMMIT_REF_SLUG": re.sub(r"[^a-z0-9]+", "-", branch.lower()).strip("-"), "CI_PIPELINE_SOURCE": source},
            changed_files=changed_files,
            local_files=local_files,
        )
        scenarios.append(
            {
                "branch": branch,
                "pipeline_source": source,
                "active_jobs": len(compiled.jobs),
                "skipped_jobs": len(compiled.skipped_jobs),
                "critical_path": compiled.critical_path,
                "estimated_parallel_seconds": compiled.estimated_parallel_seconds,
                "validation_status": compiled.validation_status,
            }
        )
    return {"scenario_count": len(scenarios), "scenarios": scenarios}


def compile_and_store_ci_config(
    session: Session,
    *,
    org_id: str,
    repo_id: str,
    config_code: str,
    raw_yaml: str,
    ref_name: str = "main",
    file_path: str = ".gitlab-ci.yml",
    created_by: str | None = None,
    local_files: Mapping[str, str] | None = None,
) -> GitLabCiConfig:
    """Compile .gitlab-ci.yml and persist or version-bump a GitLabCiConfig row."""
    compiled = compile_gitlab_ci(raw_yaml, context_vars={"CI_COMMIT_BRANCH": ref_name}, local_files=local_files)
    existing = session.execute(
        select(GitLabCiConfig).where(GitLabCiConfig.repo_id == repo_id, GitLabCiConfig.config_code == config_code)
    ).scalar_one_or_none()
    if existing is not None:
        existing.raw_yaml = raw_yaml
        existing.content_sha256 = compiled.content_sha256
        existing.stages_json = compiled.stages
        existing.variables_json = compiled.variables
        existing.includes_json = compiled.includes
        existing.compiled_dag_json = compiled.to_dict()
        existing.validation_status = compiled.validation_status
        existing.validation_errors_json = compiled.errors
        existing.validation_warnings_json = compiled.warnings
        existing.include_count = len(compiled.includes)
        existing.job_count = len(compiled.jobs)
        existing.version_number += 1
        session.flush()
        return existing

    record = GitLabCiConfig(
        org_id=org_id,
        repo_id=repo_id,
        created_by=created_by,
        config_code=config_code,
        ref_name=ref_name,
        file_path=file_path,
        raw_yaml=raw_yaml,
        content_sha256=compiled.content_sha256,
        stages_json=compiled.stages,
        variables_json=compiled.variables,
        includes_json=compiled.includes,
        compiled_dag_json=compiled.to_dict(),
        validation_status=compiled.validation_status,
        validation_errors_json=compiled.errors,
        validation_warnings_json=compiled.warnings,
        include_count=len(compiled.includes),
        job_count=len(compiled.jobs),
        version_number=1,
        is_active=True,
    )
    session.add(record)
    session.flush()
    return record
