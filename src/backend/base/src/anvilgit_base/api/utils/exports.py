"""OWASP-safe CSV and JSONL export helpers with formula-injection neutralization."""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")
_FILENAME_CLEAN_RE = re.compile(r"[^A-Za-z0-9._-]+")


def neutralize_csv_cell(value: Any) -> str:
    """Neutralize spreadsheet formula-injection payloads in CSV cells."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    else:
        text = str(value)
    stripped = text.lstrip(" ")
    if text.startswith(_DANGEROUS_PREFIXES) or stripped.startswith(_DANGEROUS_PREFIXES):
        return "'" + text
    return text


def sanitize_export_filename(name: str, *, default_ext: str = ".csv") -> str:
    """Restrict download filenames to safe ASCII basenames."""
    base = name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    cleaned = _FILENAME_CLEAN_RE.sub("_", base).strip("._") or "anvilgit_export"
    if not cleaned.lower().endswith(default_ext.lower()):
        cleaned = f"{cleaned}{default_ext}"
    return cleaned[:96]


def rows_to_csv_bytes(
    rows: Iterable[Mapping[str, Any]],
    *,
    fieldnames: Sequence[str] | None = None,
) -> bytes:
    """Serialize row mappings to UTF-8 CSV bytes with formula neutralization."""
    materialized = list(rows)
    if fieldnames is not None:
        headers = list(fieldnames)
    elif materialized:
        headers = list(materialized[0].keys())
    else:
        headers = []
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    if headers:
        writer.writerow([neutralize_csv_cell(h) for h in headers])
    for row in materialized:
        writer.writerow([neutralize_csv_cell(row.get(col)) for col in headers])
    return buf.getvalue().encode("utf-8")


def rows_to_jsonl_bytes(rows: Iterable[Mapping[str, Any]]) -> bytes:
    """Serialize row mappings to UTF-8 newline-delimited JSON bytes."""
    lines = [json.dumps(dict(row), ensure_ascii=False, default=str) for row in rows]
    payload = ("\n".join(lines) + "\n") if lines else ""
    return payload.encode("utf-8")
