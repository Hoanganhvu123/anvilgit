"""Self-contained unit test for the AnvilGit `biome_formatter` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.biome_formatter import BiomeFormatterConfig, BiomeFormatterProvider  # noqa: E402
from bundles.biome_formatter.adapters.mapper import map_biome_formatter_event  # noqa: E402
from bundles.biome_formatter.components.provider_node import BiomeFormatterActionNode  # noqa: E402


def test_biome_formatter_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "biome_formatter"
    assert manifest["category"] == "quality"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "local_socket"


def test_biome_formatter_provider_and_mapper() -> None:
    cfg = BiomeFormatterConfig()
    cfg.validate()
    provider = BiomeFormatterProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_biome_formatter_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "biome_formatter"

    node = BiomeFormatterActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
