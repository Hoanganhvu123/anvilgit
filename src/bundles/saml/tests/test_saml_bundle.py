"""Self-contained unit test for the AnvilGit `saml` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.saml import SamlConfig, SamlProvider  # noqa: E402
from bundles.saml.adapters.mapper import map_saml_event  # noqa: E402
from bundles.saml.components.provider_node import SamlActionNode  # noqa: E402


def test_saml_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "saml"
    assert manifest["category"] == "identity"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "x509_cert"


def test_saml_provider_and_mapper() -> None:
    cfg = SamlConfig()
    cfg.validate()
    provider = SamlProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_saml_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "saml"

    node = SamlActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
