"""Self-contained unit test for the AnvilGit `gitlab` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.gitlab import GitlabConfig, GitlabProvider  # noqa: E402
from bundles.gitlab.adapters.mapper import map_gitlab_event  # noqa: E402
from bundles.gitlab.components.provider_node import GitlabActionNode  # noqa: E402


def test_gitlab_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "gitlab"
    assert manifest["category"] == "scm"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "pat_bearer"


def test_gitlab_provider_and_mapper() -> None:
    cfg = GitlabConfig()
    cfg.validate()
    provider = GitlabProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_gitlab_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "gitlab"

    node = GitlabActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
