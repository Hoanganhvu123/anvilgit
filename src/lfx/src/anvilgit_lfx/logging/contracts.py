"""Contracts for `anvilgit_lfx.logging`."""

from __future__ import annotations

from typing import Protocol


class LoggingProtocol(Protocol):
    """Protocol implemented by `logging` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
