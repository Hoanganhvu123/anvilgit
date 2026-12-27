"""Canonical entity, validation, schema fingerprinting, diff, and migration models for AnvilGit LFX."""

from __future__ import annotations

import copy
import datetime as dt
import decimal
import enum
import hashlib
import json
import math
import pathlib
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, ClassVar, TypeVar

T_Record = TypeVar("T_Record", bound="AnvilRecord")

_ISO_DT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)?$")
_HEX_SHA_RE = re.compile(r"^[0-9a-f]{7,64}$")
_VALID_STACK_STATUSES = frozenset({"draft", "queued", "evaluating", "approved", "merged", "blocked", "ejected"})
_STACK_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"evaluating", "queued", "blocked"}), "evaluating": frozenset({"approved", "blocked", "draft"}),
    "approved": frozenset({"queued", "merged", "blocked", "draft"}), "queued": frozenset({"merged", "ejected", "evaluating", "blocked"}),
    "blocked": frozenset({"draft", "evaluating", "ejected"}), "ejected": frozenset({"draft", "evaluating"}), "merged": frozenset(),
}
_VALID_VERDICTS = frozenset({"pass", "block", "waive", "error"})
_SUPPORTED_FIELD_TYPES = frozenset({"str", "int", "float", "decimal", "bool", "datetime", "list", "dict", "any"})
_MAX_STACK_DEPTH = 5


def _canonical_utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _preview_value(value: Any, max_len: int = 80) -> str:
    try:
        rendered = repr(value)
    except Exception:
        rendered = f"<unrepr:{type(value).__name__}>"
    return rendered if len(rendered) <= max_len else f"{rendered[: max_len - 3]}..."


def deep_json_safe(value: Any, *, allow_non_finite: bool = False, _seen: set[int] | None = None) -> Any:
    """Convert arbitrary nested Python objects into strictly JSON-safe primitives."""
    seen = set() if _seen is None else _seen
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        if allow_non_finite:
            return str(value)
        raise ValueError(f"Non-finite float not allowed in canonical payload: {value!r}")
    if isinstance(value, decimal.Decimal):
        if not value.is_finite():
            raise ValueError(f"Non-finite Decimal not allowed: {value!r}")
        return str(value)
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=dt.timezone.utc).isoformat().replace("+00:00", "Z")
        return value.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, enum.Enum):
        return deep_json_safe(value.value, allow_non_finite=allow_non_finite, _seen=seen)
    if isinstance(value, pathlib.PurePath):
        return value.as_posix()
    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        return {"__bytes_sha256__": hashlib.sha256(raw).hexdigest(), "len": len(raw)}
    if isinstance(value, AnvilRecord):
        return deep_json_safe(value.to_dict(), allow_non_finite=allow_non_finite, _seen=seen)
    obj_id = id(value)
    if isinstance(value, (dict, list, tuple, set, frozenset)):
        if obj_id in seen:
            raise ValueError("Cyclic reference detected while serializing payload")
        seen.add(obj_id)
        try:
            if isinstance(value, dict):
                out: dict[str, Any] = {}
                for k, v in sorted(value.items(), key=lambda pair: str(pair[0])):
                    out[str(k)] = deep_json_safe(v, allow_non_finite=allow_non_finite, _seen=seen)
                return out
            if isinstance(value, (set, frozenset)):
                items = [deep_json_safe(v, allow_non_finite=allow_non_finite, _seen=seen) for v in value]
                return sorted(items, key=lambda x: json.dumps(x, sort_keys=True, separators=(",", ":")))
            return [deep_json_safe(v, allow_non_finite=allow_non_finite, _seen=seen) for v in value]
        finally:
            seen.discard(obj_id)
    if hasattr(value, "model_dump") and callable(value.model_dump):
        return deep_json_safe(value.model_dump(), allow_non_finite=allow_non_finite, _seen=seen)
    if hasattr(value, "__dataclass_fields__"):
        payload = {name: getattr(value, name) for name in value.__dataclass_fields__}
        return deep_json_safe(payload, allow_non_finite=allow_non_finite, _seen=seen)
    return str(value)


def canonical_json(payload: Any) -> str:
    """Serialize payload to deterministic compact UTF-8 JSON."""
    safe = deep_json_safe(payload)
    return json.dumps(safe, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_sha256(payload: Any) -> str:
    """Compute SHA-256 hex digest of a payload's canonical JSON form."""
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """Structured validation issue tied to a field path."""

    path: str
    code: str
    message: str
    value_preview: str = ""

    def to_dict(self) -> dict[str, str]:
        """Serialize issue to a plain dictionary."""
        return {"path": self.path, "code": self.code, "message": self.message, "value_preview": self.value_preview}


class ModelValidationError(ValueError):
    """Raised when one or more canonical model validation rules fail."""

    def __init__(self, model_name: str, issues: list[ValidationIssue]) -> None:
        self.model_name = model_name
        self.issues = list(issues)
        summary = "; ".join(f"{item.path} [{item.code}]: {item.message}" for item in self.issues[:5])
        super().__init__(f"{model_name} validation failed ({len(self.issues)} issue(s)): {summary}")

    def to_dict(self) -> dict[str, Any]:
        """Return structured error payload."""
        return {"model": self.model_name, "error_count": len(self.issues), "issues": [i.to_dict() for i in self.issues]}


class OptimisticLockError(RuntimeError):
    """Raised when an optimistic concurrency revision stamp mismatches."""

    def __init__(self, record_id: str, expected: int, actual: int) -> None:
        self.record_id = record_id
        self.expected = expected
        self.actual = actual
        super().__init__(f"Revision conflict on {record_id}: expected {expected}, found {actual}")


@dataclass(frozen=True, slots=True)
class SchemaFieldSpec:
    """Declarative validation and coercion specification for a model field."""

    name: str
    field_type: str
    required: bool = True
    nullable: bool = False
    default: Any = None
    has_default: bool = False
    min_len: int | None = None
    max_len: int | None = None
    min_val: float | None = None
    max_val: float | None = None
    pattern: str | None = None
    choices: tuple[Any, ...] | None = None
    description: str = ""
    deprecated: bool = False

    def __post_init__(self) -> None:
        if self.field_type not in _SUPPORTED_FIELD_TYPES:
            raise ValueError(f"Unsupported field_type {self.field_type!r} for {self.name!r}")
        if self.min_len is not None and self.max_len is not None and self.min_len > self.max_len:
            raise ValueError(f"Invalid length bounds for {self.name!r}")
        if self.min_val is not None and self.max_val is not None and self.min_val > self.max_val:
            raise ValueError(f"Invalid numeric bounds for {self.name!r}")
        if self.pattern is not None:
            re.compile(self.pattern)

    def fingerprint_dict(self) -> dict[str, Any]:
        """Return deterministic spec dict used in schema fingerprinting."""
        return {"name": self.name, "field_type": self.field_type, "required": self.required, "nullable": self.nullable, "min_len": self.min_len, "max_len": self.max_len, "min_val": self.min_val, "max_val": self.max_val, "pattern": self.pattern, "choices": list(self.choices) if self.choices is not None else None, "deprecated": self.deprecated}

    def to_json_schema(self) -> dict[str, Any]:
        """Emit JSON Schema / Pydantic-v2-compatible property fragment."""
        type_map = {"str": "string", "int": "integer", "float": "number", "decimal": "string", "bool": "boolean", "datetime": "string", "list": "array", "dict": "object"}
        node: dict[str, Any] = {}
        if self.field_type in type_map:
            node["type"] = [type_map[self.field_type], "null"] if self.nullable else type_map[self.field_type]
        if self.field_type == "datetime":
            node["format"] = "date-time"
        if self.min_len is not None:
            node["minLength" if self.field_type == "str" else "minItems"] = self.min_len
        if self.max_len is not None:
            node["maxLength" if self.field_type == "str" else "maxItems"] = self.max_len
        if self.min_val is not None:
            node["minimum"] = self.min_val
        if self.max_val is not None:
            node["maximum"] = self.max_val
        if self.pattern is not None:
            node["pattern"] = self.pattern
        if self.choices is not None:
            node["enum"] = list(self.choices)
        if self.description:
            node["description"] = self.description
        if self.deprecated:
            node["deprecated"] = True
        return node


def coerce_value(spec: SchemaFieldSpec, raw: Any) -> tuple[Any, list[ValidationIssue]]:
    """Strictly coerce and validate a raw field value against its SchemaFieldSpec."""
    issues: list[ValidationIssue] = []
    if raw is None:
        if spec.nullable:
            return None, issues
        issues.append(ValidationIssue(spec.name, "null_not_allowed", "Value cannot be null", "None"))
        return raw, issues
    coerced: Any = raw
    ftype = spec.field_type
    if ftype == "str":
        if not isinstance(raw, str):
            issues.append(ValidationIssue(spec.name, "type_mismatch", "Expected string", _preview_value(raw)))
            return raw, issues
        coerced = raw.strip()
        if spec.min_len is not None and len(coerced) < spec.min_len:
            issues.append(ValidationIssue(spec.name, "min_length", f"Length < {spec.min_len}", _preview_value(coerced)))
        if spec.max_len is not None and len(coerced) > spec.max_len:
            issues.append(ValidationIssue(spec.name, "max_length", f"Length > {spec.max_len}", _preview_value(coerced)))
        if spec.pattern is not None and not re.match(spec.pattern, coerced):
            issues.append(ValidationIssue(spec.name, "pattern_mismatch", f"Failed pattern {spec.pattern}", _preview_value(coerced)))
    elif ftype == "bool":
        if isinstance(raw, bool):
            coerced = raw
        elif isinstance(raw, str) and raw.strip().lower() in ("true", "false"):
            coerced = raw.strip().lower() == "true"
        else:
            issues.append(ValidationIssue(spec.name, "type_mismatch", "Expected boolean", _preview_value(raw)))
            return raw, issues
    elif ftype == "int":
        if isinstance(raw, bool):
            issues.append(ValidationIssue(spec.name, "bool_as_int", "Boolean is not accepted as int", _preview_value(raw)))
            return raw, issues
        if isinstance(raw, int):
            coerced = raw
        elif isinstance(raw, str) and re.fullmatch(r"[+-]?\d+", raw.strip()):
            coerced = int(raw.strip())
        else:
            issues.append(ValidationIssue(spec.name, "type_mismatch", "Expected integer", _preview_value(raw)))
            return raw, issues
    elif ftype == "float":
        if isinstance(raw, bool):
            issues.append(ValidationIssue(spec.name, "bool_as_float", "Boolean is not accepted as float", _preview_value(raw)))
            return raw, issues
        try:
            coerced = float(raw)
        except (TypeError, ValueError):
            issues.append(ValidationIssue(spec.name, "type_mismatch", "Expected finite float", _preview_value(raw)))
            return raw, issues
        if not math.isfinite(coerced):
            issues.append(ValidationIssue(spec.name, "non_finite", "Float must be finite", _preview_value(raw)))
            return raw, issues
    elif ftype == "decimal":
        if isinstance(raw, bool):
            issues.append(ValidationIssue(spec.name, "bool_as_decimal", "Boolean is not accepted as Decimal", _preview_value(raw)))
            return raw, issues
        try:
            coerced = raw if isinstance(raw, decimal.Decimal) else decimal.Decimal(str(raw).strip())
        except (decimal.InvalidOperation, ValueError):
            issues.append(ValidationIssue(spec.name, "type_mismatch", "Expected valid Decimal", _preview_value(raw)))
            return raw, issues
        if not coerced.is_finite():
            issues.append(ValidationIssue(spec.name, "non_finite", "Decimal must be finite", _preview_value(raw)))
            return raw, issues
    elif ftype == "datetime":
        if isinstance(raw, dt.datetime):
            coerced = deep_json_safe(raw)
        elif isinstance(raw, str) and _ISO_DT_RE.match(raw.strip()):
            coerced = raw.strip().replace(" ", "T")
            if not coerced.endswith("Z") and "+" not in coerced[10:] and "-" not in coerced[10:]:
                coerced = f"{coerced}Z" if "T" in coerced else f"{coerced}T00:00:00Z"
        else:
            issues.append(ValidationIssue(spec.name, "invalid_datetime", "Expected ISO-8601 datetime", _preview_value(raw)))
            return raw, issues
    elif ftype == "list":
        if not isinstance(raw, (list, tuple)):
            issues.append(ValidationIssue(spec.name, "type_mismatch", "Expected list", _preview_value(raw)))
            return raw, issues
        coerced = list(raw)
        if spec.min_len is not None and len(coerced) < spec.min_len:
            issues.append(ValidationIssue(spec.name, "min_items", f"Count < {spec.min_len}", str(len(coerced))))
        if spec.max_len is not None and len(coerced) > spec.max_len:
            issues.append(ValidationIssue(spec.name, "max_items", f"Count > {spec.max_len}", str(len(coerced))))
    elif ftype == "dict":
        if not isinstance(raw, dict):
            issues.append(ValidationIssue(spec.name, "type_mismatch", "Expected dict", _preview_value(raw)))
            return raw, issues
        coerced = {str(k): v for k, v in raw.items()}
    if ftype in ("int", "float", "decimal"):
        numeric = float(coerced)
        if spec.min_val is not None and numeric < spec.min_val:
            issues.append(ValidationIssue(spec.name, "min_value", f"Value < {spec.min_val}", _preview_value(coerced)))
        if spec.max_val is not None and numeric > spec.max_val:
            issues.append(ValidationIssue(spec.name, "max_value", f"Value > {spec.max_val}", _preview_value(coerced)))
    if spec.choices is not None and coerced not in spec.choices:
        issues.append(ValidationIssue(spec.name, "invalid_choice", f"Must be one of {spec.choices}", _preview_value(coerced)))
    return coerced, issues


@dataclass(frozen=True, slots=True)
class DiffEntry:
    """Single structural difference between two record snapshots."""

    path: str
    kind: str
    before: Any
    after: Any

    def to_dict(self) -> dict[str, Any]:
        """Serialize diff entry to a JSON-safe dict."""
        return {"path": self.path, "kind": self.kind, "before": deep_json_safe(self.before), "after": deep_json_safe(self.after)}


@dataclass(frozen=True, slots=True)
class RecordDiff:
    """Collection of field differences produced by diff_records."""

    added: tuple[DiffEntry, ...]
    removed: tuple[DiffEntry, ...]
    changed: tuple[DiffEntry, ...]
    type_changed: tuple[DiffEntry, ...]

    @property
    def has_changes(self) -> bool:
        """Return True if any difference exists."""
        return bool(self.added or self.removed or self.changed or self.type_changed)

    def all_entries(self) -> list[DiffEntry]:
        """Return sorted flat list of every difference entry."""
        combined = [*self.added, *self.removed, *self.changed, *self.type_changed]
        return sorted(combined, key=lambda item: item.path)

    def to_dict(self) -> dict[str, Any]:
        """Serialize record diff to summary + entry lists."""
        return {
            "has_changes": self.has_changes,
            "counts": {"added": len(self.added), "removed": len(self.removed), "changed": len(self.changed), "type_changed": len(self.type_changed)},
            "added": [e.to_dict() for e in self.added],
            "removed": [e.to_dict() for e in self.removed],
            "changed": [e.to_dict() for e in self.changed],
            "type_changed": [e.to_dict() for e in self.type_changed],
        }


def _walk_diff(
    before: Any, after: Any, path: str, ignore_keys: frozenset[str],
    added: list[DiffEntry], removed: list[DiffEntry], changed: list[DiffEntry], type_changed: list[DiffEntry],
) -> None:
    if isinstance(before, dict) and isinstance(after, dict):
        all_keys = sorted(set(before.keys()) | set(after.keys()))
        for key in all_keys:
            if key in ignore_keys:
                continue
            child_path = f"{path}.{key}" if path else str(key)
            if child_path in ignore_keys:
                continue
            if key not in before:
                added.append(DiffEntry(child_path, "added", None, after[key]))
            elif key not in after:
                removed.append(DiffEntry(child_path, "removed", before[key], None))
            else:
                _walk_diff(before[key], after[key], child_path, ignore_keys, added, removed, changed, type_changed)
        return
    if isinstance(before, list) and isinstance(after, list):
        max_len = max(len(before), len(after))
        for idx in range(max_len):
            elem_path = f"{path}[{idx}]"
            if idx >= len(before):
                added.append(DiffEntry(elem_path, "added", None, after[idx]))
            elif idx >= len(after):
                removed.append(DiffEntry(elem_path, "removed", before[idx], None))
            else:
                _walk_diff(before[idx], after[idx], elem_path, ignore_keys, added, removed, changed, type_changed)
        return
    if type(before) is not type(after):
        type_changed.append(DiffEntry(path, "type_changed", before, after))
    elif before != after:
        changed.append(DiffEntry(path, "changed", before, after))


def diff_records(
    before: AnvilRecord | dict[str, Any],
    after: AnvilRecord | dict[str, Any],
    *,
    ignore_keys: set[str] | frozenset[str] = frozenset(),
) -> RecordDiff:
    """Compute structural added, removed, changed, and type-changed paths between records."""
    left = deep_json_safe(before.to_dict() if isinstance(before, AnvilRecord) else before)
    right = deep_json_safe(after.to_dict() if isinstance(after, AnvilRecord) else after)
    added: list[DiffEntry] = []
    removed: list[DiffEntry] = []
    changed: list[DiffEntry] = []
    type_changed: list[DiffEntry] = []
    _walk_diff(left, right, "", frozenset(ignore_keys), added, removed, changed, type_changed)
    return RecordDiff(tuple(added), tuple(removed), tuple(changed), tuple(type_changed))


@dataclass(slots=True)
class AnvilRecord:
    """Base canonical AnvilGit record with schema validation, fingerprinting, and revision stamps."""

    MODEL_NAME: ClassVar[str] = "anvil.record"
    SCHEMA_VERSION: ClassVar[str] = "1.0.0"
    FIELD_SPECS: ClassVar[tuple[SchemaFieldSpec, ...]] = (
        SchemaFieldSpec("record_id", "str", required=True, min_len=1, max_len=128),
        SchemaFieldSpec("schema_version", "str", required=False, default="1.0.0", has_default=True),
        SchemaFieldSpec("revision", "int", required=False, default=1, has_default=True, min_val=1),
        SchemaFieldSpec("created_at", "datetime", required=False, default="", has_default=True),
        SchemaFieldSpec("updated_at", "datetime", required=False, default="", has_default=True),
        SchemaFieldSpec("metadata", "dict", required=False, default=None, has_default=True),
    )

    record_id: str
    schema_version: str = "1.0.0"
    revision: int = 1
    created_at: str = field(default_factory=_canonical_utc_now)
    updated_at: str = field(default_factory=_canonical_utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def schema_fingerprint(cls) -> str:
        """Return deterministic SHA-256 fingerprint of this model's field specs."""
        spec_list = sorted((s.fingerprint_dict() for s in cls.FIELD_SPECS), key=lambda d: d["name"])
        return canonical_sha256({"model": cls.MODEL_NAME, "version": cls.SCHEMA_VERSION, "fields": spec_list})

    @classmethod
    def to_pydantic_json_schema(cls) -> dict[str, Any]:
        """Export JSON Schema object matching Pydantic v2 model_json_schema conventions."""
        props: dict[str, Any] = {}
        required: list[str] = []
        for spec in cls.FIELD_SPECS:
            props[spec.name] = spec.to_json_schema()
            if spec.required and not spec.has_default:
                required.append(spec.name)
        return {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": cls.__name__, "type": "object", "properties": props, "required": sorted(required), "additionalProperties": False, "x-anvil-model": cls.MODEL_NAME, "x-anvil-schema-version": cls.SCHEMA_VERSION, "x-anvil-fingerprint": cls.schema_fingerprint()}

    @classmethod
    def validate_payload(cls, payload: dict[str, Any], *, allow_extra: bool = False) -> tuple[dict[str, Any], list[ValidationIssue]]:
        """Validate and coerce an incoming dict against FIELD_SPECS."""
        issues: list[ValidationIssue] = []
        cleaned: dict[str, Any] = {}
        spec_map = {spec.name: spec for spec in cls.FIELD_SPECS}
        if not allow_extra:
            for extra in sorted(set(payload.keys()) - set(spec_map.keys())):
                issues.append(ValidationIssue(extra, "unexpected_field", f"Unknown field on {cls.MODEL_NAME}", _preview_value(payload[extra])))
        for spec in cls.FIELD_SPECS:
            if spec.name not in payload:
                if spec.has_default:
                    if spec.field_type == "datetime" and spec.default == "":
                        cleaned[spec.name] = _canonical_utc_now()
                    elif spec.field_type == "dict" and spec.default is None:
                        cleaned[spec.name] = {}
                    elif spec.field_type == "list" and spec.default is None:
                        cleaned[spec.name] = []
                    else:
                        cleaned[spec.name] = copy.deepcopy(spec.default)
                elif spec.required:
                    issues.append(ValidationIssue(spec.name, "missing_required", "Required field omitted"))
                continue
            val, field_issues = coerce_value(spec, payload[spec.name])
            cleaned[spec.name] = val
            issues.extend(field_issues)
        return cleaned, issues

    @classmethod
    def from_dict(cls: type[T_Record], payload: dict[str, Any], *, allow_extra: bool = False) -> T_Record:
        """Instantiate a validated canonical record from a dictionary."""
        cleaned, issues = cls.validate_payload(payload, allow_extra=allow_extra)
        if issues:
            raise ModelValidationError(cls.MODEL_NAME, issues)
        return cls(**cleaned)

    @classmethod
    def from_json(cls: type[T_Record], raw_json: str, *, allow_extra: bool = False) -> T_Record:
        """Parse JSON text and return a validated canonical record."""
        data = json.loads(raw_json)
        if not isinstance(data, dict):
            raise ModelValidationError(cls.MODEL_NAME, [ValidationIssue("$", "root_not_object", "JSON root must be an object")])
        return cls.from_dict(data, allow_extra=allow_extra)

    def to_dict(self) -> dict[str, Any]:
        """Serialize record fields to a deep JSON-safe dictionary."""
        result: dict[str, Any] = {}
        for spec in self.FIELD_SPECS:
            if hasattr(self, spec.name):
                result[spec.name] = deep_json_safe(getattr(self, spec.name))
        return result

    def model_dump(self) -> dict[str, Any]:
        """Pydantic-v2-compatible alias returning a JSON-safe dict."""
        return self.to_dict()

    def to_json(self) -> str:
        """Serialize record to deterministic compact JSON."""
        return canonical_json(self.to_dict())

    def content_digest(self) -> str:
        """Compute SHA-256 digest over record fields excluding timestamps and revision."""
        body = self.to_dict()
        body.pop("updated_at", None)
        body.pop("revision", None)
        return canonical_sha256(body)

    def bump_revision(self, expected_revision: int, *, updated_at: str | None = None) -> int:
        """Increment revision with optimistic locking check."""
        if self.revision != expected_revision:
            raise OptimisticLockError(self.record_id, expected_revision, self.revision)
        self.revision += 1
        self.updated_at = updated_at or _canonical_utc_now()
        return self.revision

    def diff_against(self, other: AnvilRecord | dict[str, Any], *, ignore_keys: set[str] | frozenset[str] = frozenset()) -> RecordDiff:
        """Return field-level diff from self (before) to other (after)."""
        return diff_records(self, other, ignore_keys=ignore_keys)


@dataclass(slots=True)
class TrailSnapshot(AnvilRecord):
    """Canonical snapshot of an Agent Trail evaluation run."""

    MODEL_NAME: ClassVar[str] = "anvil.trail_snapshot"
    SCHEMA_VERSION: ClassVar[str] = "1.0.0"
    FIELD_SPECS: ClassVar[tuple[SchemaFieldSpec, ...]] = (
        *AnvilRecord.FIELD_SPECS,
        SchemaFieldSpec("repo_slug", "str", min_len=1, max_len=128), SchemaFieldSpec("branch", "str", min_len=1, max_len=256),
        SchemaFieldSpec("base_sha", "str", pattern=_HEX_SHA_RE.pattern), SchemaFieldSpec("head_sha", "str", pattern=_HEX_SHA_RE.pattern),
        SchemaFieldSpec("rubric_score", "float", min_val=0.0, max_val=100.0), SchemaFieldSpec("edit_radius_tier", "str", choices=("low", "medium", "high", "critical")),
        SchemaFieldSpec("tamper_count", "int", required=False, default=0, has_default=True, min_val=0),
        SchemaFieldSpec("verdict", "str", choices=tuple(sorted(_VALID_VERDICTS))), SchemaFieldSpec("tags", "list", required=False, default=None, has_default=True),
    )

    repo_slug: str = "default/repo"
    branch: str = "main"
    base_sha: str = "0000000"
    head_sha: str = "1111111"
    rubric_score: float = 0.0
    edit_radius_tier: str = "low"
    tamper_count: int = 0
    verdict: str = "block"
    tags: list[str] = field(default_factory=list)

    def is_blocking(self) -> bool:
        """Return True if verdict prevents merge or tamper findings exist."""
        return self.verdict in ("block", "error") or (self.tamper_count > 0 and self.verdict != "waive")

    def merge_summary(self) -> str:
        """Format compact one-line merge-gate summary string."""
        return f"{self.repo_slug}@{self.branch} [{self.verdict.upper()}] score={self.rubric_score:.1f} radius={self.edit_radius_tier} tampers={self.tamper_count}"


@dataclass(slots=True)
class CommitNode(AnvilRecord):
    """Canonical Git commit metadata record."""

    MODEL_NAME: ClassVar[str] = "anvil.commit_node"
    SCHEMA_VERSION: ClassVar[str] = "1.0.0"
    FIELD_SPECS: ClassVar[tuple[SchemaFieldSpec, ...]] = (
        *AnvilRecord.FIELD_SPECS,
        SchemaFieldSpec("sha", "str", pattern=_HEX_SHA_RE.pattern),
        SchemaFieldSpec("tree_sha", "str", pattern=_HEX_SHA_RE.pattern),
        SchemaFieldSpec("parents", "list", required=False, default=None, has_default=True),
        SchemaFieldSpec("author", "str", min_len=1, max_len=256),
        SchemaFieldSpec("subject", "str", min_len=1, max_len=512),
        SchemaFieldSpec("trailers", "dict", required=False, default=None, has_default=True),
        SchemaFieldSpec("files_changed", "list", required=False, default=None, has_default=True),
    )

    sha: str = "0000000"
    tree_sha: str = "0000000"
    parents: list[str] = field(default_factory=list)
    author: str = "unknown"
    subject: str = "commit"
    trailers: dict[str, list[str]] = field(default_factory=dict)
    files_changed: list[str] = field(default_factory=list)

    def is_merge(self) -> bool:
        """Return True when commit has more than one parent."""
        return len(self.parents) > 1

    def short_sha(self, length: int = 12) -> str:
        """Return shortened commit SHA prefix."""
        return self.sha[: max(7, min(length, len(self.sha)))]


@dataclass(slots=True)
class StackLayerSpec(AnvilRecord):
    """Canonical specification for one layer in a stacked diff chain."""

    MODEL_NAME: ClassVar[str] = "anvil.stack_layer"
    SCHEMA_VERSION: ClassVar[str] = "1.0.0"
    FIELD_SPECS: ClassVar[tuple[SchemaFieldSpec, ...]] = (
        *AnvilRecord.FIELD_SPECS,
        SchemaFieldSpec("stack_id", "str", min_len=1, max_len=128), SchemaFieldSpec("layer_index", "int", min_val=0, max_val=_MAX_STACK_DEPTH - 1),
        SchemaFieldSpec("branch", "str", min_len=1, max_len=256), SchemaFieldSpec("parent_branch", "str", min_len=1, max_len=256),
        SchemaFieldSpec("base_sha", "str", pattern=_HEX_SHA_RE.pattern), SchemaFieldSpec("head_sha", "str", pattern=_HEX_SHA_RE.pattern),
        SchemaFieldSpec("status", "str", choices=tuple(sorted(_VALID_STACK_STATUSES))), SchemaFieldSpec("trail_id", "str", required=False, nullable=True, default=None, has_default=True),
    )

    stack_id: str = "stk-0"
    layer_index: int = 0
    branch: str = "feat/layer-0"
    parent_branch: str = "main"
    base_sha: str = "0000000"
    head_sha: str = "1111111"
    status: str = "draft"
    trail_id: str | None = None

    def can_transition_to(self, next_status: str) -> bool:
        """Return True if FSM transition from current status is allowed."""
        return next_status in _STACK_TRANSITIONS.get(self.status, frozenset())

    def transition(self, next_status: str) -> None:
        """Advance stack layer status enforcing transition guards."""
        if not self.can_transition_to(next_status):
            raise ValueError(f"Illegal stack layer transition: {self.status} -> {next_status}")
        self.status = next_status
        self.bump_revision(self.revision)


@dataclass(slots=True)
class GateVerdict(AnvilRecord):
    """Canonical policy-gate outcome emitted by LFX/StepFlow evaluators."""

    MODEL_NAME: ClassVar[str] = "anvil.gate_verdict"
    SCHEMA_VERSION: ClassVar[str] = "1.0.0"
    FIELD_SPECS: ClassVar[tuple[SchemaFieldSpec, ...]] = (
        *AnvilRecord.FIELD_SPECS,
        SchemaFieldSpec("policy_id", "str", min_len=1, max_len=128),
        SchemaFieldSpec("verdict", "str", choices=tuple(sorted(_VALID_VERDICTS))),
        SchemaFieldSpec("score", "float", min_val=0.0, max_val=100.0),
        SchemaFieldSpec("threshold", "float", min_val=0.0, max_val=100.0),
        SchemaFieldSpec("blockers", "list", required=False, default=None, has_default=True),
        SchemaFieldSpec("warnings", "list", required=False, default=None, has_default=True),
        SchemaFieldSpec("waiver_id", "str", required=False, nullable=True, default=None, has_default=True),
        SchemaFieldSpec("audit_digest", "str", required=False, default="", has_default=True),
    )

    policy_id: str = "default-gate"
    verdict: str = "block"
    score: float = 0.0
    threshold: float = 75.0
    blockers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    waiver_id: str | None = None
    audit_digest: str = ""

    def requires_human_review(self) -> bool:
        """Return True when gate verdict requires explicit maintainer approval."""
        return self.verdict in ("block", "waive", "error") or len(self.blockers) > 0


@dataclass(frozen=True, slots=True)
class SchemaMigration:
    """Directed payload transformer upgrading one schema version to another."""

    model_name: str
    from_version: str
    to_version: str
    transform: Callable[[dict[str, Any]], dict[str, Any]]
    description: str = ""


class ModelRegistry:
    """Registry mapping (model_name, schema_version) pairs to canonical AnvilRecord classes."""

    def __init__(self) -> None:
        self._models: dict[tuple[str, str], type[AnvilRecord]] = {}

    def register(self, model_cls: type[AnvilRecord]) -> None:
        """Register an AnvilRecord subclass under its MODEL_NAME and SCHEMA_VERSION."""
        key = (model_cls.MODEL_NAME, model_cls.SCHEMA_VERSION)
        existing = self._models.get(key)
        if existing is not None and existing is not model_cls:
            raise ValueError(f"Duplicate registration for {key[0]}@{key[1]}")
        self._models[key] = model_cls

    def get(self, model_name: str, version: str | None = None) -> type[AnvilRecord]:
        """Look up model class by exact version or latest semantic tuple."""
        if version is not None:
            key = (model_name, version)
            if key not in self._models:
                raise KeyError(f"Unregistered model {model_name}@{version}")
            return self._models[key]
        candidates = [(ver, cls) for (name, ver), cls in self._models.items() if name == model_name]
        if not candidates:
            raise KeyError(f"Unregistered model {model_name}")
        candidates.sort(key=lambda pair: tuple(int(p) if p.isdigit() else 0 for p in pair[0].split(".")))
        return candidates[-1][1]

    def fingerprint_map(self) -> dict[str, str]:
        """Return sorted mapping from model@version to schema SHA-256 fingerprint."""
        return {f"{name}@{ver}": cls.schema_fingerprint() for (name, ver), cls in sorted(self._models.items())}

    def export_catalog(self) -> dict[str, Any]:
        """Export full registry catalog with JSON Schemas."""
        return {f"{name}@{ver}": {"fingerprint": cls.schema_fingerprint(), "schema": cls.to_pydantic_json_schema()} for (name, ver), cls in sorted(self._models.items())}


class MigrationAdapter:
    """Finds and executes shortest ordered schema migration chains via BFS."""

    def __init__(self) -> None:
        self._edges: dict[tuple[str, str], list[SchemaMigration]] = {}

    def register(self, migration: SchemaMigration) -> None:
        """Add a directed migration step."""
        self._edges.setdefault((migration.model_name, migration.from_version), []).append(migration)

    def find_path(self, model_name: str, from_version: str, to_version: str) -> list[SchemaMigration]:
        """Compute shortest migration step sequence using BFS."""
        if from_version == to_version:
            return []
        queue: deque[tuple[str, list[SchemaMigration]]] = deque([(from_version, [])])
        visited: set[str] = {from_version}
        while queue:
            current, path = queue.popleft()
            for step in self._edges.get((model_name, current), []):
                if step.to_version == to_version:
                    return [*path, step]
                if step.to_version not in visited:
                    visited.add(step.to_version)
                    queue.append((step.to_version, [*path, step]))
        raise LookupError(f"No migration path for {model_name}: {from_version} -> {to_version}")

    def migrate(self, model_name: str, payload: dict[str, Any], to_version: str, *, dry_run: bool = False) -> dict[str, Any]:
        """Execute migration chain returning upgraded payload copy and audit metadata."""
        source_version = str(payload.get("schema_version", "1.0.0"))
        steps = self.find_path(model_name, source_version, to_version)
        working = copy.deepcopy(payload)
        applied: list[str] = []
        for step in steps:
            if not dry_run:
                working = step.transform(working)
                working["schema_version"] = step.to_version
            applied.append(f"{step.from_version}->{step.to_version}")
        return {"model_name": model_name, "from_version": source_version, "to_version": to_version, "dry_run": dry_run, "steps": applied, "payload": working}


def build_default_registry() -> ModelRegistry:
    """Create a ModelRegistry pre-populated with all built-in AnvilGit LFX models."""
    registry = ModelRegistry()
    for model_cls in (AnvilRecord, TrailSnapshot, CommitNode, StackLayerSpec, GateVerdict):
        registry.register(model_cls)
    return registry
