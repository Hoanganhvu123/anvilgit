"""Self-contained unit test for the AnvilGit `claude_code` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.claude_code import ClaudeCodeConfig, ClaudeCodeProvider  # noqa: E402
from bundles.claude_code.adapters.mapper import map_claude_code_event  # noqa: E402
from bundles.claude_code.components.provider_node import ClaudeCodeActionNode  # noqa: E402


def test_claude_code_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "claude_code"
    assert manifest["category"] == "agent"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "api_key_header"


def test_claude_code_provider_and_mapper() -> None:
    cfg = ClaudeCodeConfig()
    cfg.validate()
    provider = ClaudeCodeProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_claude_code_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "claude_code"

    node = ClaudeCodeActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
