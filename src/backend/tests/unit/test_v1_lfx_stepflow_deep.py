"""Deep unit tests covering all 5 AnvilGit LFX helpers and all 6 StepFlow pipeline modules."""

from __future__ import annotations

import datetime as dt
import decimal
import pathlib
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
for pkg_src in (REPO_ROOT / "src" / "lfx" / "src", REPO_ROOT / "src" / "anvilgit-stepflow" / "src"):
    if str(pkg_src) not in sys.path:
        sys.path.insert(0, str(pkg_src))

from anvilgit_lfx.helpers.base_model import (  # noqa: E402
    AnvilRecord,
    CommitNode,
    GateVerdict,
    MigrationAdapter,
    ModelValidationError,
    OptimisticLockError,
    SchemaMigration,
    StackLayerSpec,
    TrailSnapshot,
    build_default_registry,
    deep_json_safe,
    diff_records,
)
from anvilgit_lfx.helpers.compliance import (  # noqa: E402
    WaiverRecord,
    audit_branch_and_codeowners,
    build_compliance_bundle,
    compute_soc2_slsa_scorecard,
    evaluate_license_policy,
    parse_codeowners,
    parse_spdx_expression,
    resolve_codeowners,
    scan_text_for_secrets,
    validate_waiver,
)
from anvilgit_lfx.helpers.data import (  # noqa: E402
    DataEnvelope,
    chunk_records,
    compute_quantiles,
    csv_to_records,
    cursor_paginate,
    deduplicate_records,
    delete_path,
    detect_schema_drift,
    flatten_record,
    get_path,
    group_by_aggregate,
    join_records,
    jsonl_to_records,
    neutralize_csv_cell,
    profile_records,
    records_to_csv,
    records_to_jsonl,
    set_path,
    sliding_window,
    unflatten_record,
)
from anvilgit_lfx.helpers.git_ops import (  # noqa: E402
    MAX_STACK_DEPTH,
    BlameSpan,
    CommitGraph,
    PatchConflictError,
    StackValidationError,
    apply_file_diff,
    build_stack_plan,
    compute_blame_overlaps,
    format_commit_message,
    parse_commit_message,
    parse_unified_diff,
    render_unified_diff,
    score_edit_radius,
)
from anvilgit_lfx.helpers.text import (  # noqa: E402
    TemplateRenderError,
    chunk_markdown_by_tokens,
    estimate_tokens,
    extract_checklists,
    extract_code_blocks,
    extract_headings,
    extract_tables,
    find_closest_matches,
    levenshtein_distance,
    normalize_slug_safe,
    redact_sensitive_text,
    render_template,
    segment_ci_log,
    strip_ansi,
    to_camel_case,
    to_kebab_case,
    to_pascal_case,
    to_snake_case,
    truncate_diff_excerpt,
    wrap_prose_preserving_code,
)
from anvilgit_stepflow import (  # noqa: E402
    CancelToken,
    CheckpointStore,
    ErrorPolicy,
    PipelineContext,
    PipelineSpec,
    RetrySpec,
    StepFlowPipeline,
    StepNode,
    topological_layers,
)
from anvilgit_stepflow.pipelines.mirror_sync_pipeline import (  # noqa: E402
    MirrorPolicy,
    compute_mirror_lag_report,
    filter_refs_by_refspecs,
    plan_mirror_fanout,
    run_mirror_sync,
    sign_mirror_webhook,
    validate_mirror_url,
    verify_mirror_webhook,
)
from anvilgit_stepflow.pipelines.selective_ci_pipeline import (  # noqa: E402
    analyze_runner_utilization,
    compare_ci_plans,
    compute_job_cache_keys,
    default_anvilgit_ci_catalog,
    evaluate_ci_flake_budget,
    render_ci_dag_mermaid,
    render_ci_plan_summary,
    run_selective_ci,
    simulate_ci_failure_impact,
    validate_ci_catalog,
)
from anvilgit_stepflow.pipelines.speculative_bisect_pipeline import (  # noqa: E402
    detect_interaction_pair,
    estimate_queue_throughput,
    make_fault_oracle,
    partition_candidates_into_waves,
    render_bisect_report_markdown,
    run_speculative_bisect,
    summarize_bisect_result,
    validate_bisect_trace,
)
from anvilgit_stepflow.pipelines.tamper_audit_pipeline import (  # noqa: E402
    audit_suppression_hygiene,
    build_tamper_remediation_plan,
    compare_audit_manifests,
    render_forensic_report,
    run_tamper_audit,
    scan_unified_diff_for_test_tampering,
    summarize_forensic_heatmap,
)
from anvilgit_stepflow.pipelines.trail_eval_pipeline import (  # noqa: E402
    TrailPolicy,
    TrailRubricWeights,
    detect_trail_regression,
    evaluate_trail_batch,
    render_trail_report_markdown,
    run_trail_eval,
)


def _sample_diff() -> str:
    return (
        "diff --git a/src/app/calc.py b/src/app/calc.py\n"
        "--- a/src/app/calc.py\n"
        "+++ b/src/app/calc.py\n"
        "@@ -1,3 +1,5 @@ def add(a, b):\n"
        " def add(a, b):\n"
        "+    if a < 0:\n"
        "+        return b\n"
        "     return a + b\n"
        " \n"
    )


def test_lfx_base_model_validation_diff_lock_and_migration() -> None:
    snap = TrailSnapshot.from_dict({
        "record_id": "trl-1",
        "repo_slug": "anvil-labs/core",
        "branch": "feat/auth",
        "base_sha": "aaaaaaa",
        "head_sha": "bbbbbbb",
        "rubric_score": "88.5",
        "edit_radius_tier": "medium",
        "verdict": "pass",
        "tags": ["ci", "stack"],
    })
    assert snap.is_blocking() is False
    assert "PASS" in snap.merge_summary()
    roundtrip = TrailSnapshot.from_json(snap.to_json())
    assert roundtrip.content_digest() == snap.content_digest()
    assert snap.bump_revision(1) == 2
    with pytest.raises(OptimisticLockError):
        snap.bump_revision(1)

    with pytest.raises(ModelValidationError):
        TrailSnapshot.from_dict({"record_id": "bad", "tamper_count": True, "repo_slug": "x", "branch": "m", "base_sha": "aaaaaaa", "head_sha": "bbbbbbb", "rubric_score": 50, "edit_radius_tier": "low", "verdict": "pass"})

    layer = StackLayerSpec(record_id="st-1", stack_id="stk-1", layer_index=0, branch="feat/a", parent_branch="main", base_sha="aaaaaaa", head_sha="bbbbbbb")
    layer.transition("evaluating")
    layer.transition("approved")
    with pytest.raises(ValueError, match="Illegal"):
        layer.transition("ejected")

    commit = CommitNode(record_id="c-1", sha="1234567890abcdef", tree_sha="fedcba9876543210", parents=["aaaaaaa", "bbbbbbb"], author="alice", subject="merge")
    assert commit.is_merge() is True
    assert commit.short_sha(10) == "1234567890"
    verdict = GateVerdict(record_id="g-1", policy_id="p-1", verdict="waive", score=70.0, threshold=75.0)
    assert verdict.requires_human_review() is True

    diff = diff_records({"a": 1, "b": {"x": 2}, "old": 3}, {"a": "1", "b": {"x": 9, "y": 4}})
    assert diff.has_changes is True
    assert len(diff.added) == 1 and len(diff.removed) == 1 and len(diff.changed) == 1 and len(diff.type_changed) == 1

    safe = deep_json_safe({"amount": decimal.Decimal("12.34"), "when": dt.datetime(2026, 1, 1), "items": {2, 1}})
    assert safe["amount"] == "12.34" and safe["items"] == [1, 2]

    reg = build_default_registry()
    assert reg.get("anvil.trail_snapshot") is TrailSnapshot
    assert len(reg.fingerprint_map()) == 5
    assert AnvilRecord.to_pydantic_json_schema()["type"] == "object"

    adapter = MigrationAdapter()
    adapter.register(SchemaMigration("anvil.trail_snapshot", "1.0.0", "1.1.0", lambda d: {**d, "tags": list(d.get("tags", [])) + ["migrated"]}))
    adapter.register(SchemaMigration("anvil.trail_snapshot", "1.1.0", "2.0.0", lambda d: {**d, "score_v2": d.get("rubric_score", 0)}))
    migrated = adapter.migrate("anvil.trail_snapshot", snap.to_dict(), "2.0.0")
    assert migrated["steps"] == ["1.0.0->1.1.0", "1.1.0->2.0.0"]
    assert "migrated" in migrated["payload"]["tags"] and migrated["payload"]["score_v2"] == 88.5


def test_lfx_compliance_spdx_secrets_codeowners_soc2_and_waivers() -> None:
    expr = parse_spdx_expression("(MIT OR GPL-3.0-only) AND Apache-2.0 WITH LLVM-exception")
    assert expr.leaf_licenses() == {"MIT", "GPL-3.0-only", "Apache-2.0"}
    lic = evaluate_license_policy(
        "Apache-2.0",
        {"ok_dual": "MIT OR AGPL-3.0-only", "bad_net": "AGPL-3.0-only", "weak": "MPL-2.0"},
    )
    assert lic["compatible"] is False
    assert any(v["package"] == "bad_net" and v["severity"] == "critical" for v in lic["violations"])
    assert any(w["package"] == "weak" for w in lic["warnings"])

    fake_aws = "AKIA" + "IOSFODNN7EXAMPLE"
    fake_ag = "ag_live_" + "Xy9Zp2Qr8Lm4Nv7Ks1Bt"
    raw = f"a='{fake_aws}'\nb='{fake_ag}'\nc='{fake_aws}' # pragma: allowlist secret\n"
    hits = scan_text_for_secrets(raw, file_path="src/cfg.py")
    assert {h.rule_id for h in hits} == {"aws_access_key", "anvilgit_live_key"}
    assert fake_aws not in hits[0].masked_match

    owners = parse_codeowners("* @core-team\nsrc/security/ @sec-ops\n")
    resolved = resolve_codeowners(owners, ["README.md", "src/security/auth.py"])
    assert resolved["README.md"] == ("@core-team",) and resolved["src/security/auth.py"] == ("@sec-ops",)
    audit = audit_branch_and_codeowners(
        {"block_force_push": True, "block_delete": True, "required_approving_reviews": 1, "required_status_checks": ["ci"]},
        "src/app/ @app-team\n",
        ["src/app/a.py", ".github/workflows/ci.yml"],
    )
    assert ".github/workflows/ci.yml" in audit["uncovered_sensitive_paths"]

    sc = compute_soc2_slsa_scorecard({
        "rbac_enforced": True, "mfa_required": True, "encryption_at_rest": True,
        "audit_log_hash_chained": True, "secret_scanning_enabled": True,
        "ci_gate_required": True, "branch_protection_active": True, "waiver_expiry_enforced": True,
        "build_scripted": True, "provenance_generated": True,
        "hosted_build_service": True, "provenance_signed": True,
    })
    assert sc["soc2_ready"] is True and sc["slsa_level"] == 2

    now = dt.datetime(2026, 6, 1, tzinfo=dt.timezone.utc)
    bad_w = WaiverRecord("w-1", "secret_leak", "src/*", "alice", ("alice", "bob"), "2026-06-05T00:00:00Z", "emergency hotfix reason", override_tamper=True)
    bad_res = validate_waiver(bad_w, target_rule_id="secret_leak", target_path="src/a.py", now=now)
    assert bad_res["valid"] is False and "self_approval_forbidden" in bad_res["errors"] and "tamper_override_disallowed" in bad_res["errors"]

    ok_w = WaiverRecord("w-2", "score_low", "src/*", "alice", ("bob", "carol"), "2026-06-03T00:00:00Z", "approved release maintenance window")
    assert validate_waiver(ok_w, target_rule_id="score_low", target_path="src/a.py", now=now)["valid"] is True

    bundle = build_compliance_bundle("anvil-labs/core", license_report=lic, secret_findings=hits, branch_audit=audit, scorecard=sc)
    assert bundle["passed"] is False and len(bundle["bundle_sha256"]) == 64


def test_lfx_data_paths_profiling_joins_drift_and_csv_safety() -> None:
    nested = {"meta": {"tags": ["a", "b"], "score": 10}}
    assert get_path(nested, "meta.tags[1]") == "b"
    updated = set_path(nested, "meta.owner.name", "vance")
    assert get_path(updated, "meta.owner.name") == "vance" and get_path(nested, "meta.owner.name") is None
    assert get_path(delete_path(updated, "meta.tags[0]"), "meta.tags[0]") == "b"
    with pytest.raises(ValueError, match="Unsafe"):
        get_path(nested, "__class__.__bases__")

    flat = flatten_record({"a": {"b": [1, 2]}, "c": "ok"})
    assert unflatten_record(flat) == {"a": {"b": [1, 2]}, "c": "ok"}

    rows = [
        {"id": 1, "team": "core", "latency": 10, "tags": ["a"], "email": "x@y.dev"},
        {"id": 1, "team": "core", "latency": 20, "tags": ["b"], "email": None},
        {"id": 2, "team": "edge", "latency": 50, "tags": ["c"], "email": "z@y.dev"},
    ]
    env = DataEnvelope(rows, schema_id="metrics")
    assert len(env.filter(lambda r: r["latency"] >= 20)) == 2
    assert len(env.digest()) == 64
    assert compute_quantiles([10, 20, 30, 40, 50])["p50"] == 30.0
    prof = profile_records(rows)
    assert prof["latency"].inferred_type == "int" and prof["email"].null_count == 1

    merged = deduplicate_records(rows, ("id",), strategy="merge_lists")
    assert merged[0]["tags"] == ["a", "b"]
    best = deduplicate_records(rows, ("id",), strategy="highest_score", score_field="latency")
    assert best[0]["latency"] == 20

    right = [{"id": 1, "region": "us"}, {"id": 3, "region": "eu"}]
    assert len(join_records(best, right, left_on="id", how="inner")) == 1
    assert len(join_records(best, right, left_on="id", how="full")) == 3
    assert len(join_records(best, right, left_on="id", how="anti")) == 1

    agg = group_by_aggregate(rows, ("team",), {"cnt": ("*", "count"), "avg_lat": ("latency", "avg"), "p95": ("latency", "p95")})
    assert agg[0]["team"] == "core" and agg[0]["cnt"] == 2

    page1 = cursor_paginate(rows, page_size=2)
    assert page1["has_more"] is True
    page2 = cursor_paginate(rows, page_size=2, cursor=page1["next_cursor"])
    assert len(page2["items"]) == 1
    assert len(chunk_records(rows, 2)) == 2 and len(sliding_window(rows, 2)) == 2

    drift = detect_schema_drift([{"id": 1, "name": "a"}], [{"id": "oops", "extra": 2}])
    assert drift["has_breaking_drift"] is True

    assert neutralize_csv_cell("=CMD|' /C calc'!A0").startswith("'")
    csv_text = records_to_csv([{"cmd": "=1+1", "ok": "safe"}])
    assert csv_to_records(csv_text)[0]["cmd"].startswith("'")
    assert jsonl_to_records(records_to_jsonl([{"a": 1}])) == [{"a": 1}]


def test_lfx_git_ops_diff_patch_blame_commits_dag_and_stack() -> None:
    parsed = parse_unified_diff(_sample_diff())
    assert len(parsed) == 1 and parsed[0].additions == 2
    original = "def add(a, b):\n    return a + b\n\n"
    patched = apply_file_diff(original, parsed[0])
    assert "if a < 0:" in patched
    reverted = apply_file_diff(patched, parsed[0], reverse=True)
    assert reverted == original
    assert "diff --git" in render_unified_diff(parsed[0])
    with pytest.raises(PatchConflictError):
        apply_file_diff("completely different\n", parsed[0])

    overlaps = compute_blame_overlaps([BlameSpan(1, 3, "a" * 40, "alice"), BlameSpan(4, 5, "b" * 40, "bob")], [2, 3, 4])
    assert overlaps["hotspot_author"] == "alice" and overlaps["matched_count"] == 3

    radius = score_edit_radius(_sample_diff(), declared_scope=("src/ui/**",))
    assert radius["collateral_files"] == ["src/app/calc.py"] and radius["tier"] in ("low", "medium", "high")

    msg = format_commit_message("feat", "add stack gate", scope="queue", breaking=True, body="Details here.", trailers={"Change-Id": "chg-123", "Agent-Trail": "trl-9"})
    cm = parse_commit_message(msg)
    assert cm.is_conventional is True and cm.breaking is True and cm.trailers["Agent-Trail"] == ("trl-9",)

    dag = CommitGraph()
    dag.add_commit("c0", [])
    dag.add_commit("c1", ["c0"])
    dag.add_commit("c2", ["c0"])
    dag.add_commit("c3", ["c1", "c2"])
    dag.add_commit("c4", ["c2", "c1"])
    assert dag.is_ancestor("c0", "c3") is True
    assert dag.lowest_common_ancestors("c3", "c4") == ["c1", "c2"]
    assert dag.ahead_behind("c1", "c3") == (2, 0)
    assert dag.root_commits() == ["c0"]
    assert "c3" in dag.descendants("c0")
    assert dag.rev_list_range("c1", "c3") == ["c2", "c3"]
    assert dag.summary()["merge_count"] == 2

    layers = [{"branch": f"feat/l{i}", "parent_branch": "main" if i == 0 else f"feat/l{i - 1}"} for i in range(MAX_STACK_DEPTH)]
    plan = build_stack_plan(layers)
    assert plan["depth"] == MAX_STACK_DEPTH and plan["restack_order"][0] == "feat/l0"
    with pytest.raises(StackValidationError, match="MAX_STACK_DEPTH"):
        build_stack_plan([*layers, {"branch": "feat/l5", "parent_branch": "feat/l4"}])


def test_lfx_text_tokens_chunking_redaction_logs_similarity_markdown_and_templates() -> None:
    md = "# Title\n\nIntro prose.\n\n```python\ndef f():\n    return 1\n```\n\n- [x] done item\n- [ ] open item\n\n| ColA | ColB |\n| --- | --- |\n| v1 | a\\|b |\n"
    assert estimate_tokens("hello world") >= 2
    chunks = chunk_markdown_by_tokens(md, max_tokens=40)
    assert any(c["has_code"] for c in chunks)
    assert extract_headings(md)[0]["anchor"] == "title"
    chk = extract_checklists(md)
    assert chk["done"] == 1 and chk["total"] == 2
    tbl = extract_tables(md)
    assert tbl[0].rows[0] == ("v1", "a|b")
    assert extract_code_blocks(md)[0]["language"] == "python"
    assert "def f():" in wrap_prose_preserving_code(md, width=30)

    fake_gh = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
    redacted, counts = redact_sensitive_text(f"mail a@b.co tok={fake_gh} ip=10.0.0.1 url=https://x/?token=abc")
    assert "[REDACTED:email]" in redacted and counts["github_token"] == 1 and "abc" not in redacted

    ansi_log = "\x1b[32m::group::pytest\x1b[0m\nFAILED tests/a.py\n3 passed, 1 failed in 1.25s\nexit code 1\n::endgroup::\n"
    assert "\x1b" not in strip_ansi(ansi_log)
    seg = segment_ci_log(ansi_log)
    assert seg["test_summary"]["failed"] == 1 and seg["exit_code"] == 1 and seg["sections"][0]["name"] == "pytest"

    assert to_snake_case("AnvilGitStack") == "anvil_git_stack"
    assert to_kebab_case("trailEval") == "trail-eval"
    assert to_camel_case("trail_eval") == "trailEval"
    assert to_pascal_case("trail-eval") == "TrailEval"
    assert normalize_slug_safe("My Repo!!") == "my-repo"
    assert levenshtein_distance("kitten", "sitting") == 3
    assert find_closest_matches("trail gate", ["trail-gate-eval", "mirror-sync"])[0]["candidate"] == "trail-gate-eval"

    long_diff = "\n".join(["diff --git a/a.py b/a.py", "--- a/a.py", "+++ b/a.py", "@@ -1,50 +1,50 @@", *[f"+line_{i}" for i in range(60)]])
    excerpt = truncate_diff_excerpt(long_diff, max_lines=20)
    assert "truncated" in excerpt and "diff --git" in excerpt

    tpl = render_template("Hi {{user.name|upper}} ({{role|default:dev}})", {"user": {"name": "alice"}, "unused": 1})
    assert tpl["rendered"] == "Hi ALICE (dev)" and tpl["unused_keys"] == ["unused"]
    with pytest.raises(TemplateRenderError):
        render_template("{{missing}}", {}, strict=True)


def test_stepflow_base_runtime_checkpoint_resume_cancel_retry_and_policies() -> None:
    assert topological_layers(["a", "b", "c"], [("a", "b"), ("a", "c")]) == [["a"], ["b", "c"]]
    attempts = {"b": 0}
    fail_once = {"flag": True}
    store = CheckpointStore()

    def step_a(ctx: PipelineContext) -> dict[str, int]:
        ctx.put_artifact("base", 10)
        return {"base": 10}

    def step_b(ctx: PipelineContext) -> dict[str, int]:
        attempts["b"] += 1
        if fail_once["flag"]:
            fail_once["flag"] = False
            raise RuntimeError("transient error")
        return {"val": int(ctx.get_artifact("base")) * 2}

    spec = PipelineSpec(
        "demo",
        (
            StepNode("a", step_a),
            StepNode("b", step_b, depends_on=("a",), retry=RetrySpec(max_attempts=1)),
            StepNode("c", lambda ctx: {"done": True}, depends_on=("b",)),
        ),
        error_policy=ErrorPolicy.FAIL_FAST,
    )
    pipe = StepFlowPipeline(spec, checkpoint_store=store)
    dry = pipe.run(dry_run=True)
    assert dry.dry_run is True and dry.status == "dry_run"

    first = pipe.run(run_id="run-res")
    assert first.status == "failed" and first.skipped_steps == ["c"]
    cp_id = first.checkpoint_ids[0]
    exported = store.export_json()
    store2 = CheckpointStore()
    assert store2.import_json(exported) >= 1
    pipe2 = StepFlowPipeline(spec, checkpoint_store=store2)
    resumed = pipe2.run(run_id="run-res-2", resume_from=cp_id)
    assert resumed.status == "succeeded" and resumed.resumed_from_checkpoint == cp_id

    # Retry succeeds without sleeping
    retry_calls = {"n": 0}

    def flaky(_ctx: PipelineContext) -> dict[str, bool]:
        retry_calls["n"] += 1
        if retry_calls["n"] < 3:
            raise RuntimeError("retry me")
        return {"ok": True}

    rpipe = StepFlowPipeline(PipelineSpec("retry", (StepNode("r", flaky, retry=RetrySpec(max_attempts=3, base_delay_ms=50, backoff_factor=2.0)),)))
    rr = rpipe.run()
    assert rr.status == "succeeded" and rr.outcomes["r"].attempts == 3 and rr.outcomes["r"].retry_delays_ms == [50, 100]

    # Cancel propagation
    tok = CancelToken()
    tok.cancel("stop now")
    assert pipe.run(cancel_token=tok).status == "cancelled"

    # CONTINUE_ON_ERROR policy
    cpipe = StepFlowPipeline(
        PipelineSpec(
            "cont",
            (
                StepNode("f", lambda _c: (_ for _ in ()).throw(ValueError("boom")), critical=False),
                StepNode("g", lambda _c: {"ok": True}, depends_on=("f",)),
            ),
            error_policy=ErrorPolicy.CONTINUE_ON_ERROR,
        )
    )
    cr = cpipe.run()
    assert cr.outcomes["f"].status == "failed" and cr.outcomes["g"].status == "succeeded"


def test_stepflow_trail_eval_and_tamper_audit_pipelines() -> None:
    clean_res = run_trail_eval(trail_id="t-clean", diff_text=_sample_diff(), declared_scope=("src/app/**",))
    assert clean_res.status == "succeeded"
    assert clean_res.artifacts["gate_verdict"]["verdict"] == "pass"
    assert "PASS" in render_trail_report_markdown(clean_res)

    bad_diff = (
        "diff --git a/tests/test_pay.py b/tests/test_pay.py\n"
        "--- a/tests/test_pay.py\n"
        "+++ b/tests/test_pay.py\n"
        "@@ -1,3 +1,4 @@\n"
        "-    assert charge(10) == 10\n"
        "+    assert True\n"
        "+@pytest.mark.skip\n"
    )
    blocked = run_trail_eval(trail_id="t-bad", diff_text=bad_diff, source_snapshots={"src/pay.py": "def f():\n    pass\n"})
    assert blocked.artifacts["gate_verdict"]["verdict"] == "block"
    reg = detect_trail_regression(clean_res, blocked)
    assert reg["regressed"] is True

    # Score-only waiver override works when valid quorum + non-expired
    future = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=2)).isoformat().replace("+00:00", "Z")
    waived = run_trail_eval(
        trail_id="t-waive",
        diff_text=_sample_diff(),
        policy=TrailPolicy(pass_threshold=99.0),
        waiver={"waiver_id": "wv-1", "requester": "alice", "approvers": ["bob", "carol"], "expires_at": future, "justification": "approved minor threshold waiver"},
    )
    assert waived.artifacts["gate_verdict"]["verdict"] == "waive"
    batch = evaluate_trail_batch([{"trail_id": "a", "diff_text": _sample_diff()}, {"trail_id": "b", "diff_text": bad_diff}])
    assert batch["counts"]["pass"] == 1 and batch["counts"]["block"] == 1
    assert TrailRubricWeights().compute({"diff_discipline": 100, "ast_cleanliness": 100, "test_integrity": 100, "radius_budget": 100, "security_hygiene": 100}) == 100.0

    # Tamper audit AST before/after
    before_py = "def test_sum():\n    assert 2 + 2 == 4\n\ndef test_err():\n    with pytest.raises(ValueError, match='bad'):\n        raise ValueError('bad')\n"
    after_py = "def test_sum():\n    assert True\n\n@pytest.mark.skip\ndef test_other():\n    pass\n"
    tamper_res = run_tamper_audit(
        test_pairs={"tests/test_math.py": (before_py, after_py)},
        test_history={"tests/test_math.py::test_flaky": [True, False, True, False, True]},
        suppressions=[{"id": "s1", "rule_id": "*", "path_pattern": "tests/*", "approvers": ["bob", "carol"], "expires_at": future}],
    )
    manifest = tamper_res.artifacts["forensic_manifest"]
    assert manifest["action"] == "block_merge" and len(manifest["rejected_suppressions"]) >= 1
    assert summarize_forensic_heatmap(manifest)["top_hotspot"] == "tests/test_math.py"
    assert "Forensic Tamper Audit" in render_forensic_report(manifest)
    clean_audit = run_tamper_audit(test_pairs={"tests/test_math.py": (before_py, before_py)})
    cmp_m = compare_audit_manifests(manifest, clean_audit.artifacts["forensic_manifest"])
    assert cmp_m["improved"] is True
    assert len(scan_unified_diff_for_test_tampering(bad_diff)) >= 2
    assert audit_suppression_hygiene([{"id": "s-bad", "rule_id": "*", "path_pattern": "*", "approvers": ["bob"], "expires_at": "2020-01-01T00:00:00Z"}])["flagged"] == 1
    assert build_tamper_remediation_plan(manifest)[0]["priority"] == "P0"


def test_stepflow_bisect_selective_ci_and_mirror_sync_pipelines() -> None:
    # Multi-culprit binary bisect + stack depth enforcement
    cands = [{"change_id": f"c{i:02d}", "stack_depth": 1, "author": f"dev{i % 2}"} for i in range(8)]
    cands.append({"change_id": "c_deep", "stack_depth": 6, "author": "dev0"})
    oracle = make_fault_oracle({"c02", "c06"})
    b_res = run_speculative_bisect(candidates=cands, test_oracle=oracle, max_batch_size=10, flake_retries=1)
    summary = summarize_bisect_result(b_res)
    assert sorted(summary["ejected_culprits"]) == ["c02", "c06"]
    assert "c_deep" not in summary["merge_ready"] and summary["decision"] == "eject_and_requeue"
    assert validate_bisect_trace(b_res)["valid"] is True
    assert "Speculative Bisect Report" in render_bisect_report_markdown(b_res)
    assert estimate_queue_throughput(8, culprit_count=1)["speedup"] >= 1.5
    assert len(partition_candidates_into_waves(cands, wave_size=3)["waves"]) == 3
    inter_oracle = make_fault_oracle(interaction_pairs=(("x", "y"),))
    assert detect_interaction_pair(["w", "x", "y", "z"], inter_oracle) == ("x", "y")

    # Selective CI tier escalation, CPM, runner packing, flake budget, cache keys, mermaid
    catalog = default_anvilgit_ci_catalog()
    assert validate_ci_catalog(catalog)["valid"] is True
    fast_ci = run_selective_ci(catalog=catalog, changed_files=["src/sdk/src/client.py"])
    assert fast_ci.artifacts["ci_classification"]["tier"] == "stack-fast"
    assert "e2e-integration" in fast_ci.artifacts["dag_plan"]["pruned_ids"]
    mq_ci = run_selective_ci(catalog=catalog, changed_files=[".github/workflows/ci.yml", "src/backend/a.py", "src/frontend/b.tsx"])
    assert mq_ci.artifacts["ci_classification"]["tier"] == "merge-queue"
    assert analyze_runner_utilization(mq_ci)["active_runners"] >= 1
    assert evaluate_ci_flake_budget(mq_ci, catalog)["within_budget"] is False
    assert "lint-python" in compute_job_cache_keys(fast_ci, catalog, git_tree_sha="deadbeef")
    assert "flowchart LR" in render_ci_dag_mermaid(fast_ci, catalog)
    assert "Selective CI Plan" in render_ci_plan_summary(mq_ci)
    assert "e2e-integration" in simulate_ci_failure_impact(mq_ci, catalog, "unit-backend")["blocked_downstream"]
    assert compare_ci_plans(fast_ci, mq_ci)["escalation_overhead_s"] >= 0

    # Mirror sync SSRF validation + outbound secret block + webhook HMAC + fanout
    for bad_url in (
        "http://127.0.0.1/repo.git",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/repo.git",
        "http://2130706433/repo.git",
        "http://0x7f000001/repo.git",
        "http://0177.0.0.1/repo.git",
        "http://[::ffff:127.0.0.1]/repo.git",
        "http://100.64.0.1/repo.git",
        "https://user:pass@github.com/org/repo.git",
        "https://github.com/org/repo.git\r\nX-Injected: 1",
        "file:///etc/passwd",
        "https://metadata.google.internal/computeMetadata",
    ):
        assert validate_mirror_url(bad_url)["valid"] is False, bad_url

    dns_block = validate_mirror_url("https://mirror.example.com/repo.git", dns_resolver=lambda _h: ["192.168.1.10"])
    assert dns_block["valid"] is False
    ok_res = run_mirror_sync(
        mirror_url="https://mirror.example.com/org/repo.git",
        local_refs={"refs/heads/main": "b" * 40, "refs/heads/feat": "c" * 40},
        remote_refs={"refs/heads/main": "a" * 40},
        ancestry_pairs={("a" * 40, "b" * 40)},
        dns_resolver=lambda _h: ["93.184.216.34"],
        policy=MirrorPolicy(direction="bidirectional"),
    )
    assert ok_res.artifacts["mirror_gate"]["allowed"] is True and ok_res.artifacts["mirror_gate"]["push_count"] == 2
    assert compute_mirror_lag_report(ok_res.artifacts["ref_plan"])["health"] == "catching_up"
    assert list(filter_refs_by_refspecs({"refs/heads/main": "a", "refs/notes/ci": "b"})) == ["refs/heads/main"]

    fake_key = "ag_live_" + "Ab1Cd2Ef3Gh4Ij5Kl6Mn"
    blocked_sec = run_mirror_sync(
        mirror_url="https://mirror.example.com/org/repo.git",
        local_refs={"refs/heads/main": "b" * 40},
        remote_refs={"refs/heads/main": "a" * 40},
        outbound_blobs={"cfg.py": f"KEY='{fake_key}'\n"},
        dns_resolver=lambda _h: ["93.184.216.34"],
    )
    assert blocked_sec.artifacts["mirror_gate"]["allowed"] is False

    fanout = plan_mirror_fanout(
        [{"name": "good", "url": "https://mirror.example.com/a.git", "remote_refs": {}}, {"name": "evil", "url": "http://169.254.169.254/a.git", "remote_refs": {}}],
        local_refs={"refs/heads/main": "a" * 40},
        dns_resolver=lambda _h: ["93.184.216.34"],
    )
    assert fanout["partial_success"] is True and fanout["allowed_count"] == 1 and fanout["blocked_count"] == 1

    sig = sign_mirror_webhook(b'{"ref":"main"}', "whsec-test", timestamp=1700000000)
    assert verify_mirror_webhook(b'{"ref":"main"}', "whsec-test", sig, now_ts=1700000050)["valid"] is True
    assert verify_mirror_webhook(b'{"ref":"main"}', "whsec-test", sig, now_ts=1700009000)["valid"] is False
