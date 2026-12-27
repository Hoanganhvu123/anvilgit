"""Self-contained unit test for the AnvilGit `e2b_sandbox` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.e2b_sandbox import E2bSandboxConfig, E2bSandboxProvider  # noqa: E402
from bundles.e2b_sandbox.adapters.mapper import map_e2b_sandbox_event  # noqa: E402
from bundles.e2b_sandbox.components.provider_node import E2bSandboxActionNode  # noqa: E402


def test_e2b_sandbox_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "e2b_sandbox"
    assert manifest["category"] == "sandbox"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "api_key_header"


def test_e2b_sandbox_provider_and_mapper() -> None:
    cfg = E2bSandboxConfig()
    cfg.validate()
    provider = E2bSandboxProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_e2b_sandbox_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "e2b_sandbox"

    node = E2bSandboxActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
