"""Pure-Python safe Git storage path normalization and traversal guards."""

from __future__ import annotations

import pathlib


def resolve_safe_subpath(root: pathlib.Path, *parts: str) -> pathlib.Path:
    """Resolve parts strictly inside root, raising ValueError on traversal."""
    base = root.resolve()
    candidate = base.joinpath(*parts).resolve()
    if not candidate.is_relative_to(base):
        raise ValueError(f"Path traversal blocked outside {base}")
    return candidate
