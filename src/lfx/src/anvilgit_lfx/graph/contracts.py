"""Contracts for `anvilgit_lfx.graph`."""

from __future__ import annotations

from typing import Protocol


class GraphProtocol(Protocol):
    """Protocol implemented by `graph` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
