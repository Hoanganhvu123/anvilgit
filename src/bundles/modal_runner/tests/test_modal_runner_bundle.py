"""Self-contained unit test for the AnvilGit `modal_runner` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.modal_runner import ModalRunnerConfig, ModalRunnerProvider  # noqa: E402
from bundles.modal_runner.adapters.mapper import map_modal_runner_event  # noqa: E402
from bundles.modal_runner.components.provider_node import ModalRunnerActionNode  # noqa: E402


def test_modal_runner_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "modal_runner"
    assert manifest["category"] == "sandbox"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "bearer_jwt"


def test_modal_runner_provider_and_mapper() -> None:
    cfg = ModalRunnerConfig()
    cfg.validate()
    provider = ModalRunnerProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_modal_runner_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "modal_runner"

    node = ModalRunnerActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
