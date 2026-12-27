"""Contracts for `anvilgit_lfx.run`."""

from __future__ import annotations

from typing import Protocol


class RunProtocol(Protocol):
    """Protocol implemented by `run` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
