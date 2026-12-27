"""Unified diff insertion/deletion/hunk statistical aggregators."""

from __future__ import annotations


def summarize_unified_diff(diff_text: str) -> dict[str, int]:
    """Count files, hunks, insertions, and deletions in a unified diff."""
    files = hunks = added = removed = 0
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            files += 1
        elif line.startswith("@@ "):
            hunks += 1
        elif line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    return {"files": files, "hunks": hunks, "insertions": added, "deletions": removed}
