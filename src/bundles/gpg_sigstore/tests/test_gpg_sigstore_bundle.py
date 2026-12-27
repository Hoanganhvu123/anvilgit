"""Self-contained unit test for the AnvilGit `gpg_sigstore` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.gpg_sigstore import GpgSigstoreConfig, GpgSigstoreProvider  # noqa: E402
from bundles.gpg_sigstore.adapters.mapper import map_gpg_sigstore_event  # noqa: E402
from bundles.gpg_sigstore.components.provider_node import GpgSigstoreActionNode  # noqa: E402


def test_gpg_sigstore_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "gpg_sigstore"
    assert manifest["category"] == "security"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "keyless_oidc"


def test_gpg_sigstore_provider_and_mapper() -> None:
    cfg = GpgSigstoreConfig()
    cfg.validate()
    provider = GpgSigstoreProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_gpg_sigstore_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "gpg_sigstore"

    node = GpgSigstoreActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
