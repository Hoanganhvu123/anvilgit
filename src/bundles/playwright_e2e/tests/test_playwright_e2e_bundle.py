"""Self-contained unit test for the AnvilGit `playwright_e2e` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.playwright_e2e import PlaywrightE2eConfig, PlaywrightE2eProvider  # noqa: E402
from bundles.playwright_e2e.adapters.mapper import map_playwright_e2e_event  # noqa: E402
from bundles.playwright_e2e.components.provider_node import PlaywrightE2eActionNode  # noqa: E402


def test_playwright_e2e_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "playwright_e2e"
    assert manifest["category"] == "test"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "local_socket"


def test_playwright_e2e_provider_and_mapper() -> None:
    cfg = PlaywrightE2eConfig()
    cfg.validate()
    provider = PlaywrightE2eProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_playwright_e2e_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "playwright_e2e"

    node = PlaywrightE2eActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
