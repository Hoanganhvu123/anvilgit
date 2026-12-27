"""Self-contained unit test for the AnvilGit `ssh_ca` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.ssh_ca import SshCaConfig, SshCaProvider  # noqa: E402
from bundles.ssh_ca.adapters.mapper import map_ssh_ca_event  # noqa: E402
from bundles.ssh_ca.components.provider_node import SshCaActionNode  # noqa: E402


def test_ssh_ca_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "ssh_ca"
    assert manifest["category"] == "security"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "mtls_cert"


def test_ssh_ca_provider_and_mapper() -> None:
    cfg = SshCaConfig()
    cfg.validate()
    provider = SshCaProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_ssh_ca_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "ssh_ca"

    node = SshCaActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
