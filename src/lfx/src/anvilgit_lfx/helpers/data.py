"""Structured tabular and record data helpers for AnvilGit LFX agent pipelines."""

from __future__ import annotations

import base64
import copy
import csv
import hashlib
import io
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

_PATH_TOKEN_RE = re.compile(r"\[(\d+)\]|'([^']+)'|\"([^\"]+)\"|([^.\[\]]+)")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)?$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_URL_RE = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_FORBIDDEN_SEGMENTS = frozenset({"__class__", "__dict__", "__globals__", "__init__", "__proto__", "__subclasses__", "constructor", "prototype"})
_TYPE_RANK = {"null": 0, "bool": 1, "int": 2, "float": 3, "date": 4, "email": 4, "url": 4, "str": 5, "list": 6, "dict": 7, "mixed": 8}


def parse_dot_path(path: str) -> list[str | int]:
    """Parse dot/bracket notation into safe keys and list indices."""
    if not path or not path.strip():
        raise ValueError("Path cannot be empty")
    tokens: list[str | int] = []
    for match in _PATH_TOKEN_RE.finditer(path):
        idx_s, sq, dq, bare = match.groups()
        if idx_s is not None:
            tokens.append(int(idx_s))
        else:
            key = sq if sq is not None else (dq if dq is not None else bare)
            if key in _FORBIDDEN_SEGMENTS:
                raise ValueError(f"Unsafe path segment blocked: {key!r}")
            tokens.append(key)
    if not tokens:
        raise ValueError(f"Could not parse path: {path!r}")
    return tokens


def get_path(record: Any, path: str, default: Any = None) -> Any:
    """Safely traverse nested dicts/lists using dot-path syntax."""
    current = record
    for token in parse_dot_path(path):
        if isinstance(token, int):
            if isinstance(current, (list, tuple)) and 0 <= token < len(current):
                current = current[token]
            else:
                return default
        elif isinstance(current, dict) and token in current:
            current = current[token]
        else:
            return default
    return current


def set_path(record: dict[str, Any], path: str, value: Any, *, inplace: bool = False) -> dict[str, Any]:
    """Set nested key/index along dot-path creating intermediate containers as needed."""
    target = record if inplace else copy.deepcopy(record)
    tokens = parse_dot_path(path)
    cursor: Any = target
    for pos, token in enumerate(tokens[:-1]):
        nxt = tokens[pos + 1]
        if isinstance(token, int):
            if not isinstance(cursor, list):
                raise TypeError(f"Expected list at segment {token}")
            while len(cursor) <= token:
                cursor.append([] if isinstance(nxt, int) else {})
            if cursor[token] is None:
                cursor[token] = [] if isinstance(nxt, int) else {}
            cursor = cursor[token]
        else:
            if token not in cursor or not isinstance(cursor[token], (dict, list)):
                cursor[token] = [] if isinstance(nxt, int) else {}
            cursor = cursor[token]
    leaf = tokens[-1]
    if isinstance(leaf, int):
        if not isinstance(cursor, list):
            raise TypeError(f"Expected list for leaf index {leaf}")
        while len(cursor) <= leaf:
            cursor.append(None)
        cursor[leaf] = value
    else:
        cursor[leaf] = value
    return target


def delete_path(record: dict[str, Any], path: str, *, inplace: bool = False) -> dict[str, Any]:
    """Remove leaf key/index if present and return updated record."""
    target = record if inplace else copy.deepcopy(record)
    tokens = parse_dot_path(path)
    cursor: Any = target
    for token in tokens[:-1]:
        if isinstance(token, int) and isinstance(cursor, list) and 0 <= token < len(cursor):
            cursor = cursor[token]
        elif isinstance(token, str) and isinstance(cursor, dict) and token in cursor:
            cursor = cursor[token]
        else:
            return target
    leaf = tokens[-1]
    if isinstance(leaf, int) and isinstance(cursor, list) and 0 <= leaf < len(cursor):
        del cursor[leaf]
    elif isinstance(leaf, str) and isinstance(cursor, dict):
        cursor.pop(leaf, None)
    return target


def flatten_record(record: dict[str, Any], *, sep: str = ".", max_depth: int = 16) -> dict[str, Any]:
    """Flatten nested dict/list record into single-level dot-path mapping."""
    out: dict[str, Any] = {}

    def _visit(node: Any, prefix: str, depth: int) -> None:
        if depth >= max_depth or not isinstance(node, (dict, list)):
            out[prefix] = node
            return
        if isinstance(node, dict):
            if not node:
                out[prefix] = {}
                return
            for key, val in node.items():
                child = f"{prefix}{sep}{key}" if prefix else str(key)
                _visit(val, child, depth + 1)
        else:
            if not node:
                out[prefix] = []
                return
            for idx, val in enumerate(node):
                _visit(val, f"{prefix}[{idx}]", depth + 1)

    _visit(record, "", 0)
    return out


def unflatten_record(flat: dict[str, Any]) -> dict[str, Any]:
    """Reconstruct nested dict/list structure from flattened dot-path mapping."""
    result: dict[str, Any] = {}
    for key in sorted(flat.keys()):
        set_path(result, key, flat[key], inplace=True)
    return result


@dataclass(slots=True)
class DataEnvelope:
    """Typed wrapper around a batch of tabular records with lineage metadata."""

    records: list[dict[str, Any]]
    schema_id: str = "anvil.dataset"
    version: str = "1.0.0"
    source: str = "pipeline"
    metadata: dict[str, Any] = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.records)

    def digest(self) -> str:
        """Compute deterministic SHA-256 digest of schema and record payload."""
        blob = json.dumps({"schema_id": self.schema_id, "version": self.version, "records": self.records}, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def filter(self, predicate: Callable[[dict[str, Any]], bool]) -> DataEnvelope:
        """Return new DataEnvelope retaining records matching predicate."""
        return DataEnvelope([copy.deepcopy(r) for r in self.records if predicate(r)], self.schema_id, self.version, self.source, dict(self.metadata))

    def map_records(self, transform: Callable[[dict[str, Any]], dict[str, Any]]) -> DataEnvelope:
        """Return new DataEnvelope with transform applied to each record."""
        return DataEnvelope([transform(copy.deepcopy(r)) for r in self.records], self.schema_id, self.version, self.source, dict(self.metadata))

    def sort_by(self, field_path: str, *, reverse: bool = False) -> DataEnvelope:
        """Return new DataEnvelope sorted stably placing nulls last."""
        ordered = sorted(self.records, key=lambda r: (get_path(r, field_path) is None, str(get_path(r, field_path, ""))), reverse=reverse)
        return DataEnvelope([copy.deepcopy(r) for r in ordered], self.schema_id, self.version, self.source, dict(self.metadata))

    def slice(self, start: int, end: int) -> DataEnvelope:
        """Return positional slice preserving envelope metadata."""
        return DataEnvelope([copy.deepcopy(r) for r in self.records[start:end]], self.schema_id, self.version, self.source, dict(self.metadata))


def _infer_scalar_type(value: Any) -> str:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float" if math.isfinite(value) else "mixed"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dict"
    if isinstance(value, str):
        s = value.strip()
        if _ISO_DATE_RE.match(s):
            return "date"
        if _EMAIL_RE.match(s):
            return "email"
        if _URL_RE.match(s):
            return "url"
        return "str"
    return "mixed"


def infer_column_type(values: Iterable[Any]) -> str:
    """Infer dominant column type across non-null samples."""
    seen = {_infer_scalar_type(v) for v in values}
    seen.discard("null")
    if not seen:
        return "null"
    if len(seen) == 1:
        return next(iter(seen))
    if seen <= {"int", "float"}:
        return "float"
    if seen <= {"date", "email", "url", "str"}:
        return "str"
    return "mixed"


def compute_quantiles(numbers: list[float], probs: tuple[float, ...] = (0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99)) -> dict[str, float]:
    """Compute linear-interpolated numeric quantiles."""
    clean = sorted(float(n) for n in numbers if math.isfinite(float(n)))
    if not clean:
        return {}
    out: dict[str, float] = {}
    last_idx = len(clean) - 1
    for p in probs:
        clamped = min(1.0, max(0.0, p))
        pos = clamped * last_idx
        low = int(math.floor(pos))
        high = min(last_idx, low + 1)
        frac = pos - low
        val = clean[low] + (clean[high] - clean[low]) * frac
        out[f"p{int(round(clamped * 100)):02d}"] = round(val, 6)
    return out


@dataclass(frozen=True, slots=True)
class ColumnProfile:
    """Statistical profile for a single dataset column."""

    name: str
    inferred_type: str
    total_count: int
    null_count: int
    null_ratio: float
    distinct_count: int
    cardinality_ratio: float
    top_values: tuple[tuple[str, int], ...]
    numeric_stats: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize column profile cleanly."""
        return {
            "name": self.name,
            "inferred_type": self.inferred_type,
            "total_count": self.total_count,
            "null_count": self.null_count,
            "null_ratio": self.null_ratio,
            "distinct_count": self.distinct_count,
            "cardinality_ratio": self.cardinality_ratio,
            "top_values": list(self.top_values),
            "numeric_stats": self.numeric_stats,
        }


def profile_records(records: list[dict[str, Any]], *, top_k: int = 5) -> dict[str, ColumnProfile]:
    """Profile every top-level column across records including quantiles for numeric columns."""
    columns: set[str] = set()
    for row in records:
        columns.update(row.keys())
    profiles: dict[str, ColumnProfile] = {}
    total = len(records)
    for col in sorted(columns):
        vals = [row.get(col) for row in records]
        nulls = sum(1 for v in vals if _infer_scalar_type(v) == "null")
        non_null = [v for v in vals if _infer_scalar_type(v) != "null"]
        distinct_counter = Counter(json.dumps(v, sort_keys=True, default=str) for v in non_null)
        inferred = infer_column_type(vals)
        num_stats: dict[str, Any] = {}
        if inferred in ("int", "float"):
            nums = [float(v) for v in non_null if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))]
            if nums:
                num_stats = {
                    "min": round(min(nums), 6),
                    "max": round(max(nums), 6),
                    "mean": round(statistics.fmean(nums), 6),
                    "stddev": round(statistics.pstdev(nums), 6) if len(nums) > 1 else 0.0,
                    "quantiles": compute_quantiles(nums),
                }
        profiles[col] = ColumnProfile(
            name=col,
            inferred_type=inferred,
            total_count=total,
            null_count=nulls,
            null_ratio=round(nulls / total, 4) if total else 0.0,
            distinct_count=len(distinct_counter),
            cardinality_ratio=round(len(distinct_counter) / max(1, len(non_null)), 4),
            top_values=tuple(distinct_counter.most_common(top_k)),
            numeric_stats=num_stats,
        )
    return profiles


def deduplicate_records(
    records: list[dict[str, Any]],
    key_fields: tuple[str, ...],
    *,
    strategy: str = "keep_first",
    score_field: str | None = None,
) -> list[dict[str, Any]]:
    """Deduplicate records by composite key using configurable merge strategy."""
    allowed = {"keep_first", "keep_last", "prefer_non_null", "merge_lists", "highest_score"}
    if strategy not in allowed:
        raise ValueError(f"Unsupported deduplication strategy: {strategy!r}")
    buckets: dict[tuple[Any, ...], dict[str, Any]] = {}
    order: list[tuple[Any, ...]] = []
    for row in records:
        key = tuple(json.dumps(get_path(row, k), sort_keys=True, default=str) for k in key_fields)
        if key not in buckets:
            buckets[key] = copy.deepcopy(row)
            order.append(key)
            continue
        existing = buckets[key]
        if strategy == "keep_first":
            continue
        if strategy == "keep_last":
            buckets[key] = copy.deepcopy(row)
        elif strategy == "prefer_non_null":
            for k, v in row.items():
                if existing.get(k) is None and v is not None:
                    existing[k] = copy.deepcopy(v)
        elif strategy == "merge_lists":
            for k, v in row.items():
                cur = existing.get(k)
                if isinstance(cur, list) and isinstance(v, list):
                    merged = list(cur)
                    for item in v:
                        if item not in merged:
                            merged.append(copy.deepcopy(item))
                    existing[k] = merged
                elif cur is None and v is not None:
                    existing[k] = copy.deepcopy(v)
        elif strategy == "highest_score":
            if not score_field:
                raise ValueError("score_field is required for highest_score strategy")
            cur_score = float(get_path(existing, score_field, float("-inf")))
            new_score = float(get_path(row, score_field, float("-inf")))
            if new_score > cur_score:
                buckets[key] = copy.deepcopy(row)
    return [buckets[k] for k in order]


def join_records(
    left: list[dict[str, Any]],
    right: list[dict[str, Any]],
    *,
    left_on: str,
    right_on: str | None = None,
    how: str = "inner",
    right_suffix: str = "_right",
) -> list[dict[str, Any]]:
    """Perform inner, left, right, full, or anti relational join on dot-path keys."""
    rkey = right_on or left_on
    if how not in ("inner", "left", "right", "full", "anti"):
        raise ValueError(f"Unsupported join mode: {how!r}")
    right_index: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for ridx, rrow in enumerate(right):
        token = json.dumps(get_path(rrow, rkey), sort_keys=True, default=str)
        right_index[token].append((ridx, rrow))
    matched_right: set[int] = set()
    joined: list[dict[str, Any]] = []
    for lrow in left:
        token = json.dumps(get_path(lrow, left_on), sort_keys=True, default=str)
        matches = right_index.get(token, [])
        if matches:
            if how == "anti":
                continue
            for ridx, rrow in matches:
                matched_right.add(ridx)
                merged = copy.deepcopy(lrow)
                for k, v in rrow.items():
                    dest = f"{k}{right_suffix}" if k in merged and k != rkey else k
                    merged[dest] = copy.deepcopy(v)
                joined.append(merged)
        elif how in ("left", "full", "anti"):
            joined.append(copy.deepcopy(lrow))
    if how in ("right", "full"):
        for ridx, rrow in enumerate(right):
            if ridx not in matched_right:
                joined.append(copy.deepcopy(rrow))
    return joined


def group_by_aggregate(
    records: list[dict[str, Any]],
    group_fields: tuple[str, ...],
    aggregations: dict[str, tuple[str, str]],
) -> list[dict[str, Any]]:
    """Group records and compute named aggregations mapping out_col -> (field_path, op)."""
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    keys_meta: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in records:
        gkey = tuple(get_path(row, f) for f in group_fields)
        norm_key = tuple(json.dumps(v, sort_keys=True, default=str) for v in gkey)
        groups[norm_key].append(row)
        if norm_key not in keys_meta:
            keys_meta[norm_key] = {f: gkey[idx] for idx, f in enumerate(group_fields)}
    results: list[dict[str, Any]] = []
    for norm_key in sorted(groups.keys()):
        bucket = groups[norm_key]
        out_row = dict(keys_meta[norm_key])
        for out_name, (src_path, op) in aggregations.items():
            vals = [get_path(r, src_path) for r in bucket if get_path(r, src_path) is not None]
            if op == "count":
                out_row[out_name] = len(bucket) if src_path == "*" else len(vals)
            elif op == "distinct_count":
                out_row[out_name] = len({json.dumps(v, sort_keys=True, default=str) for v in vals})
            elif op == "sum":
                out_row[out_name] = round(sum(float(v) for v in vals), 6)
            elif op == "avg":
                out_row[out_name] = round(statistics.fmean(float(v) for v in vals), 6) if vals else None
            elif op == "min":
                out_row[out_name] = min(vals) if vals else None
            elif op == "max":
                out_row[out_name] = max(vals) if vals else None
            elif op == "first":
                out_row[out_name] = vals[0] if vals else None
            elif op == "last":
                out_row[out_name] = vals[-1] if vals else None
            elif op == "collect":
                out_row[out_name] = vals
            elif op in ("p50", "p95"):
                q = compute_quantiles([float(v) for v in vals], (0.5 if op == "p50" else 0.95,))
                out_row[out_name] = next(iter(q.values()), None)
            else:
                raise ValueError(f"Unsupported aggregation operator: {op!r}")
        results.append(out_row)
    return results


def cursor_paginate(
    records: list[dict[str, Any]],
    *,
    page_size: int = 25,
    cursor: str | None = None,
    salt: str = "anvilgit",
) -> dict[str, Any]:
    """Return tamper-evident cursor-paginated slice."""
    if page_size < 1 or page_size > 500:
        raise ValueError("page_size must be between 1 and 500")
    offset = 0
    if cursor:
        try:
            decoded = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
            raw_off, sig = decoded.split(":", 1)
            expected = hashlib.sha256(f"{salt}:{raw_off}".encode("utf-8")).hexdigest()[:12]
            if sig != expected:
                raise ValueError("Invalid cursor signature")
            offset = int(raw_off)
        except Exception as exc:
            raise ValueError(f"Malformed pagination cursor: {exc}") from exc
    if offset < 0 or offset > len(records):
        raise ValueError("Pagination cursor offset out of range")
    page = records[offset : offset + page_size]
    next_offset = offset + len(page)
    next_cursor: str | None = None
    if next_offset < len(records):
        sig = hashlib.sha256(f"{salt}:{next_offset}".encode("utf-8")).hexdigest()[:12]
        next_cursor = base64.urlsafe_b64encode(f"{next_offset}:{sig}".encode("utf-8")).decode("ascii")
    return {"items": page, "total": len(records), "offset": offset, "page_size": page_size, "next_cursor": next_cursor, "has_more": next_cursor is not None}


def chunk_records(records: list[dict[str, Any]], chunk_size: int) -> list[list[dict[str, Any]]]:
    """Split records into deterministic fixed-size chunks."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be >= 1")
    return [records[i : i + chunk_size] for i in range(0, len(records), chunk_size)]


def sliding_window(records: list[dict[str, Any]], window_size: int, *, step: int = 1) -> list[list[dict[str, Any]]]:
    """Produce overlapping sliding windows over ordered records."""
    if window_size < 1 or step < 1:
        raise ValueError("window_size and step must be >= 1")
    if len(records) < window_size:
        return [list(records)] if records else []
    return [records[i : i + window_size] for i in range(0, len(records) - window_size + 1, step)]


def detect_schema_drift(baseline: list[dict[str, Any]], current: list[dict[str, Any]]) -> dict[str, Any]:
    """Detect column additions, removals, type shifts, and nullability regressions."""
    base_prof = profile_records(baseline)
    curr_prof = profile_records(current)
    drifts: list[dict[str, Any]] = []
    all_cols = sorted(set(base_prof) | set(curr_prof))
    for col in all_cols:
        if col not in base_prof:
            drifts.append({"column": col, "kind": "added_column", "severity": "info", "before": None, "after": curr_prof[col].inferred_type})
            continue
        if col not in curr_prof:
            drifts.append({"column": col, "kind": "removed_column", "severity": "breaking", "before": base_prof[col].inferred_type, "after": None})
            continue
        b, c = base_prof[col], curr_prof[col]
        if b.inferred_type != c.inferred_type:
            b_rank = _TYPE_RANK.get(b.inferred_type, 8)
            c_rank = _TYPE_RANK.get(c.inferred_type, 8)
            if b.inferred_type == "int" and c.inferred_type == "float":
                kind, sev = "type_widened", "warn"
            elif c_rank > b_rank and c.inferred_type != "mixed":
                kind, sev = "type_widened", "warn"
            elif c_rank < b_rank and c.inferred_type != "null":
                kind, sev = "type_narrowed", "breaking"
            else:
                kind, sev = "type_incompatible", "breaking"
            drifts.append({"column": col, "kind": kind, "severity": sev, "before": b.inferred_type, "after": c.inferred_type})
        if b.null_ratio == 0.0 and c.null_ratio > 0.0:
            drifts.append({"column": col, "kind": "nullability_regression", "severity": "warn", "before": b.null_ratio, "after": c.null_ratio})
    breaking = any(d["severity"] == "breaking" for d in drifts)
    return {"has_drift": bool(drifts), "has_breaking_drift": breaking, "drift_count": len(drifts), "drifts": drifts}


def neutralize_csv_cell(value: Any) -> str:
    """Escape CSV spreadsheet formulas to prevent OWASP CSV formula injection."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        text = json.dumps(value, sort_keys=True, separators=(",", ":"))
    else:
        text = str(value)
    if text and (text[0] in _FORMULA_PREFIXES or text.lstrip(" ")[0:1] in _FORMULA_PREFIXES):
        return f"'{text}"
    return text


def records_to_csv(records: list[dict[str, Any]], *, fieldnames: list[str] | None = None, safe_formulas: bool = True) -> str:
    """Serialize records to CSV string with optional formula neutralization."""
    if not records and not fieldnames:
        return ""
    cols = fieldnames or sorted({k for row in records for k in row.keys()})
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([neutralize_csv_cell(c) if safe_formulas else c for c in cols])
    for row in records:
        writer.writerow([neutralize_csv_cell(row.get(c)) if safe_formulas else ("" if row.get(c) is None else str(row.get(c))) for c in cols])
    return buf.getvalue()


def csv_to_records(csv_text: str) -> list[dict[str, str]]:
    """Parse CSV text into a list of row dicts."""
    if not csv_text.strip():
        return []
    reader = csv.DictReader(io.StringIO(csv_text))
    return [dict(row) for row in reader]


def records_to_jsonl(records: list[dict[str, Any]]) -> str:
    """Serialize records to deterministic newline-delimited JSON."""
    return "\n".join(json.dumps(r, sort_keys=True, separators=(",", ":"), default=str) for r in records) + ("\n" if records else "")


def jsonl_to_records(jsonl_text: str) -> list[dict[str, Any]]:
    """Parse newline-delimited JSON skipping empty lines."""
    rows: list[dict[str, Any]] = []
    for line_no, line in enumerate(jsonl_text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        parsed = json.loads(stripped)
        if not isinstance(parsed, dict):
            raise ValueError(f"JSONL line {line_no} is not an object")
        rows.append(parsed)
    return rows
