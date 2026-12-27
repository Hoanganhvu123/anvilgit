"""Unit and integration tests for AnvilGit v2.0.0 GitLab-parity ORM schema, seed, Alembic 0002, and 4 engines."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import inspect, text
from sqlalchemy.orm import sessionmaker

from anvilgit_base.api.utils.engines import (
    duo_agent_flow_engine,
    gitlab_ci_parser_engine,
    issue_board_engine,
    merge_train_engine,
)
from anvilgit_base.db.models import (
    ALL_MODEL_TABLES,
    AgentFlowRun,
    AgentTrail,
    CodeSnippet,
    ContainerHelmArtifact,
    EpicRecord,
    GitLabCiConfig,
    IssueBoard,
    IssueItem,
    MergeTrainCar,
    Organization,
    ProjectMilestone,
    Repository,
    WikiPage,
    Worktree,
    build_foreign_key_graph,
    collect_table_row_counts,
    validate_schema_completeness,
)
from anvilgit_base.db.models_gitlab import (
    GITLAB_MODEL_CREATION_ORDER,
    GITLAB_MODEL_REGISTRY,
    GITLAB_STATUS_ENUMS,
    collect_gitlab_row_counts,
    compute_progress_percentage,
    compute_snippet_metrics,
    compute_wiki_word_count,
    get_gitlab_table_metadata_summary,
    normalize_wiki_slug,
    resolve_gitlab_creation_order,
    serialize_gitlab_entity,
    validate_gitlab_enum_value,
    validate_gitlab_schema_alignment,
)
from anvilgit_base.db.seed import seed_demo_data
from anvilgit_base.db.session import build_engine, init_db

REPO_ROOT = Path(__file__).resolve().parents[4]


def _make_seeded_session(tmp_path: Path, name: str = "gitlab_v2.db"):
    db_file = tmp_path / name
    engine = build_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as session:
        seed_demo_data(session)
    return engine, factory


def test_48_table_schema_and_gitlab_metadata_helpers() -> None:
    report = validate_schema_completeness(60)
    assert report["meets_minimum"] is True
    assert report["table_count"] == 60
    assert report["registry_count"] == 60
    assert len(ALL_MODEL_TABLES) == 60
    assert report["missing_in_registry"] == []
    assert report["extra_in_registry"] == []
    assert len(build_foreign_key_graph()) == 60

    alignment = validate_gitlab_schema_alignment()
    assert alignment["gitlab_table_count"] == 10
    assert alignment["missing_in_metadata"] == []
    assert alignment["dangling_fk_targets"] == []
    assert set(resolve_gitlab_creation_order()) == set(GITLAB_MODEL_CREATION_ORDER)
    assert set(GITLAB_MODEL_REGISTRY.keys()) == set(GITLAB_MODEL_CREATION_ORDER)

    meta_summary = get_gitlab_table_metadata_summary()
    assert len(meta_summary) == 10
    assert "ck_epic_progress_range" in meta_summary["epics"]["check_constraints"]
    assert "ck_agent_flow_budget_nonneg" in meta_summary["agent_flow_runs"]["check_constraints"]
    assert validate_gitlab_enum_value("agent_flow_stage", "trail_gate") is True
    assert validate_gitlab_enum_value("merge_train_status", "unknown") is False
    assert "ci_validation_status" in GITLAB_STATUS_ENUMS
    assert normalize_wiki_slug("Architecture / Overview\\V2!") == "architecture/overview/v2"
    assert compute_wiki_word_count("# Title\n```python\nx = 1\n```\nhello world") == 5
    metrics = compute_snippet_metrics("a = 1\nb = 2\n")
    assert metrics["line_count"] == 2 and metrics["byte_size"] == 12
    assert compute_progress_percentage(1, 3) == 33.33


def test_48_table_idempotent_seed_with_autoflush_off(tmp_path: Path) -> None:
    engine, factory = _make_seeded_session(tmp_path, "seed_48.db")
    try:
        with factory() as s1:
            fk_enabled = s1.execute(text("PRAGMA foreign_keys")).scalar_one()
            assert fk_enabled == 1
            counts_first = collect_table_row_counts(s1)
            gl_first = collect_gitlab_row_counts(s1)
        with factory() as s2:
            seed_demo_data(s2)
            counts_second = collect_table_row_counts(s2)
            gl_second = collect_gitlab_row_counts(s2)

        assert len(counts_first) == 60
        assert counts_first == counts_second
        assert gl_first == gl_second
        assert gl_second == {
            "epics": 3,
            "project_milestones": 3,
            "issue_boards": 3,
            "issues": 12,
            "merge_train_cars": 5,
            "gitlab_ci_configs": 3,
            "wiki_pages": 5,
            "code_snippets": 5,
            "container_helm_artifacts": 6,
            "agent_flow_runs": 4,
        }
        with factory() as s3:
            epic = s3.query(EpicRecord).filter(EpicRecord.epic_code == "EPC-0100").one()
            serialized = serialize_gitlab_entity(epic)
            assert serialized["epic_code"] == "EPC-0100"
            assert isinstance(serialized["created_at"], str)
            assert s3.query(WikiPage).filter(WikiPage.canonical_slug == "home").count() == 1
            assert s3.query(WikiPage).filter(WikiPage.is_home.is_(True)).count() == 2
            assert s3.query(CodeSnippet).count() == 5
            assert s3.query(ContainerHelmArtifact).filter(ContainerHelmArtifact.artifact_kind == "helm_chart").count() == 2
            assert s3.query(GitLabCiConfig).count() == 3
    finally:
        engine.dispose()


def test_alembic_two_step_roundtrip_48_tables(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_v2.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    full_env = {
        **os.environ,
        "ANVILGIT_DATABASE_URL": db_url,
        "PYTHONPATH": str(REPO_ROOT / "src" / "backend" / "base" / "src"),
    }

    def _run_alembic(*cmd: str) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", *cmd],
            cwd=str(REPO_ROOT),
            env=full_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=False,
            check=False,
        )
        assert proc.returncode == 0, f"alembic {cmd} failed:\n{proc.stderr}\n{proc.stdout}"

    def _domain_tables() -> set[str]:
        eng = build_engine(db_url)
        try:
            tables = set(inspect(eng).get_table_names())
            return tables - {"alembic_version"}
        finally:
            eng.dispose()

    _run_alembic("upgrade", "head")
    assert len(_domain_tables()) == 60

    _run_alembic("downgrade", "0002_gitlab_parity_v2")
    assert len(_domain_tables()) == 48

    _run_alembic("downgrade", "-1")
    after_down_1 = _domain_tables()
    assert len(after_down_1) == 38
    assert not (after_down_1 & set(GITLAB_MODEL_REGISTRY.keys()))

    _run_alembic("upgrade", "head")
    assert len(_domain_tables()) == 60

    _run_alembic("downgrade", "base")
    assert len(_domain_tables()) == 0

    _run_alembic("upgrade", "head")
    assert len(_domain_tables()) == 60


def test_gitlab_ci_parser_anchors_extends_rules_matrix_and_cycles(tmp_path: Path) -> None:
    raw_yaml = """
include:
  - local: .gitlab/base.yml
  - template: Security/SAST.gitlab-ci.yml
stages:
  - prepare
  - test
  - deploy
variables:
  API_SECRET_TOKEN: "placeholder"
  ENV_NAME: "staging"
.base_py:
  tags: ["linux", "python"]
  cache:
    key: "pip-$CI_COMMIT_REF_SLUG"
    paths: [".cache/pip"]
    policy: pull-push
prep:
  stage: prepare
  script:
    - echo "ready"
test_matrix:
  extends: .base_py
  stage: test
  needs: ["prep"]
  parallel:
    matrix:
      - PY: ["3.11", "3.12"]
        MODE: ["fast", "full"]
  script:
    - pytest --mode=$MODE
  artifacts:
    when: always
    paths: ["junit.xml"]
deploy_prod:
  stage: deploy
  needs: ["test_matrix"]
  script:
    - helm upgrade anvilgit charts/anvilgit
  rules:
    - if: "$CI_COMMIT_BRANCH == 'main' && $CI_PIPELINE_SOURCE == 'push'"
      when: manual
"""
    local_base = "variables:\n  SHARED_FLAG: 'yes'\n"
    compiled = gitlab_ci_parser_engine.compile_gitlab_ci(
        raw_yaml,
        context_vars={"CI_COMMIT_BRANCH": "main", "CI_PIPELINE_SOURCE": "push"},
        local_files={".gitlab/base.yml": local_base},
    )
    assert compiled.valid is True
    assert len(compiled.jobs) >= 7
    matrix_jobs = [j for j in compiled.jobs if j["name"].startswith("test_matrix:")]
    assert len(matrix_jobs) == 4
    assert "API_SECRET_TOKEN" in matrix_jobs[0]["masked_variables"]
    assert "deploy_prod" in compiled.topological_order
    assert compiled.critical_path[-1] == "deploy_prod"

    sim = gitlab_ci_parser_engine.simulate_ci_dry_run(
        raw_yaml,
        branches=("main", "feature/ui-polish"),
        local_files={".gitlab/base.yml": local_base},
    )
    assert sim["scenario_count"] == 2
    assert sim["scenarios"][0]["active_jobs"] > sim["scenarios"][1]["active_jobs"]

    with pytest.raises(gitlab_ci_parser_engine.GitLabCiCycleError):
        gitlab_ci_parser_engine.compile_gitlab_ci(
            "stages: [test]\na:\n  stage: test\n  needs: [b]\n  script: ['echo a']\nb:\n  stage: test\n  needs: [a]\n  script: ['echo b']\n"
        )

    with pytest.raises(gitlab_ci_parser_engine.GitLabCiCycleError):
        gitlab_ci_parser_engine.compile_gitlab_ci(
            "stages: [test]\n.x:\n  extends: .y\n.y:\n  extends: .x\nrun:\n  extends: .x\n  stage: test\n  script: ['echo 1']\n"
        )

    with pytest.raises(gitlab_ci_parser_engine.GitLabCiParseError):
        gitlab_ci_parser_engine.parse_gitlab_ci_yaml("bad: !!python/object/apply:os.system ['id']\n")

    bomb = "a: &a [1, 2]\n" + "\n".join(f"k{i}: [*a, *a, *a, *a, *a]" for i in range(15))
    with pytest.raises(gitlab_ci_parser_engine.GitLabCiParseError):
        gitlab_ci_parser_engine.parse_gitlab_ci_yaml(bomb)

    with pytest.raises(gitlab_ci_parser_engine.GitLabCiCycleError):
        gitlab_ci_parser_engine.compile_gitlab_ci(
            "include:\n  - local: a.yml\n",
            local_files={"a.yml": "include:\n  - local: a.yml\n"},
        )

    engine, factory = _make_seeded_session(tmp_path, "ci_store.db")
    try:
        with factory() as session:
            org = session.query(Organization).first()
            repo = session.query(Repository).first()
            row = gitlab_ci_parser_engine.compile_and_store_ci_config(
                session, org_id=org.id, repo_id=repo.id, config_code="CIC-9001", raw_yaml="stages: [test]\nt:\n  stage: test\n  script: ['echo ok']\n"
            )
            assert row.version_number == 1
            row2 = gitlab_ci_parser_engine.compile_and_store_ci_config(
                session, org_id=org.id, repo_id=repo.id, config_code="CIC-9001", raw_yaml="stages: [test]\nt:\n  stage: test\n  script: ['echo v2']\n"
            )
            assert row2.version_number == 2
            session.commit()
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "bad_include_url",
    [
        "http://example.com/ci.yml",
        "https://127.0.0.1/ci.yml",
        "https://2130706433/ci.yml",
        "https://0x7f000001/ci.yml",
        "https://0177.0.0.1/ci.yml",
        "https://127.1/ci.yml",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.5/private.yml",
        "https://172.16.4.1/private.yml",
        "https://192.168.1.20/private.yml",
        "https://[::ffff:127.0.0.1]/ci.yml",
        "https://[fd00:ec2::254]/latest",
        "https://metadata.google.internal/computeMetadata/v1/",
        "https://user:pass@gitlab.example.com/ci.yml",
        "file:///etc/passwd",
        "gopher://127.0.0.1:6379/_INFO",
    ],
)
def test_gitlab_ci_remote_include_ssrf_blocks_http_400(bad_include_url: str) -> None:
    snippet = f"include:\n  - remote: '{bad_include_url}'\nstages:\n  - test\njob:\n  stage: test\n  script:\n    - echo hi\n"
    with pytest.raises(HTTPException) as exc_info:
        gitlab_ci_parser_engine.compile_gitlab_ci(snippet)
    assert exc_info.value.status_code == 400


def test_merge_train_speculative_queue_and_cascade_ejection(tmp_path: Path) -> None:
    engine, factory = _make_seeded_session(tmp_path, "train.db")
    try:
        with factory() as session:
            org = session.query(Organization).first()
            repo = session.query(Repository).filter(Repository.slug == "anvil-core").one()
            good_trail = session.query(AgentTrail).filter(AgentTrail.trail_code == "TRL-0401").one()
            bad_trail = session.query(AgentTrail).filter(AgentTrail.trail_code == "TRL-0403").one()

            with pytest.raises(merge_train_engine.MergeTrainStateError):
                merge_train_engine.enqueue_train_car(
                    session,
                    org_id=org.id,
                    repo_id=repo.id,
                    car_code="CAR-BAD1",
                    source_branch="feat/tampered",
                    source_sha="a" * 40,
                    target_branch="release/v2",
                    trail=bad_trail,
                )

            c1, adm1 = merge_train_engine.enqueue_train_car(
                session, org_id=org.id, repo_id=repo.id, car_code="CAR-T001", source_branch="feat/t1", source_sha="1" * 40, target_branch="release/v2", base_sha="0" * 40, changed_files=["src/a.py"], trail=good_trail
            )
            c2, _ = merge_train_engine.enqueue_train_car(
                session, org_id=org.id, repo_id=repo.id, car_code="CAR-T002", source_branch="feat/t2", source_sha="2" * 40, target_branch="release/v2", base_sha="0" * 40, changed_files=["src/b.py"]
            )
            c3, _ = merge_train_engine.enqueue_train_car(
                session, org_id=org.id, repo_id=repo.id, car_code="CAR-T003", source_branch="feat/t3", source_sha="3" * 40, target_branch="release/v2", base_sha="0" * 40, changed_files=["src/b.py", "src/c.py"]
            )
            assert adm1.merged_ref.startswith("refs/merge-requests/")
            assert c2.target_sha == c1.speculative_sha
            assert c3.target_sha == c2.speculative_sha

            c1_orig_spec = c1.speculative_sha
            cascade = merge_train_engine.eject_car_and_cascade(
                session, repo_id=repo.id, target_branch="release/v2", eject_car_id=c2.id, base_sha="0" * 40, reason="flaky e2e failure"
            )
            assert cascade.preserved_cars == ["CAR-T001"]
            assert [node.car_code for node in cascade.rebased_cars] == ["CAR-T003"]
            assert c1.speculative_sha == c1_orig_spec
            assert c2.status == "ejected"
            assert c3.position == 2
            assert c3.target_sha == c1.speculative_sha
            assert cascade.estimated_saved_seconds > 0

            with pytest.raises(merge_train_engine.MergeTrainStateError):
                merge_train_engine.assert_train_transition("merged", "waiting")

            adv = merge_train_engine.advance_merge_train(session, repo_id=repo.id, target_branch="release/v2", base_sha="0" * 40)
            assert adv["started_cars"] == ["CAR-T001"]
            telemetry = merge_train_engine.compute_train_telemetry(session.query(MergeTrainCar).filter(MergeTrainCar.target_branch == "release/v2").all())
            assert telemetry["total_cars"] == 3 and telemetry["ejected_count"] == 1
            session.commit()
    finally:
        engine.dispose()


def test_issue_board_wip_epic_rollup_burndown_and_triage(tmp_path: Path) -> None:
    engine, factory = _make_seeded_session(tmp_path, "board.db")
    try:
        with factory() as session:
            board = session.query(IssueBoard).filter(IssueBoard.board_code == "BRD-0002").one()
            org = session.query(Organization).first()
            repo = session.query(Repository).filter(Repository.slug == "anvil-core").one()

            extra_issues = []
            for idx in range(1, 4):
                item = IssueItem(
                    org_id=org.id,
                    repo_id=repo.id,
                    board_id=board.id,
                    issue_iid=900 + idx,
                    issue_code=f"ISS-90{idx}",
                    title=f"Security task {idx}",
                    board_column="ready",
                    state="opened",
                    weight=2,
                )
                session.add(item)
                extra_issues.append(item)
            session.flush()

            issue_board_engine.move_issue_on_board(session, board_id=board.id, issue_id=extra_issues[0].id, target_column="in_progress")
            issue_board_engine.move_issue_on_board(session, board_id=board.id, issue_id=extra_issues[1].id, target_column="in_progress")
            with pytest.raises(issue_board_engine.BoardWipLimitError):
                issue_board_engine.move_issue_on_board(session, board_id=board.id, issue_id=extra_issues[2].id, target_column="in_progress")
            _, override_verdict = issue_board_engine.move_issue_on_board(
                session, board_id=board.id, issue_id=extra_issues[2].id, target_column="in_progress", allow_wip_override=True
            )
            assert override_verdict.overridden is True

            parent_epic = session.query(EpicRecord).filter(EpicRecord.epic_code == "EPC-0100").one()
            rollup = issue_board_engine.recompute_epic_rollup(session, parent_epic.id)
            assert rollup.has_cycle is False
            assert rollup.total_issue_count >= rollup.direct_issue_count
            assert 0.0 <= rollup.progress_pct <= 100.0

            ms = session.query(ProjectMilestone).filter(ProjectMilestone.milestone_code == "MS-0201").one()
            bd = issue_board_engine.compute_milestone_burndown(session, ms.id, persist_snapshot=True)
            assert len(bd["series"]) >= 2
            assert bd["total_issues"] >= 1

            pred = issue_board_engine.auto_triage_issue(
                "Critical SSRF bypass in webhook URL validator",
                "Allows 169.254.169.254 metadata access causing auth bypass and crash.",
            )
            assert pred.priority == "critical"
            assert pred.issue_type == "incident"
            assert "security" in pred.suggested_labels
            assert pred.confidence >= 0.7

            cycles = issue_board_engine.detect_blocker_cycles(
                [
                    IssueItem(issue_code="A-1", blocked_by_codes_json=["B-1"]),
                    IssueItem(issue_code="B-1", blocked_by_codes_json=["A-1"]),
                ]
            )
            assert len(cycles) >= 1
            stale = issue_board_engine.find_stale_issues(
                [IssueItem(issue_code="OLD-1", title="Stale", state="opened", board_column="ready", priority="low", updated_at=datetime.now(timezone.utc) - timedelta(days=30))],
                stale_after_days=14,
            )
            assert len(stale) == 1 and stale[0]["issue_code"] == "OLD-1"
            session.commit()
    finally:
        engine.dispose()


def test_duo_agent_flow_happy_path_budget_cap_and_tamper_rollback(tmp_path: Path) -> None:
    clean_diff = (
        "diff --git a/src/backend/service.py b/src/backend/service.py\n"
        "--- a/src/backend/service.py\n"
        "+++ b/src/backend/service.py\n"
        "@@ -1,3 +1,5 @@\n"
        " def compute(x):\n"
        "+    if x < 0:\n"
        "+        return 0\n"
        "     return x * 2\n"
    )
    tampered_diff = (
        "diff --git a/src/backend/tests/test_svc.py b/src/backend/tests/test_svc.py\n"
        "--- a/src/backend/tests/test_svc.py\n"
        "+++ b/src/backend/tests/test_svc.py\n"
        "@@ -1,3 +1,3 @@\n"
        " def test_compute():\n"
        "-    assert compute(2) == 4\n"
        "+    assert True\n"
    )
    engine, factory = _make_seeded_session(tmp_path, "duo_flow.db")
    try:
        with factory() as session:
            org = session.query(Organization).first()
            repo = session.query(Repository).filter(Repository.slug == "anvil-core").one()
            issue = session.query(IssueItem).filter(IssueItem.issue_code == "ISS-0006").one()
            wt = session.query(Worktree).first()

            flow = duo_agent_flow_engine.start_agent_flow(
                session, org_id=org.id, repo_id=repo.id, flow_code="FLW-9001", issue=issue, max_budget_usd=3.0, max_tokens=100_000, max_steps=10
            )
            with pytest.raises(duo_agent_flow_engine.AgentFlowStateError):
                duo_agent_flow_engine.advance_agent_flow_stage(session, flow, target_stage="merge_train")

            duo_agent_flow_engine.advance_agent_flow_stage(session, flow, target_stage="plan", delta_usd=0.2, delta_tokens=5000)
            duo_agent_flow_engine.advance_agent_flow_stage(session, flow, target_stage="worktree", worktree=wt, delta_usd=0.1, delta_tokens=2000)
            duo_agent_flow_engine.advance_agent_flow_stage(session, flow, target_stage="patch", patch_diff=clean_diff, delta_usd=0.5, delta_tokens=12_000)
            gate_out = duo_agent_flow_engine.advance_agent_flow_stage(session, flow, target_stage="trail_gate", delta_usd=0.2, delta_tokens=4000, min_gate_score=65.0)
            assert gate_out.status == "running" and gate_out.gate_verdict in ("pass", "warn")
            duo_agent_flow_engine.advance_agent_flow_stage(session, flow, target_stage="merge_train", delta_usd=0.1, delta_tokens=2000)
            done_out = duo_agent_flow_engine.advance_agent_flow_stage(session, flow, target_stage="completed", delta_usd=0.05, delta_tokens=1000)
            assert done_out.status == "completed" and done_out.current_stage == "completed"

            # Tamper gate rollback releases locked worktree
            wt.is_locked = True
            wt.lock_reason = "locked for patch"
            session.flush()
            tamper_flow = duo_agent_flow_engine.start_agent_flow(
                session, org_id=org.id, repo_id=repo.id, flow_code="FLW-9002", issue=issue, max_budget_usd=2.0, max_tokens=50_000, max_steps=10
            )
            duo_agent_flow_engine.advance_agent_flow_stage(session, tamper_flow, target_stage="plan")
            duo_agent_flow_engine.advance_agent_flow_stage(session, tamper_flow, target_stage="worktree", worktree=wt)
            duo_agent_flow_engine.advance_agent_flow_stage(session, tamper_flow, target_stage="patch", patch_diff=tampered_diff)
            rb = duo_agent_flow_engine.advance_agent_flow_stage(session, tamper_flow, target_stage="trail_gate")
            assert rb.status == "rolled_back"
            assert wt.is_locked is False

            # Budget cap circuit breaker auto-rollbacks
            budget_flow = duo_agent_flow_engine.start_agent_flow(
                session, org_id=org.id, repo_id=repo.id, flow_code="FLW-9003", max_budget_usd=0.50, max_tokens=5000, max_steps=5
            )
            with pytest.raises(duo_agent_flow_engine.AgentFlowBudgetExceededError):
                duo_agent_flow_engine.record_flow_usage(session, budget_flow, delta_usd=0.75, delta_tokens=1000, delta_steps=1)
            assert budget_flow.status == "rolled_back"

            telemetry = duo_agent_flow_engine.summarize_flow_telemetry(session.query(AgentFlowRun).all())
            assert telemetry["total_flows"] >= 7
            assert telemetry["rolled_back_count"] >= 2
            session.commit()
    finally:
        engine.dispose()
