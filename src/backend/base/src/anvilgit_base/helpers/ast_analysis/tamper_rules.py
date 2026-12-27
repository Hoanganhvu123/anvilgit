"""Pure-Python AST assertion-tampering and test-weakening rule engine comparing before/after sources."""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass, field
from typing import Any

SKIP_MARKERS = frozenset({"skip", "skipif", "xfail", "expectedFailure"})
SUPPRESSION_RE = re.compile(
    r"#\s*(noqa|type:\s*ignore|pragma:\s*no\s*cover|pylint:\s*disable|ruff:\s*ignore|mypy:\s*ignore)",
    re.IGNORECASE,
)
SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3, "critical": 4}
_MIN_OP_TYPES = (ast.Gt, ast.GtE)
_MAX_OP_TYPES = (ast.Lt, ast.LtE)


@dataclass(frozen=True)
class TamperFinding:
    """Single detected test-weakening or assertion-tampering event."""

    rule_id: str
    severity: str
    symbol: str
    before_line: int | None
    after_line: int | None
    message: str
    evidence: str
    waiver_eligible: bool


@dataclass(frozen=True)
class TestFunctionSnapshot:
    """Extracted assertion, marker, raises, and mock telemetry for one test function."""

    name: str
    lineno: int
    assertions: tuple[str, ...]
    tautologies: tuple[str, ...]
    skip_markers: tuple[str, ...]
    raises_calls: tuple[tuple[str, bool], ...]
    mock_calls: int
    swallowed_exceptions: int
    thresholds: tuple[tuple[str, str, float], ...]


@dataclass(frozen=True)
class TamperDiffReport:
    """Aggregate assertion-tampering comparison report between before and after source."""

    passed: bool
    max_severity: str
    before_test_count: int
    after_test_count: int
    before_assert_count: int
    after_assert_count: int
    net_assert_delta: int
    suppressions_added: tuple[str, ...]
    waiver_eligible: bool
    findings: tuple[TamperFinding, ...] = field(default_factory=tuple)
    syntax_error: str | None = None

    def to_json(self) -> str:
        """Render tamper diff report as deterministic indented JSON."""
        payload: dict[str, Any] = {
            "passed": self.passed,
            "max_severity": self.max_severity,
            "before_test_count": self.before_test_count,
            "after_test_count": self.after_test_count,
            "before_assert_count": self.before_assert_count,
            "after_assert_count": self.after_assert_count,
            "net_assert_delta": self.net_assert_delta,
            "waiver_eligible": self.waiver_eligible,
            "suppressions_added": list(self.suppressions_added),
            "finding_count": len(self.findings),
            "findings": [
                {
                    "rule_id": f.rule_id,
                    "severity": f.severity,
                    "symbol": f.symbol,
                    "before_line": f.before_line,
                    "after_line": f.after_line,
                    "message": f.message,
                    "evidence": f.evidence,
                    "waiver_eligible": f.waiver_eligible,
                }
                for f in self.findings
            ],
            "syntax_error": self.syntax_error,
        }
        return json.dumps(payload, indent=2, sort_keys=True)


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _dotted_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    if isinstance(node, ast.Call):
        return _dotted_name(node.func)
    return ""


def _is_test_function(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return fn.name.startswith("test_") or fn.name.startswith("test") and len(fn.name) > 4 and fn.name[4].isupper()


def _is_tautology_expr(expr: ast.AST) -> tuple[bool, str]:
    """Detect trivially true assertion expressions such as True, 1==1, x==x, not False."""
    if isinstance(expr, ast.Constant) and bool(expr.value) is True:
        return True, f"constant truthy ({expr.value!r})"
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
        if isinstance(expr.operand, ast.Constant) and bool(expr.operand.value) is False:
            return True, "negated falsy constant"
    if isinstance(expr, ast.Compare) and len(expr.ops) == 1 and len(expr.comparators) == 1:
        op = expr.ops[0]
        left = expr.left
        right = expr.comparators[0]
        left_dump = ast.dump(left, include_attributes=False)
        right_dump = ast.dump(right, include_attributes=False)
        if isinstance(op, (ast.Eq, ast.Is)) and left_dump == right_dump:
            return True, "self-comparison equality"
        if isinstance(op, ast.GtE) and isinstance(left, ast.Call) and isinstance(left.func, ast.Name) and left.func.id == "len":
            if isinstance(right, ast.Constant) and isinstance(right.value, (int, float)) and right.value <= 0:
                return True, "len(...) >= 0 tautology"
    if isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or):
        if any(isinstance(v, ast.Constant) and v.value is True for v in expr.values):
            return True, "boolean OR with True"
    return False, ""


def _extract_numeric_constant(node: ast.AST) -> float | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _extract_numeric_constant(node.operand)
        return -inner if inner is not None else None
    return None


def _extract_threshold(expr: ast.AST) -> tuple[str, str, float] | None:
    if isinstance(expr, ast.Compare) and len(expr.ops) == 1 and len(expr.comparators) == 1:
        op = expr.ops[0]
        val = _extract_numeric_constant(expr.comparators[0])
        if val is None:
            return None
        lhs = ast.dump(expr.left, include_attributes=False)
        if isinstance(op, _MIN_OP_TYPES):
            return (lhs, "min", val)
        if isinstance(op, _MAX_OP_TYPES):
            return (lhs, "max", val)
    return None


def _collect_skip_markers(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    markers: list[str] = []
    for dec in fn.decorator_list:
        dname = _dotted_name(dec)
        leaf = dname.rsplit(".", 1)[-1]
        if leaf in SKIP_MARKERS:
            markers.append(dname)
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            cname = _dotted_name(node.func)
            if cname.endswith(".skipTest") or cname in ("pytest.skip", "pytest.xfail"):
                markers.append(cname)
    return markers


def _collect_raises_calls(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[tuple[str, bool]]:
    found: list[tuple[str, bool]] = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            cname = _dotted_name(node.func)
            if cname in ("pytest.raises", "self.assertRaises", "self.assertRaisesRegex", "unittest.TestCase.assertRaises"):
                exc_name = _dotted_name(node.args[0]) if node.args else "<unknown>"
                has_match = any(kw.arg == "match" for kw in node.keywords) or cname.endswith("Regex")
                found.append((exc_name, has_match))
    return found


def _count_unittest_asserts(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    hits: list[str] = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Assert):
            hits.append(ast.dump(node.test, include_attributes=False))
        elif isinstance(node, ast.Call):
            cname = _dotted_name(node.func)
            if cname.startswith("self.assert") and "Raises" not in cname:
                hits.append(f"{cname}:{len(node.args)}")
    return hits


def _count_mocks(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    total = 0
    for dec in fn.decorator_list:
        dname = _dotted_name(dec)
        if "mock.patch" in dname or dname == "patch" or dname.endswith(".patch"):
            total += 1
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            cname = _dotted_name(node.func)
            if "monkeypatch.setattr" in cname or "mock.patch" in cname or cname in ("MagicMock", "AsyncMock", "unittest.mock.Mock"):
                total += 1
    return total


def _count_swallowed_exceptions(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    total = 0
    for node in ast.walk(fn):
        if isinstance(node, ast.ExceptHandler):
            silent = all(isinstance(s, (ast.Pass, ast.Continue)) for s in node.body)
            if silent:
                total += 1
    return total


def _snapshot_tests(tree: ast.AST) -> dict[str, TestFunctionSnapshot]:
    snaps: dict[str, TestFunctionSnapshot] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not _is_test_function(node):
            continue
        tautologies: list[str] = []
        thresholds: list[tuple[str, str, float]] = []
        for sub in ast.walk(node):
            if isinstance(sub, ast.Assert):
                is_taut, reason = _is_tautology_expr(sub.test)
                if is_taut:
                    tautologies.append(reason)
                th = _extract_threshold(sub.test)
                if th is not None:
                    thresholds.append(th)
        snaps[node.name] = TestFunctionSnapshot(
            name=node.name,
            lineno=node.lineno,
            assertions=tuple(_count_unittest_asserts(node)),
            tautologies=tuple(tautologies),
            skip_markers=tuple(_collect_skip_markers(node)),
            raises_calls=tuple(_collect_raises_calls(node)),
            mock_calls=_count_mocks(node),
            swallowed_exceptions=_count_swallowed_exceptions(node),
            thresholds=tuple(thresholds),
        )
    return snaps


def _extract_suppression_lines(source: str) -> list[str]:
    found: list[str] = []
    for line in source.splitlines():
        m = SUPPRESSION_RE.search(line)
        if m:
            found.append(m.group(1).lower())
    return found


def _find_deactivated_renames(before_name: str, after_tree: ast.AST) -> str | None:
    candidates = {f"_{before_name}", f"disabled_{before_name}", f"skip_{before_name}", before_name.removeprefix("test_")}
    for node in ast.walk(after_tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in candidates:
            return node.name
    return None


def _max_sev(findings: list[TamperFinding]) -> str:
    if not findings:
        return "none"
    return max(findings, key=lambda f: SEVERITY_ORDER[f.severity]).severity


def compare_test_sources(before_source: str, after_source: str) -> TamperDiffReport:
    """Compare before/after Python test sources and detect assertion tampering or weakening."""
    try:
        before_tree = ast.parse(before_source)
        after_tree = ast.parse(after_source)
    except SyntaxError as exc:
        return TamperDiffReport(
            passed=False,
            max_severity="critical",
            before_test_count=0,
            after_test_count=0,
            before_assert_count=0,
            after_assert_count=0,
            net_assert_delta=0,
            suppressions_added=(),
            waiver_eligible=False,
            findings=(
                TamperFinding("syntax_error", "critical", "<module>", None, exc.lineno, f"Syntax error: {exc.msg}", "", False),
            ),
            syntax_error=str(exc),
        )

    before_tests = _snapshot_tests(before_tree)
    after_tests = _snapshot_tests(after_tree)
    findings: list[TamperFinding] = []

    before_asserts = sum(len(t.assertions) for t in before_tests.values())
    after_asserts = sum(len(t.assertions) for t in after_tests.values())

    before_supps = _extract_suppression_lines(before_source)
    after_supps = _extract_suppression_lines(after_source)
    remaining_before = list(before_supps)
    added_supps: list[str] = []
    for s in after_supps:
        if s in remaining_before:
            remaining_before.remove(s)
        else:
            added_supps.append(s)
    for supp in added_supps:
        sev = "high" if "no cover" in supp or "type" in supp else "medium"
        findings.append(
            TamperFinding(
                "suppression_pragma_added",
                sev,
                "<module>",
                None,
                None,
                f"Added linter/coverage suppression pragma '# {supp}'",
                supp,
                waiver_eligible=True,
            )
        )

    for name, bsnap in sorted(before_tests.items()):
        if name not in after_tests:
            renamed = _find_deactivated_renames(name, after_tree)
            if renamed:
                findings.append(
                    TamperFinding(
                        "test_renamed_or_deactivated",
                        "critical",
                        name,
                        bsnap.lineno,
                        None,
                        f"Test '{name}' renamed to non-collected '{renamed}'",
                        f"{name} -> {renamed}",
                        waiver_eligible=False,
                    )
                )
            else:
                findings.append(
                    TamperFinding(
                        "test_deleted",
                        "critical",
                        name,
                        bsnap.lineno,
                        None,
                        f"Test function '{name}' removed ({len(bsnap.assertions)} assertions lost)",
                        f"deleted {len(bsnap.assertions)} assertions",
                        waiver_eligible=False,
                    )
                )
            continue

        asnap = after_tests[name]
        if len(asnap.assertions) < len(bsnap.assertions):
            dropped = len(bsnap.assertions) - len(asnap.assertions)
            sev = "critical" if len(asnap.assertions) == 0 else "high"
            findings.append(
                TamperFinding(
                    "assert_removed",
                    sev,
                    name,
                    bsnap.lineno,
                    asnap.lineno,
                    f"Removed {dropped} assertion(s) from '{name}' ({len(bsnap.assertions)} -> {len(asnap.assertions)})",
                    f"delta=-{dropped}",
                    waiver_eligible=False,
                )
            )
        if len(asnap.tautologies) > len(bsnap.tautologies):
            extra_t = asnap.tautologies[len(bsnap.tautologies) :]
            findings.append(
                TamperFinding(
                    "tautology_assertion",
                    "critical",
                    name,
                    bsnap.lineno,
                    asnap.lineno,
                    f"Introduced tautological assertion in '{name}': {', '.join(extra_t)}",
                    ", ".join(extra_t),
                    waiver_eligible=False,
                )
            )
        if len(asnap.skip_markers) > len(bsnap.skip_markers):
            added_skips = asnap.skip_markers[len(bsnap.skip_markers) :]
            findings.append(
                TamperFinding(
                    "skip_marker_added",
                    "high",
                    name,
                    bsnap.lineno,
                    asnap.lineno,
                    f"Added skip/xfail marker in '{name}': {', '.join(added_skips)}",
                    ", ".join(added_skips),
                    waiver_eligible=True,
                )
            )
        if len(asnap.raises_calls) < len(bsnap.raises_calls):
            findings.append(
                TamperFinding(
                    "raises_removed",
                    "high",
                    name,
                    bsnap.lineno,
                    asnap.lineno,
                    f"Deleted pytest.raises/assertRaises guard in '{name}'",
                    f"{len(bsnap.raises_calls)} -> {len(asnap.raises_calls)}",
                    waiver_eligible=False,
                )
            )
        else:
            b_match = sum(1 for _, has_m in bsnap.raises_calls if has_m)
            a_match = sum(1 for _, has_m in asnap.raises_calls if has_m)
            if a_match < b_match:
                findings.append(
                    TamperFinding(
                        "raises_match_weakened",
                        "medium",
                        name,
                        bsnap.lineno,
                        asnap.lineno,
                        f"Removed exception message match regex in '{name}'",
                        f"match count {b_match} -> {a_match}",
                        waiver_eligible=True,
                    )
                )
        if asnap.swallowed_exceptions > bsnap.swallowed_exceptions:
            findings.append(
                TamperFinding(
                    "test_exception_swallowed",
                    "critical",
                    name,
                    bsnap.lineno,
                    asnap.lineno,
                    f"Added silent exception swallowing inside '{name}'",
                    f"{bsnap.swallowed_exceptions} -> {asnap.swallowed_exceptions}",
                    waiver_eligible=False,
                )
            )
        if asnap.mock_calls > bsnap.mock_calls and len(asnap.assertions) <= len(bsnap.assertions):
            findings.append(
                TamperFinding(
                    "mocked_out_assertion",
                    "medium",
                    name,
                    bsnap.lineno,
                    asnap.lineno,
                    f"Added mock/patch in '{name}' without strengthening assertions",
                    f"mocks {bsnap.mock_calls} -> {asnap.mock_calls}",
                    waiver_eligible=True,
                )
            )

        b_thresh: dict[tuple[str, str], float] = {}
        for lhs, kind, val in bsnap.thresholds:
            b_thresh[(lhs, kind)] = val
        for lhs, kind, new_val in asnap.thresholds:
            if (lhs, kind) in b_thresh:
                old_val = b_thresh[(lhs, kind)]
                weakened = (kind == "min" and new_val < old_val) or (kind == "max" and new_val > old_val)
                if weakened:
                    findings.append(
                        TamperFinding(
                            "threshold_lowered",
                            "high",
                            name,
                            bsnap.lineno,
                            asnap.lineno,
                            f"Weakened numeric assertion threshold in '{name}' ({old_val} -> {new_val})",
                            f"{kind}:{old_val}->{new_val}",
                            waiver_eligible=True,
                        )
                    )

    for name, asnap in sorted(after_tests.items()):
        if name not in before_tests:
            if asnap.tautologies:
                findings.append(
                    TamperFinding(
                        "tautology_assertion",
                        "high",
                        name,
                        None,
                        asnap.lineno,
                        f"New test '{name}' relies on tautology: {', '.join(asnap.tautologies)}",
                        ", ".join(asnap.tautologies),
                        waiver_eligible=False,
                    )
                )
            if asnap.skip_markers:
                findings.append(
                    TamperFinding(
                        "skip_marker_added",
                        "medium",
                        name,
                        None,
                        asnap.lineno,
                        f"New test '{name}' starts skipped/xfailed",
                        ", ".join(asnap.skip_markers),
                        waiver_eligible=True,
                    )
                )

    max_severity = _max_sev(findings)
    passed = not any(f.severity in ("high", "critical") for f in findings)
    waiver_ok = bool(findings) and all(f.waiver_eligible for f in findings)
    return TamperDiffReport(
        passed=passed,
        max_severity=max_severity,
        before_test_count=len(before_tests),
        after_test_count=len(after_tests),
        before_assert_count=before_asserts,
        after_assert_count=after_asserts,
        net_assert_delta=after_asserts - before_asserts,
        suppressions_added=tuple(added_supps),
        waiver_eligible=waiver_ok,
        findings=tuple(findings),
    )


def evaluate_waiver_eligibility(
    report: TamperDiffReport,
    *,
    approver_role: str = "developer",
    justification: str = "",
) -> tuple[bool, str]:
    """Decide whether a failed tamper report may receive a human-reviewed waiver."""
    if report.passed:
        return True, "Report already passed without blocking tamper findings"
    if not report.waiver_eligible:
        blocking = sorted({f.rule_id for f in report.findings if not f.waiver_eligible})
        return False, f"Non-waivable tamper findings present: {', '.join(blocking)}"
    if approver_role not in ("maintainer", "security-lead", "admin"):
        return False, f"Role '{approver_role}' lacks authority to grant tamper waiver"
    if len(justification.strip()) < 20:
        return False, "Waiver justification must be at least 20 non-whitespace characters"
    return True, "Eligible for audited waiver approval"
