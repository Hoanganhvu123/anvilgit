"""Handler wrapper for `translation.compat`."""

from __future__ import annotations

from ..compat import TranslationCompat


def handle_translation_compat(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `TranslationCompat` with the provided execution context."""
    return TranslationCompat().run(context)
