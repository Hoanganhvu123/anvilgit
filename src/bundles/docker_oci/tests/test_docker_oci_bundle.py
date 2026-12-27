"""Self-contained unit test for the AnvilGit `docker_oci` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.docker_oci import DockerOciConfig, DockerOciProvider  # noqa: E402
from bundles.docker_oci.adapters.mapper import map_docker_oci_event  # noqa: E402
from bundles.docker_oci.components.provider_node import DockerOciActionNode  # noqa: E402


def test_docker_oci_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "docker_oci"
    assert manifest["category"] == "registry"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "basic_token"


def test_docker_oci_provider_and_mapper() -> None:
    cfg = DockerOciConfig()
    cfg.validate()
    provider = DockerOciProvider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_docker_oci_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "docker_oci"

    node = DockerOciActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
