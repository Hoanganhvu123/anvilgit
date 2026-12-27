"""AST analysis helpers for Agent Trails slop detection and test-tampering checks."""

from anvilgit_base.helpers.ast_analysis.slop_detector import (
    FunctionMetrics,
    SlopAnalysisReport,
    SlopFinding,
    analyze_python_slop,
)
from anvilgit_base.helpers.ast_analysis.tamper_rules import (
    TamperDiffReport,
    TamperFinding,
    TestFunctionSnapshot,
    compare_test_sources,
    evaluate_waiver_eligibility,
)

__all__ = [
    "FunctionMetrics",
    "SlopAnalysisReport",
    "SlopFinding",
    "TamperDiffReport",
    "TamperFinding",
    "TestFunctionSnapshot",
    "analyze_python_slop",
    "compare_test_sources",
    "evaluate_waiver_eligibility",
]
