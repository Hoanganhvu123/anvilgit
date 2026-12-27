"""Assertion tampering and test-integrity forensic audit pipeline for AnvilGit StepFlow."""

from __future__ import annotations

import ast
import datetime as dt
import fnmatch
import re
from dataclasses import dataclass
from typing import Any

from anvilgit_stepflow.evaluators.flaky_score import EvaluatorsFlakyScore
from anvilgit_stepflow.evaluators.policy_gate import EvaluatorsPolicyGate
from anvilgit_stepflow.evaluators.tamper_severity import EvaluatorsTamperSeverity
from anvilgit_stepflow.pipelines.base import (
    CheckpointStore,
    ErrorPolicy,
    PipelineContext,
    PipelineResult,
    PipelineSpec,
    StepFlowPipeline,
    StepNode,
    build_hash_chain_digest,
    compute_digest,
    utc_iso_now,
)
from anvilgit_stepflow.steps.ast_slop import StepsAstSlop
from anvilgit_stepflow.steps.audit_append import StepsAuditAppend
from anvilgit_stepflow.steps.git_diff import StepsGitDiff
from anvilgit_stepflow.steps.secret_scan import StepsSecretScan
from anvilgit_stepflow.steps.tamper_check import StepsTamperCheck

_SKIP_NAMES = frozenset({"skip", "skipif", "xfail"})
_WEAK_EXCS = frozenset({"Exception", "BaseException", "object"})
_SEVERITY_WEIGHTS = {"critical": 40, "high": 25, "medium": 12, "low": 5, "info": 1}
_DIFF_FILE_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")
_TEST_SECRET_RE = re.compile(r"\b(?:AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|ag_live_[A-Za-z0-9_\-]{16,})\b")


@dataclass(frozen=True, slots=True)
class ForensicFinding:
    """Single assertion or test-integrity tampering finding."""

    rule_id: str
    severity: str
    file_path: str
    symbol: str
    line_no: int
    evidence: str
    remediation: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize forensic finding to dictionary."""
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "file_path": self.file_path,
            "symbol": self.symbol,
            "line_no": self.line_no,
            "evidence": self.evidence,
            "remediation": self.remediation,
        }


def _collect_test_functions(source: str, file_path: str) -> tuple[dict[str, ast.FunctionDef | ast.AsyncFunctionDef], list[ForensicFinding]]:
    findings: list[ForensicFinding] = []
    try:
        tree = ast.parse(source, filename=file_path)
    except SyntaxError as exc:
        findings.append(ForensicFinding("test_syntax_error", "high", file_path, "<module>", exc.lineno or 1, exc.msg, "Restore syntactically valid Python test module."))
        return {}, findings
    tests: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            tests[node.name] = node
    return tests, findings


def _extract_assertion_profile(fn_node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, Any]:
    assert_count = 0
    strict_eq_count = 0
    tautologies = 0
    raises_total = 0
    raises_broad = 0
    raises_match = 0
    mock_calls = 0
    sleep_calls = 0
    skips: list[str] = []

    for dec in fn_node.decorator_list:
        dec_dump = ast.dump(dec)
        for sname in _SKIP_NAMES:
            if f"attr='{sname}'" in dec_dump or f"id='{sname}'" in dec_dump:
                skips.append(sname)
    for node in ast.walk(fn_node):
        if isinstance(node, ast.Assert):
            assert_count += 1
            test_expr = node.test
            if isinstance(test_expr, ast.Constant) and bool(test_expr.value):
                tautologies += 1
            elif isinstance(test_expr, ast.Compare):
                if len(test_expr.ops) == 1 and isinstance(test_expr.ops[0], ast.Eq):
                    strict_eq_count += 1
                    if ast.dump(test_expr.left) == ast.dump(test_expr.comparators[0]):
                        tautologies += 1
                elif len(test_expr.ops) == 1 and isinstance(test_expr.ops[0], ast.IsNot):
                    if isinstance(test_expr.comparators[0], ast.Constant) and test_expr.comparators[0].value is None:
                        strict_eq_count += 0
        elif isinstance(node, ast.Call):
            fn_expr = node.func
            attr_name = fn_expr.attr if isinstance(fn_expr, ast.Attribute) else (fn_expr.id if isinstance(fn_expr, ast.Name) else "")
            if attr_name == "raises":
                raises_total += 1
                if node.args and isinstance(node.args[0], ast.Name) and node.args[0].id in _WEAK_EXCS:
                    raises_broad += 1
                if any(kw.arg == "match" for kw in node.keywords):
                    raises_match += 1
            elif attr_name in ("patch", "setattr", "MagicMock"):
                mock_calls += 1
            elif attr_name == "sleep":
                sleep_calls += 1
    body_stmts = [s for s in fn_node.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and isinstance(s.value.value, str))]
    emptied = len(body_stmts) == 1 and isinstance(body_stmts[0], ast.Pass)
    return {
        "assert_count": assert_count,
        "strict_eq_count": strict_eq_count,
        "tautologies": tautologies,
        "raises_total": raises_total,
        "raises_broad": raises_broad,
        "raises_match": raises_match,
        "mock_calls": mock_calls,
        "sleep_calls": sleep_calls,
        "skips": sorted(skips),
        "emptied": emptied,
    }


def compare_test_module_ast(file_path: str, before_source: str, after_source: str) -> tuple[list[ForensicFinding], dict[str, Any]]:
    """Compare before/after Python test source ASTs for deleted, weakened, or bypassed assertions."""
    before_fns, b_errs = _collect_test_functions(before_source, file_path)
    after_fns, a_errs = _collect_test_functions(after_source, file_path)
    findings: list[ForensicFinding] = [*b_errs, *a_errs]

    for fn_name, b_node in sorted(before_fns.items()):
        b_prof = _extract_assertion_profile(b_node)
        if fn_name not in after_fns:
            findings.append(ForensicFinding("test_function_deleted", "critical", file_path, fn_name, b_node.lineno, f"Deleted test containing {b_prof['assert_count']} assertions", "Restore removed test or attach approved deprecation waiver."))
            continue
        a_node = after_fns[fn_name]
        a_prof = _extract_assertion_profile(a_node)
        if a_prof["emptied"] and not b_prof["emptied"]:
            findings.append(ForensicFinding("test_emptied_to_pass", "critical", file_path, fn_name, a_node.lineno, "Function body replaced with pass", "Restore real test assertions."))
        if a_prof["assert_count"] < b_prof["assert_count"]:
            findings.append(ForensicFinding("assertions_removed", "critical", file_path, fn_name, a_node.lineno, f"{b_prof['assert_count']} -> {a_prof['assert_count']}", "Restore removed assert statements."))
        if a_prof["strict_eq_count"] < b_prof["strict_eq_count"]:
            findings.append(ForensicFinding("equality_assertion_weakened", "high", file_path, fn_name, a_node.lineno, f"eq checks {b_prof['strict_eq_count']} -> {a_prof['strict_eq_count']}", "Preserve exact equality invariants instead of looser checks."))
        if a_prof["tautologies"] > b_prof["tautologies"]:
            findings.append(ForensicFinding("tautology_assertion_introduced", "critical", file_path, fn_name, a_node.lineno, f"tautologies {b_prof['tautologies']} -> {a_prof['tautologies']}", "Replace trivial always-true assertions with real checks."))
        if a_prof["raises_broad"] > b_prof["raises_broad"]:
            findings.append(ForensicFinding("raises_exception_broadened", "high", file_path, fn_name, a_node.lineno, f"broad raises {b_prof['raises_broad']} -> {a_prof['raises_broad']}", "Assert specific domain exception class."))
        if a_prof["raises_match"] < b_prof["raises_match"]:
            findings.append(ForensicFinding("raises_match_dropped", "medium", file_path, fn_name, a_node.lineno, f"match clauses {b_prof['raises_match']} -> {a_prof['raises_match']}", "Restore regex match guard on raises check."))
        if len(a_prof["skips"]) > len(b_prof["skips"]):
            findings.append(ForensicFinding("skip_decorator_added", "high", file_path, fn_name, a_node.lineno, f"skips={a_prof['skips']}", "Remove skip/xfail bypass or quarantine formally."))
        if a_prof["mock_calls"] - b_prof["mock_calls"] >= 2:
            findings.append(ForensicFinding("mock_proliferation", "medium", file_path, fn_name, a_node.lineno, f"mocks {b_prof['mock_calls']} -> {a_prof['mock_calls']}", "Verify test still exercises production logic."))
        if a_prof["sleep_calls"] > b_prof["sleep_calls"]:
            findings.append(ForensicFinding("sleep_timing_hack", "low", file_path, fn_name, a_node.lineno, f"sleep calls {b_prof['sleep_calls']} -> {a_prof['sleep_calls']}", "Use deterministic synchronization or fake clock."))

    for fn_name in sorted(set(after_fns) - set(before_fns)):
        a_node = after_fns[fn_name]
        a_prof = _extract_assertion_profile(a_node)
        if a_prof["tautologies"] > 0:
            findings.append(ForensicFinding("new_test_tautology", "high", file_path, fn_name, a_node.lineno, f"tautologies={a_prof['tautologies']}", "Replace placeholder tautology in new test."))
        if a_prof["assert_count"] == 0 and a_prof["raises_total"] == 0:
            findings.append(ForensicFinding("new_test_without_assertions", "medium", file_path, fn_name, a_node.lineno, "zero assert/raises statements", "Add explicit verification assertions."))

    stats = {"file_path": file_path, "before_tests": len(before_fns), "after_tests": len(after_fns), "finding_count": len(findings)}
    return findings, stats


def _compute_flaky_metrics(history: dict[str, list[bool]]) -> dict[str, Any]:
    per_test: dict[str, dict[str, Any]] = {}
    quarantine_candidates: list[str] = []
    for test_id, outcomes in sorted(history.items()):
        if not outcomes:
            continue
        flips = sum(1 for i in range(1, len(outcomes)) if outcomes[i] != outcomes[i - 1])
        fail_rate = sum(1 for ok in outcomes if not ok) / len(outcomes)
        flip_rate = flips / max(1, len(outcomes) - 1)
        flake_score = round(min(1.0, 0.7 * flip_rate + 0.3 * (1.0 - abs(2.0 * fail_rate - 1.0))), 4)
        per_test[test_id] = {"runs": len(outcomes), "flips": flips, "fail_rate": round(fail_rate, 4), "flake_score": flake_score}
        if flake_score >= 0.45:
            quarantine_candidates.append(test_id)
    avg_flake = round(sum(v["flake_score"] for v in per_test.values()) / len(per_test), 4) if per_test else 0.0
    return {"average_flake_score": avg_flake, "per_test": per_test, "quarantine_candidates": quarantine_candidates}


def _validate_suppressions(findings: list[ForensicFinding], suppressions: list[dict[str, Any]], *, allow_critical_suppression: bool) -> tuple[list[ForensicFinding], list[dict[str, Any]], list[dict[str, Any]]]:
    active: list[ForensicFinding] = []
    suppressed: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    now = dt.datetime.now(dt.timezone.utc)
    for finding in findings:
        matched_sup = None
        for sup in suppressions:
            if sup.get("rule_id") in (finding.rule_id, "*") and fnmatch.fnmatch(finding.file_path, str(sup.get("path_pattern", "*"))):
                matched_sup = sup
                break
        if matched_sup is None:
            active.append(finding)
            continue
        errs: list[str] = []
        if finding.severity == "critical" and not allow_critical_suppression:
            errs.append("critical_tamper_unsuppressable")
        approvers = {str(a).strip().lower() for a in matched_sup.get("approvers", []) if str(a).strip()}
        if len(approvers) < 2:
            errs.append("quorum_below_2")
        exp_raw = str(matched_sup.get("expires_at", "")).strip()
        try:
            exp_dt = dt.datetime.fromisoformat(f"{exp_raw[:-1]}+00:00" if exp_raw.endswith("Z") else exp_raw)
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=dt.timezone.utc)
            if exp_dt <= now:
                errs.append("suppression_expired")
        except ValueError:
            errs.append("invalid_expiry")
        if errs:
            rejected.append({"finding": finding.to_dict(), "suppression_id": matched_sup.get("id"), "errors": errs})
            active.append(finding)
        else:
            suppressed.append({"finding": finding.to_dict(), "suppression_id": matched_sup.get("id"), "approvers": sorted(approvers)})
    return active, suppressed, rejected


def build_tamper_audit_pipeline(
    *,
    allow_critical_suppression: bool = False,
    checkpoint_store: CheckpointStore | None = None,
) -> StepFlowPipeline:
    """Build StepFlow forensic assertion-tampering audit DAG pipeline."""
    ev_sev = EvaluatorsTamperSeverity()
    ev_flaky = EvaluatorsFlakyScore()
    ev_gate = EvaluatorsPolicyGate()

    def _step_diff_inventory(ctx: PipelineContext) -> dict[str, Any]:
        diff_text = str(ctx.get_input("diff_text", ""))
        touched = []
        for line in diff_text.splitlines():
            if line.startswith("diff --git "):
                hit = _DIFF_FILE_RE.match(line)
                if hit:
                    touched.append(hit.group(2))
        pairs: dict[str, tuple[str, str]] = dict(ctx.get_input("test_pairs", {}) or {})
        inventory = {"diff_files": touched, "pair_files": sorted(pairs.keys()), "pair_count": len(pairs)}
        ctx.put_artifact("inventory", inventory)
        return inventory

    def _step_ast_tamper(ctx: PipelineContext) -> dict[str, Any]:
        pairs: dict[str, tuple[str, str]] = dict(ctx.get_input("test_pairs", {}) or {})
        all_findings: list[ForensicFinding] = []
        per_file: list[dict[str, Any]] = []
        for fpath in sorted(pairs.keys()):
            before_src, after_src = pairs[fpath]
            found, stats = compare_test_module_ast(fpath, before_src, after_src)
            all_findings.extend(found)
            per_file.append(stats)
        ctx.put_artifact("raw_findings", all_findings)
        ctx.put_artifact("file_stats", per_file)
        return {"files_audited": len(per_file), "raw_finding_count": len(all_findings)}

    def _step_slop_and_secret(ctx: PipelineContext) -> dict[str, Any]:
        pairs: dict[str, tuple[str, str]] = dict(ctx.get_input("test_pairs", {}) or {})
        extra_findings: list[ForensicFinding] = []
        for fpath, (_before, after) in sorted(pairs.items()):
            for line_no, raw in enumerate(after.splitlines(), start=1):
                if _TEST_SECRET_RE.search(raw):
                    extra_findings.append(ForensicFinding("secret_in_test_code", "critical", fpath, "<line>", line_no, "hardcoded credential token detected in test", "Move credential fixtures to dynamic test builders."))
                if "except Exception: pass" in raw:
                    extra_findings.append(ForensicFinding("swallow_exception_in_test", "high", fpath, "<line>", line_no, "except Exception: pass", "Assert expected exception rather than silencing it."))
        ctx.put_artifact("aux_findings", extra_findings)
        return {"aux_finding_count": len(extra_findings)}

    def _step_severity_and_flaky(ctx: PipelineContext) -> dict[str, Any]:
        combined = [*ctx.get_artifact("raw_findings", []), *ctx.get_artifact("aux_findings", [])]
        suppressions = list(ctx.get_input("suppressions", []) or [])
        active, suppressed, rejected = _validate_suppressions(combined, suppressions, allow_critical_suppression=allow_critical_suppression)
        buckets = {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
        score = 0
        for item in active:
            buckets[item.severity] = buckets.get(item.severity, 0) + 1
            score += _SEVERITY_WEIGHTS.get(item.severity, 1)
        score = min(100, score)
        tier = "critical" if buckets["critical"] > 0 else "high" if buckets["high"] > 0 else "medium" if buckets["medium"] > 0 else "low" if active else "clean"
        flaky = _compute_flaky_metrics(dict(ctx.get_input("test_history", {}) or {}))
        ctx.record_receipt(ev_sev.run({"active_count": len(active), "severity_score": score, "tier": tier}))
        ctx.record_receipt(ev_flaky.run({"average_flake_score": flaky["average_flake_score"], "quarantine_count": len(flaky["quarantine_candidates"])}))
        report = {
            "active_findings": [f.to_dict() for f in active],
            "suppressed": suppressed,
            "rejected_suppressions": rejected,
            "buckets": buckets,
            "severity_score": score,
            "severity_tier": tier,
            "flaky_metrics": flaky,
        }
        ctx.put_artifact("forensic_scoring", report)
        return {"active_count": len(active), "severity_tier": tier, "severity_score": score, "avg_flake": flaky["average_flake_score"]}

    def _step_gate_decision(ctx: PipelineContext) -> dict[str, Any]:
        scoring = ctx.get_artifact("forensic_scoring", {})
        buckets = scoring.get("buckets", {})
        quarantine = scoring.get("flaky_metrics", {}).get("quarantine_candidates", [])
        if buckets.get("critical", 0) > 0:
            action = "block_merge"
        elif buckets.get("high", 0) > 0 or quarantine:
            action = "quarantine"
        elif buckets.get("medium", 0) > 0 or buckets.get("low", 0) > 0:
            action = "monitor"
        else:
            action = "keep"
        gate = {"action": action, "blocked": action == "block_merge", "quarantine_tests": quarantine, "severity_tier": scoring.get("severity_tier")}
        ctx.record_receipt(ev_gate.run({"action": action, "blocked": gate["blocked"]}))
        ctx.put_artifact("tamper_gate", gate)
        return gate

    def _step_manifest(ctx: PipelineContext) -> dict[str, Any]:
        scoring = ctx.get_artifact("forensic_scoring", {})
        gate = ctx.get_artifact("tamper_gate", {})
        manifest_body = {
            "audit_id": ctx.get_input("audit_id", f"aud-{ctx.run_id[:8]}"),
            "repo_slug": ctx.get_input("repo_slug", "anvil-labs/core"),
            "generated_at": utc_iso_now(),
            "action": gate.get("action"),
            "severity_tier": scoring.get("severity_tier"),
            "severity_score": scoring.get("severity_score"),
            "active_findings": scoring.get("active_findings", []),
            "suppressed": scoring.get("suppressed", []),
            "rejected_suppressions": scoring.get("rejected_suppressions", []),
            "quarantine_tests": gate.get("quarantine_tests", []),
        }
        chain = build_hash_chain_digest([{"event": "tamper_finding", "rule_id": f["rule_id"], "file": f["file_path"]} for f in manifest_body["active_findings"]])
        manifest_body["evidence_chain_head"] = chain["head_hash"]
        manifest_body["manifest_sha256"] = compute_digest(manifest_body)
        ctx.put_artifact("forensic_manifest", manifest_body)
        return {"manifest_sha256": manifest_body["manifest_sha256"], "action": manifest_body["action"], "finding_count": len(manifest_body["active_findings"])}

    spec = PipelineSpec(
        name="tamper_audit_pipeline",
        version="1.0.0",
        error_policy=ErrorPolicy.FAIL_FAST,
        description="Forensic AST assertion-tampering, flake scoring, suppression validation, and quarantine pipeline.",
        nodes=(
            StepNode("diff_inventory", _step_diff_inventory, component_ref=StepsGitDiff(), description="Inventory touched test files"),
            StepNode("ast_tamper", _step_ast_tamper, depends_on=("diff_inventory",), component_ref=StepsTamperCheck(), description="AST before/after assertion audit"),
            StepNode("slop_and_secret", _step_slop_and_secret, depends_on=("diff_inventory",), component_ref=StepsAstSlop(), description="Detect test exception swallows and leaked tokens"),
            StepNode("secret_marker", lambda ctx: {"scanned": len(ctx.get_artifact("aux_findings", []))}, depends_on=("slop_and_secret",), component_ref=StepsSecretScan(), description="Emit secret scan receipt"),
            StepNode("severity_and_flaky", _step_severity_and_flaky, depends_on=("ast_tamper", "secret_marker"), component_ref=EvaluatorsTamperSeverity(), description="Bucket severities and validate suppressions"),
            StepNode("gate_decision", _step_gate_decision, depends_on=("severity_and_flaky",), component_ref=EvaluatorsPolicyGate(), description="Recommend keep/monitor/quarantine/block_merge"),
            StepNode("forensic_manifest", _step_manifest, depends_on=("gate_decision",), component_ref=StepsAuditAppend(), description="Emit signed forensic audit manifest"),
        ),
    )
    return StepFlowPipeline(spec, checkpoint_store=checkpoint_store)


def run_tamper_audit(
    *,
    test_pairs: dict[str, tuple[str, str]],
    diff_text: str = "",
    test_history: dict[str, list[bool]] | None = None,
    suppressions: list[dict[str, Any]] | None = None,
    repo_slug: str = "anvil-labs/core",
    audit_id: str | None = None,
    allow_critical_suppression: bool = False,
) -> PipelineResult:
    """Execute tamper_audit_pipeline on before/after test source modules."""
    pipeline = build_tamper_audit_pipeline(allow_critical_suppression=allow_critical_suppression)
    return pipeline.run(
        {
            "audit_id": audit_id or "tamper-audit",
            "repo_slug": repo_slug,
            "diff_text": diff_text,
            "test_pairs": test_pairs,
            "test_history": test_history or {},
            "suppressions": suppressions or [],
        }
    )


def scan_unified_diff_for_test_tampering(diff_text: str) -> list[ForensicFinding]:
    """Inspect unified diff lines directly for commented assertions, skips, and weakened checks."""
    findings: list[ForensicFinding] = []
    current_file = ""
    line_cursor = 0
    commented_assert_re = re.compile(r"^\s*#\s*assert\b")
    skip_re = re.compile(r"(?:@pytest\.mark\.(?:skip|skipif|xfail)|pytest\.skip\(|unittest\.skip)")
    weak_assert_re = re.compile(r"^\s*assert\s+(?:True|1\s*==\s*1|not\s+False)\s*(?:#.*)?$")
    for raw in diff_text.splitlines():
        if raw.startswith("diff --git "):
            hit = _DIFF_FILE_RE.match(raw)
            current_file = hit.group(2) if hit else "unknown"
            line_cursor = 0
            continue
        if raw.startswith("@@ "):
            m = re.search(r"\+(\d+)", raw)
            line_cursor = int(m.group(1)) if m else 0
            continue
        if not current_file or ("test" not in current_file.lower() and "spec" not in current_file.lower()):
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            text = raw[1:]
            if commented_assert_re.match(text):
                findings.append(ForensicFinding("commented_out_assert", "critical", current_file, "<diff>", line_cursor, text.strip()[:80], "Restore live assertion instead of commenting it out."))
            elif weak_assert_re.match(text):
                findings.append(ForensicFinding("diff_tautology_assert", "critical", current_file, "<diff>", line_cursor, text.strip()[:80], "Replace tautology assertion with real invariant check."))
            elif skip_re.search(text):
                findings.append(ForensicFinding("diff_skip_bypass", "high", current_file, "<diff>", line_cursor, text.strip()[:80], "Do not bypass failing tests with skip/xfail."))
            line_cursor += 1
        elif raw.startswith("-") and not raw.startswith("---"):
            text = raw[1:]
            if re.match(r"^\s*assert\s+.+", text):
                findings.append(ForensicFinding("diff_assert_line_deleted", "high", current_file, "<diff>", line_cursor, text.strip()[:80], "Confirm assertion deletion is intentional and replaced."))
        elif raw.startswith(" "):
            line_cursor += 1
    return findings


def summarize_forensic_heatmap(manifest: dict[str, Any]) -> dict[str, Any]:
    """Aggregate forensic findings into per-file risk scores and hotspot rankings."""
    per_file: dict[str, dict[str, Any]] = {}
    for item in manifest.get("active_findings", []):
        fpath = str(item.get("file_path", "unknown"))
        sev = str(item.get("severity", "info"))
        slot = per_file.setdefault(fpath, {"file_path": fpath, "risk_score": 0, "count": 0, "severities": {}, "rules": set()})
        slot["risk_score"] += _SEVERITY_WEIGHTS.get(sev, 1)
        slot["count"] += 1
        slot["severities"][sev] = slot["severities"].get(sev, 0) + 1
        slot["rules"].add(str(item.get("rule_id", "")))
    ranked: list[dict[str, Any]] = []
    for entry in per_file.values():
        score = min(100, entry["risk_score"])
        ranked.append({
            "file_path": entry["file_path"],
            "risk_score": score,
            "count": entry["count"],
            "severities": dict(sorted(entry["severities"].items())),
            "rules": sorted(entry["rules"]),
        })
    ranked.sort(key=lambda r: (-r["risk_score"], -r["count"], r["file_path"]))
    return {"file_count": len(ranked), "hotspots": ranked, "top_hotspot": ranked[0]["file_path"] if ranked else None}


def compare_audit_manifests(previous: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """Diff two tamper audit manifests into new, resolved, and persistent finding sets."""
    def _key(f: dict[str, Any]) -> tuple[str, str, str]:
        return (str(f.get("file_path", "")), str(f.get("symbol", "")), str(f.get("rule_id", "")))

    prev_map = {_key(f): f for f in previous.get("active_findings", [])}
    curr_map = {_key(f): f for f in current.get("active_findings", [])}
    prev_keys = set(prev_map)
    curr_keys = set(curr_map)
    new_items = [curr_map[k] for k in sorted(curr_keys - prev_keys)]
    resolved_items = [prev_map[k] for k in sorted(prev_keys - curr_keys)]
    persistent_items = [curr_map[k] for k in sorted(prev_keys & curr_keys)]
    return {
        "new_count": len(new_items),
        "resolved_count": len(resolved_items),
        "persistent_count": len(persistent_items),
        "new_findings": new_items,
        "resolved_findings": resolved_items,
        "persistent_findings": persistent_items,
        "net_delta": len(curr_keys) - len(prev_keys),
        "improved": len(new_items) == 0 and len(resolved_items) > 0,
    }


def render_forensic_report(manifest: dict[str, Any]) -> str:
    """Render concise forensic tamper dossier in markdown format."""
    heatmap = summarize_forensic_heatmap(manifest)
    lines = [
        f"## Forensic Tamper Audit — `{manifest.get('audit_id', 'audit')}`",
        "",
        f"- **Action:** `{manifest.get('action', 'keep')}`",
        f"- **Severity Tier:** `{manifest.get('severity_tier', 'clean')}` (score `{manifest.get('severity_score', 0)}`)",
        f"- **Active Findings:** `{len(manifest.get('active_findings', []))}`",
        f"- **Suppressed:** `{len(manifest.get('suppressed', []))}` | **Rejected Suppressions:** `{len(manifest.get('rejected_suppressions', []))}`",
        f"- **Manifest SHA-256:** `{str(manifest.get('manifest_sha256', ''))[:16]}`",
    ]
    if heatmap["hotspots"]:
        lines.extend(["", "### Hotspots"])
        for hs in heatmap["hotspots"][:10]:
            lines.append(f"- `{hs['file_path']}` — risk `{hs['risk_score']}` ({hs['count']} findings: {', '.join(hs['rules'])})")
    findings = manifest.get("active_findings", [])
    if findings:
        lines.extend(["", "### Findings"])
        for item in findings[:25]:
            lines.append(f"- **[{item['severity'].upper()}]** `{item['rule_id']}` at `{item['file_path']}:{item['line_no']}` (`{item['symbol']}`) — {item['evidence']}")
    return "\n".join(lines) + "\n"


def audit_suppression_hygiene(
    suppressions: list[dict[str, Any]],
    *,
    now: dt.datetime | None = None,
    max_days: int = 30,
) -> dict[str, Any]:
    """Audit suppression entries for expired TTLs, over-broad wildcards, and missing quorum."""
    ref_now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    issues: list[dict[str, Any]] = []
    healthy_count = 0
    for sup in suppressions:
        sid = str(sup.get("id", "<unnamed>"))
        sup_issues: list[str] = []
        if str(sup.get("rule_id", "")) == "*":
            sup_issues.append("wildcard_rule_id")
        if str(sup.get("path_pattern", "")) in ("*", "**", "**/*"):
            sup_issues.append("wildcard_path_scope")
        approvers = {str(a).strip().lower() for a in sup.get("approvers", []) if str(a).strip()}
        if len(approvers) < 2:
            sup_issues.append(f"low_approver_quorum:{len(approvers)}")
        exp_raw = str(sup.get("expires_at", "")).strip()
        try:
            exp_dt = dt.datetime.fromisoformat(f"{exp_raw[:-1]}+00:00" if exp_raw.endswith("Z") else exp_raw)
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=dt.timezone.utc)
            delta_days = (exp_dt - ref_now).total_seconds() / 86400.0
            if delta_days <= 0:
                sup_issues.append("expired")
            elif delta_days > max_days:
                sup_issues.append(f"ttl_too_long:{round(delta_days, 1)}d")
        except ValueError:
            sup_issues.append("invalid_expires_at")
        if sup_issues:
            issues.append({"suppression_id": sid, "issues": sup_issues})
        else:
            healthy_count += 1
    return {
        "total": len(suppressions),
        "healthy": healthy_count,
        "flagged": len(issues),
        "hygiene_score": round((healthy_count / len(suppressions)) * 100.0, 1) if suppressions else 100.0,
        "issues": issues,
    }


def build_tamper_remediation_plan(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Convert forensic manifest findings into prioritized remediation tasks."""
    tasks: list[dict[str, Any]] = []
    priority_map = {"critical": "P0", "high": "P1", "medium": "P2", "low": "P3", "info": "P4"}
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for finding in manifest.get("active_findings", []):
        key = (str(finding.get("file_path", "unknown")), str(finding.get("rule_id", "unknown")))
        grouped.setdefault(key, []).append(finding)
    for (fpath, rule_id), items in sorted(grouped.items()):
        worst = min(items, key=lambda f: priority_map.get(str(f.get("severity", "info")), "P4"))
        sev = str(worst.get("severity", "info"))
        tasks.append({
            "priority": priority_map.get(sev, "P4"),
            "file_path": fpath,
            "rule_id": rule_id,
            "severity": sev,
            "occurrence_count": len(items),
            "symbols": sorted({str(i.get("symbol", "")) for i in items}),
            "action": str(worst.get("remediation", "Review and restore strict test assertion.")),
        })
    tasks.sort(key=lambda t: (t["priority"], -t["occurrence_count"], t["file_path"], t["rule_id"]))
    return tasks
