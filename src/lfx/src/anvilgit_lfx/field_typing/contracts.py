"""Contracts for `anvilgit_lfx.field_typing`."""

from __future__ import annotations

from typing import Protocol


class FieldTypingProtocol(Protocol):
    """Protocol implemented by `field_typing` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
