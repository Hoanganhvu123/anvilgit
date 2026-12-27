"""Contracts for `anvilgit_lfx.template`."""

from __future__ import annotations

from typing import Protocol


class TemplateProtocol(Protocol):
    """Protocol implemented by `template` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
