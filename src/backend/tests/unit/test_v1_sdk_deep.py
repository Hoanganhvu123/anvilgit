"""Deep unit and live ASGI integration tests for the AnvilGit Python SDK."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from anvilgit_base.main import create_app
from anvilgit_sdk import (
    ASYNC_RESOURCE_PATHS,
    RESOURCE_ROUTE_MAP,
    AnvilGitClient,
    AnvilGitConflictError,
    AnvilGitSSRFError,
    AnvilGitTamperBlockedError,
    AnvilGitValidationError,
    AsyncAnvilGitClient,
    ImmutableAuditLogError,
    SDKConfig,
)
from anvilgit_sdk.resources.audit_logs import (
    GENESIS_PREV_HASH,
    AuditLogEntry,
    build_audit_checkpoint,
    build_compliance_evidence_pack,
    build_merkle_inclusion_proof,
    build_merkle_root,
    compare_audit_checkpoints,
    compute_local_entry_hash,
    detect_burst_anomalies,
    detect_prev_hash_forks,
    detect_sequence_gaps,
    verify_entry_rehash,
    verify_local_hash_chain,
    verify_merkle_inclusion_proof,
)
from anvilgit_sdk.resources.base import (
    FilterBuilder,
    deterministic_idempotency_key,
    encode_path_segment,
    parse_semver_tuple,
    validate_resource_uuid,
)
from anvilgit_sdk.resources.bisect_runs import (
    compute_bisect_efficiency,
    evaluate_flaky_bisect_confidence,
    run_local_binary_bisect,
    run_multi_culprit_bisect,
    simulate_bisect_ci_savings,
)
from anvilgit_sdk.resources.branches import (
    BranchRecord,
    compute_branch_cleanup_plan,
    compute_protection_gap_report,
    generate_unique_branch_name,
    validate_branch_name,
)
from anvilgit_sdk.resources.commits import (
    CommitRecordModel,
    compute_author_bus_factor,
    compute_churn_percentiles,
    extract_change_id_from_message,
    extract_commit_trailers,
    generate_markdown_changelog,
    parse_conventional_subject,
)
from anvilgit_sdk.resources.merge_queue import (
    QueueItemRecord,
    compute_rebalanced_positions,
    detect_position_collisions,
    select_speculative_batch,
    simulate_throughput_per_hour,
)
from anvilgit_sdk.resources.mirrors import (
    MirrorRecord,
    check_redirect_chain_safety,
    classify_mirror_provider,
    compute_bidirectional_ref_plan,
    compute_sync_backoff_seconds,
    enforce_safe_mirror_url,
    evaluate_lag_budget,
    inspect_mirror_remote_url,
)
from anvilgit_sdk.resources.packages import (
    DependencyRequirement,
    PackageRecordModel,
    PackageVersionEntry,
    build_install_command,
    build_pep503_simple_html,
    detect_dependency_conflicts,
    normalize_pep503_name,
    parse_npm_package_name,
    parse_oci_reference,
    parse_wheel_filename,
    plan_topological_install_order,
    select_latest_compatible_version,
    validate_package_coordinate,
    version_satisfies_constraint,
)
from anvilgit_sdk.resources.pipelines import (
    classify_selective_tier,
    compute_full_cpm_schedule,
    detect_redundant_edges,
    estimate_critical_path_seconds,
    expand_job_matrix,
    prune_unaffected_stages,
    validate_dag_acyclic,
)
from anvilgit_sdk.resources.repositories import (
    RepoCreateSpec,
    parse_repo_remote,
    suggest_safe_repo_slug,
)
from anvilgit_sdk.resources.runners import (
    JobPlacementSpec,
    RunnerCapacityProfile,
    RunnerRecord,
    compute_autoscale_recommendation,
    plan_bin_packed_fleet,
    rank_runners_for_job,
    summarize_pool_capacity,
)
from anvilgit_sdk.resources.stacks import (
    MAX_STACK_DEPTH,
    DiffStackRecord,
    StackLayerSummary,
    build_stack_creation_plan,
    compute_rebase_cascade,
    validate_layer_sequence,
    validate_local_stack_depth,
)
from anvilgit_sdk.resources.tamper_findings import (
    TamperFindingRecord,
    compare_ast_assertion_counts,
    detect_local_tautology_hints,
    evaluate_suppression_policy,
    score_findings_risk,
)
from anvilgit_sdk.resources.trails import (
    AgentTrailDetail,
    can_transition_trail,
    classify_radius_tier_from_metrics,
    compute_weighted_rubric_score,
    decide_gate_verdict,
    evaluate_rubric_breakdown,
)
from anvilgit_sdk.resources.webhooks import (
    SecretRotationWindow,
    WebhookDeliveryRecord,
    WebhookRecord,
    advise_circuit_action,
    build_signed_webhook_headers,
    check_webhook_target_safety,
    compute_delivery_sla_metrics,
    match_event_subscription,
    validate_header_overrides,
    verify_webhook_signature,
)
from anvilgit_sdk.resources.worktrees import (
    WorktreeLease,
    compute_lease_fairness_score,
    compute_lease_reconciliation_diff,
    detect_duplicate_branch_leases,
    parse_local_porcelain,
    plan_worktree_evictions,
    validate_worktree_path_safety,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_PATH = REPO_ROOT / "docs" / "openapi.json"


def _make_mock_sync_client(routes: dict[tuple[str, str], tuple[int, Any]]) -> tuple[AnvilGitClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        key = (request.method.upper(), request.url.path)
        if key in routes:
            code, payload = routes[key]
            if isinstance(payload, str):
                return httpx.Response(code, text=payload, headers={"content-type": "text/plain"})
            return httpx.Response(code, json=payload)
        return httpx.Response(200, json={"ok": True, "path": request.url.path, "items": [], "total": 0})

    http_client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://anvilgit.test")
    return AnvilGitClient(base_url="http://anvilgit.test", max_retries=0, http_client=http_client), seen


def test_sdk_config_root_probe_url_edge_cases() -> None:
    cfg = SDKConfig(base_url="http://127.0.0.1:8930/")
    assert cfg.full_url("/health") == "http://127.0.0.1:8930/health"
    assert cfg.full_url("/health/") == "http://127.0.0.1:8930/health/"
    assert cfg.full_url("/health?verbose=1") == "http://127.0.0.1:8930/health?verbose=1"
    assert cfg.full_url("/ready?deep=true") == "http://127.0.0.1:8930/ready?deep=true"
    assert cfg.full_url("/metrics") == "http://127.0.0.1:8930/metrics"
    assert cfg.full_url("/api/v1/repositories") == "http://127.0.0.1:8930/api/v1/repositories"
    assert cfg.full_url("/agent-trails") == "http://127.0.0.1:8930/api/v1/agent-trails"


def test_all_15_sdk_resources_match_openapi_paths() -> None:
    spec = json.loads(OPENAPI_PATH.read_text(encoding="utf-8"))
    openapi_paths = set(spec["paths"].keys())
    assert len(RESOURCE_ROUTE_MAP) == 15
    assert RESOURCE_ROUTE_MAP == ASYNC_RESOURCE_PATHS
    for attr_name, prefix in RESOURCE_ROUTE_MAP.items():
        assert prefix in openapi_paths, f"{attr_name} prefix {prefix} missing in openapi.json"
        assert f"{prefix}/stats" in openapi_paths, f"{attr_name} /stats missing in openapi.json"
    for root_probe in ("/health", "/ready", "/metrics"):
        assert root_probe in openapi_paths


def test_live_asgi_root_probes_health_ready_metrics() -> None:
    app = create_app()

    async def _run() -> None:
        async with AsyncAnvilGitClient.from_asgi_app(app) as client:
            health = await client.health()
            ready = await client.ready()
            metrics = await client.metrics()
            snapshot = await client.probe_all()
            verdict = await client.verify_all_root_probes()
            assert health.get("status") in {"ok", "healthy", "pass"}
            assert ready.get("status") in {"ok", "ready", "healthy", "pass"}
            assert isinstance(metrics, str) and len(metrics.strip()) > 0
            assert snapshot.is_healthy is True
            assert verdict == {"health": True, "ready": True, "metrics": True}

            probe_urls = client.verify_probe_paths()
            assert any(u.endswith("/health") and "/api/v1" not in u for u in probe_urls)
            assert any(u.endswith("/ready") and "/api/v1" not in u for u in probe_urls)
            assert any(u.endswith("/metrics") and "/api/v1" not in u for u in probe_urls)

    asyncio.run(_run())


def test_base_utilities_and_filter_builder() -> None:
    assert encode_path_segment("repo-1") == "repo-1"
    with pytest.raises(ValueError, match="traversal"):
        encode_path_segment("..")
    with pytest.raises(ValueError, match="path separators"):
        encode_path_segment("a/b")
    uid = "12345678-1234-1234-1234-1234567890ab"
    assert validate_resource_uuid(uid) == uid
    with pytest.raises(AnvilGitValidationError):
        validate_resource_uuid("not-a-uuid")
    assert parse_semver_tuple("1.2.3") > parse_semver_tuple("1.2.3-rc.1")
    k1 = deterministic_idempotency_key("repo", {"b": 2, "a": 1})
    k2 = deterministic_idempotency_key("repo", {"a": 1, "b": 2})
    assert k1 == k2
    params = (
        FilterBuilder()
        .eq("status", "open")
        .flag("active", True)
        .in_csv("tags", ["a", "b"])
        .search("forge")
        .paginate(page=2, page_size=25)
        .build()
    )
    assert params == {"status": "open", "active": "true", "tags": "a,b", "q": "forge", "page": 2, "page_size": 25}


def test_sync_client_mounts_all_15_resources_and_auth_lifecycle() -> None:
    routes = {
        ("GET", "/health"): (200, {"status": "ok"}),
        ("GET", "/ready"): (200, {"status": "ready"}),
        ("GET", "/metrics"): (200, "anvilgit_requests_total 42\n"),
        ("POST", "/api/v1/auth/login"): (200, {"access_token": "jwt-demo-token"}),
        ("GET", "/api/v1/auth/me"): (200, {"id": "u-1", "email": "dev@anvil.local", "role": "developer"}),
        ("POST", "/api/v1/auth/logout"): (200, {"status": "revoked"}),
        ("GET", "/api/v1/repositories/export/csv"): (200, "slug,visibility\ncore,private\n"),
    }
    client, seen = _make_mock_sync_client(routes)
    with client:
        for attr in RESOURCE_ROUTE_MAP:
            assert hasattr(client, attr)
        snap = client.probe_all()
        assert snap.is_healthy is True
        client.login("dev@anvil.local", "secret-pw")
        me = client.me()
        assert me.email == "dev@anvil.local"
        assert any(req.headers.get("authorization") == "Bearer jwt-demo-token" for req in seen if req.url.path == "/api/v1/auth/me")
        artifact = client.repositories.export_csv()
        assert artifact.is_csv is True
        assert artifact.row_estimate == 1
        assert client.git_clone_url("anvil-labs", "forge.git") == "http://anvilgit.test/git/anvil-labs/forge.git"
        client.logout()
        assert client.config.bearer_token is None
        diag = client.diagnostics()
        assert diag.authenticated_via == "anonymous"
        assert len(diag.mounted_resources) == 15


def test_repositories_branches_commits_worktrees_domain_logic() -> None:
    spec = RepoCreateSpec(slug="anvil-core", visibility="private", hash_algorithm="sha256")
    assert spec.to_payload()["slug"] == "anvil-core"
    assert parse_repo_remote("http://localhost:8930/git/anvil-labs/core.git") == ("anvil-labs", "core")
    assert suggest_safe_repo_slug("admin") == "admin-repo"

    assert validate_branch_name("feat/agent-trail")[0] is True
    assert validate_branch_name("bad..ref")[0] is False
    assert validate_branch_name("foo.lock")[0] is False
    brs = [
        BranchRecord(id="1", name="main", is_default=True, is_protected=False),
        BranchRecord(id="2", name="feat/old", behind_count=80),
        BranchRecord(id="3", name="release/1.0", behind_count=80),
    ]
    assert compute_protection_gap_report(brs)["gap_count"] == 2
    assert compute_branch_cleanup_plan(brs)["candidate_count"] == 1
    assert generate_unique_branch_name("fix", ["agent/fix"]) == "agent/fix-2"

    msg = "feat(sdk)!: add typed resources\n\nChange-Id: I1234567890abcdef1234\nAgent-Trail: TRL-100"
    assert parse_conventional_subject(msg)["breaking"] is True
    assert extract_change_id_from_message(msg) == "I1234567890abcdef1234"
    assert extract_commit_trailers(msg)["Agent-Trail"] == ["TRL-100"]
    commits = [
        CommitRecordModel(id="c1", sha="a" * 40, author_email="a@x", message=msg, additions=120, deletions=30, signed=True),
        CommitRecordModel(id="c2", sha="b" * 40, author_email="b@x", message="fix: edge case", additions=10, deletions=5, signed=False),
    ]
    assert compute_churn_percentiles(commits)["max"] == 150.0
    assert compute_author_bus_factor(commits)["bus_factor"] == 1
    assert "Breaking Changes" in generate_markdown_changelog(commits)

    assert validate_worktree_path_safety("/data/wt/a", base_dir="/data/wt")[0] is True
    assert validate_worktree_path_safety("/data/wt/../secret", base_dir="/data/wt")[0] is False
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    leases = [
        WorktreeLease(id="w1", agent_id="a1", branch_name="feat/x", path="/wt/1", head_sha="1234567", expires_at=future),
        WorktreeLease(id="w2", agent_id="a1", branch_name="feat/x", path="/wt/2", head_sha="abcdef0", expires_at=past),
    ]
    assert "feat/x" in detect_duplicate_branch_leases(leases)
    assert len(plan_worktree_evictions(leases, max_active_per_agent=1)) == 1
    blocks = parse_local_porcelain("worktree /wt/1\nHEAD 1234567\nbranch refs/heads/feat/x\n")
    assert compute_lease_reconciliation_diff(leases, blocks)["only_in_db"] == ["/wt/2"]
    assert compute_lease_fairness_score(leases) == 1.0


def test_trails_tamper_stacks_queue_bisect_pipelines_logic() -> None:
    assert can_transition_trail("draft", "evaluating") is True
    assert can_transition_trail("merged", "open") is False
    score = compute_weighted_rubric_score(tests_pass_score=95, docs_score=90, tamper_penalty=0)
    assert score > 90
    assert classify_radius_tier_from_metrics(files_changed=2, dirs_touched=1, lines_changed=40) == "low"
    assert decide_gate_verdict(rubric_score=90, tamper_count=1, radius_tier="low", waiver_approved=True)["gate_decision"] == "block"
    assert decide_gate_verdict(rubric_score=60, tamper_count=0, radius_tier="medium", waiver_approved=True)["gate_decision"] == "waived"
    assert evaluate_rubric_breakdown(correctness=90, test_integrity=95, scope_discipline=85, security_hygiene=90, maintainability=80)["passing"] is True
    assert AgentTrailDetail(id="t1", rubric_score=88, tamper_count=0, gate_decision="pass").is_merge_eligible is True

    ast_cmp = compare_ast_assertion_counts(
        "def test_ok():\n    assert x == 1\n",
        "def test_ok():\n    assert True\n",
    )
    assert ast_cmp["tamper_suspected"] is True
    assert detect_local_tautology_hints("assert True\npytest.mark.skip")
    f_crit = TamperFindingRecord(id="f1", rule_id="tautology_assert_true", severity="critical", status="open")
    assert score_findings_risk([f_crit]).merge_blocked is True
    assert evaluate_suppression_policy(f_crit, approver_role="developer")["allowed"] is False

    assert validate_local_stack_depth(MAX_STACK_DEPTH)[0] is True
    assert validate_local_stack_depth(MAX_STACK_DEPTH + 1)[0] is False
    layers = [
        StackLayerSummary(position=1, layer_id="l1", branch_name="feat/1"),
        StackLayerSummary(position=2, layer_id="l2", branch_name="feat/2"),
    ]
    assert validate_layer_sequence(layers)["valid"] is True
    assert compute_rebase_cascade(layers, 1) == ["l2"]
    assert build_stack_creation_plan("r1", "big", [f"b{i}" for i in range(7)])["stack_count_needed"] == 2
    assert DiffStackRecord(id="s1", depth=5).is_full is True

    q_items = [
        QueueItemRecord(id="q1", branch_name="b1", status="waiting", priority=5, position=1, lock_token="tok-1"),
        QueueItemRecord(id="q2", branch_name="b2", status="waiting", priority=1, position=1, lock_token="tok-2"),
    ]
    assert select_speculative_batch(q_items, max_batch_size=1)[0].id == "q1"
    assert "default" in detect_position_collisions(q_items)
    assert len(compute_rebalanced_positions(q_items)) == 1
    assert simulate_throughput_per_hour(batch_size=4, avg_ci_seconds=300, failure_rate=0.0)["expected_merges_per_hour"] == 48.0

    # Optimistic lock retry helper on 409
    attempts = {"count": 0}

    def conflict_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/lock-token"):
            attempts["count"] += 1
            return httpx.Response(200, json={"lock_token": f"tok-{attempts['count']}"})
        if request.method == "PATCH" and attempts["count"] == 1:
            return httpx.Response(409, json={"detail": "stale lock token"})
        return httpx.Response(200, json={"id": "q1", "priority": 9})

    c_http = httpx.Client(transport=httpx.MockTransport(conflict_handler), base_url="http://anvilgit.test")
    with AnvilGitClient(base_url="http://anvilgit.test", max_retries=0, http_client=c_http) as cli:
        res = cli.merge_queue.update_with_retry_lock("q1", {"priority": 9})
        assert res["priority"] == 9
        assert attempts["count"] == 2
    with pytest.raises(AnvilGitConflictError):
        c_fail = httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(409, json={"detail": "conflict"})),
            base_url="http://anvilgit.test",
        )
        with AnvilGitClient(base_url="http://anvilgit.test", max_retries=0, http_client=c_fail) as cli:
            cli.merge_queue.update("q1", {"priority": 3}, lock_token="stale")

    # Binary bisect & multi-culprit
    cands = [f"m{i}" for i in range(8)]
    single = run_local_binary_bisect(cands, lambda subset: "m5" not in subset)
    assert single["status"] == "culprit_found" and single["culprit"] == "m5"
    multi = run_multi_culprit_bisect(cands, lambda subset: not ({"m2", "m6"} & set(subset)))
    assert set(multi["culprits"]) == {"m2", "m6"}
    assert compute_bisect_efficiency(8, 3)["optimal_log2_steps"] == 3
    assert evaluate_flaky_bisect_confidence([True, False, True])["flaky"] is True
    assert simulate_bisect_ci_savings([8])["minutes_saved"] > 0

    # Pipelines DAG / CPM / selective CI
    assert classify_selective_tier(["docs/readme.md"]) == "stack-fast"
    assert classify_selective_tier(["migrations/0002.py"]) == "merge-queue"
    ok, waves = validate_dag_acyclic(["a", "b", "c"], [("a", "b"), ("a", "c")])
    assert ok and waves == [["a"], ["b", "c"]]
    assert validate_dag_acyclic(["a", "b"], [("a", "b"), ("b", "a")])[0] is False
    assert estimate_critical_path_seconds({"a": 10, "b": 20, "c": 5}, [("a", "b"), ("a", "c")]) == 30.0
    cpm = compute_full_cpm_schedule({"a": 10, "b": 20, "c": 5}, [("a", "b"), ("a", "c")])
    assert cpm["critical_nodes"] == ["a", "b"]
    assert detect_redundant_edges([("a", "b"), ("b", "c"), ("a", "c")]) == [("a", "c")]
    assert prune_unaffected_stages({"fe": ["src/fe/"], "be": ["src/be/"], "e2e": ["src/fe/"]}, [("fe", "e2e")], ["src/fe/a.ts"]) == ["e2e", "fe"]
    assert len(expand_job_matrix({"py": ["3.11", "3.12"], "os": ["linux", "win"]})) == 4


def test_runners_packages_mirrors_webhooks_audit_logs_deep() -> None:
    now = datetime.now(timezone.utc)
    runners = [
        RunnerRecord(id="r1", name="lin-1", status="online", arch="amd64", labels=["linux", "docker"], capacity=RunnerCapacityProfile(cpu_cores=8, memory_mb=16384, max_concurrency=4, active_jobs=1), last_heartbeat_at=now),
        RunnerRecord(id="r2", name="arm-1", status="online", arch="arm64", labels=["linux", "arm"], capacity=RunnerCapacityProfile(cpu_cores=4, memory_mb=8192, max_concurrency=2, active_jobs=2), last_heartbeat_at=now),
    ]
    spec = JobPlacementSpec(job_name="pytest", required_labels=["linux"], required_arch="amd64", required_cpu=2, required_memory_mb=1024)
    ranked = rank_runners_for_job(runners, spec, now=now)
    assert ranked[0].runner_id == "r1" and ranked[0].eligible is True
    assert ranked[1].eligible is False
    cap = summarize_pool_capacity(runners, now=now)
    assert cap.free_slots == 3
    assert plan_bin_packed_fleet(runners, [spec], now=now)["assigned_count"] == 1
    assert compute_autoscale_recommendation(cap, queued_jobs=10)["action"] == "scale_up"

    assert normalize_pep503_name("My_Pkg.Name") == "my-pkg-name"
    assert validate_package_coordinate("pypi", "anvil_core", "1.2.3")[0] is True
    assert version_satisfies_constraint("1.4.0", "^1.2.0") is True
    assert version_satisfies_constraint("2.0.0", "^1.2.0") is False
    assert select_latest_compatible_version(["1.0.0", "1.2.0", "2.0.0-alpha.1", "2.0.0"], "<2.0.0") == "1.2.0"
    assert parse_wheel_filename("anvil_core-1.0.0-py3-none-any.whl").is_pure_python is True
    assert parse_oci_reference("reg.example.com/org/app:1.0@sha256:" + "a" * 64)["tag"] == "1.0"
    assert parse_npm_package_name("@anvil/sdk") == ("@anvil", "sdk")
    html = build_pep503_simple_html("anvil_sdk", [PackageVersionEntry(id="v1", version="1.0.0", sha256="b" * 64)])
    assert "sha256=" in html
    assert plan_topological_install_order({"app": ["sdk"], "sdk": ["core"], "core": []}) == (True, ["core", "sdk", "app"])
    assert detect_dependency_conflicts([DependencyRequirement("pypi", "a", ">=2.0")], {"pypi:a": ["1.0.0"]})["satisfiable"] is False
    assert "pip install" in build_install_command(PackageRecordModel(id="p1", ecosystem="pypi", name="Anvil_SDK", latest_version="1.0.0"))

    ssrf_vectors = [
        "http://127.0.0.1/hook",
        "http://2130706433/hook",
        "http://0x7f000001/hook",
        "http://0177.0.0.1/hook",
        "http://127.1/hook",
        "http://[::ffff:127.0.0.1]/hook",
        "http://100.64.0.1/hook",
        "http://100.100.100.200/latest/meta-data",
        "http://198.18.0.1/hook",
        "http://[fd00:ec2::254]/latest",
        "http://0.0.0.0/hook",
        "http://10.0.0.1/hook",
        "http://user:pass@example.com/hook",
        "https://example.com/a\r\nb",
        "file:///etc/passwd",
        "gopher://example.com/1",
    ]
    for bad_url in ssrf_vectors:
        assert inspect_mirror_remote_url(bad_url)[0] is False, f"Expected mirror SSRF block for {bad_url}"
        assert check_webhook_target_safety(bad_url)[0] is False, f"Expected webhook SSRF block for {bad_url}"
    with pytest.raises(AnvilGitSSRFError):
        enforce_safe_mirror_url("http://169.254.169.254/latest/meta-data")
    assert inspect_mirror_remote_url("https://github.com/anvil-labs/anvilgit.git")[0] is True
    assert classify_mirror_provider("https://github.com/anvil-labs/anvilgit.git") == "github"
    assert check_redirect_chain_safety(["https://github.com/a", "http://127.0.0.1/b"])["safe"] is False
    plan = compute_bidirectional_ref_plan({"main": "aaa", "local": "bbb"}, {"main": "ccc", "remote": "ddd"}, protected_refs=["main"])
    assert plan.refs_to_push == ["local"] and plan.conflicts == ["main"]
    assert compute_sync_backoff_seconds(3) == 120
    assert evaluate_lag_budget(MirrorRecord(id="m1", interval_seconds=60, last_synced_at=now - timedelta(minutes=10)), now=now)["severity"] == "critical"

    now_ts = int(time.time())
    body = b'{"event":"push"}'
    headers = build_signed_webhook_headers("sec-new", body, delivery_id="del-1", timestamp=now_ts)
    assert verify_webhook_signature("sec-new", body, headers["X-AnvilGit-Signature-256"], timestamp_header=now_ts, now_ts=now_ts)[0] is True
    rot = SecretRotationWindow(active_secret="sec-next", previous_secret="sec-new", grace_until_ts=now_ts + 60)
    assert verify_webhook_signature(rot.active_secret, body, headers["X-AnvilGit-Signature-256"], timestamp_header=now_ts, now_ts=now_ts, previous_secrets=rot.accepted_secrets(now_ts=now_ts)[1:])[0] is True
    assert verify_webhook_signature("sec-new", body, headers["X-AnvilGit-Signature-256"], timestamp_header=now_ts - 900, now_ts=now_ts)[0] is False
    assert match_event_subscription(["trail.*"], "trail.evaluated") is True
    assert validate_header_overrides({"X-Test": "ok\r\nEvil: 1"})[0] is False
    sla = compute_delivery_sla_metrics([WebhookDeliveryRecord(id="d1", status_code=200, latency_ms=42.0, succeeded=True), WebhookDeliveryRecord(id="d2", status_code=503, latency_ms=150.0, succeeded=False)])
    assert sla["failure_classes"] == {"upstream_5xx": 1}
    assert advise_circuit_action(WebhookRecord(id="w1", target_url="https://hooks.example.com/in/secret", failure_count=12), [WebhookDeliveryRecord(id="d1", status_code=500)] * 3)["recommended_action"] == "pause_and_alert"

    # Immutable audit log client guards + hash chain + Merkle proofs
    t0 = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    h1 = compute_local_entry_hash(prev_hash=GENESIS_PREV_HASH, actor_id="u1", action="repo.create", resource_type="repo", resource_id="r1", created_at=t0.isoformat())
    e1 = AuditLogEntry(id="a1", seq=1, actor_id="u1", action="repo.create", resource_type="repo", resource_id="r1", prev_hash=GENESIS_PREV_HASH, entry_hash=h1, created_at=t0)
    t1 = t0 + timedelta(seconds=5)
    h2 = compute_local_entry_hash(prev_hash=h1, actor_id="u1", action="role.delete", resource_type="role", resource_id="x1", created_at=t1.isoformat())
    e2 = AuditLogEntry(id="a2", seq=3, actor_id="u1", action="role.delete", resource_type="role", resource_id="x1", prev_hash=h1, entry_hash=h2, created_at=t1)
    assert verify_entry_rehash(e1) is True
    assert verify_local_hash_chain([e1, e2]).valid is True
    broken = AuditLogEntry(id="a2", seq=2, actor_id="u1", action="role.delete", resource_type="role", resource_id="x1", prev_hash="f" * 64, entry_hash=h2, created_at=t1)
    assert verify_local_hash_chain([e1, broken]).valid is False
    root = build_merkle_root([h1, h2])
    proof = build_merkle_inclusion_proof([h1, h2], 1)
    assert verify_merkle_inclusion_proof(h2, proof, root) is True
    assert detect_sequence_gaps([e1, e2]) == [{"after_seq": 1, "before_seq": 3, "missing_count": 1}]
    assert detect_prev_hash_forks([e1, e2, AuditLogEntry(id="a3", prev_hash=h1, entry_hash="c" * 64)]) != {}
    assert detect_burst_anomalies([e1, e2], window_seconds=60, threshold=2)
    cp1 = build_audit_checkpoint("cp1", [e1])
    cp2 = build_audit_checkpoint("cp2", [e1, e2])
    assert compare_audit_checkpoints(cp1, cp2)["status"] == "extended"
    assert build_compliance_evidence_pack([e1, e2])["compliant"] is False

    client, _ = _make_mock_sync_client({})
    with client:
        with pytest.raises(ImmutableAuditLogError):
            client.audit_logs.update("a1", {"action": "tamper"})
        with pytest.raises(ImmutableAuditLogError):
            client.audit_logs.delete("a1")
        with pytest.raises(ImmutableAuditLogError):
            client.audit_logs.bulk_delete(["a1"])
        with pytest.raises(ImmutableAuditLogError):
            client.audit_logs.clone("a1")
        with pytest.raises(AnvilGitTamperBlockedError):
            c_tamper = httpx.Client(
                transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"tamper_count": 2, "gate_decision": "block"})),
                base_url="http://anvilgit.test",
            )
            with AnvilGitClient(base_url="http://anvilgit.test", max_retries=0, http_client=c_tamper) as tc:
                tc.trails.evaluate("t1", raise_on_tamper=True)
