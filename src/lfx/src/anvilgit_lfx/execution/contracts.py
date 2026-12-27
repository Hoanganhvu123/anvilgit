"""Contracts for `anvilgit_lfx.execution`."""

from __future__ import annotations

from typing import Protocol


class ExecutionProtocol(Protocol):
    """Protocol implemented by `execution` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
