"""Self-contained unit test for the AnvilGit `prometheus` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.prometheus import PrometheusConfig, PrometheusProvider  # noqa: E402
from bundles.prometheus.adapters.mapper import map_prometheus_event  # noqa: E402
from bundles.prometheus.components.provider_node import PrometheusActionNode  # noqa: E402


def test_prometheus_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "prometheus"
    assert manifest["category"] == "obs"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "none_local"


def test_prometheus_provider_and_mapper() -> None:
    cfg = PrometheusConfig()
    cfg.validate()
    provider = PrometheusProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_prometheus_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "prometheus"

    node = PrometheusActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
