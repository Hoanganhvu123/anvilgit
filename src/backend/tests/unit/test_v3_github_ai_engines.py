"""Unit and integration tests for AnvilGit v3.0.0 60-table schema, Alembic 0003, 6 GitHub-for-AI engines, and Git LFS HTTP routes."""

from __future__ import annotations

import base64
import hashlib
import os
import struct
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.orm import sessionmaker

from anvilgit_base.api.utils import engines as engines_pkg
from anvilgit_base.api.utils.engines import (
    agent_card_leaderboard_engine,
    git_lfs_engine,
    github_actions_engine,
    pr_community_engine,
    semantic_code_search_engine,
    ssh_git_engine,
)
from anvilgit_base.config import reset_settings_cache
from anvilgit_base.db.models import (
    ALL_MODEL_TABLES,
    DOMAIN_STATUS_ENUMS,
    MODEL_REGISTRY,
    AgentRepoCard,
    AgentTrail,
    DiscussionThread,
    EvalLeaderboardEntry,
    MergeTrainCar,
    Organization,
    PullRequestRecord,
    Repository,
    User,
    build_foreign_key_graph,
    collect_table_row_counts,
    validate_schema_completeness,
)
from anvilgit_base.db.models_github_ai import (
    GITHUB_AI_CREATION_ORDER,
    GITHUB_AI_MODEL_REGISTRY,
    calculate_rank_deltas,
    compare_semver_tags,
    compute_readiness_grade,
    count_github_ai_rows,
    format_pr_merge_ref,
    inspect_github_ai_fk_matrix,
    parse_semver_tag,
    row_to_public_dict,
    summarize_github_ai_constraints,
    validate_github_ai_enum,
    validate_lfs_oid,
    verify_github_ai_metadata_health,
)
from anvilgit_base.db.seed import seed_demo_data
from anvilgit_base.db.session import build_engine, get_db, init_db
from anvilgit_base.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[4]


def _make_seeded_factory(tmp_path: Path, db_name: str = "github_ai_v3.db"):
    db_file = tmp_path / db_name
    engine = build_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as session:
        seed_demo_data(session)
    return engine, factory, db_file


def test_60_table_schema_and_18_engine_exports() -> None:
    report = validate_schema_completeness(60)
    assert report["meets_minimum"] is True
    assert report["table_count"] == 60
    assert report["registry_count"] == 60
    assert len(ALL_MODEL_TABLES) == 60
    assert len(MODEL_REGISTRY) == 60
    assert len(build_foreign_key_graph()) == 60
    assert report["missing_in_registry"] == []
    assert report["extra_in_registry"] == []
    assert len(engines_pkg.__all__) == 18

    health = verify_github_ai_metadata_health()
    assert health["github_ai_table_count"] == 12
    assert health["unregistered_tables"] == []
    assert health["broken_fks"] == []
    assert "pr_state" in DOMAIN_STATUS_ENUMS
    assert "lfs_lock_state" in DOMAIN_STATUS_ENUMS
    assert validate_github_ai_enum("pr_state", "approved") is True
    assert validate_github_ai_enum("pr_state", "invalid") is False

    fk_matrix = inspect_github_ai_fk_matrix()
    assert len(fk_matrix) == 12
    assert any("agent_trails" in x for x in fk_matrix["pull_requests"]["external_fks"])
    constraints = summarize_github_ai_constraints()
    assert "ck_pr_number_positive" in constraints["pull_requests"]["check_constraint_names"]
    assert "ck_eval_lb_tasks_valid" in constraints["eval_leaderboard_entries"]["check_constraint_names"]

    assert parse_semver_tag("v3.0.0-alpha.1")["prerelease"] == "alpha.1"
    assert compare_semver_tags("v3.0.0-alpha.1", "v3.0.0") == -1
    assert compare_semver_tags("v2.0.0", "v1.9.9") == 1
    assert format_pr_merge_ref(42, kind="merge") == "refs/pull/42/merge"
    assert compute_readiness_grade(95.0) == "A+"
    assert compute_readiness_grade(86.0) == "A"
    assert calculate_rank_deltas({"A": 3, "B": 1}, {"A": 1, "B": 2}) == {"A": 2, "B": -1}
    assert len(validate_lfs_oid("sha256:" + "a" * 64)) == 64
    with pytest.raises(ValueError):
        validate_lfs_oid("not-a-hash")


def test_60_table_idempotent_seed_under_autoflush_off(tmp_path: Path) -> None:
    engine, factory, _ = _make_seeded_factory(tmp_path, "seed_60.db")
    try:
        with factory() as s1:
            assert s1.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
            first_all = collect_table_row_counts(s1)
            first_v3 = count_github_ai_rows(s1)
        with factory() as s2:
            seed_demo_data(s2)
            second_all = collect_table_row_counts(s2)
            second_v3 = count_github_ai_rows(s2)

        assert len(first_all) == 60
        assert first_all == second_all
        assert first_v3 == second_v3
        assert second_v3 == {
            "pull_requests": 4,
            "repo_stars": 9,
            "repo_forks": 2,
            "releases": 3,
            "discussion_threads": 4,
            "lfs_objects": 4,
            "lfs_locks": 3,
            "github_action_workflows": 3,
            "github_action_runs": 4,
            "ssh_key_records": 3,
            "agent_repo_cards": 3,
            "eval_leaderboard_entries": 6,
        }
        with factory() as s3:
            pr = s3.query(PullRequestRecord).filter(PullRequestRecord.pr_code == "PR-0001").one()
            dumped = row_to_public_dict(pr)
            assert dumped["pr_code"] == "PR-0001"
            assert isinstance(dumped["created_at"], str)
            assert set(GITHUB_AI_CREATION_ORDER) == set(GITHUB_AI_MODEL_REGISTRY.keys())
    finally:
        engine.dispose()


def test_alembic_three_step_roundtrip_60_48_38_0_60(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_v3.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    env = {
        **os.environ,
        "ANVILGIT_DATABASE_URL": db_url,
        "PYTHONPATH": str(REPO_ROOT / "src" / "backend" / "base" / "src"),
    }

    def _run(*args: str) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=False,
            check=False,
        )
        assert proc.returncode == 0, f"alembic {args} failed:\n{proc.stderr}\n{proc.stdout}"

    def _tables_and_ver() -> tuple[set[str], str | None]:
        eng = build_engine(db_url)
        try:
            tables = set(inspect(eng).get_table_names())
            ver = None
            if "alembic_version" in tables:
                with eng.connect() as conn:
                    ver = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
            return tables - {"alembic_version"}, ver
        finally:
            eng.dispose()

    _run("upgrade", "head")
    t60, v3 = _tables_and_ver()
    assert len(t60) == 60 and v3 == "0003_github_ai_hub_v3"

    _run("downgrade", "0002_gitlab_parity_v2")
    t48, v2 = _tables_and_ver()
    assert len(t48) == 48 and v2 == "0002_gitlab_parity_v2"
    assert not (t48 & set(GITHUB_AI_MODEL_REGISTRY.keys()))

    _run("downgrade", "0001_initial_schema")
    t38, v1 = _tables_and_ver()
    assert len(t38) == 38 and v1 == "0001_initial_schema"

    _run("downgrade", "base")
    t0, v0 = _tables_and_ver()
    assert len(t0) == 0 and v0 is None

    _run("upgrade", "head")
    t60_final, v3_final = _tables_and_ver()
    assert len(t60_final) == 60 and v3_final == "0003_github_ai_hub_v3"


def test_git_lfs_engine_pointer_chunks_s3_and_http_batch_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = b"anvil-weights-tensor-" * 300
    oid = git_lfs_engine.compute_sha256_bytes(payload)
    ptr = git_lfs_engine.build_lfs_pointer_from_bytes(payload)
    encoded = ptr.encode()
    assert git_lfs_engine.is_lfs_pointer_blob(encoded) is True
    reparsed = git_lfs_engine.parse_lfs_pointer(encoded)
    assert reparsed.oid == oid and reparsed.size == len(payload) and reparsed.canonical is True

    store = git_lfs_engine.ChunkedLocalLfsStore(tmp_path / "lfs_store", chunk_size=2048)
    part1, part2 = payload[:2048], payload[2048:]
    store.put_chunk("anvil-labs", "anvil-core", oid, 1, part1)
    store.put_chunk("anvil-labs", "anvil-core", oid, 2, part2)
    assembled = store.assemble_chunks("anvil-labs", "anvil-core", oid, 2)
    assert assembled["verified"] is True and assembled["size"] == len(payload)
    assert store.verify_object("anvil-labs", "anvil-core", oid, expected_size=len(payload))["verified"] is True

    s3_meta = git_lfs_engine.sign_s3_compatible_transfer_url(
        git_lfs_engine.S3TargetConfig(endpoint_url="https://minio.anvil-labs.example", bucket="lfs-bucket"),
        method="GET",
        org="anvil-labs",
        repo="anvil-core",
        oid=oid,
    )
    assert "X-Amz-Signature=" in s3_meta["href"]

    monkeypatch.setenv("ANVILGIT_GIT_STORAGE_DIR", str(tmp_path / "git_storage"))
    reset_settings_cache()
    engine, factory, _ = _make_seeded_factory(tmp_path, "lfs_http.db")
    try:
        app = create_app()
        assert app.user_middleware[0].cls is CORSMiddleware

        def _override_db():
            db = factory()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _override_db
        client = TestClient(app)
        blob = b"binary-model-checkpoint-data-v3"
        b_oid = hashlib.sha256(blob).hexdigest()

        bad_trav = client.post("/git/anvil-labs/anvil-core.git/info/lfs/objects/batch", json={"operation": "upload", "objects": []})
        assert bad_trav.status_code == 200
        trav = client.get("/git/anvil-labs/anvil-core.git/info/lfs/objects/..%2f..%2fetc")
        assert trav.status_code == 400
        bad_oid = client.get("/git/anvil-labs/anvil-core.git/info/lfs/objects/not-a-valid-oid")
        assert bad_oid.status_code == 400

        batch_up = client.post(
            "/git/anvil-labs/anvil-core.git/info/lfs/objects/batch",
            json={"operation": "upload", "transfers": ["basic"], "objects": [{"oid": b_oid, "size": len(blob)}]},
        )
        assert batch_up.status_code == 200
        assert "upload" in batch_up.json()["objects"][0]["actions"]

        put_res = client.put(f"/git/anvil-labs/anvil-core.git/info/lfs/objects/{b_oid}", content=blob)
        assert put_res.status_code == 200 and put_res.json()["verified"] is True

        ver_res = client.post("/git/anvil-labs/anvil-core.git/info/lfs/objects/verify", json={"oid": b_oid, "size": len(blob)})
        assert ver_res.status_code == 200 and ver_res.json()["verified"] is True

        batch_dl = client.post(
            "/git/anvil-labs/anvil-core.git/info/lfs/objects/batch",
            json={"operation": "download", "objects": [{"oid": b_oid, "size": len(blob)}]},
        )
        assert "download" in batch_dl.json()["objects"][0]["actions"]
        get_res = client.get(f"/git/anvil-labs/anvil-core.git/info/lfs/objects/{b_oid}")
        assert get_res.status_code == 200 and get_res.content == blob

        lock_create = client.post("/git/anvil-labs/anvil-core.git/info/lfs/locks", json={"path": "weights/v3.safetensors"})
        assert lock_create.status_code == 201
        lock_id = lock_create.json()["lock"]["id"]
        lock_dup = client.post("/git/anvil-labs/anvil-core.git/info/lfs/locks", json={"path": "weights/v3.safetensors"})
        assert lock_dup.status_code == 409
        lock_verify = client.post("/git/anvil-labs/anvil-core.git/info/lfs/locks/verify", json={})
        assert lock_verify.status_code == 200 and len(lock_verify.json()["ours"]) >= 1
        unlock = client.post(f"/git/anvil-labs/anvil-core.git/info/lfs/locks/{lock_id}/unlock", json={"force": False})
        assert unlock.status_code == 200
    finally:
        engine.dispose()
        reset_settings_cache()


def test_github_actions_engine_matrix_expr_ssrf_and_dry_run() -> None:
    wf_yaml = """
name: Matrix CI
on:
  push:
    branches: ['main']
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      fail-fast: true
      matrix:
        os: ['ubuntu', 'windows']
        py: ['3.11', '3.12']
        exclude:
          - os: 'windows'
            py: '3.11'
        include:
          - os: 'macos'
            py: '3.12'
    steps:
      - uses: actions/checkout@v4
      - name: Run tests
        run: pytest -q
  deploy:
    needs: build
    runs-on: ubuntu-latest
    if: github.event_name == 'push' && !contains(github.ref, 'wip')
    steps:
      - name: Publish
        run: echo "deploying"
"""
    compiled = github_actions_engine.compile_workflow_yaml(wf_yaml)
    assert compiled.matrix_summary["build"] == 4
    assert len(compiled.dag_layers) == 2

    sim_ok = github_actions_engine.simulate_workflow_dry_run(wf_yaml, event_name="push", ref_name="refs/heads/main")
    assert sim_ok["conclusion"] == "success"
    deploy_job = next(j for j in sim_ok["job_results"] if j["job_id"] == "deploy")
    assert deploy_job["conclusion"] == "success"

    sim_skip = github_actions_engine.simulate_workflow_dry_run(wf_yaml, event_name="pull_request", ref_name="refs/heads/wip")
    deploy_skip = next(j for j in sim_skip["job_results"] if j["job_id"] == "deploy")
    assert deploy_skip["conclusion"] == "skipped"

    assert github_actions_engine.evaluate_expression("startsWith('refs/heads/main', 'refs/heads/') && (1 < 2)", {}) is True
    assert github_actions_engine.evaluate_expression("format('hi {0}', 'anvil')", {}) == "hi anvil"

    ssrf_yaml = """
name: Evil
on: push
jobs:
  exfil:
    runs-on: ubuntu-latest
    steps:
      - name: Call metadata
        with:
          webhook_url: http://169.254.169.254/latest/meta-data/
        run: echo nope
"""
    with pytest.raises(HTTPException) as exc_info:
        github_actions_engine.compile_workflow_yaml(ssrf_yaml)
    assert exc_info.value.status_code == 400


def test_ssh_git_engine_parser_command_sshsig_and_rotation(tmp_path: Path) -> None:
    ed_key = ssh_git_engine.make_synthetic_ed25519_key("unit-key-1", comment="alice@anvil;bad")
    parsed = ssh_git_engine.parse_ssh_public_key(ed_key)
    assert parsed.key_type == "ssh-ed25519"
    assert parsed.fingerprint_sha256.startswith("SHA256:")
    assert ";" not in parsed.comment

    ak_line = ssh_git_engine.build_authorized_keys_line(
        parsed, user_id="u1", key_id="SSH-9001", scopes=["git:read", "git:write"], is_agent_key=True
    )
    assert "no-port-forwarding" in ak_line and "no-pty" in ak_line and "--agent" in ak_line

    auth_ok = ssh_git_engine.parse_and_authorize_git_ssh_command(
        "git-receive-pack 'anvil-labs/anvil-core.git'", scopes=["git:read", "git:write"], allowed_orgs=["anvil-labs"]
    )
    assert auth_ok["allowed"] is True
    with pytest.raises(HTTPException) as bad_cmd:
        ssh_git_engine.parse_and_authorize_git_ssh_command("git-upload-pack 'anvil-labs/../../etc.git'", scopes=["git:read"])
    assert bad_cmd.value.status_code == 400
    with pytest.raises(HTTPException) as denied:
        ssh_git_engine.parse_and_authorize_git_ssh_command("git-receive-pack 'anvil-labs/anvil-core.git'", scopes=["git:read"])
    assert denied.value.status_code == 403

    def _pack_s(b: bytes) -> bytes:
        return struct.pack(">I", len(b)) + b

    wire_pub = _pack_s(b"ssh-ed25519") + _pack_s(hashlib.sha256(b"sigkey").digest())
    raw_sshsig = (
        b"SSHSIG" + struct.pack(">I", 1) + _pack_s(wire_pub) + _pack_s(b"git") + _pack_s(b"") + _pack_s(b"sha256") + _pack_s(b"fakesigbytes")
    )
    armored = "-----BEGIN SSH SIGNATURE-----\n" + base64.b64encode(raw_sshsig).decode("ascii") + "\n-----END SSH SIGNATURE-----"
    sig_info = ssh_git_engine.parse_sshsig_armor(armored)
    assert sig_info["valid_structure"] is True and sig_info["namespace"] == "git"

    engine, factory, _ = _make_seeded_factory(tmp_path, "ssh_rot.db")
    try:
        with factory() as db:
            org = db.query(Organization).filter(Organization.slug == "anvil-labs").one()
            usr = db.query(User).filter(User.username == "vanceshelby").one()
            k1 = ssh_git_engine.register_ssh_key(db, org_id=org.id, user_id=usr.id, key_code="SSH-9100", title="K1", public_key=ed_key)
            k2_pub = ssh_git_engine.make_synthetic_ed25519_key("unit-key-2", comment="alice2@anvil")
            rot = ssh_git_engine.rotate_ssh_key(db, old_key=k1, new_key_code="SSH-9101", new_title="K2", new_public_key=k2_pub)
            assert rot["revoked_key_code"] == "SSH-9100" and rot["new_key_code"] == "SSH-9101"
    finally:
        engine.dispose()


def test_semantic_code_search_engine_ast_trigram_and_redos_guard(tmp_path: Path) -> None:
    idx = semantic_code_search_engine.TrigramCodeIndex()
    idx.add_document(
        "d1",
        "src/auth/guard.py",
        "class TokenGuard:\n    def verify_jwt(self, token: str) -> bool:\n        return token.startswith('ey')\n",
    )
    idx.add_document(
        "d2",
        "src/ui/Card.tsx",
        "export interface CardProps { title: string; }\nexport const AgentCard = (props: CardProps) => {\n  return props.title;\n};\n",
    )
    idx.add_document(
        "d3",
        "crates/runner/src/main.rs",
        "pub struct RunnerPool {}\npub fn dispatch_job(id: u64) -> bool { true }\n",
    )
    res_py = idx.search("lang:python symbol:verify_jwt token")
    assert res_py["total_hits"] == 1 and res_py["results"][0]["doc_id"] == "d1"
    assert res_py["results"][0]["contexts"]

    res_ts = idx.search("lang:typescript symbol:AgentCard")
    assert res_ts["total_hits"] == 1 and res_ts["results"][0]["doc_id"] == "d2"

    res_rs = idx.search("lang:rust symbol:dispatch_job")
    assert res_rs["total_hits"] == 1 and res_rs["results"][0]["doc_id"] == "d3"

    with pytest.raises(HTTPException) as redos:
        semantic_code_search_engine.validate_regex_safe("(a+)+$")
    assert redos.value.status_code == 400
    with pytest.raises(HTTPException) as back_ref:
        semantic_code_search_engine.validate_regex_safe(r"(abc)\1")
    assert back_ref.value.status_code == 400

    engine, factory, _ = _make_seeded_factory(tmp_path, "search_db.db")
    try:
        with factory() as db:
            db_res = semantic_code_search_engine.search_forge_corpus(db, "MergeTrain")
            assert db_res["index_stats"]["documents"] > 5
    finally:
        engine.dispose()


def test_agent_card_leaderboard_and_pr_community_engines(tmp_path: Path) -> None:
    ag_md = (
        "---\nname: SampleAgent\nlicense: Apache-2.0\ntools: [mcp, sdk, cli]\nframeworks: [fastapi, sqlalchemy]\n---\n"
        "# Architecture\n" + ("Detailed agent instructions covering repo layout and API layers. " * 18) + "\n"
        "## Testing\n```bash\npytest -q\nruff check src\n```\n"
        "## Security\n"
        "- Block SSRF private networks and path traversal attempts strictly.\n"
        "- Enforce secret redaction, HMAC verification, and assertion-tamper guards.\n"
        "## Benchmarks\n| Suite | Score |\n| swe-bench | 91.5% |\n| tamper-gate | 99.0% |\n"
    )
    bundle = agent_card_leaderboard_engine.parse_and_grade_agent_card(agents_md=ag_md)
    assert bundle["ai_readiness_score"] >= 70.0
    audit = agent_card_leaderboard_engine.audit_card_consistency(bundle)
    assert audit["healthy"] is True

    entries = [
        {"entry_code": "E1", "benchmark_suite": "anvil-swe-bench", "model_name": "m1", "agent_harness": "h1", "overall_score": 90.0, "pass_rate_pct": 88.0, "tamper_block_rate_pct": 100.0, "avg_cost_usd": 0.40, "avg_latency_sec": 20.0, "tasks_total": 50, "tasks_passed": 44, "previous_rank": 2, "verification_status": "verified"},
        {"entry_code": "E2", "benchmark_suite": "anvil-swe-bench", "model_name": "m2", "agent_harness": "h2", "overall_score": 82.0, "pass_rate_pct": 80.0, "tamper_block_rate_pct": 96.0, "avg_cost_usd": 0.08, "avg_latency_sec": 10.0, "tasks_total": 50, "tasks_passed": 40, "previous_rank": 1, "verification_status": "verified"},
    ]
    ranking = agent_card_leaderboard_engine.rank_leaderboard_entries(entries, benchmark_suite="anvil-swe-bench")
    assert ranking["entries"][0]["entry_code"] == "E1"
    assert set(ranking["pareto_frontier_codes"]) == {"E1", "E2"}
    md_table = agent_card_leaderboard_engine.export_leaderboard_markdown(ranking)
    assert "Benchmark Leaderboard" in md_table

    quorum_blocked = pr_community_engine.evaluate_review_quorum(
        author_login="alice",
        reviews=[{"reviewer": "alice", "state": "approved"}],
        required_approvals=1,
        trail_gate_decision="fail",
        trail_tamper_count=2,
    )
    assert quorum_blocked["mergeable"] is False
    assert "assertion_tamper_detected:2" in quorum_blocked["blockers"]

    fork_plan = pr_community_engine.plan_fork_sync(
        upstream_commits=["a", "b", "c"],
        fork_commits=["a", "x"],
        upstream_changed_files=["src/core.py"],
        fork_changed_files=["src/core.py"],
    )
    assert fork_plan["sync_status"] == "conflict"

    now = datetime.now(timezone.utc)
    trend = pr_community_engine.compute_trending_score(
        star_timestamps=[now - timedelta(hours=2), now - timedelta(days=1)],
        fork_count=4,
        recent_pr_merges=3,
        ai_readiness_score=91.0,
        days_since_release=2.0,
        now=now,
    )
    assert trend["trending_score"] > 10.0

    engine, factory, _ = _make_seeded_factory(tmp_path, "pr_comm_db.db")
    try:
        with factory() as db:
            repo = db.query(Repository).filter(Repository.slug == "anvil-core").one()
            pr2 = db.query(PullRequestRecord).filter(PullRequestRecord.pr_code == "PR-0002").one()
            trail = db.query(AgentTrail).filter(AgentTrail.trail_code == "TRL-0402").one()
            car = db.query(MergeTrainCar).filter(MergeTrainCar.car_code == "CAR-0002").one()
            linked = pr_community_engine.link_pr_to_trail_and_train(db, pr2, trail=trail, car=car)
            assert linked["linked_trail_code"] == "TRL-0402"
            merged = pr_community_engine.execute_pr_merge(db, pr2, author_login="claude-coder-01")
            assert merged["state"] == "merged"

            disc = db.query(DiscussionThread).filter(DiscussionThread.discussion_code == "DSC-0002").one()
            rep = pr_community_engine.append_discussion_reply(db, disc, author_label="vance", body="Agreed, adopt v1 schema.", mark_as_answer=True)
            assert rep["state"] == "answered"

            snaps = pr_community_engine.build_repo_trending_snapshots(db, now=now)
            feed = pr_community_engine.rank_trending_repositories(snaps, now=now)
            assert feed[0]["slug"] == "anvil-core"
            assert db.query(AgentRepoCard).filter(AgentRepoCard.repo_id == repo.id).one().ai_readiness_score >= 70.0
            ranked_lb = agent_card_leaderboard_engine.recompute_db_leaderboard_ranks(db, benchmark_suite="anvil-swe-bench")
            assert len(ranked_lb) == 3
            assert db.query(EvalLeaderboardEntry).count() == 6
    finally:
        engine.dispose()
