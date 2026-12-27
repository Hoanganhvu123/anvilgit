"""Git ref validation following check-ref-format invariants."""

from __future__ import annotations

import re

_VALID_REF = re.compile(r"^refs/[a-zA-Z0-9._/-]{1,200}$")


def is_valid_ref_name(ref: str) -> bool:
    """Return True if ref follows safe Git ref-name constraints."""
    if not _VALID_REF.match(ref):
        return False
    if ".." in ref or "@{" in ref or ref.endswith("/") or ref.endswith(".lock"):
        return False
    return "//" not in ref
