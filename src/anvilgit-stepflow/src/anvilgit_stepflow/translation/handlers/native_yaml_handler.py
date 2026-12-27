"""Handler wrapper for `translation.native_yaml`."""

from __future__ import annotations

from ..native_yaml import TranslationNativeYaml


def handle_translation_native_yaml(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `TranslationNativeYaml` with the provided execution context."""
    return TranslationNativeYaml().run(context)
