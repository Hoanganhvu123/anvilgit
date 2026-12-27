"""Self-contained unit test for the AnvilGit `slack` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.slack import SlackConfig, SlackProvider  # noqa: E402
from bundles.slack.adapters.mapper import map_slack_event  # noqa: E402
from bundles.slack.components.provider_node import SlackActionNode  # noqa: E402


def test_slack_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "slack"
    assert manifest["category"] == "notify"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "bot_oauth"


def test_slack_provider_and_mapper() -> None:
    cfg = SlackConfig()
    cfg.validate()
    provider = SlackProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_slack_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "slack"

    node = SlackActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
