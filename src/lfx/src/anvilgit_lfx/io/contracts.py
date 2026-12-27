"""Contracts for `anvilgit_lfx.io`."""

from __future__ import annotations

from typing import Protocol


class IoProtocol(Protocol):
    """Protocol implemented by `io` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
