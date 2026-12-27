"""Self-contained unit test for the AnvilGit `bors_queue` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.bors_queue import BorsQueueConfig, BorsQueueProvider  # noqa: E402
from bundles.bors_queue.adapters.mapper import map_bors_queue_event  # noqa: E402
from bundles.bors_queue.components.provider_node import BorsQueueActionNode  # noqa: E402


def test_bors_queue_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "bors_queue"
    assert manifest["category"] == "vcs"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "hmac_signed"


def test_bors_queue_provider_and_mapper() -> None:
    cfg = BorsQueueConfig()
    cfg.validate()
    provider = BorsQueueProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_bors_queue_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "bors_queue"

    node = BorsQueueActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
