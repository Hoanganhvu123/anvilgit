"""Contracts for `anvilgit_lfx.templates`."""

from __future__ import annotations

from typing import Protocol


class TemplatesProtocol(Protocol):
    """Protocol implemented by `templates` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
