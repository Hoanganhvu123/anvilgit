"""Self-contained unit test for the AnvilGit `cargo_registry` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.cargo_registry import CargoRegistryConfig, CargoRegistryProvider  # noqa: E402
from bundles.cargo_registry.adapters.mapper import map_cargo_registry_event  # noqa: E402
from bundles.cargo_registry.components.provider_node import CargoRegistryActionNode  # noqa: E402


def test_cargo_registry_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "cargo_registry"
    assert manifest["category"] == "registry"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "api_token"


def test_cargo_registry_provider_and_mapper() -> None:
    cfg = CargoRegistryConfig()
    cfg.validate()
    provider = CargoRegistryProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_cargo_registry_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "cargo_registry"

    node = CargoRegistryActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
