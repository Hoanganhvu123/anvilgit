"""Idempotent demo dataset seeder for all 10 AnvilGit v2.0.0 GitLab-parity ORM tables."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.gitlab_ci_parser_engine import compile_gitlab_ci
from anvilgit_base.api.utils.engines.merge_train_engine import (
    compute_speculative_sha,
    synthesize_train_ref,
)
from anvilgit_base.db.models import (
    AgentFlowRun,
    AgentSession,
    AgentTrail,
    CodeSnippet,
    ContainerHelmArtifact,
    EpicRecord,
    GitLabCiConfig,
    IssueBoard,
    IssueItem,
    MergeBatch,
    MergeTrainCar,
    Organization,
    PipelineRun,
    ProjectMilestone,
    Repository,
    User,
    WikiPage,
    Worktree,
)
from anvilgit_base.db.models_gitlab import (
    collect_gitlab_row_counts,
    compute_content_digest,
    compute_progress_percentage,
    compute_snippet_metrics,
    compute_wiki_word_count,
    normalize_wiki_slug,
)

GITLAB_SEED_NS = uuid.UUID("9c4d7e10-81bc-4a2e-a3d5-2b7f88c90200")


def _gl_det_id(tag: str) -> str:
    return str(uuid.uuid5(GITLAB_SEED_NS, tag))


def _gl_sha1(tag: str) -> str:
    return hashlib.sha1(tag.encode("utf-8"), usedforsecurity=False).hexdigest()


def _gl_sha256(tag: str) -> str:
    return hashlib.sha256(tag.encode("utf-8")).hexdigest()


def upsert_by_id(session: Session, model: type[Any], obj_id: str, **fields: Any) -> tuple[Any, bool]:
    """Fetch ORM entity by primary key or stage a new instance for flush."""
    existing = session.get(model, obj_id)
    if existing is not None:
        return existing, False
    instance = model(id=obj_id, **fields)
    session.add(instance)
    return instance, True


_gl_upsert = upsert_by_id


def _sample_ci_full_yaml() -> str:
    return (
        "stages:\n"
        "  - lint\n"
        "  - test\n"
        "  - build\n"
        "  - deploy\n"
        "variables:\n"
        "  PYTHON_VERSION: '3.12'\n"
        "  PIP_CACHE_DIR: '.cache/pip'\n"
        ".python_base:\n"
        "  image: python:3.12-slim\n"
        "  cache:\n"
        "    key: pip-$CI_COMMIT_REF_SLUG\n"
        "    paths:\n"
        "      - .cache/pip\n"
        "    policy: pull-push\n"
        "lint_ruff:\n"
        "  extends: .python_base\n"
        "  stage: lint\n"
        "  script:\n"
        "    - ruff check src\n"
        "unit_pytest:\n"
        "  extends: .python_base\n"
        "  stage: test\n"
        "  needs:\n"
        "    - lint_ruff\n"
        "  script:\n"
        "    - pytest --import-mode=importlib\n"
        "  artifacts:\n"
        "    when: always\n"
        "    expire_in: 14 days\n"
        "    paths:\n"
        "      - reports/junit.xml\n"
        "build_wheel:\n"
        "  extends: .python_base\n"
        "  stage: build\n"
        "  needs:\n"
        "    - unit_pytest\n"
        "  script:\n"
        "    - python -m build\n"
        "  rules:\n"
        "    - if: $CI_COMMIT_BRANCH == 'main'\n"
        "deploy_staging:\n"
        "  stage: deploy\n"
        "  needs:\n"
        "    - build_wheel\n"
        "  script:\n"
        "    - helm upgrade --install anvilgit charts/anvilgit\n"
        "  rules:\n"
        "    - if: $CI_COMMIT_BRANCH == 'main'\n"
        "      when: manual\n"
    )


def _sample_ci_security_yaml() -> str:
    return (
        "include:\n"
        "  - template: Security/SAST.gitlab-ci.yml\n"
        "  - template: Security/Secret-Detection.gitlab-ci.yml\n"
        "stages:\n"
        "  - test\n"
        "  - verify\n"
        "matrix_verify:\n"
        "  stage: verify\n"
        "  parallel:\n"
        "    matrix:\n"
        "      - PY_VER: ['3.11', '3.12']\n"
        "        DB_MODE: ['sqlite']\n"
        "  script:\n"
        "    - pytest src/backend/tests/unit/test_git_core.py\n"
    )


def _sample_ci_stack_yaml() -> str:
    return (
        "stages:\n"
        "  - check\n"
        "  - gate\n"
        "stack_lint:\n"
        "  stage: check\n"
        "  script:\n"
        "    - ruff check src/backend/base\n"
        "trail_gate_eval:\n"
        "  stage: gate\n"
        "  needs:\n"
        "    - stack_lint\n"
        "  script:\n"
        "    - anvilgit gate evaluate --strict\n"
        "  rules:\n"
        "    - if: $CI_PIPELINE_SOURCE == 'merge_request_event'\n"
        "    - if: $CI_COMMIT_BRANCH == 'main'\n"
    )


def _seed_epics(
    session: Session,
    org: Organization,
    repos: dict[str, Repository],
    admin: User,
    now: datetime,
) -> dict[str, EpicRecord]:
    specs = [
        ("EPC-0100", None, "anvil-core", "AnvilGit v2.0 GitLab-Parity Platform", "Deliver full planning, CI YAML, Merge Trains, Wiki, Snippets, OCI/Helm, and Duo Agent Flows.", "in_progress", "#2563eb", ["v2.0", "gitlab-parity"], 21, 8, 6, 2, -21, 14),
        ("EPC-0101", "EPC-0100", "anvil-core", "Merge Train & Speculative CI Engine", "Replace serial queues with speculative pipeline refs and selective downstream cascade rebase.", "in_progress", "#7c3aed", ["merge-train", "ci/cd"], 11, 5, 3, 1, -14, 7),
        ("EPC-0102", "EPC-0100", "forge-ui", "Issue Boards, Wiki & Duo Flow Workbench", "Expose Kanban WIP guards, burndown charts, wiki canonical slugs, and autonomous flow telemetry.", "open", "#059669", ["frontend", "duo-flows"], 10, 3, 3, 1, -7, 21),
    ]
    created: dict[str, EpicRecord] = {}
    for code, parent_code, rslug, title, desc, st, color, labels, wt, wc, ic, cc, start_d, due_d in specs:
        ep, _ = _gl_upsert(
            session,
            EpicRecord,
            _gl_det_id(f"epic:{code}"),
            org_id=org.id,
            repo_id=repos[rslug].id if rslug in repos else None,
            parent_epic_id=created[parent_code].id if parent_code else None,
            epic_code=code,
            title=title,
            description=desc,
            status=st,
            color_hex=color,
            labels_json=labels,
            weight_total=wt,
            completed_weight=wc,
            issue_count=ic,
            closed_issue_count=cc,
            progress_pct=compute_progress_percentage(wc, wt),
            confidential=False,
            author_id=admin.id,
            start_date=now + timedelta(days=start_d),
            due_date=now + timedelta(days=due_d),
            metadata_json={"quarter": "2026-Q4", "target_release": "v2.0.0"},
        )
        session.flush()
        created[code] = ep
    return created


def _seed_milestones_and_boards(
    session: Session,
    org: Organization,
    repos: dict[str, Repository],
    admin: User,
    now: datetime,
) -> tuple[dict[str, ProjectMilestone], dict[str, IssueBoard]]:
    core = repos["anvil-core"]
    ui = repos["forge-ui"]
    ci_repo = repos.get("ci-kernel", core)

    snapshot_active = [
        {"day": 0, "date": (now - timedelta(days=7)).date().isoformat(), "ideal_remaining_weight": 21.0, "actual_remaining_weight": 21.0},
        {"day": 3, "date": (now - timedelta(days=4)).date().isoformat(), "ideal_remaining_weight": 15.0, "actual_remaining_weight": 16.0},
        {"day": 7, "date": now.date().isoformat(), "ideal_remaining_weight": 10.5, "actual_remaining_weight": 11.0},
    ]
    ms_defs = [
        ("MS-0201", core, "Sprint 24: GitLab Core Parity", "ORM schema, Alembic 0002, CI parser, and Merge Train engine", "active", -7, 7, 6, 2, 16, 6, snapshot_active),
        ("MS-0202", ui, "Sprint 25: Boards & Wiki UX", "Kanban WIP enforcement, Epic rollup panel, and Wiki slug routing", "active", -5, 9, 4, 1, 10, 2, snapshot_active),
        ("MS-0203", ci_repo, "Sprint 26: Container & Helm GA", "OCI registry hardening, cosign attestations, and SBOM verification", "planned", 7, 21, 2, 0, 5, 0, []),
    ]
    milestones: dict[str, ProjectMilestone] = {}
    for code, repo, title, desc, state, start_d, due_d, tot_i, cls_i, tot_w, cmp_w, snap in ms_defs:
        ms, _ = _gl_upsert(
            session,
            ProjectMilestone,
            _gl_det_id(f"milestone:{code}"),
            org_id=org.id,
            repo_id=repo.id,
            milestone_code=code,
            title=title,
            description=desc,
            state=state,
            start_date=now + timedelta(days=start_d),
            due_date=now + timedelta(days=due_d),
            total_issues=tot_i,
            closed_issues=cls_i,
            total_weight=tot_w,
            completed_weight=cmp_w,
            burndown_snapshot_json=snap,
            owner_id=admin.id,
        )
        session.flush()
        milestones[code] = ms

    board_defs = [
        ("BRD-0001", core, milestones["MS-0201"], "Core Engineering Kanban", "Default execution board with strict WIP caps", ["backlog", "ready", "in_progress", "in_review", "blocked", "done"], {"in_progress": 3, "in_review": 2}, [], True),
        ("BRD-0002", core, milestones["MS-0201"], "Security & SSRF Triage", "Focused triage board for SSRF, tamper, and secret findings", ["backlog", "ready", "in_progress", "in_review", "done"], {"in_progress": 2}, ["security"], False),
        ("BRD-0003", ui, milestones["MS-0202"], "Frontend Sprint Board", "UI board tracking React 19 workbench parity features", ["backlog", "ready", "in_progress", "in_review", "done"], {"in_progress": 3}, ["frontend"], True),
    ]
    boards: dict[str, IssueBoard] = {}
    for code, repo, ms, name, desc, cols, wips, lfilter, is_def in board_defs:
        brd, _ = _gl_upsert(
            session,
            IssueBoard,
            _gl_det_id(f"board:{code}"),
            org_id=org.id,
            repo_id=repo.id,
            milestone_id=ms.id,
            board_code=code,
            name=name,
            description=desc,
            columns_json=cols,
            wip_limits_json=wips,
            labels_filter_json=lfilter,
            sort_order="priority_desc",
            is_default=is_def,
            created_by=admin.id,
        )
        session.flush()
        boards[code] = brd
    return milestones, boards


def _seed_issues(
    session: Session,
    org: Organization,
    repos: dict[str, Repository],
    users: dict[str, User],
    epics: dict[str, EpicRecord],
    milestones: dict[str, ProjectMilestone],
    boards: dict[str, IssueBoard],
    trails: dict[str, AgentTrail],
    worktree: Worktree | None,
    now: datetime,
) -> dict[str, IssueItem]:
    core = repos["anvil-core"]
    ui = repos["forge-ui"]
    ci_repo = repos.get("ci-kernel", core)
    admin = users["admin"]
    reviewer = users["reviewer"]
    agent = users["agent"]

    issue_specs = [
        (1, "ISS-0001", core, "BRD-0001", "EPC-0101", "MS-0201", "Add SSRF guard for remote .gitlab-ci.yml includes", "Reject RFC1918, loopback, metadata, hex/octal IPv4, and non-HTTPS remote include URLs with HTTP 400.", "incident", "closed", "done", "critical", "critical", 3, ["security", "ci/cd"], admin, "TRL-0401", 0.94, "High-signal SSRF and CI/CD security issue", [], -10, -2),
        (2, "ISS-0002", core, "BRD-0001", "EPC-0101", "MS-0201", "Implement speculative Merge Train cascade rebase", "When car k fails CI, preserve upstream cars and selectively rebase downstream speculative refs.", "objective", "closed", "done", "high", "medium", 3, ["merge-train", "backend"], reviewer, "TRL-0402", 0.89, "Core merge train architecture milestone", [], -9, -1),
        (3, "ISS-0003", core, "BRD-0001", "EPC-0101", "MS-0201", "Parse parallel:matrix and extends in GitLab CI compiler", "Support Cartesian job expansion capped at 128 variants plus cycle-safe extends resolution.", "task", "in_review", "in_review", "high", "medium", 5, ["ci/cd", "backend"], agent, "TRL-0402", 0.84, "CI YAML matrix and inheritance task", ["ISS-0001"], -6, None),
        (4, "ISS-0004", core, "BRD-0001", "EPC-0100", "MS-0201", "Add Alembic 0002 migration for 10 GitLab-parity tables", "Ensure SQLite batch_alter_table round-trip passes upgrade/downgrade base/head cleanly.", "task", "in_progress", "in_progress", "high", "medium", 3, ["database", "ci/cd"], admin, None, 0.82, "Migration matched infra/alembic rule", [], -5, None),
        (5, "ISS-0005", core, "BRD-0002", "EPC-0100", "MS-0201", "Block assertion tamper in Duo Agent Flow trail_gate", "Force deterministic rollback and release locked worktree when agent drops assertions.", "incident", "blocked", "blocked", "critical", "high", 2, ["security", "ai-agent"], reviewer, "TRL-0403", 0.92, "Tamper security guard issue", ["ISS-0004"], -4, None),
        (6, "ISS-0006", core, "BRD-0001", "EPC-0101", "MS-0201", "Expose Merge Train queue depth telemetry metric", "Track p50/p95 car duration, ejection rate, and conflict ratio across target branches.", "issue", "opened", "ready", "medium", "low", 2, ["merge-train", "observability"], agent, None, 0.74, "Telemetry enhancement for train ops", [], -3, None),
        (7, "ISS-0007", ui, "BRD-0003", "EPC-0102", "MS-0202", "Build Kanban Board WIP limit warning banner", "Render live column occupancy ratio and override prompt when moving card past WIP cap.", "issue", "closed", "done", "medium", "low", 2, ["frontend", "ux"], reviewer, "TRL-0412", 0.81, "Frontend UX Kanban indicator", [], -8, -1),
        (8, "ISS-0008", ui, "BRD-0003", "EPC-0102", "MS-0202", "Add Milestone Burndown SVG chart component", "Plot ideal linear burn vs actual remaining weight with scope-creep delta callout.", "issue", "in_progress", "in_progress", "high", "medium", 3, ["frontend", "analytics"], agent, None, 0.79, "UI analytics burndown visualization", [], -4, None),
        (9, "ISS-0009", ui, "BRD-0003", "EPC-0102", "MS-0202", "Implement Wiki canonical slug redirect toast", "Resolve alias_slugs_json transparently and show redirect banner pointing to canonical slug.", "task", "opened", "ready", "medium", "low", 2, ["frontend", "wiki"], admin, None, 0.71, "Wiki navigation parity", [], -2, None),
        (10, "ISS-0010", ui, "BRD-0003", "EPC-0102", "MS-0202", "Create Duo Agent Flow timeline drawer", "Visualize stage_history_json, Decimal budget utilization bar, and rollback checkpoint ref.", "objective", "opened", "backlog", "high", "medium", 3, ["frontend", "ai-agent"], None, None, 0.86, "Duo agent flow interactive monitor", ["ISS-0005"], -1, None),
        (11, "ISS-0011", ci_repo, "BRD-0001", "EPC-0100", "MS-0203", "Sign OCI container images with cosign attestations", "Reject unsigned production deployments and attach SPDX SBOM URI to manifest.", "task", "opened", "ready", "high", "high", 3, ["security", "registry"], admin, None, 0.88, "Supply chain signing milestone", [], -2, None),
        (12, "ISS-0012", ci_repo, "BRD-0001", "EPC-0100", "MS-0203", "Add Helm chart version immutability check", "Prevent overwriting published chart tag digest unless org admin override is logged.", "issue", "opened", "backlog", "medium", "medium", 2, ["registry", "helm"], None, None, 0.73, "Helm registry integrity guard", [], -1, None),
    ]
    created: dict[str, IssueItem] = {}
    for iid, code, repo, bcode, ecode, mcode, title, desc, itype, state, col, prio, sev, wt, labels, assignee, tr_code, conf, rat, blockers, crt_d, cls_d in issue_specs:
        tr = trails.get(tr_code) if tr_code else None
        item, _ = _gl_upsert(
            session,
            IssueItem,
            _gl_det_id(f"issue:{code}"),
            org_id=org.id,
            repo_id=repo.id,
            board_id=boards[bcode].id,
            epic_id=epics[ecode].id,
            milestone_id=milestones[mcode].id,
            linked_trail_id=tr.id if tr else None,
            worktree_id=worktree.id if (worktree and code in {"ISS-0003", "ISS-0004"}) else None,
            issue_iid=iid,
            issue_code=code,
            title=title,
            description=desc,
            issue_type=itype,
            state=state,
            board_column=col,
            priority=prio,
            severity=sev,
            weight=wt,
            labels_json=labels,
            confidential=(code == "ISS-0005"),
            author_id=admin.id,
            assignee_id=assignee.id if assignee else None,
            triage_confidence=conf,
            triage_rationale=rat,
            time_estimate_sec=wt * 7200,
            time_spent_sec=(wt * 6000) if state == "closed" else (wt * 1800 if state == "in_progress" else 0),
            discussion_count=2 if state != "opened" else 0,
            upvotes=iid % 5 + 1,
            blocked_by_codes_json=blockers,
            due_date=now + timedelta(days=7 if state != "closed" else -1),
            closed_at=(now + timedelta(days=cls_d)) if cls_d is not None else None,
            created_at=now + timedelta(days=crt_d),
        )
        created[code] = item
    session.flush()
    return created


def _seed_merge_train_and_ci(
    session: Session,
    org: Organization,
    repos: dict[str, Repository],
    users: dict[str, User],
    trails: dict[str, AgentTrail],
    batch: MergeBatch | None,
    pipeline: PipelineRun | None,
    worktree: Worktree | None,
    now: datetime,
) -> dict[str, MergeTrainCar]:
    core = repos["anvil-core"]
    admin = users["admin"]
    base_sha = _gl_sha1("anvil-core:main:base")
    car_defs = [
        ("CAR-0001", "feat/pkt-line-v2", "TRL-0401", 1, "merged", ["src/git_core/pkt_line.py"], False, False, "", 54.2, -55, -50),
        ("CAR-0002", "feat/hook-tamper-guard", "TRL-0402", 2, "running", ["src/git_core/hook_guard.py"], False, False, "", 38.5, -28, None),
        ("CAR-0003", "fix/invoice-rounding", "TRL-0403", 3, "ejected", ["src/billing/invoice.py", "tests/test_invoice.py"], False, True, "Trail Gate blocked: 3 assertion tamper finding(s)", 19.0, -24, -18),
        ("CAR-0004", "feat/gitlab-ci-matrix", "TRL-0402", 3, "waiting", ["src/backend/base/src/anvilgit_base/api/utils/engines/gitlab_ci_parser_engine.py"], True, False, "", 0.0, -14, None),
        ("CAR-0005", "feat/wiki-canonical-slugs", None, 4, "waiting", ["src/backend/base/src/anvilgit_base/db/models_gitlab.py"], False, False, "", 0.0, -10, None),
    ]
    cars: dict[str, MergeTrainCar] = {}
    running_parent = base_sha
    for code, sbranch, tr_code, pos, st, files, reb, conf, ej, dur, enq_m, cmp_m in car_defs:
        src_sha = _gl_sha1(f"car-src:{code}")
        spec_sha = compute_speculative_sha(running_parent, src_sha, "main", pos)
        tr = trails.get(tr_code) if tr_code else None
        car, _ = _gl_upsert(
            session,
            MergeTrainCar,
            _gl_det_id(f"train-car:{code}"),
            org_id=org.id,
            repo_id=core.id,
            trail_id=tr.id if tr else None,
            batch_id=batch.id if batch else None,
            pipeline_run_id=pipeline.id if (pipeline and pos <= 2) else None,
            worktree_id=worktree.id if (worktree and pos == 2) else None,
            author_id=admin.id,
            car_code=code,
            target_branch="main",
            source_branch=sbranch,
            source_sha=src_sha,
            target_sha=running_parent,
            speculative_sha=spec_sha,
            merged_ref=synthesize_train_ref("main", code, pos),
            position=pos,
            status=st,
            changed_files_json=files,
            auto_merge_enabled=True,
            rebase_required=reb,
            conflict_detected=conf,
            eject_reason=ej,
            duration_seconds=dur,
            enqueued_at=now + timedelta(minutes=enq_m),
            started_at=(now + timedelta(minutes=enq_m + 2)) if st in ("merged", "running", "ejected") else None,
            completed_at=(now + timedelta(minutes=cmp_m)) if cmp_m is not None else None,
        )
        cars[code] = car
        if st != "ejected":
            running_parent = spec_sha
    session.flush()

    ci_defs = [
        ("CIC-0001", core, "main", ".gitlab-ci.yml", _sample_ci_full_yaml(), 2),
        ("CIC-0002", core, "security/hardening", ".gitlab/security-ci.yml", _sample_ci_security_yaml(), 1),
        ("CIC-0003", repos["forge-ui"], "stack/03-api", ".gitlab-ci.yml", _sample_ci_stack_yaml(), 1),
    ]
    for code, repo, ref, fpath, raw_yml, ver in ci_defs:
        compiled = compile_gitlab_ci(raw_yml, context_vars={"CI_COMMIT_BRANCH": ref})
        _gl_upsert(
            session,
            GitLabCiConfig,
            _gl_det_id(f"ciconfig:{code}"),
            org_id=org.id,
            repo_id=repo.id,
            pipeline_run_id=pipeline.id if (pipeline and code == "CIC-0001") else None,
            created_by=admin.id,
            config_code=code,
            ref_name=ref,
            file_path=fpath,
            raw_yaml=raw_yml,
            content_sha256=compiled.content_sha256,
            stages_json=compiled.stages,
            variables_json=compiled.variables,
            includes_json=compiled.includes,
            compiled_dag_json=compiled.to_dict(),
            validation_status=compiled.validation_status,
            validation_errors_json=compiled.errors,
            validation_warnings_json=compiled.warnings,
            include_count=len(compiled.includes),
            job_count=len(compiled.jobs),
            version_number=ver,
            is_active=True,
        )
    session.flush()
    return cars


def _seed_wiki_snippets_artifacts(
    session: Session,
    org: Organization,
    repos: dict[str, Repository],
    users: dict[str, User],
    pipeline: PipelineRun | None,
    now: datetime,
) -> None:
    core = repos["anvil-core"]
    ui = repos["forge-ui"]
    ci_repo = repos.get("ci-kernel", core)
    admin = users["admin"]
    reviewer = users["reviewer"]

    wiki_defs = [
        (core, "home", ["index", "welcome"], "AnvilGit v2.0 Home", None, True, "# AnvilGit v2.0\n\nAgent-native Git forge with deterministic Trail Gates, GitLab CI YAML compilation, speculative Merge Trains, and Duo Agent Flows."),
        (core, "architecture/overview", ["arch-overview"], "Architecture Overview", "home", False, "# Architecture Overview\n\n48 SQLAlchemy 2.0 ORM tables backed by Alembic 0001/0002, zero-dependency Smart HTTP CGI bridge, and 12 domain computation engines."),
        (core, "runbooks/merge-trains", ["merge-train-guide"], "Merge Train Runbook", "architecture/overview", False, "# Merge Train Runbook\n\nCars board `refs/merge-requests/{iid}/train-*`. Failing cars eject cleanly while preserving upstream speculative pipelines."),
        (core, "ci-cd/gitlab-ci-reference", ["ci-yaml-ref"], "GitLab CI YAML Reference", "home", False, "# GitLab CI YAML Reference\n\nSupports stages, needs DAG, extends, anchors, rules, parallel:matrix, and SSRF-hardened remote include validation."),
        (ui, "duo-flows/playbook", ["agent-flow-playbook"], "Duo Agent Flow Playbook", None, True, "# Duo Agent Flow Playbook\n\nSix-stage state machine: issue -> plan -> worktree -> patch -> trail_gate -> merge_train with exact Decimal budget circuit breakers."),
    ]
    for repo, raw_slug, aliases, title, parent_slug, is_home, body in wiki_defs:
        canon = normalize_wiki_slug(raw_slug)
        _gl_upsert(
            session,
            WikiPage,
            _gl_det_id(f"wiki:{repo.slug}:{canon}"),
            org_id=org.id,
            repo_id=repo.id,
            author_id=admin.id,
            last_editor_id=reviewer.id,
            slug=canon,
            canonical_slug=canon,
            alias_slugs_json=[normalize_wiki_slug(a) for a in aliases],
            title=title,
            format="markdown",
            content=body,
            content_sha256=compute_content_digest(body),
            summary=body.splitlines()[-1][:200],
            parent_slug=parent_slug,
            commit_sha=_gl_sha1(f"wiki-commit:{canon}"),
            front_matter_json={"owner": "platform-core", "review_cadence": "monthly"},
            version_number=2 if is_home else 1,
            word_count=compute_wiki_word_count(body),
            is_home=is_home,
            is_archived=False,
        )

    snippet_defs = [
        ("SNP-0001", core, "Compile .gitlab-ci.yml with SSRF Guard", "compile_ci.py", "python", "internal", ["ci/cd", "python"], "from anvilgit_base.api.utils.engines import gitlab_ci_parser_engine\nresult = gitlab_ci_parser_engine.compile_gitlab_ci(raw_yaml)\nprint(result.critical_path)\n"),
        ("SNP-0002", core, "Eject Car & Simulate Cascade Rebase", "eject_car.py", "python", "internal", ["merge-train"], "from anvilgit_base.api.utils.engines import merge_train_engine\nplan = merge_train_engine.simulate_car_ejection_cascade(cars, eject_car_id='CAR-0003', target_branch='main', base_sha=sha, reason='ci_fail')\n"),
        ("SNP-0003", core, "Sample Secure GitLab CI Template", "secure-ci.yml", "yaml", "public", ["template", "security"], "stages:\n  - test\nunit:\n  stage: test\n  script:\n    - pytest --import-mode=importlib\n"),
        ("SNP-0004", ui, "Alembic 2-Step Round-Trip Command", "verify_alembic.ps1", "powershell", "internal", ["database", "qa"], "python -m alembic upgrade head\npython -m alembic downgrade -1\npython -m alembic upgrade head\n"),
        ("SNP-0005", ci_repo, "Cosign Verify OCI Image Digest", "verify_oci.sh", "bash", "public", ["oci", "security"], "#!/usr/bin/env bash\ncosign verify --certificate-identity-regexp='anvilgit' \"$IMAGE_REF\"\n"),
    ]
    for code, repo, title, fname, lang, vis, labels, content in snippet_defs:
        metrics = compute_snippet_metrics(content)
        _gl_upsert(
            session,
            CodeSnippet,
            _gl_det_id(f"snippet:{code}"),
            org_id=org.id,
            repo_id=repo.id,
            author_id=admin.id,
            snippet_code=code,
            title=title,
            description=f"Verified reference snippet {code} for {repo.slug}.",
            file_name=fname,
            language=lang,
            content=content,
            content_sha256=metrics["content_sha256"],
            visibility=vis,
            files_json=[{"file_name": fname, "language": lang, "byte_size": metrics["byte_size"]}],
            labels_json=labels,
            line_count=metrics["line_count"],
            byte_size=metrics["byte_size"],
            fork_count=1 if vis == "public" else 0,
            view_count=18 + metrics["line_count"] * 3,
            secret_flagged=False,
            is_archived=False,
        )

    artifact_defs = [
        ("ART-0001", core, "oci_image", "anvil-labs/anvilgit-api", "v2.0.0", "application/vnd.oci.image.manifest.v1+json", 142_800_000, 9, 0, 0, 1, 4, "cosign_verified", True, 214),
        ("ART-0002", core, "oci_image", "anvil-labs/anvilgit-api", "sha-latest", "application/vnd.oci.image.manifest.v1+json", 143_120_000, 9, 0, 1, 2, 6, "unsigned", False, 48),
        ("ART-0003", ui, "oci_image", "anvil-labs/forge-ui", "v2.0.0", "application/vnd.oci.image.manifest.v1+json", 58_400_000, 5, 0, 0, 0, 2, "cosign_verified", True, 189),
        ("ART-0004", ci_repo, "helm_chart", "anvil-labs/charts/anvilgit", "2.0.0", "application/vnd.cncf.helm.config.v1+json", 42_600, 2, 0, 0, 0, 0, "kms_signed", True, 96),
        ("ART-0005", ci_repo, "helm_chart", "anvil-labs/charts/ci-runner", "2.0.0-rc1", "application/vnd.cncf.helm.config.v1+json", 31_200, 2, 0, 0, 1, 1, "cosign_verified", False, 33),
        ("ART-0006", core, "sbom_bundle", "anvil-labs/sbom/anvilgit-api", "v2.0.0", "application/spdx+json", 612_400, 1, 0, 0, 0, 0, "cosign_verified", True, 72),
    ]
    for code, repo, kind, rpath, tag, mtype, sz, layers, vc, vh, vm, vl, sig, imm, pulls in artifact_defs:
        digest = f"sha256:{_gl_sha256(f'{kind}:{rpath}:{tag}')}"
        _gl_upsert(
            session,
            ContainerHelmArtifact,
            _gl_det_id(f"oci-helm:{code}"),
            org_id=org.id,
            repo_id=repo.id,
            pipeline_run_id=pipeline.id if (pipeline and code in {"ART-0001", "ART-0004"}) else None,
            published_by=admin.id,
            artifact_code=code,
            artifact_kind=kind,
            repository_path=rpath,
            tag=tag,
            digest_sha256=digest,
            media_type=mtype,
            architecture="amd64" if kind == "oci_image" else "noarch",
            os_name="linux" if kind == "oci_image" else "any",
            size_bytes=sz,
            layer_count=layers,
            manifest_json={"schemaVersion": 2, "mediaType": mtype, "digest": digest},
            chart_metadata_json={"apiVersion": "v2", "name": rpath.split("/")[-1], "version": tag} if kind == "helm_chart" else {},
            vuln_critical=vc,
            vuln_high=vh,
            vuln_medium=vm,
            vuln_low=vl,
            signature_status=sig,
            sbom_uri=f"oci://registry.anvilgit.internal/{rpath}:{tag}.spdx.json",
            is_immutable=imm,
            pull_count=pulls,
            expires_at=None if imm else (now + timedelta(days=30)),
            pushed_at=now - timedelta(hours=pulls % 24 + 1),
        )
    session.flush()


def _seed_agent_flows(
    session: Session,
    org: Organization,
    repos: dict[str, Repository],
    users: dict[str, User],
    issues: dict[str, IssueItem],
    trails: dict[str, AgentTrail],
    cars: dict[str, MergeTrainCar],
    worktree: Worktree | None,
    agent_session: AgentSession | None,
    pipeline: PipelineRun | None,
    now: datetime,
) -> None:
    core = repos["anvil-core"]
    ui = repos["forge-ui"]
    admin = users["admin"]
    flow_defs = [
        ("FLW-0001", core, "ISS-0001", "TRL-0401", "CAR-0001", "completed", "completed", "duo/iss-0001-ci-ssrf-guard", 5.0, 1.42, 200_000, 62_400, 24, 6, "refs/heads/main", "", -60, -35),
        ("FLW-0002", core, "ISS-0003", "TRL-0402", "CAR-0004", "trail_gate", "running", "duo/iss-0003-ci-matrix-extends", 5.0, 0.94, 200_000, 41_200, 24, 5, _gl_sha1("chk:FLW-0002"), "", -25, None),
        ("FLW-0003", core, "ISS-0005", "TRL-0403", "CAR-0003", "trail_gate", "rolled_back", "duo/iss-0005-tamper-block", 2.0, 1.68, 120_000, 98_500, 12, 5, _gl_sha1("chk:FLW-0003:base"), "Trail Gate rejected patch: 3 assertion tamper finding(s)", -45, -30),
        ("FLW-0004", ui, "ISS-0008", None, None, "patch", "running", "duo/iss-0008-burndown-svg", 4.0, 0.56, 160_000, 28_100, 20, 4, _gl_sha1("chk:FLW-0004:wt"), "", -18, None),
    ]
    for code, repo, icode, tr_code, c_code, stage, st, branch, max_b, sp_b, max_t, use_t, max_s, use_s, rref, err, st_m, cmp_m in flow_defs:
        iss = issues.get(icode)
        tr = trails.get(tr_code) if tr_code else None
        car = cars.get(c_code) if c_code else None
        _gl_upsert(
            session,
            AgentFlowRun,
            _gl_det_id(f"agent-flow:{code}"),
            org_id=org.id,
            repo_id=repo.id,
            issue_id=iss.id if iss else None,
            trail_id=tr.id if tr else None,
            worktree_id=worktree.id if (worktree and repo.id == core.id) else None,
            session_id=agent_session.id if agent_session else None,
            pipeline_run_id=pipeline.id if (pipeline and code == "FLW-0001") else None,
            merge_train_car_id=car.id if car else None,
            triggered_by=admin.id,
            flow_code=code,
            flow_kind="issue_to_merge_train",
            current_stage=stage,
            status=st,
            branch_name=branch,
            plan_json={"issue_code": icode, "declared_globs": ["src/backend/**", "src/backend/tests/**"], "estimated_tokens": 52_000},
            patch_diff="diff --git a/src/app.py b/src/app.py\n+    return True\n" if stage in ("patch", "trail_gate", "completed") else "",
            stage_history_json=[
                {"from_stage": "none", "to_stage": "issue", "status": "running", "steps_executed": 0, "timestamp": (now + timedelta(minutes=st_m)).isoformat()},
                {"from_stage": "issue", "to_stage": stage, "status": st, "steps_executed": use_s, "timestamp": (now + timedelta(minutes=cmp_m or -5)).isoformat()},
            ],
            checkpoints_json=[
                {"checkpoint_id": f"chk-{code.lower()}-init", "stage": "issue", "rollback_ref": rref, "spent_budget_usd": 0.0},
            ],
            max_budget_usd=max_b,
            spent_budget_usd=sp_b,
            max_tokens=max_t,
            tokens_used=use_t,
            max_steps=max_s,
            steps_executed=use_s,
            rollback_ref=rref,
            error_summary=err,
            started_at=now + timedelta(minutes=st_m),
            completed_at=(now + timedelta(minutes=cmp_m)) if cmp_m is not None else None,
        )
    session.flush()


def seed_gitlab_demo_data(session: Session) -> dict[str, int]:
    """Idempotently populate all 10 GitLab-parity v2.0.0 tables using existing core seed records."""
    now = datetime.now(timezone.utc)
    org = session.query(Organization).filter(Organization.slug == "anvil-labs").one_or_none()
    if org is None:
        raise RuntimeError("Core seed organization 'anvil-labs' must exist before seed_gitlab_demo_data()")

    repos = {r.slug: r for r in session.query(Repository).filter(Repository.org_id == org.id).all()}
    users_by_name = {u.username: u for u in session.query(User).filter(User.org_id == org.id).all()}
    admin = users_by_name["vanceshelby"]
    users = {
        "admin": admin,
        "reviewer": users_by_name.get("elena.rostova", admin),
        "agent": users_by_name.get("claude-coder-01", admin),
    }
    trails = {t.trail_code: t for t in session.query(AgentTrail).all()}
    worktree = session.query(Worktree).first()
    batch = session.query(MergeBatch).first()
    pipeline = session.query(PipelineRun).first()
    agent_session = session.query(AgentSession).first()

    epics = _seed_epics(session, org, repos, admin, now)
    milestones, boards = _seed_milestones_and_boards(session, org, repos, admin, now)
    issues = _seed_issues(session, org, repos, users, epics, milestones, boards, trails, worktree, now)
    cars = _seed_merge_train_and_ci(session, org, repos, users, trails, batch, pipeline, worktree, now)
    _seed_wiki_snippets_artifacts(session, org, repos, users, pipeline, now)
    _seed_agent_flows(session, org, repos, users, issues, trails, cars, worktree, agent_session, pipeline, now)
    session.flush()
    return collect_gitlab_row_counts(session)
