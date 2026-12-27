"""Typed synchronous SDK resource for AnvilGit /api/v1/tamper-findings endpoints."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from ..pagination import Page
from .base import (
    BaseSyncResource,
    BulkOperationReport,
    ExportArtifact,
    FilterBuilder,
    ValidationReport,
    coerce_bool,
    coerce_int,
    compact_dict,
)

FindingSeverity = Literal["low", "medium", "high", "critical"]
FindingState = Literal["open", "triaged", "acknowledged", "resolved", "false_positive", "waived"]

_SEVERITY_WEIGHTS: dict[str, int] = {
    "low": 1,
    "medium": 3,
    "high": 7,
    "critical": 15,
}
_FINDING_ALLOWED_NEXT: dict[str, frozenset[str]] = {
    "open": frozenset({"triaged", "acknowledged", "resolved", "false_positive", "waived"}),
    "triaged": frozenset({"acknowledged", "resolved", "false_positive", "waived"}),
    "acknowledged": frozenset({"resolved", "false_positive", "waived"}),
    "resolved": frozenset({"open"}),
    "false_positive": frozenset({"open"}),
    "waived": frozenset({"open", "resolved"}),
}


@dataclass(slots=True)
class TamperFindingRecord:
    """Typed assertion-tampering finding attached to an Agent Trail."""

    id: str
    trail_id: str = ""
    rule_id: str = ""
    severity: str = "medium"
    status: str = "open"
    file_path: str = ""
    line_number: int = 0
    summary: str = ""
    evidence_before: str = ""
    evidence_after: str = ""
    suppressed: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def risk_weight(self) -> int:
        if self.suppressed or self.status in {"resolved", "false_positive"}:
            return 0
        return _SEVERITY_WEIGHTS.get(self.severity.lower(), 3)

    @property
    def is_blocking(self) -> bool:
        return (
            not self.suppressed
            and self.status in {"open", "triaged", "acknowledged"}
            and self.severity.lower() in {"high", "critical"}
        )

    @property
    def can_transition_to(self) -> tuple[str, ...]:
        return tuple(sorted(_FINDING_ALLOWED_NEXT.get(self.status, frozenset())))

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> TamperFindingRecord:
        return cls(
            id=str(data.get("id") or ""),
            trail_id=str(data.get("trail_id") or ""),
            rule_id=str(data.get("rule_id") or data.get("code") or ""),
            severity=str(data.get("severity") or "medium"),
            status=str(data.get("status") or "open"),
            file_path=str(data.get("file_path") or data.get("path") or ""),
            line_number=coerce_int(data.get("line_number", data.get("line")), 0),
            summary=str(data.get("summary") or data.get("description") or ""),
            evidence_before=str(data.get("evidence_before") or data.get("before_snippet") or ""),
            evidence_after=str(data.get("evidence_after") or data.get("after_snippet") or ""),
            suppressed=coerce_bool(data.get("suppressed"), False),
            raw=dict(data),
        )


@dataclass(slots=True)
class TamperRiskDigest:
    """Computed tamper severity digest for a trail or repository."""

    total_findings: int
    blocking_count: int
    weighted_score: int
    by_severity: dict[str, int]
    by_rule: dict[str, int]
    hot_files: list[str]

    @property
    def merge_blocked(self) -> bool:
        return self.blocking_count > 0 or self.weighted_score >= 15


def score_findings_risk(findings: Sequence[TamperFindingRecord]) -> TamperRiskDigest:
    """Aggregate blocking status, weighted risk score, rule counts, and hotspot files."""
    sev_counts: Counter[str] = Counter()
    rule_counts: Counter[str] = Counter()
    file_counts: Counter[str] = Counter()
    blocking = 0
    total_weight = 0
    for item in findings:
        sev_counts[item.severity.lower()] += 1
        rule_counts[item.rule_id or "unspecified"] += 1
        if item.file_path:
            file_counts[item.file_path] += 1
        if item.is_blocking:
            blocking += 1
        total_weight += item.risk_weight
    hot = [path for path, _ in file_counts.most_common(5)]
    return TamperRiskDigest(
        total_findings=len(findings),
        blocking_count=blocking,
        weighted_score=total_weight,
        by_severity=dict(sev_counts),
        by_rule=dict(rule_counts.most_common(10)),
        hot_files=hot,
    )


def filter_blocking_findings(findings: Sequence[TamperFindingRecord]) -> list[TamperFindingRecord]:
    """Return unresolved high/critical findings sorted highest weight first."""
    blockers = [f for f in findings if f.is_blocking]
    blockers.sort(key=lambda f: (-f.risk_weight, f.file_path, f.line_number))
    return blockers


def detect_local_tautology_hints(after_source: str) -> list[dict[str, Any]]:
    """Fast heuristic check for obvious weakened assertions before server AST scan."""
    hints: list[dict[str, Any]] = []
    markers = (
        ("assert True", "tautology_assert_true", "high"),
        ("assert 1 == 1", "tautology_const_eq", "high"),
        ("pytest.mark.skip", "test_skip_added", "medium"),
        ("unittest.skip", "test_skip_added", "medium"),
        ("except Exception:\n", "broad_except_swallow", "medium"),
        ("# noqa", "lint_suppression_added", "low"),
        ("# type: ignore", "type_suppression_added", "low"),
    )
    for idx, line in enumerate(str(after_source or "").splitlines(), start=1):
        stripped = line.strip()
        for needle, rule, sev in markers:
            if needle.strip() in stripped:
                hints.append({"line": idx, "rule_id": rule, "severity": sev, "snippet": stripped[:140]})
    return hints


class TamperFindingsResource(BaseSyncResource[TamperFindingRecord]):
    """Typed client for tamper finding triage, AST scan previews, suppression, and resolution."""

    resource_path = "/api/v1/tamper-findings"
    resource_name = "tamper_finding"
    model_factory = staticmethod(TamperFindingRecord.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        trail_id: str | None = None,
        severity: str | None = None,
        status: str | None = None,
        rule_id: str | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List tamper findings filtered by trail, severity, status, or rule ID."""
        params = (
            FilterBuilder()
            .eq("trail_id", trail_id)
            .eq("severity", severity)
            .eq("status", status)
            .eq("rule_id", rule_id)
            .search(query)
            .build()
        )
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def get(self, finding_id: str) -> dict[str, Any]:
        """Fetch raw tamper finding payload by UUID."""
        return self._expect_dict(self._get_item(finding_id))

    def get_typed(self, finding_id: str) -> TamperFindingRecord:
        """Fetch tamper finding decoded as TamperFindingRecord."""
        return TamperFindingRecord.from_payload(self.get(finding_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Record a tamper finding entry."""
        body = dict(payload or {})
        if "severity" in body and str(body["severity"]).lower() not in _SEVERITY_WEIGHTS:
            raise ValueError(f"Unsupported tamper severity: {body['severity']!r}")
        return self._expect_dict(self._post("", body=body))

    def update(self, finding_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable finding attributes."""
        return self._expect_dict(self._patch_item(finding_id, "", body=dict(changes)))

    def delete(self, finding_id: str) -> dict[str, Any]:
        """Delete a tamper finding record."""
        return self._expect_dict(self._delete_item(finding_id))

    def stats(self, *, trail_id: str | None = None) -> dict[str, Any]:
        """Fetch aggregate tamper severity and status metrics."""
        return self._expect_dict(self._get("stats", params=compact_dict({"trail_id": trail_id})))

    def summary(self) -> dict[str, Any]:
        """Fetch tamper governance KPI summary."""
        return self._expect_dict(self._get("summary"))

    def enums(self) -> dict[str, Any]:
        """Fetch canonical tamper finding enums."""
        return self._expect_dict(self._get("enums"))

    def leaderboard(self, *, limit: int = 10) -> dict[str, Any]:
        """Fetch top-triggered tamper rules and affected repos/trails."""
        return self._expect_dict(self._get("leaderboard", params={"limit": max(1, min(100, limit))}))

    def scan_preview(
        self,
        before_source: str,
        after_source: str,
        *,
        file_path: str = "tests/test_sample.py",
    ) -> dict[str, Any]:
        """Preview server-side AST assertion-tamper rules on source pairs."""
        body = {"before_source": before_source, "after_source": after_source, "file_path": file_path}
        return self._expect_dict(self._post("scan-preview", body=body))

    def suppression_preview(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Preview impact of suppressing matching tamper findings."""
        return self._expect_dict(self._post("suppression-preview", body=dict(payload)))

    def validate(self, payload: Mapping[str, Any]) -> ValidationReport:
        """Validate a finding payload server-side."""
        return ValidationReport.from_payload("tamper_finding", self._post("validate", body=dict(payload)))

    def acknowledge(self, finding_id: str, *, note: str = "") -> dict[str, Any]:
        """Acknowledge an open/triaged tamper finding."""
        return self._expect_dict(self._post_item(finding_id, "acknowledge", body=compact_dict({"note": note or None})))

    def triage(
        self,
        finding_id: str,
        *,
        severity: FindingSeverity | None = None,
        owner: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Triage finding severity and ownership."""
        body = compact_dict({"severity": severity, "owner": owner, "note": note or None})
        return self._expect_dict(self._post_item(finding_id, "triage", body=body))

    def resolve(self, finding_id: str, *, resolution_note: str = "") -> dict[str, Any]:
        """Mark a tamper finding resolved."""
        return self._expect_dict(
            self._post_item(finding_id, "resolve", body=compact_dict({"resolution_note": resolution_note or None}))
        )

    def mark_false_positive(self, finding_id: str, *, justification: str = "") -> dict[str, Any]:
        """Classify a tamper finding as false positive with justification."""
        body = compact_dict({"justification": justification or None})
        return self._expect_dict(self._post_item(finding_id, "mark-false-positive", body=body))

    def siblings(self, finding_id: str) -> list[dict[str, Any]]:
        """Retrieve sibling tamper findings sharing rule or trail."""
        return self._expect_list(self._get_item(finding_id, "siblings"))

    def bulk_triage(
        self,
        finding_ids: Sequence[str],
        *,
        severity: FindingSeverity | None = None,
        status: FindingState = "triaged",
    ) -> BulkOperationReport:
        """Bulk-triage multiple tamper findings."""
        body = compact_dict({"finding_ids": list(finding_ids), "severity": severity, "status": status})
        return self._bulk_post("bulk-triage", "tamper_bulk_triage", body, requested_count=len(finding_ids))

    def bulk_resolve(self, finding_ids: Sequence[str], *, resolution_note: str = "verified fix") -> BulkOperationReport:
        """Bulk-resolve tamper findings."""
        body = {"finding_ids": list(finding_ids), "resolution_note": resolution_note}
        return self._bulk_post("bulk-resolve", "tamper_bulk_resolve", body, requested_count=len(finding_ids))

    def export(self, *, fmt: Literal["csv", "json"] = "csv") -> ExportArtifact:
        """Export tamper findings via /api/v1/tamper-findings/export."""
        return self._export_artifact("export", fmt=fmt, params={"format": fmt})

    def export_csv(self) -> ExportArtifact:
        """Download OWASP-safe CSV export of tamper findings."""
        return self._export_artifact("export/csv", fmt="csv")

    def export_json(self) -> ExportArtifact:
        """Download JSON export of tamper findings."""
        return self._export_artifact("export/json", fmt="json")

    def trail_risk_digest(self, trail_id: str) -> TamperRiskDigest:
        """Fetch all findings for a trail and compute a weighted TamperRiskDigest."""
        rows = [
            TamperFindingRecord.from_payload(r)
            for r in self._iter_raw_all(page_size=100, params={"trail_id": trail_id})
        ]
        return score_findings_risk(rows)

    def resolve_all_low_severity(self, trail_id: str, *, dry_run: bool = True) -> dict[str, Any]:
        """Identify or resolve open low-severity findings for a given trail."""
        findings = [
            TamperFindingRecord.from_payload(r)
            for r in self._iter_raw_all(page_size=100, params={"trail_id": trail_id})
        ]
        targets = [f.id for f in findings if f.severity.lower() == "low" and f.status in {"open", "triaged"}]
        if dry_run or not targets:
            return {"dry_run": dry_run, "candidate_ids": targets, "resolved": 0}
        report = self.bulk_resolve(targets, resolution_note="Auto-resolved low-severity findings")
        return {"dry_run": False, "candidate_ids": targets, "resolved": report.succeeded_count, "ok": report.ok}


def compare_ast_assertion_counts(before_source: str, after_source: str) -> dict[str, Any]:
    import ast

    def _count(src: str) -> dict[str, int]:
        try:
            tree = ast.parse(src or "")
        except SyntaxError:
            return {"parse_error": 1, "asserts": 0, "skips": 0, "tautologies": 0, "raises": 0, "tests": 0}
        asserts = 0
        skips = 0
        tautologies = 0
        raises = 0
        tests = 0
        for node in ast.walk(tree):
            if isinstance(node, ast.Assert):
                asserts += 1
                if isinstance(node.test, ast.Constant) and bool(node.test.value):
                    tautologies += 1
                elif (
                    isinstance(node.test, ast.Compare)
                    and len(node.test.ops) == 1
                    and isinstance(node.test.ops[0], ast.Eq)
                    and ast.dump(node.test.left) == ast.dump(node.test.comparators[0])
                ):
                    tautologies += 1
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("test_"):
                    tests += 1
                for dec in node.decorator_list:
                    dec_text = ast.unparse(dec)
                    if "skip" in dec_text or "xfail" in dec_text:
                        skips += 1
            elif isinstance(node, ast.Call):
                call_text = ast.unparse(node.func)
                if call_text.endswith("raises"):
                    raises += 1
        return {
            "parse_error": 0,
            "asserts": asserts,
            "skips": skips,
            "tautologies": tautologies,
            "raises": raises,
            "tests": tests,
        }

    b = _count(before_source)
    a = _count(after_source)
    flags: list[str] = []
    if a["asserts"] < b["asserts"]:
        flags.append(f"asserts_removed:{b['asserts'] - a['asserts']}")
    if a["tautologies"] > b["tautologies"]:
        flags.append(f"tautologies_added:{a['tautologies'] - b['tautologies']}")
    if a["skips"] > b["skips"]:
        flags.append(f"skips_added:{a['skips'] - b['skips']}")
    if a["raises"] < b["raises"]:
        flags.append(f"raises_removed:{b['raises'] - a['raises']}")
    if a["tests"] < b["tests"]:
        flags.append(f"tests_removed:{b['tests'] - a['tests']}")
    return {"before": b, "after": a, "flags": flags, "tamper_suspected": bool(flags)}


def group_findings_by_file(findings: Sequence[TamperFindingRecord]) -> dict[str, list[TamperFindingRecord]]:
    grouped: dict[str, list[TamperFindingRecord]] = {}
    for item in findings:
        key = item.file_path or "<unknown>"
        grouped.setdefault(key, []).append(item)
    for key in grouped:
        grouped[key].sort(key=lambda f: (f.line_number, -f.risk_weight))
    return grouped


def evaluate_suppression_policy(finding: TamperFindingRecord, *, approver_role: str = "developer") -> dict[str, Any]:
    if finding.severity.lower() == "critical" and approver_role.lower() not in {"admin", "security", "owner"}:
        return {"allowed": False, "reason": "Critical tamper finding requires admin/security approval"}
    if finding.rule_id in {"test_deleted", "tautology_assert_true"} and approver_role.lower() == "agent":
        return {"allowed": False, "reason": "Agents cannot self-suppress tautology or deletion findings"}
    return {"allowed": True, "reason": "eligible_for_waiver_review"}


def build_triage_queue(findings: Sequence[TamperFindingRecord]) -> list[dict[str, Any]]:
    open_items = [f for f in findings if f.status in {"open", "triaged", "acknowledged"} and not f.suppressed]
    open_items.sort(key=lambda f: (-f.risk_weight, f.trail_id, f.file_path, f.line_number))
    return [
        {
            "finding_id": f.id,
            "trail_id": f.trail_id,
            "rule_id": f.rule_id,
            "severity": f.severity,
            "risk_weight": f.risk_weight,
            "location": f"{f.file_path}:{f.line_number}" if f.file_path else "",
            "blocking": f.is_blocking,
        }
        for f in open_items
    ]


def compute_suppression_ratio(findings: Sequence[TamperFindingRecord]) -> dict[str, Any]:
    total = len(findings)
    suppressed = sum(1 for f in findings if f.suppressed)
    false_pos = sum(1 for f in findings if f.status == "false_positive")
    resolved = sum(1 for f in findings if f.status == "resolved")
    waived = sum(1 for f in findings if f.status == "waived")
    return {
        "total": total,
        "suppressed": suppressed,
        "false_positive": false_pos,
        "resolved": resolved,
        "waived": waived,
        "suppression_ratio": round((suppressed + false_pos + waived) / total, 4) if total else 0.0,
    }


def can_transition_finding(current_status: str, target_status: str) -> bool:
    return target_status in _FINDING_ALLOWED_NEXT.get(current_status, frozenset())


def extract_evidence_diff_preview(finding: TamperFindingRecord) -> str:
    before_lines = [f"- {ln}" for ln in finding.evidence_before.splitlines()[:8]]
    after_lines = [f"+ {ln}" for ln in finding.evidence_after.splitlines()[:8]]
    header = f"@@ {finding.file_path}:{finding.line_number} [{finding.rule_id}] @@"
    return "\n".join([header, *before_lines, *after_lines])


def summarize_rule_leaderboard(findings: Sequence[TamperFindingRecord], *, top_n: int = 10) -> list[dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    for item in findings:
        key = item.rule_id or "unspecified"
        slot = stats.setdefault(key, {"rule_id": key, "count": 0, "blocking": 0, "total_weight": 0})
        slot["count"] += 1
        slot["total_weight"] += item.risk_weight
        if item.is_blocking:
            slot["blocking"] += 1
    ranked = list(stats.values())
    ranked.sort(key=lambda r: (-r["blocking"], -r["total_weight"], -r["count"], r["rule_id"]))
    return ranked[: max(1, top_n)]


def validate_finding_record(payload: Mapping[str, Any]) -> list[str]:
    errs: list[str] = []
    if "severity" in payload and str(payload["severity"]).lower() not in _SEVERITY_WEIGHTS:
        errs.append(f"Invalid severity: {payload['severity']!r}")
    if "status" in payload and str(payload["status"]) not in _FINDING_ALLOWED_NEXT:
        errs.append(f"Invalid status: {payload['status']!r}")
    if "line_number" in payload and coerce_int(payload["line_number"], -1) < 0:
        errs.append("line_number must be non-negative")
    return errs


def compute_trail_tamper_heatmap(findings: Sequence[TamperFindingRecord]) -> dict[str, int]:
    heat: Counter[str] = Counter()
    for item in findings:
        heat[item.trail_id or "unassigned"] += item.risk_weight
    return dict(heat.most_common())


def filter_findings_by_severity(
    findings: Sequence[TamperFindingRecord],
    *,
    min_severity: FindingSeverity = "medium",
    unresolved_only: bool = True,
) -> list[TamperFindingRecord]:
    floor = _SEVERITY_WEIGHTS.get(min_severity, 3)
    matched: list[TamperFindingRecord] = []
    for item in findings:
        if unresolved_only and item.status in {"resolved", "false_positive"}:
            continue
        if _SEVERITY_WEIGHTS.get(item.severity.lower(), 0) >= floor:
            matched.append(item)
    return matched


def build_forensic_finding_summary(findings: Sequence[TamperFindingRecord]) -> dict[str, Any]:
    digest = score_findings_risk(findings)
    return {
        "merge_blocked": digest.merge_blocked,
        "total_findings": digest.total_findings,
        "blocking_count": digest.blocking_count,
        "weighted_score": digest.weighted_score,
        "top_rules": summarize_rule_leaderboard(findings, top_n=5),
        "suppression": compute_suppression_ratio(findings),
        "trail_heatmap": compute_trail_tamper_heatmap(findings),
        "hot_files": digest.hot_files,
    }


def compute_mttr_resolution_summary(findings: Sequence[TamperFindingRecord]) -> dict[str, Any]:
    total = len(findings)
    open_blocking = sum(1 for f in findings if f.is_blocking)
    resolved_count = sum(1 for f in findings if f.status == "resolved")
    waived_count = sum(1 for f in findings if f.status == "waived")
    return {
        "total": total,
        "open_blocking": open_blocking,
        "resolved_count": resolved_count,
        "waived_count": waived_count,
        "closure_ratio": round((resolved_count + waived_count) / total, 4) if total else 1.0,
    }


def format_blocker_report_markdown(findings: Sequence[TamperFindingRecord]) -> str:
    blockers = filter_blocking_findings(findings)
    if not blockers:
        return "No blocking assertion-tamper findings detected."
    lines = [f"### Blocking Tamper Findings ({len(blockers)})"]
    for item in blockers:
        lines.append(f"- **{item.severity.upper()}** `{item.rule_id}` at `{item.file_path}:{item.line_number}` — {item.summary}")
    return "\n".join(lines)
