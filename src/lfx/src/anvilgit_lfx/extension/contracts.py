"""Contracts for `anvilgit_lfx.extension`."""

from __future__ import annotations

from typing import Protocol


class ExtensionProtocol(Protocol):
    """Protocol implemented by `extension` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
