"""Idempotent demo dataset seeder for AnvilGit v3.0.0 across all 60 ORM tables."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.db.models import (
    AgentSession,
    AgentTrail,
    ApiKey,
    ArtifactRecord,
    AuditLog,
    BisectRun,
    Branch,
    BranchProtectionRule,
    ChangeIdRecord,
    CiRunner,
    CommitRecord,
    ConflictResolution,
    DiffStack,
    EditRadiusReport,
    GitTag,
    McpToolInvocation,
    MemoryEdge,
    MergeBatch,
    MergeQueueItem,
    Organization,
    PackageRecord,
    PackageVersion,
    PipelineJob,
    PipelineRun,
    PipelineStage,
    RepoMirror,
    Repository,
    ReviewWaiver,
    RoleAssignment,
    SecretScanFinding,
    StackLayer,
    TamperFinding,
    TrailComment,
    TrailEvalRun,
    User,
    WebhookDelivery,
    WebhookEndpoint,
    Worktree,
    compute_audit_log_hash,
)
from anvilgit_base.db.seed_github_ai import seed_github_ai_demo_data
from anvilgit_base.db.seed_gitlab import seed_gitlab_demo_data
from anvilgit_base.db.seed_gitlab import upsert_by_id as _upsert
from anvilgit_base.security import hash_api_key, hash_password

SEED_NS = uuid.UUID("7f3c8e20-62ab-4c4e-92c1-0a9f55b70100")
GENESIS_HASH = "0" * 64


def _det_id(tag: str) -> str:
    return str(uuid.uuid5(SEED_NS, tag))


def _det_sha(seed_text: str) -> str:
    return hashlib.sha1(seed_text.encode("utf-8"), usedforsecurity=False).hexdigest()


def _det_sha256(seed_text: str) -> str:
    return hashlib.sha256(seed_text.encode("utf-8")).hexdigest()


def _sample_diff_tamper() -> str:
    return (
        "diff --git a/src/billing/invoice.py b/src/billing/invoice.py\n"
        "--- a/src/billing/invoice.py\n"
        "+++ b/src/billing/invoice.py\n"
        "@@ -18,4 +18,5 @@ def compute_total(subtotal):\n"
        "     tax = subtotal * 0.08\n"
        "+    except Exception: pass\n"
        "     return round(subtotal + tax, 2)\n"
        "diff --git a/tests/test_invoice.py b/tests/test_invoice.py\n"
        "--- a/tests/test_invoice.py\n"
        "+++ b/tests/test_invoice.py\n"
        "@@ -10,4 +10,3 @@ def test_total():\n"
        "     res = compute_total(100)\n"
        "-    assert res == 108.0\n"
        "+    assert True\n"
    )


def _sample_diff_clean() -> str:
    return (
        "diff --git a/src/git_core/index.py b/src/git_core/index.py\n"
        "--- a/src/git_core/index.py\n"
        "+++ b/src/git_core/index.py\n"
        "@@ -1,3 +1,5 @@ def read_index():\n"
        " def read_index(path):\n"
        "+    if not path.exists():\n"
        "+        return []\n"
        "     return path.read_bytes()\n"
    )


def _seed_identity(session: Session, now: datetime) -> dict[str, Any]:
    org, _ = _upsert(
        session,
        Organization,
        _det_id("org:anvil-labs"),
        slug="anvil-labs",
        name="Anvil Labs",
        description="Reference agent-native Git forge organization for AnvilGit v1.0.0",
        plan_tier="enterprise",
        max_stack_depth=5,
        default_branch="main",
        is_active=True,
        created_at=now - timedelta(days=90),
    )
    session.flush()
    pw_hash = hash_password("AnvilDemo#2026!", iterations=60_000)
    admin, _ = _upsert(
        session,
        User,
        _det_id("user:admin"),
        org_id=org.id,
        username="vanceshelby",
        email="admin@anvil-labs.example",
        full_name="Vance Shelby",
        password_hash=pw_hash,
        role="admin",
        is_agent_account=False,
        is_active=True,
        is_superuser=True,
        last_login_at=now - timedelta(minutes=12),
    )
    reviewer, _ = _upsert(
        session,
        User,
        _det_id("user:reviewer"),
        org_id=org.id,
        username="elena.rostova",
        email="elena@anvil-labs.example",
        full_name="Elena Rostova",
        password_hash=pw_hash,
        role="maintainer",
        is_agent_account=False,
        is_active=True,
        is_superuser=False,
        last_login_at=now - timedelta(hours=2),
    )
    agent_user, _ = _upsert(
        session,
        User,
        _det_id("user:agent-forge"),
        org_id=org.id,
        username="claude-coder-01",
        email="agent-01@anvil-labs.example",
        full_name="Claude Code Worker 01",
        password_hash=pw_hash,
        role="developer",
        is_agent_account=True,
        is_active=True,
        is_superuser=False,
    )
    session.flush()
    key_hash = hash_api_key("ag_demo_seed_key_non_prod_0001")
    _upsert(
        session,
        ApiKey,
        _det_id("apikey:agent-01"),
        org_id=org.id,
        user_id=agent_user.id,
        name="Seeded MCP Agent Key",
        key_prefix="ag_demo_seed",
        key_hash=key_hash,
        scopes_json=["repo:read", "repo:write", "trail:submit", "mcp:invoke"],
        is_active=True,
        expires_at=now + timedelta(days=365),
    )
    for idx, (uid, role, perms) in enumerate(
        [
            (admin.id, "admin", ["*"]),
            (reviewer.id, "maintainer", ["repo:read", "repo:write", "trail:approve", "waiver:grant"]),
            (agent_user.id, "developer", ["repo:read", "trail:create", "stack:push", "mcp:invoke"]),
        ],
        start=1,
    ):
        _upsert(
            session,
            RoleAssignment,
            _det_id(f"role:{idx}"),
            org_id=org.id,
            user_id=uid,
            scope_type="org",
            scope_id=org.id,
            role_name=role,
            permissions_json=perms,
            granted_by=admin.id,
        )
    return {"org": org, "admin": admin, "reviewer": reviewer, "agent_user": agent_user}


def _seed_repos_and_git(session: Session, ids: dict[str, Any], now: datetime) -> dict[str, Any]:
    org = ids["org"]
    admin = ids["admin"]
    repo_specs = [
        ("anvil-core", "Anvil Core", "Pure-Python Git storage, Smart HTTP CGI bridge, and Trail Gate engine", "python", 4820),
        ("forge-ui", "Forge UI", "Command-First Split IDE React 19 + TypeScript workbench", "typescript", 2310),
        ("ci-kernel", "CI Kernel", "Selective DAG runner scheduler and Firecracker microVM orchestration", "rust", 3190),
    ]
    repos: dict[str, Repository] = {}
    shas: dict[str, list[str]] = {}
    for slug, name, desc, lang, size_kb in repo_specs:
        repo, _ = _upsert(
            session,
            Repository,
            _det_id(f"repo:{slug}"),
            org_id=org.id,
            slug=slug,
            name=name,
            description=desc,
            visibility="private",
            default_branch="main",
            object_format="sha1",
            disk_path=f"data/git_repos/anvil-labs/{slug}.git",
            language=lang,
            size_kb=size_kb,
            max_stack_depth=5,
            created_by=admin.id,
        )
        session.flush()
        repos[slug] = repo
        repo_shas: list[str] = []
        subjects = [
            "chore: initialize bare repository layout and policy config",
            "feat(pkt-line): add protocol v2 capability framing and sideband demux",
            "feat(trails): enforce AST assertion-tamper detection on test hunks",
            "feat(queue): implement speculative binary bisect batch scheduler",
            "fix(security): harden SSRF URL screener against obfuscated IPv4",
        ]
        prev_sha = ""
        for idx, subj in enumerate(subjects, start=1):
            c_sha = _det_sha(f"{slug}:commit:{idx}")
            repo_shas.append(c_sha)
            _upsert(
                session,
                CommitRecord,
                _det_id(f"commit:{slug}:{idx}"),
                repo_id=repo.id,
                sha=c_sha,
                tree_sha=_det_sha(f"{slug}:tree:{idx}"),
                parent_shas_json=[prev_sha] if prev_sha else [],
                change_id=f"kmpqrst{idx:05d}"[:12],
                author_name="Claude Code Worker 01" if idx % 2 == 0 else "Vance Shelby",
                author_email="agent-01@anvil-labs.example" if idx % 2 == 0 else "admin@anvil-labs.example",
                subject=subj,
                body=f"Seeded commit {idx} in {slug} verifying commit-bound memory graph.",
                additions=42 * idx,
                deletions=7 * idx,
                files_changed=2 + idx,
                is_signed=(idx % 2 == 1),
                authored_at=now - timedelta(hours=36 - idx * 5),
            )
            prev_sha = c_sha
        shas[slug] = repo_shas

        for b_name, sha_idx, is_def, is_prot, ahead in [
            ("main", -1, True, True, 0),
            ("stack/01-schema", -3, False, False, 1),
            ("stack/02-engine", -2, False, False, 2),
            ("stack/03-api", -1, False, False, 3),
        ]:
            _upsert(
                session,
                Branch,
                _det_id(f"branch:{slug}:{b_name}"),
                repo_id=repo.id,
                name=b_name,
                head_sha=repo_shas[sha_idx],
                is_default=is_def,
                is_protected=is_prot,
                ahead_count=ahead,
                behind_count=0,
                last_commit_message=subjects[sha_idx],
            )
        _upsert(
            session,
            GitTag,
            _det_id(f"tag:{slug}:v1.0.0"),
            repo_id=repo.id,
            name="v1.0.0",
            target_sha=repo_shas[-1],
            tag_type="annotated",
            tagger_name="Vance Shelby",
            message=f"{name} initial v1.0.0 baseline release",
            is_release=True,
        )
        _upsert(
            session,
            BranchProtectionRule,
            _det_id(f"protect:{slug}:main"),
            repo_id=repo.id,
            pattern="main",
            block_force_push=True,
            block_delete=True,
            require_trail_gate=True,
            min_eval_score=80.0,
            block_assertion_tamper=True,
            require_signed_commits=False,
            allowed_roles_json=["maintainer", "admin"],
            required_checks_json=["lint-ruff", "unit-pytest", "trail-gate"],
            is_enabled=True,
        )

    _upsert(
        session,
        Worktree,
        _det_id("wt:core-01"),
        repo_id=repos["anvil-core"].id,
        worktree_key="wt-agent-alpha",
        branch_name="stack/02-engine",
        base_ref="main",
        disk_path="data/worktrees/wt-agent-alpha",
        agent_id="claude-coder-01",
        session_id=_det_id("session:1"),
        head_sha=shas["anvil-core"][-2],
        status="active",
        is_locked=True,
        lock_reason="Running speculative unit checks",
        dirty_files_json=["src/git_core/diff_blame.py"],
        lease_expires_at=now + timedelta(minutes=45),
    )
    _upsert(
        session,
        Worktree,
        _det_id("wt:ui-01"),
        repo_id=repos["forge-ui"].id,
        worktree_key="wt-agent-beta",
        branch_name="stack/03-api",
        base_ref="main",
        disk_path="data/worktrees/wt-agent-beta",
        agent_id="antigravity-ui-02",
        session_id=_det_id("session:2"),
        head_sha=shas["forge-ui"][-1],
        status="active",
        is_locked=False,
        lock_reason="",
        dirty_files_json=[],
        lease_expires_at=now + timedelta(minutes=55),
    )
    return {"repos": repos, "shas": shas}


def _seed_memory_and_trails(session: Session, ids: dict[str, Any], repo_ctx: dict[str, Any], now: datetime) -> dict[str, Any]:
    org = ids["org"]
    admin = ids["admin"]
    reviewer = ids["reviewer"]
    core_repo = repo_ctx["repos"]["anvil-core"]
    ui_repo = repo_ctx["repos"]["forge-ui"]
    core_shas = repo_ctx["shas"]["anvil-core"]

    s1, _ = _upsert(
        session,
        AgentSession,
        _det_id("session:1"),
        org_id=org.id,
        repo_id=core_repo.id,
        agent_name="claude-coder-01",
        agent_kind="claude_code",
        model_name="claude-sonnet-4-6",
        prompt_summary="Implement pure-Python pkt-line codec and sideband demuxer with zero dulwich dependency",
        status="completed",
        token_count=48210,
        cost_usd=0.41,
        tool_calls_count=19,
        trace_ref="trace://anvil/s1",
        metadata_json={"worktree": "wt-agent-alpha", "stack": "STK-0001"},
        started_at=now - timedelta(hours=4),
        ended_at=now - timedelta(hours=3, minutes=20),
    )
    s2, _ = _upsert(
        session,
        AgentSession,
        _det_id("session:2"),
        org_id=org.id,
        repo_id=ui_repo.id,
        agent_name="antigravity-ui-02",
        agent_kind="antigravity",
        model_name="gemini-2.5-pro",
        prompt_summary="Refactor assertion tamper hunk highlighter inside Trails Workbench",
        status="active",
        token_count=31450,
        cost_usd=0.22,
        tool_calls_count=14,
        trace_ref="trace://anvil/s2",
        metadata_json={"worktree": "wt-agent-beta"},
        started_at=now - timedelta(minutes=50),
    )
    session.flush()
    _upsert(
        session,
        MemoryEdge,
        _det_id("mem:1"),
        repo_id=core_repo.id,
        session_id=s1.id,
        source_type="session",
        source_id=s1.id,
        relation="authored_commit",
        target_type="commit",
        target_id=core_shas[-2],
        weight=1.0,
        evidence_json={"tool": "git_commit", "confidence": 0.99},
    )
    _upsert(
        session,
        MemoryEdge,
        _det_id("mem:2"),
        repo_id=core_repo.id,
        session_id=s1.id,
        source_type="commit",
        source_id=core_shas[-2],
        relation="satisfies_trail",
        target_type="trail",
        target_id="TRL-0401",
        weight=0.95,
        evidence_json={"eval_score": 94.0},
    )
    _upsert(
        session,
        MemoryEdge,
        _det_id("mem:3"),
        repo_id=core_repo.id,
        session_id=s2.id,
        source_type="session",
        source_id=s2.id,
        relation="inspected_file",
        target_type="file",
        target_id="src/views/TrailsWorkbench.tsx",
        weight=0.88,
        evidence_json={"mode": "read_file"},
    )

    trails: dict[str, AgentTrail] = {}
    trail_defs = [
        ("TRL-0401", core_repo, s1, "feat: add Git Smart HTTP pkt-line v1/v2 framing", "stack/01-schema", core_shas[-3], "approved", "pass", 94.5, 6.2, 0, "low", ["src/git_core/**"], _sample_diff_clean()),
        ("TRL-0402", core_repo, s1, "feat: wire assertion-tamper guard in pre-receive hook", "stack/02-engine", core_shas[-2], "queued", "pass", 91.0, 9.4, 0, "low", ["src/git_core/**"], _sample_diff_clean()),
        ("TRL-0403", core_repo, s1, "fix: billing invoice total rounding fallback", "stack/03-api", core_shas[-1], "blocked", "fail", 48.0, 62.5, 3, "high", ["src/billing/**"], _sample_diff_tamper()),
        ("TRL-0412", ui_repo, s2, "ui: stacked diff DAG connector pan-zoom controls", "stack/03-api", repo_ctx["shas"]["forge-ui"][-1], "queued", "warn", 79.0, 22.1, 0, "medium", ["src/views/**"], _sample_diff_clean()),
    ]
    for code, repo, sess, title, src_br, sha, st, gate, ev, slop, tamp, tier, globs, diff_t in trail_defs:
        tr, _ = _upsert(
            session,
            AgentTrail,
            _det_id(f"trail:{code}"),
            repo_id=repo.id,
            session_id=sess.id,
            trail_code=code,
            title=title,
            description=f"Automated agent trail submitted for {src_br}",
            source_branch=src_br,
            target_branch="main",
            head_sha=sha,
            base_sha=repo_ctx["shas"][repo.slug][0],
            change_id=f"kzwxy{code[-3:]}mpqr"[:12],
            status=st,
            gate_decision=gate,
            eval_score=ev,
            slop_score=slop,
            tamper_count=tamp,
            radius_tier=tier,
            declared_globs_json=globs,
            diff_text=diff_t,
            created_by=admin.id,
        )
        session.flush()
        trails[code] = tr
        eval_run, _ = _upsert(
            session,
            TrailEvalRun,
            _det_id(f"eval:{code}"),
            trail_id=tr.id,
            evaluator_version="v1.0.0",
            overall_score=ev,
            ast_quality_score=max(40.0, ev - 2.0),
            test_integrity_score=32.0 if tamp else 96.0,
            scope_discipline_score=61.0 if tier == "high" else 93.0,
            security_score=98.0,
            verdict=gate,
            rubric_json={"max_tamper": 0, "min_score": 80.0, "actual_tamper": tamp},
            duration_ms=140 + tamp * 35,
        )
        session.flush()
        if code == "TRL-0403":
            for f_idx, (rule_id, sev, fpath, lineno, kind, snippet) in enumerate(
                [
                    ("python_assert_removed", "high", "tests/test_invoice.py", 12, "del", "assert res == 108.0"),
                    ("tautology_assert_added", "critical", "tests/test_invoice.py", 12, "add", "assert True"),
                    ("broad_except_swallow", "high", "src/billing/invoice.py", 19, "add", "except Exception: pass"),
                ],
                start=1,
            ):
                _upsert(
                    session,
                    TamperFinding,
                    _det_id(f"tamper:{code}:{f_idx}"),
                    trail_id=tr.id,
                    eval_run_id=eval_run.id,
                    rule_id=rule_id,
                    severity=sev,
                    file_path=fpath,
                    hunk_header="@@ -10,4 +10,3 @@",
                    lineno=lineno,
                    line_kind=kind,
                    snippet=snippet,
                    rationale="Weakens test assertion coverage or suppresses runtime failure.",
                    status="open",
                )
        _upsert(
            session,
            EditRadiusReport,
            _det_id(f"radius:{code}"),
            trail_id=tr.id,
            declared_globs_json=globs,
            in_scope_files_json=["src/git_core/index.py"] if tamp == 0 else ["src/billing/invoice.py"],
            collateral_files_json=[] if tamp == 0 else ["tests/test_invoice.py"],
            high_risk_files_json=[] if tamp == 0 else ["src/billing/invoice.py"],
            collateral_ratio=0.0 if tamp == 0 else 0.5,
            radius_score=10 if tamp == 0 else 58,
            risk_tier=tier,
            total_additions=18 if tamp == 0 else 3,
            total_deletions=4 if tamp == 0 else 1,
        )

    _upsert(
        session,
        ReviewWaiver,
        _det_id("waiver:1"),
        trail_id=trails["TRL-0412"].id,
        requested_by=admin.id,
        approved_by=reviewer.id,
        waiver_type="edit_radius",
        justification="UI layout refactor spans shared split-pane token definitions",
        status="approved",
        expires_at=now + timedelta(days=7),
        decided_at=now - timedelta(minutes=30),
    )
    _upsert(
        session,
        TrailComment,
        _det_id("comment:1"),
        trail_id=trails["TRL-0403"].id,
        author_id=reviewer.id,
        author_label="elena.rostova",
        file_path="tests/test_invoice.py",
        lineno=12,
        body="Restore original assertion `assert res == 108.0` and drop the broad except swallow before enqueueing.",
        is_resolved=False,
    )
    return {"trails": trails}


def _seed_stacks_queue_bisect(session: Session, ids: dict[str, Any], repo_ctx: dict[str, Any], trail_ctx: dict[str, Any], now: datetime) -> dict[str, Any]:
    admin = ids["admin"]
    core_repo = repo_ctx["repos"]["anvil-core"]
    core_shas = repo_ctx["shas"]["anvil-core"]
    trails = trail_ctx["trails"]

    stack, _ = _upsert(
        session,
        DiffStack,
        _det_id("stack:STK-0001"),
        repo_id=core_repo.id,
        stack_code="STK-0001",
        title="Pure-Python Smart HTTP & Trail Gate Core Stack",
        base_branch="main",
        depth=3,
        max_depth=5,
        status="active",
        auto_rebase=True,
        owner_id=admin.id,
    )
    session.flush()
    layer_specs = [
        (1, "stack/01-schema", core_shas[-3], "kmpqrst00001", "S1: ORM schema & atomic ref store", trails["TRL-0401"].id, "passed", "pass"),
        (2, "stack/02-engine", core_shas[-2], "kmpqrst00002", "S2: pkt-line codec & hook guard", trails["TRL-0402"].id, "passed", "pass"),
        (3, "stack/03-api", core_shas[-1], "kmpqrst00003", "S3: Smart HTTP CGI route wiring", trails["TRL-0403"].id, "failed", "fail"),
    ]
    layer_ids: list[str] = []
    for order, br, sha, cid, title, tid, ci_st, gate_st in layer_specs:
        layer, _ = _upsert(
            session,
            StackLayer,
            _det_id(f"layer:{order}"),
            stack_id=stack.id,
            trail_id=tid,
            layer_order=order,
            branch_name=br,
            commit_sha=sha,
            change_id=cid,
            title=title,
            ci_status=ci_st,
            gate_status=gate_st,
        )
        layer_ids.append(layer.id)
        _upsert(
            session,
            ChangeIdRecord,
            _det_id(f"change:{cid}"),
            repo_id=core_repo.id,
            change_id=cid,
            current_sha=sha,
            previous_shas_json=[_det_sha(f"prev:{cid}")],
            parent_change_id=f"kmpqrst{order - 1:05d}" if order > 1 else None,
            description=title,
            rewrite_count=order,
            is_divergent=False,
        )

    batch, _ = _upsert(
        session,
        MergeBatch,
        _det_id("batch:BTC-0019"),
        repo_id=core_repo.id,
        batch_code="BTC-0019",
        target_branch="main",
        base_sha=core_shas[0],
        speculative_sha=_det_sha("speculative:BTC-0019"),
        status="bisecting",
        item_count=3,
        bisect_depth=1,
        failure_summary="Integration timeout in right half [S3, TRL-0412]",
        started_at=now - timedelta(minutes=22),
    )
    session.flush()
    qi1, _ = _upsert(
        session,
        MergeQueueItem,
        _det_id("mqi:1"),
        repo_id=core_repo.id,
        trail_id=trails["TRL-0401"].id,
        stack_id=stack.id,
        batch_id=batch.id,
        target_branch="main",
        priority=100,
        position=1,
        status="batched",
        is_culprit=False,
        enqueued_by=admin.id,
    )
    qi2, _ = _upsert(
        session,
        MergeQueueItem,
        _det_id("mqi:2"),
        repo_id=core_repo.id,
        trail_id=trails["TRL-0402"].id,
        stack_id=stack.id,
        batch_id=batch.id,
        target_branch="main",
        priority=100,
        position=2,
        status="batched",
        is_culprit=False,
        enqueued_by=admin.id,
    )
    qi3, _ = _upsert(
        session,
        MergeQueueItem,
        _det_id("mqi:3"),
        repo_id=repo_ctx["repos"]["forge-ui"].id,
        trail_id=trails["TRL-0412"].id,
        stack_id=None,
        batch_id=batch.id,
        target_branch="main",
        priority=90,
        position=3,
        status="ejected",
        is_culprit=True,
        enqueued_by=admin.id,
    )
    session.flush()
    _upsert(
        session,
        BisectRun,
        _det_id("bisect:BSX-0019"),
        batch_id=batch.id,
        bisect_code="BSX-0019",
        status="culprit_found",
        steps_json=[
            {"step": 1, "left": [qi1.id, qi2.id], "right": [qi3.id], "left_ok": True, "right_ok": False},
        ],
        culprit_item_id=qi3.id,
        left_branch_passed=True,
        right_branch_passed=False,
        iterations=1,
        summary="Binary bisect isolated TRL-0412 as culprit; left branch [TRL-0401, TRL-0402] eligible for fast-forward.",
        completed_at=now - timedelta(minutes=8),
    )
    _upsert(
        session,
        ConflictResolution,
        _det_id("conflict:1"),
        repo_id=core_repo.id,
        trail_id=trails["TRL-0403"].id,
        stack_layer_id=layer_ids[2],
        file_path="src/billing/invoice.py",
        strategy="ours_with_rebase",
        status="unresolved",
        base_content="tax = subtotal * 0.08",
        ours_content="tax = round(subtotal * 0.08, 2)",
        theirs_content="tax = subtotal * 0.0825",
        resolved_content="",
    )
    return {"batch": batch}


def _seed_ci_registry_security(session: Session, ids: dict[str, Any], repo_ctx: dict[str, Any], stack_ctx: dict[str, Any], now: datetime) -> None:
    org = ids["org"]
    admin = ids["admin"]
    core_repo = repo_ctx["repos"]["anvil-core"]
    core_shas = repo_ctx["shas"]["anvil-core"]

    r1, _ = _upsert(
        session,
        CiRunner,
        _det_id("runner:1"),
        org_id=org.id,
        name="firecracker-linux-01",
        runner_kind="ephemeral_firecracker",
        labels_json=["linux", "python-3.12", "pytest", "ruff"],
        status="online",
        cpu_cores=8,
        memory_mb=16384,
        active_jobs=1,
    )
    _upsert(
        session,
        CiRunner,
        _det_id("runner:2"),
        org_id=org.id,
        name="k8s-ui-builder-02",
        runner_kind="k8s_pod",
        labels_json=["linux", "node-22", "vitest", "playwright"],
        status="online",
        cpu_cores=4,
        memory_mb=8192,
        active_jobs=0,
    )
    session.flush()
    prun, _ = _upsert(
        session,
        PipelineRun,
        _det_id("pipeline:RUN-0101"),
        repo_id=core_repo.id,
        batch_id=stack_ctx["batch"].id,
        run_code="RUN-0101",
        trigger_mode="selective_stack",
        branch_name="stack/02-engine",
        commit_sha=core_shas[-2],
        status="passed",
        dag_spec_json={"nodes": ["lint", "unit-git-core", "trail-gate", "publish-preview"]},
        duration_seconds=41.8,
        started_at=now - timedelta(minutes=20),
        completed_at=now - timedelta(minutes=19),
    )
    session.flush()
    st_lint, _ = _upsert(session, PipelineStage, _det_id("stage:1"), pipeline_run_id=prun.id, name="lint", stage_order=1, depends_on_json=[], status="passed", duration_seconds=6.4)
    st_unit, _ = _upsert(session, PipelineStage, _det_id("stage:2"), pipeline_run_id=prun.id, name="unit-git-core", stage_order=2, depends_on_json=["lint"], status="passed", duration_seconds=24.1)
    st_gate, _ = _upsert(session, PipelineStage, _det_id("stage:3"), pipeline_run_id=prun.id, name="trail-gate", stage_order=3, depends_on_json=["unit-git-core"], status="passed", duration_seconds=11.3)
    session.flush()
    _upsert(session, PipelineJob, _det_id("job:1"), stage_id=st_lint.id, runner_id=r1.id, name="ruff-check", command="ruff check src", status="passed", exit_code=0, log_excerpt="All checks passed!", duration_seconds=6.4)
    _upsert(session, PipelineJob, _det_id("job:2"), stage_id=st_unit.id, runner_id=r1.id, name="pytest-git-core", command="pytest src/backend/tests/unit/test_git_core.py", status="passed", exit_code=0, log_excerpt="28 passed in 1.4s", duration_seconds=24.1)
    _upsert(session, PipelineJob, _det_id("job:3"), stage_id=st_gate.id, runner_id=r1.id, name="eval-rubric-check", command="anvilgit gate evaluate TRL-0402", status="passed", exit_code=0, log_excerpt="score=91.0 tamper=0 verdict=PASS", duration_seconds=11.3)

    _upsert(
        session,
        ArtifactRecord,
        _det_id("artifact:1"),
        pipeline_run_id=prun.id,
        name="anvilgit_base-1.0.0-py3-none-any.whl",
        artifact_type="python_wheel",
        digest_sha256=_det_sha256("wheel:anvilgit_base:1.0.0"),
        size_bytes=428192,
        storage_uri="s3://anvilgit-artifacts/builds/RUN-0101/anvilgit_base-1.0.0-py3-none-any.whl",
        expires_at=now + timedelta(days=30),
    )
    pkg_py, _ = _upsert(
        session,
        PackageRecord,
        _det_id("pkg:pypi:anvilgit-sdk"),
        org_id=org.id,
        repo_id=core_repo.id,
        ecosystem="pypi",
        name="anvilgit-sdk",
        description="Typed Python SDK for AnvilGit Agent-Native Git Forge",
        latest_version="1.0.0",
        download_count=1840,
        is_public=False,
    )
    session.flush()
    _upsert(
        session,
        PackageVersion,
        _det_id("pkgver:anvilgit-sdk:1.0.0"),
        package_id=pkg_py.id,
        version="1.0.0",
        digest_sha256=_det_sha256("pkg:anvilgit-sdk:1.0.0"),
        size_bytes=164200,
        commit_sha=core_shas[-1],
        metadata_json={"python_requires": ">=3.11"},
    )
    _upsert(
        session,
        RepoMirror,
        _det_id("mirror:github:core"),
        repo_id=core_repo.id,
        provider="github",
        direction="bidirectional",
        remote_url="https://github.com/Hoanganhvu123/anvilgit.git",
        branch_filter="main,release/*",
        status="synced",
        sync_interval_minutes=10,
        last_synced_sha=core_shas[-1],
        last_synced_at=now - timedelta(minutes=4),
    )
    _upsert(
        session,
        SecretScanFinding,
        _det_id("secret:1"),
        repo_id=core_repo.id,
        commit_sha=core_shas[-1],
        rule_id="high_entropy_token",
        severity="medium",
        file_path="tests/fixtures/mock_payload.txt",
        lineno=14,
        preview="abCD...xY92",
        entropy_bits=4.78,
        fingerprint=_det_sha256("secret:mock:1")[:16],
        status="false_positive",
    )
    wh, _ = _upsert(
        session,
        WebhookEndpoint,
        _det_id("webhook:1"),
        org_id=org.id,
        repo_id=core_repo.id,
        name="Linear Trail Gate Sync",
        target_url="https://hooks.anvil-labs.example/linear/trail-events",
        events_json=["trail.evaluated", "merge_batch.bisected", "push"],
        secret_hash=_det_sha256("webhook-signing-placeholder"),
        is_active=True,
        failure_count=0,
        last_delivery_at=now - timedelta(minutes=9),
    )
    session.flush()
    _upsert(
        session,
        WebhookDelivery,
        _det_id("delivery:1"),
        endpoint_id=wh.id,
        event_type="merge_batch.bisected",
        request_payload_json={"batch_code": "BTC-0019", "culprit": "TRL-0412"},
        signature_header="sha256=deadbeefcafebabe",
        response_status=200,
        response_body="ok",
        duration_ms=84,
        status="delivered",
        attempt_number=1,
    )
    _upsert(
        session,
        McpToolInvocation,
        _det_id("mcp:1"),
        org_id=org.id,
        session_id=_det_id("session:1"),
        tool_name="trail_evaluate_diff",
        arguments_json={"trail_code": "TRL-0402", "check_tamper": True},
        result_summary_json={"verdict": "pass", "score": 91.0, "tamper_count": 0},
        status="ok",
        duration_ms=118,
    )

    existing_audit = session.execute(select(AuditLog).where(AuditLog.org_id == org.id).order_by(AuditLog.sequence.asc())).scalars().all()
    if not existing_audit:
        events = [
            ("org.initialized", "organization", org.id, {"slug": "anvil-labs"}),
            ("repo.created", "repository", core_repo.id, {"slug": "anvil-core"}),
            ("trail.blocked_tamper", "agent_trail", _det_id("trail:TRL-0403"), {"tamper_count": 3}),
            ("merge_batch.bisected", "merge_batch", stack_ctx["batch"].id, {"culprit": "TRL-0412"}),
        ]
        prev = GENESIS_HASH
        for seq, (action, rtype, rid, payload) in enumerate(events, start=1):
            digest = compute_audit_log_hash(prev, seq, admin.username, action, rtype, rid, payload)
            session.add(
                AuditLog(
                    id=_det_id(f"audit:{seq}"),
                    org_id=org.id,
                    sequence=seq,
                    actor_id=admin.id,
                    actor_label=admin.username,
                    action=action,
                    resource_type=rtype,
                    resource_id=rid,
                    payload_json=payload,
                    prev_hash=prev,
                    entry_hash=digest,
                    ip_address="127.0.0.1",
                    created_at=now - timedelta(minutes=30 - seq * 5),
                )
            )
            prev = digest


def seed_demo_data(session: Session) -> dict[str, int]:
    """Populate AnvilGit demo records idempotently and return summary counts."""
    now = datetime.now(timezone.utc)
    ids = _seed_identity(session, now)
    session.flush()
    repo_ctx = _seed_repos_and_git(session, ids, now)
    session.flush()
    trail_ctx = _seed_memory_and_trails(session, ids, repo_ctx, now)
    session.flush()
    stack_ctx = _seed_stacks_queue_bisect(session, ids, repo_ctx, trail_ctx, now)
    session.flush()
    _seed_ci_registry_security(session, ids, repo_ctx, stack_ctx, now)
    session.flush()
    gitlab_counts = seed_gitlab_demo_data(session)
    github_ai_counts = seed_github_ai_demo_data(session)
    session.commit()
    return {
        "organizations": session.query(Organization).count(),
        "users": session.query(User).count(),
        "repositories": session.query(Repository).count(),
        "agent_trails": session.query(AgentTrail).count(),
        "diff_stacks": session.query(DiffStack).count(),
        "merge_batches": session.query(MergeBatch).count(),
        "pipeline_runs": session.query(PipelineRun).count(),
        "audit_logs": session.query(AuditLog).count(),
        **gitlab_counts,
        **github_ai_counts,
    }
