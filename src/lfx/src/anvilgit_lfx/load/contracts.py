"""Contracts for `anvilgit_lfx.load`."""

from __future__ import annotations

from typing import Protocol


class LoadProtocol(Protocol):
    """Protocol implemented by `load` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
