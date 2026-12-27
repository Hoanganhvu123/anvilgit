"""Contracts for `anvilgit_lfx.interface`."""

from __future__ import annotations

from typing import Protocol


class InterfaceProtocol(Protocol):
    """Protocol implemented by `interface` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
