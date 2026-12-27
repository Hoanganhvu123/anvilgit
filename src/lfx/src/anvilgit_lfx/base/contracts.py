"""Contracts for `anvilgit_lfx.base`."""

from __future__ import annotations

from typing import Protocol


class BaseProtocol(Protocol):
    """Protocol implemented by `base` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
