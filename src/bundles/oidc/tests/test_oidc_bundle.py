"""Self-contained unit test for the AnvilGit `oidc` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.oidc import OidcConfig, OidcProvider  # noqa: E402
from bundles.oidc.adapters.mapper import map_oidc_event  # noqa: E402
from bundles.oidc.components.provider_node import OidcActionNode  # noqa: E402


def test_oidc_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "oidc"
    assert manifest["category"] == "identity"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "oauth2_pkce"


def test_oidc_provider_and_mapper() -> None:
    cfg = OidcConfig()
    cfg.validate()
    provider = OidcProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_oidc_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "oidc"

    node = OidcActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
