"""Integration and contract tests for AnvilGit v2.0.0 GitLab-parity API v1/v2, MCP (80 tools), SDK, and OpenAPI."""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from anvilgit_base.api.mcp.tools import MCP_TOOL_SPECS
from anvilgit_base.api.v1.router import V1_ROUTE_MODULES
from anvilgit_base.api.v1.schemas.gitlab_parity import (
    AgentFlowStage,
    AgentFlowStatus,
    ArtifactKind,
    ArtifactSignatureStatus,
    CiValidationStatus,
    EpicStatus,
    IssuePriority,
    IssueState,
    IssueType,
    MergeTrainStatus,
    MilestoneState,
    SnippetVisibility,
    WikiFormat,
)
from anvilgit_base.db.models_gitlab import GITLAB_STATUS_ENUMS
from anvilgit_base.main import create_app
from anvilgit_sdk import RESOURCE_ROUTE_MAP, AnvilGitClient, AsyncAnvilGitClient

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_PATH = REPO_ROOT / "docs" / "openapi.json"

GITLAB_V1_PREFIXES: tuple[str, ...] = (
    "/api/v1/issues",
    "/api/v1/issue-boards",
    "/api/v1/epics",
    "/api/v1/project-milestones",
    "/api/v1/merge-trains",
    "/api/v1/gitlab-ci",
    "/api/v1/wiki-pages",
    "/api/v1/code-snippets",
    "/api/v1/container-helm",
    "/api/v1/agent-flows",
)

SSRF_VECTORS: tuple[str, ...] = (
    "http://127.0.0.1/evil.yml",
    "http://localhost/ci.yml",
    "http://169.254.169.254/latest/meta-data/",
    "http://100.100.100.200/latest/meta-data/",
    "http://10.0.0.1/internal.yml",
    "http://192.168.1.1/router.yml",
    "http://2130706433/int.yml",
    "http://0x7f000001/hex.yml",
    "http://0177.0.0.1/oct.yml",
    "http://[::1]/loop.yml",
    "http://[::ffff:127.0.0.1]/v4mapped.yml",
    "http://[fd00:ec2::254]/meta.yml",
    "file:///etc/passwd",
    "gopher://127.0.0.1:6379/_INFO",
)


@pytest.fixture()
def live_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    db_file = tmp_path / "anvilgit_v2_api_sdk.db"
    git_dir = tmp_path / "git_repos"
    git_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ANVILGIT_DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("ANVILGIT_GIT_STORAGE_DIR", str(git_dir))
    monkeypatch.setenv("ANVILGIT_SEED_ON_STARTUP", "true")
    monkeypatch.setenv("ANVILGIT_JWT_SECRET", "test-secret-key-for-v2-gitlab-parity-suite-32bytes")

    from anvilgit_base.config import reset_settings_cache
    from anvilgit_base.db import session as db_session

    reset_settings_cache()
    db_session.reset_db_cache()
    app = create_app()
    yield app
    db_session.reset_db_cache()
    reset_settings_cache()


@pytest.fixture()
def client(live_app: Any) -> TestClient:
    with TestClient(live_app) as tc:
        yield tc


def test_gitlab_enum_parity_and_router_counts() -> None:
    expected_map = {
        "epic_status": EpicStatus,
        "milestone_state": MilestoneState,
        "issue_type": IssueType,
        "issue_state": IssueState,
        "issue_priority": IssuePriority,
        "merge_train_status": MergeTrainStatus,
        "ci_validation_status": CiValidationStatus,
        "wiki_format": WikiFormat,
        "snippet_visibility": SnippetVisibility,
        "artifact_kind": ArtifactKind,
        "artifact_signature_status": ArtifactSignatureStatus,
        "agent_flow_stage": AgentFlowStage,
        "agent_flow_status": AgentFlowStatus,
    }
    for key, enum_cls in expected_map.items():
        assert tuple(m.value for m in enum_cls) == GITLAB_STATUS_ENUMS[key]
    assert len(V1_ROUTE_MODULES) == 61
    assert len(MCP_TOOL_SPECS) == 100
    assert len(RESOURCE_ROUTE_MAP) == 25


def test_all_10_gitlab_routers_minimal_post_stats_and_no_redirects(client: TestClient) -> None:
    created_ids: dict[str, str] = {}
    for prefix in GITLAB_V1_PREFIXES:
        get_resp = client.get(prefix, follow_redirects=False)
        assert get_resp.status_code == 200, f"GET {prefix} -> {get_resp.status_code}"
        body = get_resp.json()
        assert {"items", "total", "limit", "offset", "has_more"} <= set(body.keys())

        stats_resp = client.get(f"{prefix}/stats", follow_redirects=False)
        assert stats_resp.status_code == 200, f"GET {prefix}/stats -> {stats_resp.status_code}"

        create_resp = client.post(prefix, json={}, follow_redirects=False)
        assert create_resp.status_code == 201, f"POST {prefix} {{}} -> {create_resp.status_code} {create_resp.text}"
        created = create_resp.json()
        assert created.get("id")
        created_ids[prefix] = created["id"]

        fetch_resp = client.get(f"{prefix}/{created['id']}", follow_redirects=False)
        assert fetch_resp.status_code == 200

        export_csv = client.get(f"{prefix}/export?format=csv", follow_redirects=False)
        assert export_csv.status_code == 200
        assert "text/csv" in export_csv.headers.get("content-type", "")

    bad_uuid = str(uuid.uuid4())
    assert client.post("/api/v1/issues", json={"epic_id": bad_uuid}).status_code == 404
    assert client.post("/api/v1/issues", json={"milestone_id": bad_uuid}).status_code == 404
    assert client.post("/api/v1/issues", json={"board_id": bad_uuid}).status_code == 404
    assert client.post("/api/v1/merge-trains", json={"trail_id": bad_uuid}).status_code == 404
    assert client.post("/api/v1/agent-flows", json={"issue_id": bad_uuid}).status_code == 404
    assert client.get(f"/api/v1/issues/{bad_uuid}").status_code == 404
    assert client.get(f"/api/v1/gitlab-ci/{bad_uuid}").status_code == 404


def test_gitlab_ci_ssrf_400_and_mcp_80_tools(client: TestClient) -> None:
    for bad_url in SSRF_VECTORS:
        r_v1 = client.post("/api/v1/gitlab-ci/validate-include", json={"url": bad_url})
        assert r_v1.status_code == 400, f"v1 validate-include missed {bad_url}: {r_v1.status_code}"

        yaml_body = f"include:\n  - remote: {bad_url}\nstages:\n  - test\njob:\n  stage: test\n  script:\n    - echo hi\n"
        r_lint = client.post("/api/v1/gitlab-ci/lint", json={"raw_yaml": yaml_body})
        assert r_lint.status_code == 400, f"v1 lint missed {bad_url}: {r_lint.status_code}"

        r_create = client.post("/api/v1/gitlab-ci", json={"raw_yaml": yaml_body})
        assert r_create.status_code == 400, f"v1 create missed {bad_url}: {r_create.status_code}"

        r_v2 = client.post("/api/v2/gitlab/ci/validate-include", json={"url": bad_url})
        assert r_v2.status_code == 400, f"v2 validate-include missed {bad_url}: {r_v2.status_code}"

        r_mcp = client.post(
            "/api/v2/mcp/invoke",
            json={"tool_name": "validate_ci_include_url", "arguments": {"url": bad_url}},
        )
        assert r_mcp.status_code == 400, f"MCP validate_ci_include_url missed {bad_url}: {r_mcp.status_code}"

    ok_lint = client.post(
        "/api/v1/gitlab-ci/lint",
        json={"raw_yaml": "stages:\n  - build\n  - test\nbuild:\n  stage: build\n  script:\n    - echo ok\n"},
    )
    assert ok_lint.status_code == 200
    assert ok_lint.json()["valid"] is True

    mcp_health = client.get("/api/v2/mcp/health")
    assert mcp_health.status_code == 200
    assert mcp_health.json()["tool_count"] == 100
    assert mcp_health.json()["status"] == "ok"

    mcp_diag = client.get("/api/v2/mcp/diagnostics")
    assert mcp_diag.status_code == 200
    assert mcp_diag.json()["exact_100_tools"] is True

    tools_resp = client.get("/api/v2/mcp/tools")
    assert tools_resp.status_code == 200
    specs = tools_resp.json()["tools"]
    assert len(specs) == 100
    for spec in specs:
        args = (
            {"url": "https://gitlab.example.com/ci/base.yml"}
            if spec["name"] in {"validate_outbound_url", "validate_ci_include_url"}
            else {}
        )
        inv = client.post("/api/v2/mcp/invoke", json={"tool_name": spec["name"], "arguments": args})
        assert inv.status_code == 200, f"MCP tool {spec['name']} -> {inv.status_code} {inv.text}"
        assert inv.json()["ok"] is True


def test_gitlab_owasp_csv_and_v2_hub(client: TestClient) -> None:
    evil_title = '=CMD|"/C calc"!A0'
    created = client.post("/api/v1/issues", json={"title": evil_title, "description": "formula probe"})
    assert created.status_code == 201

    v1_csv = client.get("/api/v1/issues/export?format=csv").text
    assert "'=CMD" in v1_csv

    v2_csv = client.get("/api/v2/gitlab/exports/gitlab-csv?dataset=issues").text
    assert "'=CMD" in v2_csv

    ov = client.get("/api/v2/gitlab/overview")
    assert ov.status_code == 200
    assert ov.json()["enum_groups"] == 13
    assert len(ov.json()["table_counts"]) == 10

    plan = client.get("/api/v2/gitlab/planning/summary")
    assert plan.status_code == 200
    ready = client.get("/api/v2/gitlab/release-readiness")
    assert ready.status_code == 200
    know = client.get("/api/v2/gitlab/knowledge/search?q=anvil")
    assert know.status_code == 200

    v2_meta = client.get("/api/v2/capabilities")
    assert v2_meta.status_code == 200
    assert v2_meta.json()["mcp_tool_count"] == 100

    topo = client.get("/api/v2/topology")
    assert topo.status_code == 200
    api_surfaces = {s["name"]: s for s in topo.json()["api_surfaces"]}
    assert api_surfaces["rest-v1"]["router_count"] == 61
    assert api_surfaces["enterprise-v2"]["router_count"] == 9
    assert api_surfaces["mcp-hub"]["tool_count"] == 100


def test_sync_and_async_sdk_gitlab_resources_live(live_app: Any) -> None:
    with TestClient(live_app) as tc:
        sdk_sync = AnvilGitClient(base_url="http://testserver", http_client=tc, max_retries=0)
        assert sdk_sync.issues.list().items is not None
        assert sdk_sync.merge_trains.stats()
        assert sdk_sync.gitlab_ci.templates()
        assert sdk_sync.wiki_snippets.tree()
        assert sdk_sync.agent_flows.telemetry()

        async def _run() -> None:
            transport = httpx.ASGITransport(app=live_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://anvilgit.test") as aclient:
                sdk = AsyncAnvilGitClient(http_client=aclient, max_retries=0)
                issues_page = await sdk.issues.get_json("")
                assert "items" in issues_page
                trains_stats = await sdk.merge_trains.get_json("stats")
                assert isinstance(trains_stats, dict)
                ci_templates = await sdk.gitlab_ci.get_json("templates")
                assert ci_templates["count"] >= 1
                wiki_tree = await sdk.wiki_snippets.get_json("tree")
                assert "tree" in wiki_tree
                flow_tel = await sdk.agent_flows.get_json("telemetry")
                assert "total_flows" in flow_tel

        asyncio.run(_run())


def test_openapi_export_parity_and_shadowing(live_app: Any) -> None:
    assert OPENAPI_PATH.exists(), "docs/openapi.json must be exported"
    disk_spec = json.loads(OPENAPI_PATH.read_text(encoding="utf-8"))
    live_spec = live_app.openapi()
    assert disk_spec == live_spec
    paths = disk_spec["paths"]
    op_count = sum(
        1
        for methods in paths.values()
        for m in methods
        if m.lower() in {"get", "post", "put", "patch", "delete", "head", "options"}
    )
    assert len(paths) >= 1150, f"Expected >= 1150 paths, got {len(paths)}"
    assert op_count >= 1300, f"Expected >= 1300 ops, got {op_count}"
    for prefix in GITLAB_V1_PREFIXES:
        assert prefix in paths, f"Missing {prefix} in openapi.json"
        assert f"{prefix}/" not in paths, f"Trailing slash redirect trap on {prefix}/"
