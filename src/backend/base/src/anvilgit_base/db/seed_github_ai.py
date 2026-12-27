"""Idempotent demo dataset seeder for all 12 AnvilGit v3.0.0 GitHub-for-AI ORM tables."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.agent_card_leaderboard_engine import (
    parse_and_grade_agent_card,
    rank_leaderboard_entries,
)
from anvilgit_base.api.utils.engines.git_lfs_engine import DEFAULT_CHUNK_SIZE
from anvilgit_base.api.utils.engines.github_actions_engine import (
    compile_workflow_yaml,
    simulate_workflow_dry_run,
)
from anvilgit_base.api.utils.engines.pr_community_engine import (
    build_release_notes_markdown,
    build_sha256sums_manifest,
)
from anvilgit_base.api.utils.engines.ssh_git_engine import (
    build_restricted_command,
    make_synthetic_ed25519_key,
    parse_ssh_public_key,
)
from anvilgit_base.db.models import (
    AgentRepoCard,
    AgentTrail,
    DiffStack,
    DiscussionThread,
    EvalLeaderboardEntry,
    GitHubActionRun,
    GitHubActionWorkflow,
    GitTag,
    IssueItem,
    LfsLock,
    LfsObject,
    MergeTrainCar,
    Organization,
    PipelineRun,
    PullRequestRecord,
    ReleaseRecord,
    RepoFork,
    Repository,
    RepoStar,
    SshKeyRecord,
    TrailEvalRun,
    User,
)
from anvilgit_base.db.models_github_ai import (
    count_github_ai_rows,
    parse_semver_tag,
)
from anvilgit_base.db.seed_gitlab import upsert_by_id

GITHUB_AI_SEED_NS = uuid.UUID("a4b92c11-70de-4f53-9f18-4d6e22c80300")


def _v3_uuid(key: str) -> str:
    return str(uuid.uuid5(GITHUB_AI_SEED_NS, f"anvilgit-v3:{key}"))


def _v3_digest(label: str, *, algo: str = "sha256") -> str:
    raw = f"anvilgit-v3-seed::{label}".encode("utf-8")
    if algo == "sha1":
        return hashlib.sha1(raw, usedforsecurity=False).hexdigest()
    return hashlib.sha256(raw).hexdigest()


def _workflow_ci_yaml() -> str:
    return (
        "name: AnvilGit Core CI\n"
        "on:\n"
        "  push:\n"
        "    branches:\n"
        "      - main\n"
        "  pull_request:\n"
        "    branches:\n"
        "      - main\n"
        "  workflow_dispatch: {}\n"
        "permissions:\n"
        "  contents: read\n"
        "  pull-requests: write\n"
        "env:\n"
        "  PYTHONUNBUFFERED: '1'\n"
        "jobs:\n"
        "  lint:\n"
        "    name: Ruff & Format Check\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - name: Checkout repository\n"
        "        uses: actions/checkout@v4\n"
        "      - name: Run ruff lint\n"
        "        run: ruff check src\n"
        "  test:\n"
        "    name: Pytest Matrix\n"
        "    needs:\n"
        "      - lint\n"
        "    runs-on: ubuntu-latest\n"
        "    strategy:\n"
        "      fail-fast: true\n"
        "      max-parallel: 2\n"
        "      matrix:\n"
        "        python: ['3.11', '3.12']\n"
        "        exclude:\n"
        "          - python: '3.11'\n"
        "    steps:\n"
        "      - name: Run unit tests\n"
        "        run: pytest --import-mode=importlib\n"
        "  release_check:\n"
        "    name: Verify Release Attestation\n"
        "    needs:\n"
        "      - test\n"
        "    runs-on: ubuntu-latest\n"
        "    if: github.event_name == 'push'\n"
        "    steps:\n"
        "      - name: Check trail gate\n"
        "        run: anvilgit gate verify --strict\n"
    )


def _workflow_lfs_audit_yaml() -> str:
    return (
        "name: LFS & SSH Security Audit\n"
        "on:\n"
        "  schedule:\n"
        "    - cron: '0 3 * * *'\n"
        "  workflow_dispatch: {}\n"
        "permissions:\n"
        "  contents: read\n"
        "jobs:\n"
        "  audit_lfs:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - name: Verify LFS SHA-256 checksums\n"
        "        run: anvilgit lfs fsck --strict\n"
        "  audit_ssh:\n"
        "    needs: audit_lfs\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - name: Detect authorized_keys drift\n"
        "        run: anvilgit ssh drift-check\n"
    )


def _workflow_ui_yaml() -> str:
    return (
        "name: Forge UI Build\n"
        "on:\n"
        "  push:\n"
        "    branches:\n"
        "      - main\n"
        "  pull_request: {}\n"
        "permissions:\n"
        "  contents: read\n"
        "jobs:\n"
        "  typecheck:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - name: Install dependencies\n"
        "        run: npm ci\n"
        "      - name: TypeScript & Vitest\n"
        "        run: npm run test\n"
    )


def _agents_md_core() -> str:
    return (
        "---\n"
        "name: AnvilGit Core Forge\n"
        "task: agent-native-git-forge\n"
        "license: Apache-2.0\n"
        "tools: [mcp, openapi, sdk, cli, lfs, ssh]\n"
        "capabilities: [stacked-diffs, trail-gate, merge-trains, git-lfs, github-actions]\n"
        "frameworks: [fastapi, sqlalchemy, alembic, pydantic]\n"
        "---\n"
        "# Architecture Overview\n"
        "AnvilGit provides an open-source GitHub-for-AI-Agents platform built on 60 SQLAlchemy 2.0 ORM tables, "
        "pure-Python Smart HTTP + Git LFS Batch endpoints, and zero-eval GitHub Actions matrix compilation.\n\n"
        "## Verification Commands\n"
        "```bash\n"
        "pytest --import-mode=importlib\n"
        "ruff check src/backend/base\n"
        "alembic upgrade head\n"
        "```\n\n"
        "## Security Guardrails\n"
        "- Block SSRF private IPv4/IPv6/metadata URLs with HTTP 400 across webhooks, CI includes, and Actions.\n"
        "- Reject path traversal tokens in Smart HTTP, LFS object paths, and SSH_ORIGINAL_COMMAND.\n"
        "- Enforce AST assertion-tamper detection before any Pull Request enters the Merge Train.\n"
        "- Guard regex code search against catastrophic ReDoS backtracking.\n\n"
        "## Benchmarks & Evals\n"
        "| Suite | Score | Notes |\n"
        "| anvil-swe-bench | 92.4% | Verified on 100 tasks |\n"
        "| tamper-resistance | 99.1% | AST hunk verifier |\n"
    )


def _skill_md_core() -> str:
    return (
        "---\n"
        "name: AnvilGit PR & LFS Skill\n"
        "license: Apache-2.0\n"
        "tools: [mcp, rest_api, git-lfs]\n"
        "---\n"
        "# Skill Guide\n"
        "Use `pr_community_engine` to evaluate review quorum, cross-link `AgentTrail` and `MergeTrainCar`, "
        "and run `git_lfs_engine` to verify SHA-256 pointers before pushing binary model weights.\n"
    )


def _agents_md_ui() -> str:
    return (
        "---\n"
        "name: Forge UI Workbench\n"
        "task: web-ide-frontend\n"
        "license: Apache-2.0\n"
        "tools: [openapi, sdk]\n"
        "frameworks: [react, vite, tailwind]\n"
        "---\n"
        "# Architecture Overview\n"
        "React 19 + TypeScript command-first workbench rendering PR diffs, Actions DAGs, LFS locks, and AI leaderboards.\n\n"
        "## Build & Test Commands\n"
        "```bash\n"
        "npm test\n"
        "tsc --noEmit\n"
        "```\n\n"
        "## Security Policy\n"
        "- Never store secret API keys or tokens in browser localStorage snapshots.\n"
    )


def _agents_md_ci() -> str:
    return (
        "---\n"
        "name: CI Kernel Runner\n"
        "task: ci-dag-executor\n"
        "license: Apache-2.0\n"
        "frameworks: [rust]\n"
        "---\n"
        "# Overview\n"
        "Deterministic selective DAG runner scheduling ephemeral microVMs for stacked diffs and matrix pipelines.\n\n"
        "## Testing\n"
        "```bash\n"
        "cargo test --workspace\n"
        "```\n"
    )


def _seed_prs_and_social(
    session: Session,
    org: Organization,
    repos: dict[str, Repository],
    users: dict[str, User],
    trails: dict[str, AgentTrail],
    cars: dict[str, MergeTrainCar],
    stacks: dict[str, DiffStack],
    issues: dict[str, IssueItem],
    now: datetime,
) -> dict[str, PullRequestRecord]:
    core = repos["anvil-core"]
    ui = repos["forge-ui"]
    ci_repo = repos.get("ci-kernel", core)
    admin = users["admin"]
    reviewer = users["reviewer"]
    agent = users["agent"]

    pr_specs = [
        (1, "PR-0001", core, "feat(lfs): ship Git LFS Batch API & chunked SHA-256 store", "feat/lfs-batch-v3", "main", "merged", "merge_train", False, "approved", 2, 0, ["elena.rostova", "vanceshelby"], 482, 34, 6, "TRL-0401", "CAR-0001", "STK-0001", "ISS-0001", -5, -1),
        (2, "PR-0002", core, "feat(actions): add GitHub Actions matrix compiler & SSRF guard", "feat/gha-compiler", "main", "approved", "merge_train", False, "approved", 1, 0, ["elena.rostova"], 614, 18, 4, "TRL-0402", "CAR-0002", "STK-0001", "ISS-0003", -3, None),
        (3, "PR-0003", core, "fix(billing): soften rounding tolerance fallback", "fix/invoice-fallback", "main", "changes_requested", "squash", False, "changes_requested", 0, 1, [], 42, 19, 2, "TRL-0403", "CAR-0003", None, "ISS-0005", -2, None),
        (4, "PR-0004", ui, "feat(explore): trending velocity cards & AI-readiness badges", "feat/explore-ui", "main", "draft", "squash", True, "pending", 0, 0, [], 295, 22, 5, "TRL-0412", None, None, "ISS-0008", -1, None),
    ]
    prs: dict[str, PullRequestRecord] = {}
    for num, code, repo, title, src_b, tgt_b, st, method, is_dr, rev_dec, app_c, cr_c, approvers, adds, dels, fcnt, tr_code, car_code, stk_code, iss_code, crt_d, mrg_d in pr_specs:
        tr = trails.get(tr_code)
        car = cars.get(car_code) if car_code else None
        stk = stacks.get(stk_code) if stk_code else None
        iss = issues.get(iss_code) if iss_code else None
        reviews = []
        for login in approvers:
            reviews.append({"reviewer": login, "state": "approved", "body": "LGTM — Trail Gate clean.", "submitted_at": (now + timedelta(days=crt_d, hours=6)).isoformat()})
        if cr_c:
            reviews.append({"reviewer": "elena.rostova", "state": "changes_requested", "body": "Assertion tamper detected; restore original test assertions.", "submitted_at": (now + timedelta(days=crt_d, hours=4)).isoformat()})
        checks = [
            {"name": "ruff-check", "conclusion": "success"},
            {"name": "pytest-unit", "conclusion": "failure" if cr_c else "success"},
            {"name": "trail-gate", "conclusion": "failure" if cr_c else "success"},
        ]
        pr_row, _ = upsert_by_id(
            session,
            PullRequestRecord,
            _v3_uuid(f"pr:{code}"),
            org_id=org.id,
            repo_id=repo.id,
            source_repo_id=repo.id,
            linked_trail_id=tr.id if tr else None,
            linked_merge_train_car_id=car.id if car else None,
            linked_stack_id=stk.id if stk else None,
            linked_issue_id=iss.id if iss else None,
            author_id=agent.id if num % 2 == 0 else admin.id,
            merged_by_id=reviewer.id if st == "merged" else None,
            pr_number=num,
            pr_code=code,
            title=title,
            body=f"Automated AnvilGit v3.0.0 Pull Request {code} linked to Trail {tr_code}.",
            state=st,
            merge_method=method,
            source_branch=src_b,
            target_branch=tgt_b,
            head_sha=_v3_digest(f"pr-head:{code}", algo="sha1"),
            base_sha=_v3_digest(f"pr-base:{code}", algo="sha1"),
            merge_commit_sha=_v3_digest(f"pr-merge:{code}", algo="sha1") if st == "merged" else "",
            is_draft=is_dr,
            is_locked=False,
            is_cross_fork=False,
            review_decision=rev_dec,
            required_approvals=1,
            approval_count=app_c,
            change_requests_count=cr_c,
            comment_count=len(reviews),
            additions=adds,
            deletions=dels,
            changed_files_count=fcnt,
            labels_json=["v3.0", "github-for-ai"] + (["blocked-tamper"] if cr_c else []),
            requested_reviewers_json=["elena.rostova"],
            approvers_json=approvers,
            reviews_json=reviews,
            status_checks_json=checks,
            auto_merge_enabled=(st == "approved"),
            auto_merge_method="merge_train",
            merged_at=(now + timedelta(days=mrg_d)) if mrg_d is not None else None,
            created_at=now + timedelta(days=crt_d),
        )
        prs[code] = pr_row

    star_entries = [
        (core, admin, "vanceshelby", "repo_header", "core", 0.2),
        (core, reviewer, "elena.rostova", "explore", "favorites", 0.6),
        (core, agent, "claude-coder-01", "mcp", "agents", 1.1),
        (core, None, "oss-builder-01", "trending", "", 2.4),
        (core, None, "ai-researcher-02", "trending", "mlops", 3.2),
        (ui, admin, "vanceshelby", "repo_header", "ui", 1.5),
        (ui, reviewer, "elena.rostova", "explore", "", 4.0),
        (ci_repo, admin, "vanceshelby", "api", "infra", 5.5),
        (ci_repo, None, "rustacean-09", "trending", "ci", 8.0),
    ]
    for repo, usr, login, surf, bucket, days_ago in star_entries:
        upsert_by_id(
            session,
            RepoStar,
            _v3_uuid(f"star:{repo.slug}:{login}"),
            org_id=org.id,
            repo_id=repo.id,
            user_id=usr.id if usr else None,
            actor_login=login,
            source_surface=surf,
            list_bucket=bucket,
            is_active=True,
            starred_at=now - timedelta(days=days_ago),
        )

    fork_specs = [
        ("FRK-0001", core, ui, "behind", 0, 2),
        ("FRK-0002", core, ci_repo, "diverged", 3, 1),
    ]
    for fcode, src_repo, dst_repo, s_stat, ahead, behind in fork_specs:
        upsert_by_id(
            session,
            RepoFork,
            _v3_uuid(f"fork:{fcode}"),
            org_id=org.id,
            source_repo_id=src_repo.id,
            fork_repo_id=dst_repo.id,
            forked_by_id=admin.id,
            fork_code=fcode,
            default_branch="main",
            sync_status=s_stat,
            ahead_by=ahead,
            behind_by=behind,
            last_synced_sha=_v3_digest(f"fork-sync:{fcode}", algo="sha1"),
            upstream_head_sha=_v3_digest(f"fork-up:{fcode}", algo="sha1"),
            auto_sync_enabled=(s_stat == "behind"),
            last_synced_at=now - timedelta(hours=14),
        )
    session.flush()
    return prs


def _seed_releases_and_discussions(
    session: Session,
    org: Organization,
    repos: dict[str, Repository],
    users: dict[str, User],
    prs: dict[str, PullRequestRecord],
    issues: dict[str, IssueItem],
    now: datetime,
) -> None:
    core = repos["anvil-core"]
    admin = users["admin"]
    reviewer = users["reviewer"]
    tag = session.query(GitTag).filter(GitTag.repo_id == core.id).first()

    rel_specs = [
        ("REL-0001", "v1.0.0", "AnvilGit v1.0.0 Foundation", "published", False, False, False, 1420, 28, ["feat: pure-python Smart HTTP bridge", "feat: AST tamper gate"]),
        ("REL-0002", "v2.0.0", "AnvilGit v2.0.0 GitLab Parity", "published", False, False, True, 980, 7, ["feat: speculative Merge Trains", "feat: GitLab CI YAML compiler", "security: SSRF HTTP 400 guard"]),
        ("REL-0003", "v3.0.0-alpha.1", "AnvilGit v3.0.0 GitHub-for-AI Preview", "prerelease", False, True, False, 315, 1, ["feat: Git LFS Batch API", "feat: GitHub Actions matrix engine", "feat: AI-readiness rubric & leaderboard"]),
    ]
    for code, tag_name, name, st, is_dr, is_pre, is_lat, downloads, days_ago, commits in rel_specs:
        parsed_ver = parse_semver_tag(tag_name)
        assets = [
            {
                "name": f"anvilgit-{tag_name}-py3-none-any.whl",
                "size_bytes": 482_120 + downloads,
                "sha256": _v3_digest(f"asset-whl:{tag_name}"),
                "content_type": "application/octet-stream",
                "download_url": f"https://releases.anvil-labs.example/{tag_name}/anvilgit.whl",
                "downloads": downloads,
            }
        ]
        _, manifest_sha = build_sha256sums_manifest(assets)
        sbom = f"oci://registry.anvilgit.internal/sbom/anvilgit:{tag_name}.spdx.json"
        body_md = build_release_notes_markdown(tag_name=tag_name, commit_subjects=commits, assets=assets, sbom_uri=sbom)
        upsert_by_id(
            session,
            ReleaseRecord,
            _v3_uuid(f"release:{code}"),
            org_id=org.id,
            repo_id=core.id,
            tag_id=tag.id if (tag and tag_name == "v1.0.0") else None,
            author_id=admin.id,
            release_code=code,
            tag_name=tag_name,
            target_commitish="main",
            name=name,
            body_markdown=body_md,
            semver_major=parsed_ver["major"],
            semver_minor=parsed_ver["minor"],
            semver_patch=parsed_ver["patch"],
            semver_prerelease=parsed_ver["prerelease"],
            status=st,
            is_draft=is_dr,
            is_prerelease=is_pre,
            is_latest=is_lat,
            assets_json=assets,
            checksum_manifest_sha256=manifest_sha,
            sbom_uri=sbom,
            download_count=downloads,
            published_at=now - timedelta(days=days_ago),
        )

    disc_specs = [
        (1, "DSC-0001", "q_and_a", "How does Git LFS lock verification interact with pre-receive?", "answered", False, False, True, "Push hook partitions active locks into ours/theirs; any path matching theirs rejects the push with HTTP 409 conflict details.", 18, ["lfs", "security"]),
        (2, "DSC-0002", "rfc", "RFC: Standardize AGENTS.md frontmatter schema for AI hubs", "open", True, False, False, "", 27, ["rfc", "agents-md"]),
        (3, "DSC-0003", "agent_evals", "Benchmark protocol for tamper-resistance leaderboard submissions", "open", False, False, False, "", 14, ["evals", "leaderboard"]),
        (4, "DSC-0004", "announcements", "AnvilGit v3.0.0 going public under Apache-2.0", "locked", True, True, False, "", 44, ["release", "oss"]),
    ]
    for dnum, code, cat, title, st, pinned, locked, answered, ans_body, votes, labels in disc_specs:
        replies = [{"reply_id": _v3_digest(f"rep:{code}")[:10], "author": "elena.rostova", "body": ans_body or "Tracking feedback for v3.0 GA.", "is_answer": answered, "created_at": (now - timedelta(hours=12)).isoformat()}]
        upsert_by_id(
            session,
            DiscussionThread,
            _v3_uuid(f"discussion:{code}"),
            org_id=org.id,
            repo_id=core.id,
            author_id=admin.id,
            answered_by_id=reviewer.id if answered else None,
            linked_pr_id=prs["PR-0001"].id if dnum == 1 else None,
            linked_issue_id=issues["ISS-0001"].id if dnum == 1 else None,
            discussion_number=dnum,
            discussion_code=code,
            category=cat,
            title=title,
            body_markdown=f"Community thread {code} on {title}.",
            state=st,
            is_pinned=pinned,
            is_locked=locked,
            is_answered=answered,
            answer_body=ans_body,
            upvote_count=votes,
            comment_count=len(replies),
            labels_json=labels,
            replies_json=replies,
            answered_at=(now - timedelta(hours=10)) if answered else None,
        )
    session.flush()


def _seed_lfs_actions_ssh(
    session: Session,
    org: Organization,
    repos: dict[str, Repository],
    users: dict[str, User],
    prs: dict[str, PullRequestRecord],
    now: datetime,
) -> None:
    core = repos["anvil-core"]
    ui = repos["forge-ui"]
    admin = users["admin"]
    reviewer = users["reviewer"]
    agent = users["agent"]
    pipeline = session.query(PipelineRun).first()

    lfs_specs = [
        ("models/anvil-code-7b.safetensors", 128_450_560, "s3_compatible", 31, True, "verified", 84),
        ("datasets/swe-bench-lite.parquet", 14_280_192, "local_chunked", 4, True, "verified", 42),
        ("models/lora-adapter-v3.bin", 8_388_608, "local_chunked", 2, False, "pending", 0),
        ("datasets/corrupt-probe.bin", 1_048_576, "local_chunked", 1, False, "corrupt", 0),
    ]
    for path_label, size_b, backend, chunks, ver, st, dls in lfs_specs:
        oid = _v3_digest(f"lfs:{path_label}")
        upsert_by_id(
            session,
            LfsObject,
            _v3_uuid(f"lfs-obj:{path_label}"),
            org_id=org.id,
            repo_id=core.id,
            uploaded_by_id=agent.id if "lora" in path_label else admin.id,
            oid=oid,
            hash_algo="sha256",
            size_bytes=size_b,
            storage_backend=backend,
            storage_uri=f"s3://anvilgit-lfs/anvil-labs/anvil-core/{oid[:2]}/{oid[2:4]}/{oid}" if backend == "s3_compatible" else f"file://data/git_repos/_lfs_objects/anvil-labs/anvil-core/sha256/{oid[:2]}/{oid[2:4]}/{oid}",
            content_type="application/octet-stream",
            chunk_count=chunks,
            chunk_size_bytes=DEFAULT_CHUNK_SIZE,
            verified=ver,
            state=st,
            download_count=dls,
            last_verified_at=(now - timedelta(hours=3)) if ver else None,
        )

    lock_specs = [
        ("LCK-0001", "models/anvil-code-7b.safetensors", "refs/heads/main", reviewer, "elena.rostova", "active", "Quantizing checkpoint"),
        ("LCK-0002", "datasets/swe-bench-lite.parquet", "refs/heads/main", agent, "claude-coder-01", "active", "Appending eval shard"),
        ("LCK-0003", "assets/architecture-diagram.fig", "refs/heads/main", admin, "vanceshelby", "released", "Design finalized"),
    ]
    for code, lpath, ref, usr, oname, st, reason in lock_specs:
        upsert_by_id(
            session,
            LfsLock,
            _v3_uuid(f"lfs-lock:{code}"),
            org_id=org.id,
            repo_id=core.id,
            owner_id=usr.id,
            unlocked_by_id=usr.id if st == "released" else None,
            lock_code=code,
            path=lpath,
            refspec=ref,
            owner_name=oname,
            state=st,
            reason=reason,
            locked_at=now - timedelta(hours=6),
            unlocked_at=(now - timedelta(hours=1)) if st == "released" else None,
        )

    wf_defs = [
        ("WFL-0001", core, ".github/workflows/ci.yml", _workflow_ci_yaml()),
        ("WFL-0002", core, ".github/workflows/lfs-ssh-audit.yml", _workflow_lfs_audit_yaml()),
        ("WFL-0003", ui, ".github/workflows/ui-build.yml", _workflow_ui_yaml()),
    ]
    wf_rows: dict[str, GitHubActionWorkflow] = {}
    for wcode, repo, fpath, raw_yml in wf_defs:
        compiled = compile_workflow_yaml(raw_yml)
        row, _ = upsert_by_id(
            session,
            GitHubActionWorkflow,
            _v3_uuid(f"gha-wf:{wcode}"),
            org_id=org.id,
            repo_id=repo.id,
            created_by_id=admin.id,
            workflow_code=wcode,
            name=compiled.name,
            file_path=fpath,
            ref_name="main",
            raw_yaml=raw_yml,
            content_sha256=compiled.content_sha256,
            triggers_json=compiled.triggers,
            permissions_json=compiled.permissions,
            env_json=compiled.env,
            jobs_json=compiled.jobs,
            matrix_summary_json=compiled.matrix_summary,
            compiled_dag_json=compiled.to_dict(),
            validation_status=compiled.validation_status,
            validation_errors_json=compiled.errors,
            validation_warnings_json=compiled.warnings,
            job_count=len(compiled.jobs),
            is_active=True,
            version_number=1,
        )
        wf_rows[wcode] = row
    session.flush()

    dry_ok = simulate_workflow_dry_run(_workflow_ci_yaml(), event_name="push")
    dry_fail = simulate_workflow_dry_run(_workflow_ci_yaml(), event_name="pull_request", fail_job_ids=["test"])
    run_specs = [
        ("GRN-0001", core, "WFL-0001", 1, "push", "completed", "success", False, dry_ok, 47.0),
        ("GRN-0002", core, "WFL-0001", 2, "pull_request", "completed", "failure", True, dry_fail, 31.0),
        ("GRN-0003", core, "WFL-0002", 1, "schedule", "completed", "success", True, simulate_workflow_dry_run(_workflow_lfs_audit_yaml(), event_name="schedule"), 26.0),
        ("GRN-0004", ui, "WFL-0003", 1, "pull_request", "queued", "pending", True, {"job_results": []}, 0.0),
    ]
    for rcode, repo, wcode, rnum, ev, st, conc, is_dry, sim, dur in run_specs:
        upsert_by_id(
            session,
            GitHubActionRun,
            _v3_uuid(f"gha-run:{rcode}"),
            org_id=org.id,
            repo_id=repo.id,
            workflow_id=wf_rows[wcode].id,
            triggered_by_id=agent.id if ev == "pull_request" else admin.id,
            linked_pr_id=prs["PR-0002"].id if rcode == "GRN-0002" else None,
            linked_pipeline_run_id=pipeline.id if (pipeline and rcode == "GRN-0001") else None,
            run_number=rnum,
            run_code=rcode,
            event_name=ev,
            head_branch="main" if ev != "pull_request" else "feat/gha-compiler",
            head_sha=_v3_digest(f"run-sha:{rcode}", algo="sha1"),
            status=st,
            conclusion=conc,
            is_dry_run=is_dry,
            inputs_json={"strict": True},
            matrix_plan_json=wf_rows[wcode].jobs_json,
            job_results_json=sim.get("job_results", []),
            artifacts_json=[{"name": "coverage.xml", "size_bytes": 18240}] if conc == "success" else [],
            logs_excerpt=f"Simulated {len(sim.get('job_results', []))} job(s) conclusion={conc}",
            duration_seconds=dur,
            attempt_number=1,
            started_at=(now - timedelta(minutes=25)) if st != "queued" else None,
            completed_at=(now - timedelta(minutes=24)) if st == "completed" else None,
        )

    key_specs = [
        ("SSH-0001", admin, "Vance Workstation Ed25519", "vance@anvil-labs", ["git:read", "git:write", "lfs:transfer", "signing"], False, True, "active", ""),
        ("SSH-0002", agent, "Claude Worker Sandbox Key", "claude-01@anvil-labs", ["git:read", "git:write", "lfs:transfer"], True, False, "active", ""),
        ("SSH-0003", reviewer, "Retired CI Deploy Key", "old-runner@anvil-labs", ["git:read"], False, False, "revoked", "rotated_to_ed25519"),
    ]
    for kcode, usr, title, comment, scopes, is_ag, is_sig, st, rev_reason in key_specs:
        parsed = parse_ssh_public_key(make_synthetic_ed25519_key(f"anvil-seed-key:{kcode}", comment=comment))
        upsert_by_id(
            session,
            SshKeyRecord,
            _v3_uuid(f"ssh:{kcode}"),
            org_id=org.id,
            user_id=usr.id,
            key_code=kcode,
            title=title,
            key_type=parsed.key_type,
            public_key=parsed.normalized_line,
            fingerprint_sha256=parsed.fingerprint_hex,
            comment=parsed.comment,
            bit_length=parsed.bit_length,
            scopes_json=scopes,
            authorized_command=build_restricted_command(user_id=usr.id, key_id=kcode, scopes=scopes, is_agent_key=is_ag),
            is_agent_key=is_ag,
            is_signing_key=is_sig,
            state=st,
            usage_count=42 if st == "active" else 7,
            last_used_at=(now - timedelta(hours=2)) if st == "active" else None,
            revoked_at=(now - timedelta(days=3)) if st == "revoked" else None,
            revoke_reason=rev_reason,
        )
    session.flush()


def _seed_cards_and_leaderboard(
    session: Session,
    org: Organization,
    repos: dict[str, Repository],
    users: dict[str, User],
    now: datetime,
) -> None:
    admin = users["admin"]
    eval_run = session.query(TrailEvalRun).first()
    card_defs = [
        ("CRD-0001", repos["anvil-core"], _agents_md_core(), _skill_md_core(), ""),
        ("CRD-0002", repos["forge-ui"], _agents_md_ui(), "", ""),
        ("CRD-0003", repos.get("ci-kernel", repos["anvil-core"]), _agents_md_ci(), "", ""),
    ]
    cards: dict[str, AgentRepoCard] = {}
    for ccode, repo, ag_md, sk_md, mc_md in card_defs:
        graded = parse_and_grade_agent_card(agents_md=ag_md, skill_md=sk_md, model_card_md=mc_md)
        parsed = graded["parsed"]
        row, _ = upsert_by_id(
            session,
            AgentRepoCard,
            _v3_uuid(f"card:{ccode}"),
            org_id=org.id,
            repo_id=repo.id,
            updated_by_id=admin.id,
            card_code=ccode,
            source_file=graded["source_file"],
            raw_markdown=graded["raw_markdown"],
            content_sha256=parsed["content_sha256"],
            model_or_agent_name=parsed["model_or_agent_name"],
            primary_task=parsed["primary_task"],
            license_spdx=parsed["license_spdx"] or "Apache-2.0",
            capabilities_json=parsed["capabilities"],
            tools_json=parsed["tools"],
            frameworks_json=parsed["frameworks"],
            safety_notes_json=parsed["safety_notes"],
            eval_claims_json=parsed["eval_claims"],
            ai_readiness_score=graded["ai_readiness_score"],
            readiness_grade=graded["readiness_grade"],
            rubric_breakdown_json=graded["rubric_breakdown"],
            missing_sections_json=graded["missing_sections"],
            has_agents_md=graded["has_agents_md"],
            has_skill_md=graded["has_skill_md"],
            has_model_card=graded["has_model_card"],
            is_verified=graded["ai_readiness_score"] >= 75.0,
        )
        cards[ccode] = row
    session.flush()

    raw_lb = [
        {"entry_code": "LBD-0001", "benchmark_suite": "anvil-swe-bench", "model_name": "claude-sonnet-4-6", "agent_harness": "anvil-coder-v3", "version_tag": "v3.0.0", "overall_score": 92.4, "pass_rate_pct": 88.0, "tamper_block_rate_pct": 100.0, "avg_latency_sec": 34.2, "avg_cost_usd": 0.42, "tokens_per_task": 41200, "tasks_total": 100, "tasks_passed": 88, "previous_rank": 2, "verification_status": "verified"},
        {"entry_code": "LBD-0002", "benchmark_suite": "anvil-swe-bench", "model_name": "gemini-2.5-pro", "agent_harness": "antigravity-v3", "version_tag": "v3.0.0", "overall_score": 90.8, "pass_rate_pct": 86.0, "tamper_block_rate_pct": 99.0, "avg_latency_sec": 28.5, "avg_cost_usd": 0.29, "tokens_per_task": 38900, "tasks_total": 100, "tasks_passed": 86, "previous_rank": 1, "verification_status": "verified"},
        {"entry_code": "LBD-0003", "benchmark_suite": "anvil-swe-bench", "model_name": "qwen2.5-coder-32b", "agent_harness": "local-vllm", "version_tag": "v3.0.0", "overall_score": 78.6, "pass_rate_pct": 72.0, "tamper_block_rate_pct": 94.0, "avg_latency_sec": 19.4, "avg_cost_usd": 0.06, "tokens_per_task": 33400, "tasks_total": 100, "tasks_passed": 72, "previous_rank": 3, "verification_status": "verified"},
        {"entry_code": "LBD-0004", "benchmark_suite": "trail-integrity", "model_name": "claude-sonnet-4-6", "agent_harness": "anvil-gate-v3", "version_tag": "v3.0.0", "overall_score": 97.2, "pass_rate_pct": 96.0, "tamper_block_rate_pct": 100.0, "avg_latency_sec": 4.1, "avg_cost_usd": 0.04, "tokens_per_task": 6200, "tasks_total": 50, "tasks_passed": 48, "previous_rank": 1, "verification_status": "verified"},
        {"entry_code": "LBD-0005", "benchmark_suite": "trail-integrity", "model_name": "gemini-2.5-pro", "agent_harness": "antigravity-gate", "version_tag": "v3.0.0", "overall_score": 95.8, "pass_rate_pct": 94.0, "tamper_block_rate_pct": 100.0, "avg_latency_sec": 3.4, "avg_cost_usd": 0.03, "tokens_per_task": 5800, "tasks_total": 50, "tasks_passed": 47, "previous_rank": 2, "verification_status": "verified"},
        {"entry_code": "LBD-0006", "benchmark_suite": "trail-integrity", "model_name": "deepseek-coder-v2", "agent_harness": "open-eval", "version_tag": "v3.0.0-alpha", "overall_score": 84.5, "pass_rate_pct": 80.0, "tamper_block_rate_pct": 92.0, "avg_latency_sec": 5.9, "avg_cost_usd": 0.02, "tokens_per_task": 7400, "tasks_total": 50, "tasks_passed": 40, "previous_rank": 3, "verification_status": "verified"},
    ]
    for suite in ("anvil-swe-bench", "trail-integrity"):
        ranked = rank_leaderboard_entries(raw_lb, benchmark_suite=suite)
        for item in ranked["entries"]:
            code = item["entry_code"]
            upsert_by_id(
                session,
                EvalLeaderboardEntry,
                _v3_uuid(f"lb:{code}"),
                org_id=org.id,
                repo_id=repos["anvil-core"].id,
                agent_card_id=cards["CRD-0001"].id,
                trail_eval_run_id=eval_run.id if eval_run else None,
                submitted_by_id=admin.id,
                entry_code=code,
                benchmark_suite=suite,
                model_name=item["model_name"],
                agent_harness=item["agent_harness"],
                version_tag=item["version_tag"],
                overall_score=item["overall_score"],
                pass_rate_pct=item["pass_rate_pct"],
                tamper_block_rate_pct=item["tamper_block_rate_pct"],
                avg_latency_sec=item["avg_latency_sec"],
                avg_cost_usd=item["avg_cost_usd"],
                tokens_per_task=item["tokens_per_task"],
                tasks_total=item["tasks_total"],
                tasks_passed=item["tasks_passed"],
                rank_position=item["rank_position"],
                previous_rank=item["previous_rank"],
                rank_delta=item["rank_delta"],
                verification_status=item["verification_status"],
                evidence_uri=f"https://evals.anvil-labs.example/runs/{code}",
                metadata_json={"is_pareto_optimal": item["is_pareto_optimal"], "pass_rate_ci_95": item["pass_rate_ci_95"]},
                evaluated_at=now - timedelta(hours=12),
            )
    session.flush()


def seed_github_ai_demo_data(session: Session) -> dict[str, int]:
    """Idempotently populate all 12 GitHub-for-AI v3.0.0 tables using existing core and v2 seed rows."""
    now = datetime.now(timezone.utc)
    org = session.query(Organization).filter(Organization.slug == "anvil-labs").one_or_none()
    if org is None:
        raise RuntimeError("Core seed organization 'anvil-labs' must exist before seed_github_ai_demo_data()")

    repos = {r.slug: r for r in session.query(Repository).filter(Repository.org_id == org.id).all()}
    users_map = {u.username: u for u in session.query(User).filter(User.org_id == org.id).all()}
    admin = users_map["vanceshelby"]
    users = {
        "admin": admin,
        "reviewer": users_map.get("elena.rostova", admin),
        "agent": users_map.get("claude-coder-01", admin),
    }
    trails = {t.trail_code: t for t in session.query(AgentTrail).all()}
    cars = {c.car_code: c for c in session.query(MergeTrainCar).all()}
    stacks = {s.stack_code: s for s in session.query(DiffStack).all()}
    issues = {i.issue_code: i for i in session.query(IssueItem).all()}

    prs = _seed_prs_and_social(session, org, repos, users, trails, cars, stacks, issues, now)
    _seed_releases_and_discussions(session, org, repos, users, prs, issues, now)
    _seed_lfs_actions_ssh(session, org, repos, users, prs, now)
    _seed_cards_and_leaderboard(session, org, repos, users, now)
    session.flush()
    return count_github_ai_rows(session)
