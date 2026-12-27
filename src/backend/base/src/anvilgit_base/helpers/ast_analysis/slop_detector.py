"""Pure-Python AST AI-slop detector for Agent Trails code quality gating."""

from __future__ import annotations

import ast
import builtins
import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Sequence

TODO_RE = re.compile(r"#.*\b(TODO|FIXME|HACK|XXX|PLACEHOLDER|TEMP|STUB)\b", re.IGNORECASE)
BUILTIN_NAMES = frozenset(dir(builtins))
SEVERITY_WEIGHTS = {"low": 2.0, "medium": 6.0, "high": 12.0, "critical": 20.0}
_TERMINAL_NODES = (ast.Return, ast.Raise, ast.Break, ast.Continue)
_BRANCH_NODES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp)
_SUSPICIOUS_BUILTIN_SHADOWS = frozenset({"list", "dict", "set", "str", "int", "float", "id", "type", "input", "filter", "map", "sum", "min", "max", "len", "object", "format"})


@dataclass(frozen=True)
class SlopFinding:
    """Single AI-slop smell or structural defect identified in Python source."""

    rule_id: str
    severity: str
    line: int
    symbol: str
    message: str
    weight: float
    suggestion: str


@dataclass(frozen=True)
class FunctionMetrics:
    """Complexity, nesting, and body-hash metrics for one function or method."""

    name: str
    lineno: int
    end_lineno: int
    statement_count: int
    cyclomatic_complexity: int
    max_nesting_depth: int
    has_docstring: bool
    is_stub: bool
    is_trivial_wrapper: bool
    body_hash: str | None


@dataclass(frozen=True)
class SlopAnalysisReport:
    """Aggregate AST slop analysis with weighted score, grade, and remediation plan."""

    valid_syntax: bool
    total_lines: int
    code_lines: int
    comment_lines: int
    docstring_lines: int
    blank_lines: int
    comment_to_code_ratio: float
    function_count: int
    duplicate_groups: tuple[tuple[str, ...], ...]
    slop_score: float
    grade: str
    findings: tuple[SlopFinding, ...] = field(default_factory=tuple)
    functions: tuple[FunctionMetrics, ...] = field(default_factory=tuple)
    recommendations: tuple[str, ...] = field(default_factory=tuple)
    syntax_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize analysis report into JSON-compatible telemetry."""
        return {
            "valid_syntax": self.valid_syntax,
            "total_lines": self.total_lines,
            "code_lines": self.code_lines,
            "comment_lines": self.comment_lines,
            "docstring_lines": self.docstring_lines,
            "comment_to_code_ratio": self.comment_to_code_ratio,
            "function_count": self.function_count,
            "slop_score": self.slop_score,
            "grade": self.grade,
            "duplicate_groups": [list(g) for g in self.duplicate_groups],
            "finding_count": len(self.findings),
            "findings": [
                {
                    "rule_id": f.rule_id,
                    "severity": f.severity,
                    "line": f.line,
                    "symbol": f.symbol,
                    "message": f.message,
                    "suggestion": f.suggestion,
                }
                for f in self.findings
            ],
            "recommendations": list(self.recommendations),
            "syntax_error": self.syntax_error,
        }


class _AstNormalizer(ast.NodeTransformer):
    """Canonicalize identifiers and literal strings for duplicate-body hashing."""

    def visit_Name(self, node: ast.Name) -> ast.AST:
        return ast.copy_location(ast.Name(id="_N", ctx=node.ctx), node)

    def visit_arg(self, node: ast.arg) -> ast.AST:
        return ast.copy_location(ast.arg(arg="_P", annotation=None), node)

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        if isinstance(node.value, str):
            return ast.copy_location(ast.Constant(value="_T"), node)
        return node


def _collect_docstring_lines(tree: ast.AST) -> set[int]:
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr):
                val = node.body[0].value
                if isinstance(val, ast.Constant) and isinstance(val.value, str):
                    end = getattr(node.body[0], "end_lineno", node.body[0].lineno) or node.body[0].lineno
                    lines.update(range(node.body[0].lineno, end + 1))
    return lines


def _strip_docstring_stmts(body: Sequence[ast.stmt]) -> list[ast.stmt]:
    if body and isinstance(body[0], ast.Expr):
        val = body[0].value
        if isinstance(val, ast.Constant) and isinstance(val.value, str):
            return list(body[1:])
    return list(body)


def _compute_cyclomatic_complexity(node: ast.AST) -> int:
    score = 1
    for child in ast.walk(node):
        if isinstance(child, _BRANCH_NODES):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += max(0, len(child.values) - 1)
        elif isinstance(child, ast.comprehension):
            score += 1 + len(child.ifs)
    return score


def _compute_max_nesting(stmts: Sequence[ast.stmt], current: int = 0) -> int:
    best = current
    nesting_types = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try, ast.Match)
    for stmt in stmts:
        if isinstance(stmt, nesting_types):
            depth = current + 1
            best = max(best, depth)
            for field_name in ("body", "orelse", "finalbody"):
                sub = getattr(stmt, field_name, None)
                if isinstance(sub, list):
                    best = max(best, _compute_max_nesting(sub, depth))
            if isinstance(stmt, ast.Try):
                for handler in stmt.handlers:
                    best = max(best, _compute_max_nesting(handler.body, depth))
    return best


def _is_empty_stub(body: Sequence[ast.stmt]) -> bool:
    meaningful = _strip_docstring_stmts(body)
    if not meaningful:
        return True
    for stmt in meaningful:
        if isinstance(stmt, ast.Pass):
            continue
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis:
            continue
        if isinstance(stmt, ast.Return) and stmt.value is None:
            continue
        return False
    return True


def _is_not_implemented_stub(body: Sequence[ast.stmt]) -> bool:
    meaningful = _strip_docstring_stmts(body)
    if len(meaningful) != 1:
        return False
    stmt = meaningful[0]
    if not isinstance(stmt, ast.Raise) or stmt.exc is None:
        return False
    exc = stmt.exc
    if isinstance(exc, ast.Name) and exc.id == "NotImplementedError":
        return True
    if isinstance(exc, ast.Call) and isinstance(exc.func, ast.Name) and exc.func.id == "NotImplementedError":
        return True
    return False


def _is_trivial_wrapper(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    meaningful = _strip_docstring_stmts(fn.body)
    if len(meaningful) != 1:
        return False
    stmt = meaningful[0]
    if isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Call):
        arg_names = [a.arg for a in fn.args.args if a.arg not in ("self", "cls")]
        call_args = stmt.value.args
        if len(call_args) == len(arg_names) and not stmt.value.keywords:
            if all(isinstance(ca, ast.Name) and ca.id == pn for ca, pn in zip(call_args, arg_names)):
                return True
    return False


def _hash_function_body(body: Sequence[ast.stmt]) -> str | None:
    meaningful = _strip_docstring_stmts(body)
    if len(meaningful) < 4:
        return None
    normalized = [_AstNormalizer().visit(ast.fix_missing_locations(stmt)) for stmt in meaningful]
    dump = ast.dump(ast.Module(body=normalized, type_ignores=[]), include_attributes=False)
    return hashlib.sha256(dump.encode("utf-8")).hexdigest()[:16]


def _scan_unreachable_blocks(stmts: Sequence[ast.stmt], symbol: str, findings: list[SlopFinding]) -> None:
    terminated = False
    for stmt in stmts:
        if terminated:
            findings.append(
                SlopFinding(
                    "unreachable_code",
                    "high",
                    stmt.lineno,
                    symbol,
                    f"Statement ({type(stmt).__name__}) is unreachable after control-flow exit",
                    SEVERITY_WEIGHTS["high"],
                    "Remove dead code or fix conditional branching so statement can execute.",
                )
            )
            break
        if isinstance(stmt, _TERMINAL_NODES):
            terminated = True
        else:
            for attr in ("body", "orelse", "finalbody"):
                sub = getattr(stmt, attr, None)
                if isinstance(sub, list):
                    _scan_unreachable_blocks(sub, symbol, findings)
            if isinstance(stmt, ast.Try):
                for handler in stmt.handlers:
                    _scan_unreachable_blocks(handler.body, symbol, findings)


def _scan_exception_handlers(tree: ast.AST, findings: list[SlopFinding]) -> None:
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        is_bare = node.type is None
        is_broad = isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException")
        only_silent = all(
            isinstance(s, (ast.Pass, ast.Continue))
            or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and s.value.value is Ellipsis)
            for s in node.body
        )
        if is_bare and only_silent:
            findings.append(
                SlopFinding(
                    "bare_except_swallowed",
                    "critical",
                    node.lineno,
                    "<except>",
                    "Bare except silently swallows all errors including KeyboardInterrupt",
                    SEVERITY_WEIGHTS["critical"],
                    "Catch specific exception types and log or re-raise with context.",
                )
            )
        elif is_bare:
            findings.append(
                SlopFinding(
                    "bare_except",
                    "high",
                    node.lineno,
                    "<except>",
                    "Bare except clause catches system-exiting exceptions",
                    SEVERITY_WEIGHTS["high"],
                    "Replace bare 'except:' with explicit exception class(es).",
                )
            )
        elif is_broad and only_silent:
            findings.append(
                SlopFinding(
                    "swallowed_exception",
                    "high",
                    node.lineno,
                    "<except>",
                    f"Broad 'except {node.type.id}' silently swallows failures",
                    SEVERITY_WEIGHTS["high"],
                    "Handle expected failures narrowly or propagate/record structured errors.",
                )
            )


def _scan_unused_imports(tree: ast.Module, findings: list[SlopFinding]) -> None:
    imported: dict[str, int] = {}
    used_names: set[str] = set()
    all_exports: set[str] = set()

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                if not bound.startswith("_"):
                    imported.setdefault(bound, node.lineno)
        elif isinstance(node, ast.ImportFrom):
            if node.module == "__future__":
                continue
            for alias in node.names:
                if alias.name == "*":
                    continue
                bound = alias.asname or alias.name
                if not bound.startswith("_"):
                    imported.setdefault(bound, node.lineno)
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "__all__" and isinstance(node.value, (ast.List, ast.Tuple)):
                    for elt in node.value.elts:
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                            all_exports.add(elt.value)

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used_names.add(node.id)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            for token in re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", node.value):
                if token in imported:
                    used_names.add(token)

    for name, lineno in sorted(imported.items(), key=lambda item: item[1]):
        if name not in used_names and name not in all_exports:
            findings.append(
                SlopFinding(
                    "unused_import",
                    "low",
                    lineno,
                    name,
                    f"Imported symbol '{name}' appears unused in module",
                    SEVERITY_WEIGHTS["low"],
                    f"Remove unused import '{name}' to keep module surface minimal.",
                )
            )


def _scan_unused_locals_and_shadows(fn: ast.FunctionDef | ast.AsyncFunctionDef, findings: list[SlopFinding]) -> None:
    assigned: dict[str, int] = {}
    loaded: set[str] = set()
    for arg in list(fn.args.args) + list(fn.args.kwonlyargs):
        if arg.arg in _SUSPICIOUS_BUILTIN_SHADOWS:
            findings.append(
                SlopFinding(
                    "shadowed_builtin",
                    "medium",
                    fn.lineno,
                    fn.name,
                    f"Parameter '{arg.arg}' shadows Python builtin",
                    SEVERITY_WEIGHTS["medium"],
                    f"Rename parameter '{arg.arg}' to a domain-specific identifier.",
                )
            )
    for node in ast.walk(fn):
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Store):
                if not node.id.startswith("_"):
                    assigned.setdefault(node.id, node.lineno)
                if node.id in _SUSPICIOUS_BUILTIN_SHADOWS:
                    findings.append(
                        SlopFinding(
                            "shadowed_builtin",
                            "low",
                            node.lineno,
                            fn.name,
                            f"Local variable '{node.id}' shadows Python builtin",
                            SEVERITY_WEIGHTS["low"],
                            f"Rename local variable '{node.id}' to avoid shadowing builtins.",
                        )
                    )
            elif isinstance(node.ctx, ast.Load):
                loaded.add(node.id)
    for var_name, lineno in sorted(assigned.items(), key=lambda item: item[1]):
        if var_name not in loaded:
            findings.append(
                SlopFinding(
                    "unused_local_var",
                    "low",
                    lineno,
                    fn.name,
                    f"Local variable '{var_name}' is assigned but never read in '{fn.name}'",
                    SEVERITY_WEIGHTS["low"],
                    f"Delete dead assignment '{var_name}' or use '_' if intentionally discarded.",
                )
            )


def _scan_uncalled_magic_builtins(tree: ast.AST, findings: list[SlopFinding]) -> None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            cname = node.func.id
            if cname in ("eval", "exec", "compile") and not cname.startswith("_"):
                findings.append(
                    SlopFinding(
                        "unsafe_dynamic_exec",
                        "critical",
                        node.lineno,
                        cname,
                        f"Dynamic code execution call '{cname}()' detected",
                        SEVERITY_WEIGHTS["critical"],
                        "Replace dynamic eval/exec with explicit AST/data parsing logic.",
                    )
                )


def _compute_grade(score: float) -> str:
    if score < 10.0:
        return "clean"
    if score < 25.0:
        return "review"
    if score < 50.0:
        return "risky"
    return "slop"


def _build_recommendations(findings: Sequence[SlopFinding], comment_ratio: float, dup_count: int) -> list[str]:
    rule_ids = {f.rule_id for f in findings}
    recs: list[str] = []
    if "empty_stub" in rule_ids or "not_implemented_placeholder" in rule_ids:
        recs.append("Implement stub/NotImplementedError functions or delete unrequested placeholders before merge.")
    if "swallowed_exception" in rule_ids or "bare_except_swallowed" in rule_ids:
        recs.append("Replace swallowed broad/bare except blocks with narrow exception handling and structured errors.")
    if "unreachable_code" in rule_ids:
        recs.append("Remove unreachable dead statements after return/raise/break/continue.")
    if dup_count > 0:
        recs.append("Consolidate duplicated function bodies into shared parameterized helpers.")
    if "high_complexity" in rule_ids or "deep_nesting" in rule_ids:
        recs.append("Refactor high-complexity/deeply nested functions into smaller cohesive units.")
    if comment_ratio > 0.45:
        recs.append("Trim verbose comment/docstring bloat to keep comment-to-code ratio balanced.")
    if not recs:
        recs.append("No significant AI-slop smells detected.")
    return recs


def analyze_python_slop(
    source: str,
    *,
    max_complexity: int = 12,
    max_nesting: int = 4,
    max_comment_ratio: float = 0.45,
) -> SlopAnalysisReport:
    """Run full pure-Python AST slop analysis and return weighted risk score and findings."""
    lines = source.splitlines()
    total_lines = len(lines)
    blank_lines = sum(1 for ln in lines if not ln.strip())
    comment_lines = sum(1 for ln in lines if ln.strip().startswith("#"))

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return SlopAnalysisReport(
            valid_syntax=False,
            total_lines=total_lines,
            code_lines=0,
            comment_lines=comment_lines,
            docstring_lines=0,
            blank_lines=blank_lines,
            comment_to_code_ratio=0.0,
            function_count=0,
            duplicate_groups=(),
            slop_score=100.0,
            grade="slop",
            findings=(
                SlopFinding(
                    "syntax_error",
                    "critical",
                    exc.lineno or 1,
                    "<module>",
                    f"Source failed to parse: {exc.msg}",
                    100.0,
                    "Fix syntax error before re-running Agent Trails slop analysis.",
                ),
            ),
            syntax_error=str(exc),
            recommendations=("Fix Python syntax errors before running downstream gates.",),
        )

    doc_lines_set = _collect_docstring_lines(tree)
    docstring_lines = len(doc_lines_set)
    code_lines = sum(
        1
        for idx, ln in enumerate(lines, start=1)
        if ln.strip() and not ln.strip().startswith("#") and idx not in doc_lines_set
    )
    comment_ratio = round((comment_lines + docstring_lines) / max(1, code_lines), 3)
    findings: list[SlopFinding] = []

    for idx, ln in enumerate(lines, start=1):
        if TODO_RE.search(ln):
            findings.append(
                SlopFinding(
                    "todo_comment",
                    "low",
                    idx,
                    "<comment>",
                    f"Unresolved placeholder marker: {ln.strip()[:80]}",
                    SEVERITY_WEIGHTS["low"],
                    "Complete the deferred task or track it in a linked issue before merge.",
                )
            )

    if code_lines >= 15 and comment_ratio > max_comment_ratio:
        findings.append(
            SlopFinding(
                "comment_bloat",
                "medium",
                1,
                "<module>",
                f"Comment/docstring-to-code ratio {comment_ratio:.2f} exceeds threshold {max_comment_ratio:.2f}",
                SEVERITY_WEIGHTS["medium"],
                "Remove redundant narrative comments that restate obvious code.",
            )
        )

    _scan_exception_handlers(tree, findings)
    _scan_unused_imports(tree, findings)
    _scan_uncalled_magic_builtins(tree, findings)
    _scan_unreachable_blocks(tree.body, "<module>", findings)

    fn_metrics: list[FunctionMetrics] = []
    hash_buckets: dict[str, list[str]] = defaultdict(list)

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        meaningful = _strip_docstring_stmts(node.body)
        has_doc = len(meaningful) != len(node.body)
        is_stub = _is_empty_stub(node.body)
        is_not_impl = _is_not_implemented_stub(node.body)
        is_wrap = _is_trivial_wrapper(node)
        complexity = _compute_cyclomatic_complexity(node)
        nesting = _compute_max_nesting(node.body)
        body_hash = _hash_function_body(node.body)
        end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno

        fn_metrics.append(
            FunctionMetrics(
                name=node.name,
                lineno=node.lineno,
                end_lineno=end_ln,
                statement_count=len(meaningful),
                cyclomatic_complexity=complexity,
                max_nesting_depth=nesting,
                has_docstring=has_doc,
                is_stub=is_stub or is_not_impl,
                is_trivial_wrapper=is_wrap,
                body_hash=body_hash,
            )
        )

        if is_stub:
            findings.append(
                SlopFinding(
                    "empty_stub",
                    "high",
                    node.lineno,
                    node.name,
                    f"Function '{node.name}' is an empty/pass/ellipsis stub",
                    SEVERITY_WEIGHTS["high"],
                    "Implement real domain logic or remove the stub.",
                )
            )
        elif is_not_impl:
            findings.append(
                SlopFinding(
                    "not_implemented_placeholder",
                    "high",
                    node.lineno,
                    node.name,
                    f"Function '{node.name}' only raises NotImplementedError",
                    SEVERITY_WEIGHTS["high"],
                    "Provide a concrete implementation or mark clearly as abstract Protocol.",
                )
            )
        if is_wrap:
            findings.append(
                SlopFinding(
                    "trivial_wrapper",
                    "low",
                    node.lineno,
                    node.name,
                    f"Function '{node.name}' trivially forwards arguments without added logic",
                    SEVERITY_WEIGHTS["low"],
                    "Call the underlying function directly unless required by a public contract.",
                )
            )
        if complexity > max_complexity:
            findings.append(
                SlopFinding(
                    "high_complexity",
                    "medium",
                    node.lineno,
                    node.name,
                    f"Cyclomatic complexity {complexity} exceeds limit {max_complexity}",
                    SEVERITY_WEIGHTS["medium"],
                    "Decompose branchy logic into focused helper functions.",
                )
            )
        if nesting > max_nesting:
            findings.append(
                SlopFinding(
                    "deep_nesting",
                    "medium",
                    node.lineno,
                    node.name,
                    f"Nesting depth {nesting} exceeds limit {max_nesting}",
                    SEVERITY_WEIGHTS["medium"],
                    "Use early returns and guard clauses to flatten control flow.",
                )
            )
        if body_hash:
            hash_buckets[body_hash].append(f"{node.name}@{node.lineno}")
        _scan_unused_locals_and_shadows(node, findings)

    dup_groups = tuple(sorted(tuple(names) for names in hash_buckets.values() if len(names) > 1))
    for group in dup_groups:
        findings.append(
            SlopFinding(
                "duplicate_function_body",
                "high",
                1,
                group[0],
                f"Normalized AST duplicate body shared by: {', '.join(group)}",
                SEVERITY_WEIGHTS["high"],
                "Extract shared helper instead of repeating identical logic blocks.",
            )
        )

    raw_score = sum(f.weight for f in findings)
    slop_score = round(min(100.0, raw_score), 2)
    grade = _compute_grade(slop_score)
    recs = _build_recommendations(findings, comment_ratio, len(dup_groups))
    return SlopAnalysisReport(
        valid_syntax=True,
        total_lines=total_lines,
        code_lines=code_lines,
        comment_lines=comment_lines,
        docstring_lines=docstring_lines,
        blank_lines=blank_lines,
        comment_to_code_ratio=comment_ratio,
        function_count=len(fn_metrics),
        duplicate_groups=dup_groups,
        slop_score=slop_score,
        grade=grade,
        findings=tuple(findings),
        functions=tuple(fn_metrics),
        recommendations=tuple(recs),
    )
