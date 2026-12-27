"""Unified diff header and hunk range line parsers."""

from __future__ import annotations

import re

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_hunk_header(line: str) -> tuple[int, int, int, int] | None:
    """Parse unified diff hunk header into (old_start, old_len, new_start, new_len)."""
    match = _HUNK_RE.match(line)
    if not match:
        return None
    old_s, old_l, new_s, new_l = match.groups()
    return (int(old_s), int(old_l or "1"), int(new_s), int(new_l or "1"))
