"""Self-contained unit test for the AnvilGit `cloudflare_tunnel` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.cloudflare_tunnel import CloudflareTunnelConfig, CloudflareTunnelProvider  # noqa: E402
from bundles.cloudflare_tunnel.adapters.mapper import map_cloudflare_tunnel_event  # noqa: E402
from bundles.cloudflare_tunnel.components.provider_node import CloudflareTunnelActionNode  # noqa: E402


def test_cloudflare_tunnel_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "cloudflare_tunnel"
    assert manifest["category"] == "network"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "bearer_jwt"


def test_cloudflare_tunnel_provider_and_mapper() -> None:
    cfg = CloudflareTunnelConfig()
    cfg.validate()
    provider = CloudflareTunnelProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_cloudflare_tunnel_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "cloudflare_tunnel"

    node = CloudflareTunnelActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
