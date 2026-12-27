"""Contracts for `anvilgit_lfx.memory`."""

from __future__ import annotations

from typing import Protocol


class MemoryProtocol(Protocol):
    """Protocol implemented by `memory` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
