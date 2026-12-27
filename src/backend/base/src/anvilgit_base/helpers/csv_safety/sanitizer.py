"""OWASP CSV formula-injection neutralizer, RFC 4180 validator, schema checker, and safe exporter."""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Collection, Iterable, Mapping, Sequence

DANGEROUS_LEADING_CHARS = ("=", "+", "-", "@", "\t", "\r", "\n", "|", "%")
SUPPORTED_MODES = frozenset({"strict", "excel", "libreoffice", "sheets"})
EXCEL_MAX_CELL_LEN = 32_767

_FULLWIDTH_MAP = str.maketrans(
    {
        "\uff1d": "=",
        "\uff0b": "+",
        "\uff0d": "-",
        "\uff20": "@",
        "\uff5c": "|",
        "\uff05": "%",
        "\u2212": "-",
        "\u2010": "-",
        "\u2011": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\ufe62": "+",
        "\ufe63": "-",
        "\ufe66": "=",
        "\ufe6b": "@",
        "\u00a0": " ",
        "\u3000": " ",
    }
)
_INVISIBLE_CHARS = frozenset(
    {
        "\u200b",
        "\u200c",
        "\u200d",
        "\u200e",
        "\u200f",
        "\u202a",
        "\u202b",
        "\u202c",
        "\u202d",
        "\u202e",
        "\u2060",
        "\u2066",
        "\u2067",
        "\u2068",
        "\u2069",
        "\ufeff",
    }
)
_NUMERIC_LITERAL_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?$")
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_DDE_OR_CMD_RE = re.compile(
    r"(?:^|[\s'\"=+\-@])(?:cmd|powershell|pwsh|mshta|wscript|cscript|rundll32|regsvr32)\s*(?:\||\.exe|/c)",
    re.IGNORECASE,
)
_SPREADSHEET_FN_RE = re.compile(
    r"^\s*[=+\-@]?\s*(?:dde|hyperlink|webservice|importxml|importdata|importrange|importhtml|importfeed|exec|shell|system|call|register)\s*\(",
    re.IGNORECASE,
)
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_DOUBLE_EXEC_EXT_RE = re.compile(r"\.(?:exe|bat|cmd|ps1|vbs|js|scr|msi|com|pif|hta)(?:\.csv)?$", re.IGNORECASE)


class CsvSafetyError(ValueError):
    """Raised when CSV parsing, encoding, or safety constraints fail."""


class CsvSchemaError(CsvSafetyError):
    """Raised when CSV rows violate declared column schema constraints."""


@dataclass(frozen=True)
class CellSanitizationResult:
    """Result of inspecting and neutralizing a single tabular cell."""

    original: str
    sanitized: str
    modified: bool
    risk_flags: tuple[str, ...]
    neutralized_reason: str | None = None


@dataclass(frozen=True)
class ColumnSchema:
    """Validation and export policy for a single CSV column."""

    name: str
    dtype: str = "str"
    required: bool = False
    max_length: int = 4096
    allow_negative_number: bool = True
    allowed_values: frozenset[str] | None = None
    redact: bool = False


@dataclass(frozen=True)
class CsvInspectionReport:
    """Comprehensive encoding, structure, formula, and schema report for a CSV document."""

    encoding: str
    has_utf8_bom: bool
    line_ending: str
    row_count: int
    column_count: int
    headers: tuple[str, ...]
    formula_hits: int
    dde_hits: int
    nested_json_hits: int
    schema_errors: tuple[str, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def safe(self) -> bool:
        """Return True when zero formula, DDE, nested JSON injection, or schema issues exist."""
        return self.formula_hits == 0 and self.dde_hits == 0 and self.nested_json_hits == 0 and not self.schema_errors


@dataclass(frozen=True)
class CsvDiffSummary:
    """Safe row-level diff summary between two tabular snapshots."""

    key_column: str
    added_rows: tuple[dict[str, str], ...]
    removed_rows: tuple[dict[str, str], ...]
    modified_rows: tuple[dict[str, Any], ...]
    unchanged_count: int
    changed_cells: int


def normalize_leading_confusables(text: str) -> tuple[str, list[str]]:
    """Map Unicode fullwidth operators and strip invisible prefixes to reveal hidden triggers."""
    flags: list[str] = []
    mapped = text.translate(_FULLWIDTH_MAP)
    if mapped != text:
        flags.append("unicode_homoglyph")
    stripped_chars: list[str] = []
    saw_invisible = False
    leading = True
    for ch in mapped:
        if ch in _INVISIBLE_CHARS:
            saw_invisible = True
            if leading:
                continue
        else:
            if ch not in (" ", "\u00a0"):
                leading = False
        stripped_chars.append(ch)
    if saw_invisible:
        flags.append("invisible_unicode")
    return "".join(stripped_chars), flags


def detect_formula_injection(value: str, *, allow_numeric_negative: bool = False) -> list[str]:
    """Identify formula, homoglyph, DDE/CMD pipe, multiline, and dangerous-function vectors."""
    if not value:
        return []
    flags: list[str] = []
    normalized, norm_flags = normalize_leading_confusables(value)
    lead_probe = normalized.lstrip(" ")
    if allow_numeric_negative and _NUMERIC_LITERAL_RE.match(value.strip()):
        return []
    if value[0] in DANGEROUS_LEADING_CHARS:
        flags.append("leading_formula_char")
    elif lead_probe and lead_probe[0] in DANGEROUS_LEADING_CHARS:
        flags.append("whitespace_prefixed_formula")
        flags.extend(norm_flags)
    if "\r" in value or "\n" in value:
        for line in value.replace("\r\n", "\n").replace("\r", "\n").split("\n")[1:]:
            nl_norm, _ = normalize_leading_confusables(line)
            nl_probe = nl_norm.lstrip(" ")
            if nl_probe and nl_probe[0] in DANGEROUS_LEADING_CHARS:
                flags.append("multiline_formula_trigger")
                break
    if _DDE_OR_CMD_RE.search(normalized):
        flags.append("dde_cmd_pipe")
    if _SPREADSHEET_FN_RE.search(lead_probe):
        flags.append("dangerous_spreadsheet_function")
    if "!" in lead_probe and "|" in lead_probe and ("'" in lead_probe or lead_probe.startswith("=")):
        flags.append("dde_bang_pipe")
    if any(ch in _INVISIBLE_CHARS for ch in value[:8]) and "invisible_unicode" not in flags:
        flags.append("leading_invisible_prefix")
    return sorted(set(flags))


def _maybe_parse_json_cell(text: str) -> Any | None:
    """Parse string as JSON only when trimmed value looks like a JSON object or array."""
    s = text.strip()
    if len(s) < 2:
        return None
    if not ((s[0] == "{" and s[-1] == "}") or (s[0] == "[" and s[-1] == "]")):
        return None
    try:
        return json.loads(s)
    except (ValueError, TypeError):
        return None


def sanitize_json_payload(obj: Any, *, mode: str = "strict", escape_char: str = "'") -> tuple[Any, int]:
    """Recursively neutralize dangerous string values nested inside JSON objects or arrays."""
    hits = 0
    if isinstance(obj, str):
        flags = detect_formula_injection(obj, allow_numeric_negative=False)
        if flags:
            return f"{escape_char}{obj}", 1
        return obj, 0
    if isinstance(obj, list):
        out_list: list[Any] = []
        for item in obj:
            san, count = sanitize_json_payload(item, mode=mode, escape_char=escape_char)
            out_list.append(san)
            hits += count
        return out_list, hits
    if isinstance(obj, dict):
        out_dict: dict[str, Any] = {}
        for k, v in obj.items():
            sk, kc = sanitize_json_payload(str(k), mode=mode, escape_char=escape_char)
            sv, vc = sanitize_json_payload(v, mode=mode, escape_char=escape_char)
            out_dict[sk] = sv
            hits += kc + vc
        return out_dict, hits
    return obj, 0


def sanitize_cell(
    value: Any,
    *,
    mode: str = "strict",
    allow_numeric_negative: bool = False,
    parse_json_cells: bool = True,
    max_length: int = EXCEL_MAX_CELL_LEN,
    escape_char: str = "'",
) -> CellSanitizationResult:
    """Sanitize a single tabular cell according to OWASP CSV injection defense modes."""
    if mode not in SUPPORTED_MODES:
        raise CsvSafetyError(f"Unsupported CSV sanitization mode: {mode!r}")
    if value is None:
        return CellSanitizationResult("", "", False, ())
    if isinstance(value, bool):
        s = "true" if value else "false"
        return CellSanitizationResult(s, s, False, ())
    if isinstance(value, (int, float)):
        s = str(value)
        return CellSanitizationResult(s, s, False, ())

    raw = str(value)
    if not raw:
        return CellSanitizationResult("", "", False, ())

    work = raw
    flags = list(detect_formula_injection(work, allow_numeric_negative=allow_numeric_negative))
    reasons: list[str] = []

    if "\x00" in work:
        work = work.replace("\x00", "")
        flags.append("nul_byte_stripped")
        reasons.append("stripped embedded NUL bytes")

    if parse_json_cells:
        parsed_json = _maybe_parse_json_cell(work)
        if parsed_json is not None:
            sanitized_obj, json_hits = sanitize_json_payload(parsed_json, mode=mode, escape_char=escape_char)
            if json_hits > 0:
                work = json.dumps(sanitized_obj, ensure_ascii=False, separators=(",", ":"))
                flags.append("nested_json_formula")
                reasons.append(f"neutralized {json_hits} nested JSON value(s)")

    if mode in ("strict", "excel", "libreoffice") and "\r" in work:
        if "multiline_formula_trigger" in flags:
            work = re.sub(r"([\r\n]+)([ \u00a0\u3000]*[=+\-@|%])", lambda m: f"{m.group(1)}{escape_char}{m.group(2)}", work)
            reasons.append("prefixed multiline formula trigger")
    elif mode == "sheets" and "multiline_formula_trigger" in flags:
        work = re.sub(r"(\n)([ \t]*[=+\-@])", lambda m: f"{m.group(1)}{escape_char}{m.group(2)}", work)
        reasons.append("prefixed sheets multiline trigger")

    if flags and any(f in flags for f in ("leading_formula_char", "whitespace_prefixed_formula", "dde_cmd_pipe", "dangerous_spreadsheet_function", "dde_bang_pipe", "leading_invisible_prefix")):
        if mode == "sheets" and work.startswith("%") and "dde_cmd_pipe" not in flags:
            pass
        else:
            if not work.startswith(escape_char):
                work = f"{escape_char}{work}"
                reasons.append(f"prefixed formula payload with {escape_char!r}")

    effective_cap = min(max_length, EXCEL_MAX_CELL_LEN) if mode == "excel" else max_length
    if effective_cap > 0 and len(work) > effective_cap:
        work = work[:effective_cap]
        flags.append("truncated_max_length")
        reasons.append(f"truncated cell to {effective_cap} chars")

    return CellSanitizationResult(
        original=raw,
        sanitized=work,
        modified=work != raw,
        risk_flags=tuple(sorted(set(flags))),
        neutralized_reason="; ".join(reasons) if reasons else None,
    )


def sanitize_filename(
    filename: str,
    *,
    fallback: str = "export.csv",
    max_length: int = 120,
    force_csv_ext: bool = True,
) -> str:
    """Sanitize a download filename against path traversal, bidi spoofing, and reserved OS names."""
    if not isinstance(filename, str) or not filename.strip():
        return fallback
    cleaned = filename.replace("\\", "/").split("/")[-1]
    cleaned = "".join(ch for ch in cleaned if ch not in _INVISIBLE_CHARS and ord(ch) >= 32 and ord(ch) != 127)
    cleaned = re.sub(r'[<>:"|?*]', "_", cleaned).strip(" .")
    if not cleaned or cleaned in (".", ".."):
        return fallback
    if _DOUBLE_EXEC_EXT_RE.search(cleaned):
        cleaned = _DOUBLE_EXEC_EXT_RE.sub("", cleaned) + ".csv"
    stem, dot, ext = cleaned.rpartition(".")
    if not dot:
        stem, ext = cleaned, ""
    if stem.upper() in _WINDOWS_RESERVED_NAMES:
        stem = f"safe_{stem}"
    if force_csv_ext:
        result = f"{stem}.csv"
    else:
        result = f"{stem}.{ext}" if ext else stem
    result = re.sub(r"[^A-Za-z0-9._-]", "_", result)
    result = re.sub(r"\.{2,}", ".", result).strip("._")
    if not result:
        return fallback
    if len(result) > max_length:
        if force_csv_ext and max_length > 4:
            result = result[: max_length - 4].rstrip("._") + ".csv"
        else:
            result = result[:max_length]
    return result or fallback


def inspect_csv_bytes(raw: bytes, *, max_bytes: int = 10_000_000) -> dict[str, Any]:
    """Detect encoding, UTF-8 BOM, line-ending consistency, and binary/NUL contamination."""
    if not isinstance(raw, (bytes, bytearray)):
        raise CsvSafetyError("CSV input must be bytes")
    data = bytes(raw)
    if len(data) > max_bytes:
        raise CsvSafetyError(f"CSV payload size {len(data)} exceeds limit {max_bytes}")
    has_bom = data.startswith(b"\xef\xbb\xbf")
    encoding = "utf-8"
    warnings: list[str] = []
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode("utf-8-sig" if has_bom else "utf-8")
        except UnicodeDecodeError:
            encoding = "latin-1"
            text = data.decode("latin-1")
            warnings.append("non-UTF-8 input decoded with latin-1 fallback")
    nul_count = text.count("\x00")
    if nul_count:
        warnings.append(f"detected {nul_count} embedded NUL byte(s)")
    crlf_count = text.count("\r\n")
    stripped = text.replace("\r\n", "")
    lf_count = stripped.count("\n")
    cr_count = stripped.count("\r")
    active = sum(1 for c in (crlf_count, lf_count, cr_count) if c > 0)
    if active == 0:
        ending = "none"
    elif active > 1:
        ending = "mixed"
        warnings.append("mixed CRLF/LF/CR line endings detected")
    elif crlf_count:
        ending = "crlf"
    elif lf_count:
        ending = "lf"
    else:
        ending = "cr"
    return {
        "encoding": encoding,
        "has_utf8_bom": has_bom,
        "line_ending": ending,
        "nul_count": nul_count,
        "byte_length": len(data),
        "warnings": warnings,
        "text": text,
    }


def _check_dtype(val: str, col: ColumnSchema) -> str | None:
    """Validate string cell value against declared ColumnSchema dtype."""
    if col.dtype == "str":
        return None
    if col.dtype == "int":
        return None if re.fullmatch(r"-?[0-9]+", val) else f"expected integer, got {val!r}"
    if col.dtype == "float":
        return None if _NUMERIC_LITERAL_RE.match(val) else f"expected float, got {val!r}"
    if col.dtype == "bool":
        return None if val.lower() in {"true", "false", "1", "0", "yes", "no"} else f"expected bool, got {val!r}"
    if col.dtype == "email":
        return None if _EMAIL_RE.match(val) else f"invalid email {val!r}"
    if col.dtype == "date":
        try:
            date.fromisoformat(val)
            return None
        except ValueError:
            return f"invalid ISO date {val!r}"
    if col.dtype == "enum":
        if col.allowed_values is not None and val not in col.allowed_values:
            return f"value {val!r} not in allowed enum"
        return None
    return f"unknown column dtype {col.dtype!r}"


def validate_row_schema(
    row: Mapping[str, Any],
    schema: Sequence[ColumnSchema],
    *,
    row_index: int,
    strict_columns: bool = False,
) -> list[str]:
    """Validate a single row dictionary against ColumnSchema specifications."""
    errors: list[str] = []
    known = {c.name for c in schema}
    if strict_columns:
        extra = sorted(k for k in row.keys() if k not in known)
        if extra:
            errors.append(f"row {row_index}: unexpected column(s) {', '.join(extra)}")
    for col in schema:
        raw_val = row.get(col.name, "")
        text = "" if raw_val is None else str(raw_val)
        if col.required and not text.strip():
            errors.append(f"row {row_index}: missing required column '{col.name}'")
            continue
        if not text:
            continue
        if len(text) > col.max_length:
            errors.append(f"row {row_index}: column '{col.name}' length {len(text)} exceeds {col.max_length}")
        dtype_err = _check_dtype(text.strip(), col)
        if dtype_err:
            errors.append(f"row {row_index}: column '{col.name}' {dtype_err}")
    return errors


def parse_safe_csv(
    data: bytes | str,
    *,
    delimiter: str = ",",
    schema: Sequence[ColumnSchema] | None = None,
    strict_columns: bool = False,
    max_rows: int = 50_000,
    max_field_size: int = 131_072,
) -> tuple[list[str], list[dict[str, str]], CsvInspectionReport]:
    """Parse RFC 4180 CSV with streaming row validation, encoding check, and injection scan."""
    if len(delimiter) != 1:
        raise CsvSafetyError("CSV delimiter must be a single character")
    if isinstance(data, (bytes, bytearray)):
        meta = inspect_csv_bytes(bytes(data))
        text = meta["text"]
        encoding = meta["encoding"]
        has_bom = meta["has_utf8_bom"]
        ending = meta["line_ending"]
        warnings: list[str] = list(meta["warnings"])
    else:
        has_bom = data.startswith("\ufeff")
        text = data.lstrip("\ufeff")
        encoding = "utf-8"
        ending = "crlf" if "\r\n" in text else ("lf" if "\n" in text else "none")
        warnings = []

    old_limit = csv.field_size_limit()
    csv.field_size_limit(max(max_field_size, 1024))
    try:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, quotechar='"', strict=True)
        try:
            headers = next(reader)
        except StopIteration:
            return [], [], CsvInspectionReport(encoding, has_bom, ending, 0, 0, (), 0, 0, 0, (), tuple(warnings))
        if len(headers) != len(set(headers)):
            warnings.append("duplicate header names detected")
        rows: list[dict[str, str]] = []
        schema_errors: list[str] = []
        formula_hits = 0
        dde_hits = 0
        nested_json_hits = 0
        schema_map = {c.name: c for c in (schema or ())}

        for r_idx, raw_row in enumerate(reader):
            if r_idx >= max_rows:
                raise CsvSafetyError(f"CSV row count exceeds maximum {max_rows}")
            if len(raw_row) != len(headers):
                warnings.append(f"row {r_idx}: column count {len(raw_row)} != header count {len(headers)}")
            row_dict = {h: (raw_row[i] if i < len(raw_row) else "") for i, h in enumerate(headers)}
            for h, cell in row_dict.items():
                allow_neg = schema_map[h].allow_negative_number if h in schema_map else False
                flags = detect_formula_injection(cell, allow_numeric_negative=allow_neg)
                if "dde_cmd_pipe" in flags or "dde_bang_pipe" in flags:
                    dde_hits += 1
                if flags:
                    formula_hits += 1
                parsed = _maybe_parse_json_cell(cell)
                if parsed is not None:
                    _, jhits = sanitize_json_payload(parsed)
                    if jhits > 0:
                        nested_json_hits += 1
            if schema:
                schema_errors.extend(validate_row_schema(row_dict, schema, row_index=r_idx, strict_columns=strict_columns))
            rows.append(row_dict)
    except csv.Error as exc:
        raise CsvSafetyError(f"Malformed RFC 4180 CSV: {exc}") from exc
    finally:
        csv.field_size_limit(old_limit)

    report = CsvInspectionReport(
        encoding=encoding,
        has_utf8_bom=has_bom,
        line_ending=ending,
        row_count=len(rows),
        column_count=len(headers),
        headers=tuple(headers),
        formula_hits=formula_hits,
        dde_hits=dde_hits,
        nested_json_hits=nested_json_hits,
        schema_errors=tuple(schema_errors),
        warnings=tuple(warnings),
    )
    return headers, rows, report


def write_safe_csv(
    headers: Sequence[str],
    rows: Iterable[Mapping[str, Any] | Sequence[Any]],
    *,
    mode: str = "strict",
    delimiter: str = ",",
    line_ending: str = "\r\n",
    include_bom: bool = False,
    schema: Sequence[ColumnSchema] | None = None,
    redact_columns: Collection[str] = (),
    mask: str = "[REDACTED]",
) -> str:
    """Serialize rows as OWASP-sanitized RFC 4180 CSV with optional redaction and BOM."""
    if mode not in SUPPORTED_MODES:
        raise CsvSafetyError(f"Unsupported CSV mode: {mode!r}")
    buf = io.StringIO()
    if include_bom:
        buf.write("\ufeff")
    writer = csv.writer(buf, delimiter=delimiter, quotechar='"', quoting=csv.QUOTE_MINIMAL, lineterminator=line_ending)
    schema_map = {c.name: c for c in (schema or ())}
    redacted_set = set(redact_columns) | {c.name for c in (schema or ()) if c.redact}
    safe_headers = [sanitize_cell(h, mode=mode, parse_json_cells=False).sanitized for h in headers]
    writer.writerow(safe_headers)
    for row in rows:
        out_cells: list[str] = []
        if isinstance(row, Mapping):
            for col in headers:
                if col in redacted_set:
                    out_cells.append(mask)
                else:
                    allow_neg = schema_map[col].allow_negative_number if col in schema_map else False
                    out_cells.append(sanitize_cell(row.get(col, ""), mode=mode, allow_numeric_negative=allow_neg).sanitized)
        else:
            for idx, col in enumerate(headers):
                if col in redacted_set:
                    out_cells.append(mask)
                else:
                    val = row[idx] if idx < len(row) else ""
                    allow_neg = schema_map[col].allow_negative_number if col in schema_map else False
                    out_cells.append(sanitize_cell(val, mode=mode, allow_numeric_negative=allow_neg).sanitized)
        writer.writerow(out_cells)
    return buf.getvalue()


def diff_csv_rows(
    before_rows: Sequence[Mapping[str, Any]],
    after_rows: Sequence[Mapping[str, Any]],
    *,
    key_column: str,
    redact_columns: Collection[str] = (),
    mode: str = "strict",
) -> CsvDiffSummary:
    """Compute a sanitized, redaction-aware diff between two keyed tabular datasets."""
    redacted = set(redact_columns)
    def _clean(row: Mapping[str, Any]) -> dict[str, str]:
        return {
            str(k): ("[REDACTED]" if str(k) in redacted else sanitize_cell(v, mode=mode).sanitized)
            for k, v in row.items()
        }
    before_idx = {str(r.get(key_column, "")): _clean(r) for r in before_rows}
    after_idx = {str(r.get(key_column, "")): _clean(r) for r in after_rows}
    added: list[dict[str, str]] = []
    removed: list[dict[str, str]] = []
    modified: list[dict[str, Any]] = []
    unchanged = 0
    changed_cells = 0
    for key in sorted(set(before_idx) | set(after_idx)):
        in_b = key in before_idx
        in_a = key in after_idx
        if in_a and not in_b:
            added.append(after_idx[key])
        elif in_b and not in_a:
            removed.append(before_idx[key])
        else:
            b_row = before_idx[key]
            a_row = after_idx[key]
            changes: dict[str, dict[str, str]] = {}
            for col in sorted(set(b_row) | set(a_row)):
                if b_row.get(col, "") != a_row.get(col, ""):
                    changes[col] = {"before": b_row.get(col, ""), "after": a_row.get(col, "")}
                    changed_cells += 1
            if changes:
                modified.append({"key": key, "changes": changes})
            else:
                unchanged += 1
    return CsvDiffSummary(
        key_column=key_column,
        added_rows=tuple(added),
        removed_rows=tuple(removed),
        modified_rows=tuple(modified),
        unchanged_count=unchanged,
        changed_cells=changed_cells,
    )


def export_redacted_csv(
    headers: Sequence[str],
    rows: Iterable[Mapping[str, Any]],
    *,
    redact_columns: Collection[str],
    mask: str = "[REDACTED]",
    mode: str = "strict",
) -> str:
    """Convenience wrapper exporting formula-neutralized CSV with sensitive columns masked."""
    return write_safe_csv(
        headers,
        rows,
        mode=mode,
        redact_columns=redact_columns,
        mask=mask,
        include_bom=False,
        line_ending="\r\n",
    )
