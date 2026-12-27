"""Handler wrapper for `translation.woodpecker`."""

from __future__ import annotations

from ..woodpecker import TranslationWoodpecker


def handle_translation_woodpecker(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `TranslationWoodpecker` with the provided execution context."""
    return TranslationWoodpecker().run(context)
