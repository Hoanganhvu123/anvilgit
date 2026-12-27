"""Contracts for `anvilgit_lfx.exceptions`."""

from __future__ import annotations

from typing import Protocol


class ExceptionsProtocol(Protocol):
    """Protocol implemented by `exceptions` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
