"""Handler wrapper for `translation.buildkite`."""

from __future__ import annotations

from ..buildkite import TranslationBuildkite


def handle_translation_buildkite(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `TranslationBuildkite` with the provided execution context."""
    return TranslationBuildkite().run(context)
