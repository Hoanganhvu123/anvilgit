"""Contracts for `anvilgit_lfx.custom`."""

from __future__ import annotations

from typing import Protocol


class CustomProtocol(Protocol):
    """Protocol implemented by `custom` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
