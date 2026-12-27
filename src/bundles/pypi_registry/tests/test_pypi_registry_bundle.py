"""Self-contained unit test for the AnvilGit `pypi_registry` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.pypi_registry import PypiRegistryConfig, PypiRegistryProvider  # noqa: E402
from bundles.pypi_registry.adapters.mapper import map_pypi_registry_event  # noqa: E402
from bundles.pypi_registry.components.provider_node import PypiRegistryActionNode  # noqa: E402


def test_pypi_registry_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "pypi_registry"
    assert manifest["category"] == "registry"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "api_token"


def test_pypi_registry_provider_and_mapper() -> None:
    cfg = PypiRegistryConfig()
    cfg.validate()
    provider = PypiRegistryProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_pypi_registry_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "pypi_registry"

    node = PypiRegistryActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
