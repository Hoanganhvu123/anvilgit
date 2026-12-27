"""Contracts for `anvilgit_lfx.type_extraction`."""

from __future__ import annotations

from typing import Protocol


class TypeExtractionProtocol(Protocol):
    """Protocol implemented by `type_extraction` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
