"""Integration and contract tests for AnvilGit v3.0.0 GitHub-for-AI API v1/v2, 100 MCP tools, 25 SDK resources, and OpenAPI."""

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
from anvilgit_base.api.v1.schemas.github_ai import (
    DiscussionCategory,
    DiscussionState,
    ForkSyncStatus,
    GhaRunConclusion,
    GhaRunStatus,
    GhaValidationStatus,
    LeaderboardVerification,
    LfsLockState,
    LfsObjectState,
    PrMergeMethod,
    PrReviewDecision,
    PrState,
    ReadinessGrade,
    ReleaseStatus,
    SshKeyState,
    SshKeyType,
)
from anvilgit_base.db.models_github_ai import GITHUB_AI_STATUS_ENUMS
from anvilgit_base.main import create_app
from anvilgit_sdk import ASYNC_RESOURCE_PATHS, RESOURCE_ROUTE_MAP, AnvilGitClient, AsyncAnvilGitClient

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_PATH = REPO_ROOT / "docs" / "openapi.json"

GITHUB_AI_V1_PREFIXES: tuple[str, ...] = (
    "/api/v1/pull-requests",
    "/api/v1/repo-stars",
    "/api/v1/repo-forks",
    "/api/v1/releases",
    "/api/v1/discussions",
    "/api/v1/lfs-objects",
    "/api/v1/lfs-locks",
    "/api/v1/github-actions",
    "/api/v1/github-action-runs",
    "/api/v1/ssh-keys",
    "/api/v1/agent-cards",
    "/api/v1/eval-leaderboard",
)

SSRF_VECTORS: tuple[str, ...] = (
    "http://127.0.0.1/callback",
    "http://localhost/action.yml",
    "http://169.254.169.254/latest/meta-data/",
    "http://100.100.100.200/latest/meta-data/",
    "http://10.0.0.1/internal",
    "http://192.168.1.1/admin",
    "http://0x7f000001/hex",
    "http://[::ffff:127.0.0.1]/v4mapped",
    "http://[fd00:ec2::254]/meta",
    "file:///etc/passwd",
)

REDOS_QUERIES: tuple[str, ...] = (
    "/(a+)+$/",
    "regex:(a+)+$",
    "/([a-zA-Z]+)*/",
    "/(a|aa)+$/",
)


@pytest.fixture()
def v3_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    db_file = tmp_path / "anvilgit_v3_github_ai.db"
    git_dir = tmp_path / "git_repos"
    git_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ANVILGIT_DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("ANVILGIT_GIT_STORAGE_DIR", str(git_dir))
    monkeypatch.setenv("ANVILGIT_SEED_ON_STARTUP", "true")
    monkeypatch.setenv("ANVILGIT_JWT_SECRET", "test-secret-key-for-v3-github-ai-suite-32bytes!!")

    from anvilgit_base.config import reset_settings_cache
    from anvilgit_base.db import session as db_session

    reset_settings_cache()
    db_session.reset_db_cache()
    app = create_app()
    yield app
    db_session.reset_db_cache()
    reset_settings_cache()


@pytest.fixture()
def client(v3_app: Any) -> TestClient:
    with TestClient(v3_app) as tc:
        yield tc


def test_v3_enum_sync_and_exact_counts() -> None:
    expected = {
        "pr_state": PrState,
        "pr_review_decision": PrReviewDecision,
        "pr_merge_method": PrMergeMethod,
        "fork_sync_status": ForkSyncStatus,
        "release_status": ReleaseStatus,
        "discussion_category": DiscussionCategory,
        "discussion_state": DiscussionState,
        "lfs_object_state": LfsObjectState,
        "lfs_lock_state": LfsLockState,
        "gha_validation_status": GhaValidationStatus,
        "gha_run_status": GhaRunStatus,
        "gha_run_conclusion": GhaRunConclusion,
        "ssh_key_type": SshKeyType,
        "ssh_key_state": SshKeyState,
        "readiness_grade": ReadinessGrade,
        "leaderboard_verification": LeaderboardVerification,
    }
    for key, enum_cls in expected.items():
        assert tuple(m.value for m in enum_cls) == GITHUB_AI_STATUS_ENUMS[key]
    assert len(V1_ROUTE_MODULES) == 61
    assert len(MCP_TOOL_SPECS) == 100
    assert len({s.name for s in MCP_TOOL_SPECS}) == 100
    assert len(RESOURCE_ROUTE_MAP) == 25
    assert RESOURCE_ROUTE_MAP == ASYNC_RESOURCE_PATHS


def test_all_12_github_ai_routers_crud_minimal_post_and_bad_fk_404(client: TestClient) -> None:
    for prefix in GITHUB_AI_V1_PREFIXES:
        r_list = client.get(prefix, follow_redirects=False)
        assert r_list.status_code == 200, f"GET {prefix} -> {r_list.status_code}"
        body = r_list.json()
        assert {"items", "total", "limit", "offset", "has_more"} <= set(body.keys())

        r_stats = client.get(f"{prefix}/stats", follow_redirects=False)
        assert r_stats.status_code == 200, f"GET {prefix}/stats -> {r_stats.status_code}"

        r_create = client.post(prefix, json={}, follow_redirects=False)
        assert r_create.status_code == 201, f"POST {prefix} {{}} -> {r_create.status_code} {r_create.text}"
        created_id = r_create.json()["id"]
        assert created_id

        r_get = client.get(f"{prefix}/{created_id}", follow_redirects=False)
        assert r_get.status_code == 200, f"GET {prefix}/{created_id} -> {r_get.status_code}"

        r_csv = client.get(f"{prefix}/export?format=csv", follow_redirects=False)
        assert r_csv.status_code == 200
        assert "text/csv" in r_csv.headers.get("content-type", "")

        r_del = client.delete(f"{prefix}/{created_id}", follow_redirects=False)
        assert r_del.status_code == 200
        assert r_del.json()["deleted"] is True

    bad_id = str(uuid.uuid4())
    assert client.post("/api/v1/pull-requests", json={"linked_trail_id": bad_id}).status_code == 404
    assert client.post("/api/v1/pull-requests", json={"linked_merge_train_car_id": bad_id}).status_code == 404
    assert client.post("/api/v1/repo-stars", json={"repo_id": bad_id}).status_code == 404
    assert client.post("/api/v1/repo-forks", json={"source_repo_id": bad_id}).status_code == 404
    assert client.post("/api/v1/releases", json={"tag_id": bad_id}).status_code == 404
    assert client.post("/api/v1/discussions", json={"linked_pr_id": bad_id}).status_code == 404
    assert client.post("/api/v1/github-action-runs", json={"workflow_id": bad_id}).status_code == 404
    assert client.post("/api/v1/eval-leaderboard", json={"agent_card_id": bad_id}).status_code == 404
    assert client.get(f"/api/v1/pull-requests/{bad_id}").status_code == 404


def test_pr_review_quorum_merge_and_owasp_csv(client: TestClient) -> None:
    evil_title = '=HYPERLINK("http://evil.local","Click")'
    pr = client.post("/api/v1/pull-requests", json={"title": evil_title, "required_approvals": 1})
    assert pr.status_code == 201
    pr_id = pr.json()["id"]

    # Merge blocked without approval
    assert client.post(f"/api/v1/pull-requests/{pr_id}/merge", json={}).status_code == 409

    # Self-approval ignored
    rev_self = client.post(
        f"/api/v1/pull-requests/{pr_id}/reviews",
        json={"reviewer_login": "author", "author_login": "author", "verdict": "approved", "body": "self"},
    )
    assert rev_self.status_code == 200
    assert rev_self.json()["quorum"]["approval_count"] == 0

    # Independent approval enables merge
    rev_ok = client.post(
        f"/api/v1/pull-requests/{pr_id}/reviews",
        json={"reviewer_login": "senior-reviewer", "author_login": "author", "verdict": "approved", "body": "LGTM"},
    )
    assert rev_ok.status_code == 200
    assert rev_ok.json()["quorum"]["mergeable"] is True

    merged = client.post(f"/api/v1/pull-requests/{pr_id}/merge", json={"author_login": "author"})
    assert merged.status_code == 200
    assert merged.json()["pull_request"]["state"] == "merged"

    csv_text = client.get("/api/v1/pull-requests/export?format=csv").text
    assert "'=HYPERLINK" in csv_text
    hub_csv = client.get("/api/v2/github-ai/exports/csv?dataset=pull_requests").text
    assert "'=HYPERLINK" in hub_csv


def test_ssrf_400_redos_400_and_v2_hub(client: TestClient) -> None:
    for bad_url in SSRF_VECTORS:
        bad_yaml = (
            "name: Bad\n"
            "on: push\n"
            "jobs:\n  fetch:\n    runs-on: ubuntu-latest\n"
            f"    env:\n      TARGET: {bad_url}\n"
            "    steps:\n      - name: Run\n        run: echo hi\n"
        )
        assert client.post("/api/v1/github-actions/validate-url", json={"url": bad_url}).status_code == 400
        assert client.post("/api/v1/github-actions/lint", json={"raw_yaml": bad_yaml}).status_code == 400
        assert client.post("/api/v1/github-actions", json={"raw_yaml": bad_yaml}).status_code == 400
        assert client.post("/api/v2/github-ai/actions/lint", json={"raw_yaml": bad_yaml}).status_code == 400
        assert client.post("/api/v2/github-ai/actions/dry-run", json={"raw_yaml": bad_yaml}).status_code == 400
        assert client.post("/api/v2/mcp/invoke", json={"tool_name": "lint_github_action_yaml", "arguments": {"raw_yaml": bad_yaml}}).status_code == 400

    for bad_rx in REDOS_QUERIES:
        r_get = client.get("/api/v2/github-ai/search/code", params={"q": bad_rx})
        assert r_get.status_code == 400, f"GET search missed ReDoS {bad_rx}: {r_get.status_code}"
        r_post = client.post("/api/v2/github-ai/search/code", json={"query": bad_rx})
        assert r_post.status_code == 400, f"POST search missed ReDoS {bad_rx}: {r_post.status_code}"

    # LFS traversal blocked
    assert client.post("/api/v1/lfs-locks", json={"path": "../../etc/passwd"}).status_code == 400

    # V2 Hub endpoints
    assert client.get("/api/v2/github-ai/health").json()["status"] == "ok"
    assert client.get("/api/v2/github-ai/overview").json()["enum_groups"] == 16
    assert client.get("/api/v2/github-ai/enums").json()["count"] == 16
    assert client.get("/api/v2/github-ai/explore/trending").status_code == 200
    assert client.get("/api/v2/github-ai/leaderboard/summary").status_code == 200
    assert client.get("/api/v2/github-ai/pr-trail-train/rollup").status_code == 200
    assert client.get("/api/v2/github-ai/actions/health").status_code == 200
    assert client.get("/api/v2/github-ai/lfs-ssh/health").status_code == 200
    assert client.get("/api/v2/github-ai/community/pulse").status_code == 200
    assert client.post("/api/v2/github-ai/search/code", json={"query": "def"}).status_code == 200


def test_100_mcp_tools_unique_and_live(client: TestClient) -> None:
    resp = client.get("/api/v2/mcp/tools")
    assert resp.status_code == 200
    tools = resp.json()["tools"]
    assert len(tools) == 100
    assert len({t["name"] for t in tools}) == 100
    diag = client.get("/api/v2/mcp/diagnostics").json()
    assert diag["exact_100_tools"] is True
    assert diag["tool_count"] == 100
    for spec in tools:
        args = (
            {"url": "https://gitlab.example.com/ci/base.yml"}
            if spec["name"] in {"validate_outbound_url", "validate_ci_include_url"}
            else {}
        )
        inv = client.post("/api/v2/mcp/invoke", json={"tool_name": spec["name"], "arguments": args})
        assert inv.status_code == 200, f"Tool {spec['name']} failed: {inv.status_code} {inv.text}"
        assert inv.json()["ok"] is True


def test_sync_and_async_sdk_25_resources_live(v3_app: Any) -> None:
    with TestClient(v3_app) as tc:
        sdk = AnvilGitClient(base_url="http://testserver", http_client=tc, max_retries=0)
        assert len(sdk.diagnostics().mounted_resources) == 25
        assert sdk.pull_requests.stats()["total_prs"] >= 0
        assert sdk.lfs.stats()["total_objects"] >= 0
        assert sdk.github_actions.templates()["count"] >= 1
        assert sdk.community.star_stats()["total_records"] >= 0
        assert sdk.eval_hub.v2_health()["status"] == "ok"

        async def _run() -> None:
            transport = httpx.ASGITransport(app=v3_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://anvilgit.test") as aclient:
                async_sdk = AsyncAnvilGitClient(http_client=aclient, max_retries=0)
                assert isinstance(await async_sdk.pull_requests.get_json("stats"), dict)
                assert isinstance(await async_sdk.lfs.get_json("stats"), dict)
                assert isinstance(await async_sdk.github_actions.get_json("templates"), dict)
                assert isinstance(await async_sdk.community.get_json("stats"), dict)
                assert isinstance(await async_sdk.eval_hub.get_json("stats"), dict)

        asyncio.run(_run())


def test_openapi_v3_export_parity_and_shadowing(v3_app: Any) -> None:
    assert OPENAPI_PATH.exists(), "docs/openapi.json missing"
    disk_spec = json.loads(OPENAPI_PATH.read_text(encoding="utf-8"))
    live_spec = v3_app.openapi()
    assert disk_spec == live_spec
    paths = disk_spec["paths"]
    ops = sum(
        1
        for methods in paths.values()
        for m in methods
        if m.lower() in {"get", "post", "put", "patch", "delete", "head", "options"}
    )
    assert len(paths) >= 1400, f"Expected >= 1400 paths, got {len(paths)}"
    assert ops >= 1550, f"Expected >= 1550 ops, got {ops}"
    for prefix in GITHUB_AI_V1_PREFIXES:
        assert prefix in paths, f"Missing {prefix}"
        assert f"{prefix}/" not in paths, f"Trailing slash trap {prefix}/"
