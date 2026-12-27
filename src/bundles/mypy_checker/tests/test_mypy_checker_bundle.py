"""Self-contained unit test for the AnvilGit `mypy_checker` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.mypy_checker import MypyCheckerConfig, MypyCheckerProvider  # noqa: E402
from bundles.mypy_checker.adapters.mapper import map_mypy_checker_event  # noqa: E402
from bundles.mypy_checker.components.provider_node import MypyCheckerActionNode  # noqa: E402


def test_mypy_checker_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "mypy_checker"
    assert manifest["category"] == "quality"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "local_socket"


def test_mypy_checker_provider_and_mapper() -> None:
    cfg = MypyCheckerConfig()
    cfg.validate()
    provider = MypyCheckerProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_mypy_checker_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "mypy_checker"

    node = MypyCheckerActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
