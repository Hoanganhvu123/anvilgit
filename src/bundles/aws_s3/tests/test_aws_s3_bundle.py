"""Self-contained unit test for the AnvilGit `aws_s3` bundle."""

from __future__ import annotations

import json
import pathlib
import sys

BUNDLE_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_PARENT = BUNDLE_ROOT.parent.parent
if str(BUNDLES_PARENT) not in sys.path:
    sys.path.insert(0, str(BUNDLES_PARENT))

from bundles.aws_s3 import AwsS3Config, AwsS3Provider  # noqa: E402
from bundles.aws_s3.adapters.mapper import map_aws_s3_event  # noqa: E402
from bundles.aws_s3.components.provider_node import AwsS3ActionNode  # noqa: E402


def test_aws_s3_manifest_and_schema() -> None:
    manifest = json.loads((BUNDLE_ROOT / "bundle.json").read_text(encoding="utf-8"))
    schema = json.loads((BUNDLE_ROOT / "schemas" / "bundle_schema.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "aws_s3"
    assert manifest["category"] == "storage"
    assert manifest["version"] == "1.0.0"
    assert schema["properties"]["auth_scheme"]["const"] == "sigv4"


def test_aws_s3_provider_and_mapper() -> None:
    cfg = AwsS3Config()
    cfg.validate()
    provider = AwsS3Provider(cfg)
    assert provider.probe_ready()["ready"] is True
    assert "credential_configured" in provider.describe()["config"]

    fixture = json.loads((BUNDLE_ROOT / "tests" / "fixtures" / "sample_event.json").read_text(encoding="utf-8"))
    mapped = map_aws_s3_event(fixture["event_type"], fixture["payload"])
    assert mapped["bundle"] == "aws_s3"

    node = AwsS3ActionNode(provider)
    assert node.execute("health", "status")["ready"] is True
