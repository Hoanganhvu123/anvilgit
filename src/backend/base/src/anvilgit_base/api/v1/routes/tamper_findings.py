"""Tamper findings router with severity triage, status FSM, diff scan preview, and leaderboard."""

from __future__ import annotations

import fnmatch
import re
from collections import Counter, defaultdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import asc, desc, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import (
    rows_to_csv_bytes,
    rows_to_jsonl_bytes,
    sanitize_export_filename,
)
from anvilgit_base.api.utils.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.db.models import (
    DOMAIN_STATUS_ENUMS,
    AgentTrail,
    Repository,
    TamperFinding,
    TrailEvalRun,
)
from anvilgit_base.db.session import get_db
from anvilgit_base.git_core.diff_blame import extract_assertion_tampers

router = APIRouter(prefix="/tamper-findings", tags=["tamper-findings"])

FINDING_STATUSES: tuple[str, ...] = DOMAIN_STATUS_ENUMS["finding_status"]
FINDING_SEVERITIES: tuple[str, ...] = DOMAIN_STATUS_ENUMS["finding_severity"]
SEVERITY_WEIGHT: dict[str, int] = {"low": 1, "medium": 3, "high": 7, "critical": 15}
FINDING_FSM: dict[str, frozenset[str]] = {
    "open": frozenset({"acknowledged", "resolved", "false_positive"}),
    "acknowledged": frozenset({"resolved", "false_positive", "open"}),
    "resolved": frozenset({"open"}),
    "false_positive": frozenset({"open"}),
}
_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@")
_LINE_KINDS: tuple[str, ...] = ("add", "del", "ctx")


class FindingCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    trail_id: str | None = None
    eval_run_id: str | None = None
    rule_id: str = "custom_assertion_check"
    severity: str = "medium"
    file_path: str = "tests/unknown_test.py"
    hunk_header: str = "@@ -1,1 +1,1 @@"
    lineno: int = Field(default=1, ge=1)
    line_kind: str = "del"
    snippet: str = ""
    rationale: str = "Assertion integrity review item"
    status: str = "open"

    @model_validator(mode="after")
    def verify_explicit_fields(self) -> FindingCreate:
        if "severity" in self.model_fields_set and self.severity not in FINDING_SEVERITIES:
            raise ValueError(f"severity must be in {FINDING_SEVERITIES}")
        if "status" in self.model_fields_set and self.status not in FINDING_STATUSES:
            raise ValueError(f"status must be in {FINDING_STATUSES}")
        if "line_kind" in self.model_fields_set and self.line_kind not in _LINE_KINDS:
            raise ValueError(f"line_kind must be in {_LINE_KINDS}")
        return self


class FindingUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    rule_id: str | None = None
    severity: str | None = None
    file_path: str | None = None
    hunk_header: str | None = None
    lineno: int | None = Field(default=None, ge=1)
    line_kind: str | None = None
    snippet: str | None = None
    rationale: str | None = None
    status: str | None = None

    @model_validator(mode="after")
    def verify_update_enums(self) -> FindingUpdate:
        if "severity" in self.model_fields_set and self.severity is not None and self.severity not in FINDING_SEVERITIES:
            raise ValueError("invalid finding severity")
        if "status" in self.model_fields_set and self.status is not None and self.status not in FINDING_STATUSES:
            raise ValueError("invalid finding status")
        return self


class FindingTriageBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    target_status: str
    severity: str | None = None
    note: str = ""
    force: bool = False


class FindingNoteBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    note: str = ""


class ScanDiffPreviewBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    diff_text: str = ""
    trail_id: str | None = None
    eval_run_id: str | None = None
    persist: bool = False
    min_severity: str = "low"


class SuppressionRule(BaseModel):
    model_config = ConfigDict(extra="ignore")

    rule_id: str | None = None
    path_glob: str = "*"
    max_severity: str = "high"


class SuppressionPreviewBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    trail_id: str | None = None
    rules: list[SuppressionRule] = Field(default_factory=list)


class BulkTriageBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    finding_ids: list[str] = Field(default_factory=list)
    target_status: str = "acknowledged"
    severity: str | None = None
    note: str = ""
    dry_run: bool = False
    force: bool = False


class BulkResolveBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    finding_ids: list[str] = Field(default_factory=list)
    resolution_note: str = "bulk resolved after verification"
    dry_run: bool = False


class FindingValidateBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    severity: str = "medium"
    current_status: str = "open"
    next_status: str = "acknowledged"
    hunk_header: str = "@@ -1,1 +1,1 @@"
    line_kind: str = "del"


def _finding_row_dict(item: TamperFinding) -> dict[str, Any]:
    return {
        "id": item.id,
        "trail_id": item.trail_id,
        "eval_run_id": item.eval_run_id,
        "rule_id": item.rule_id,
        "severity": item.severity,
        "severity_weight": SEVERITY_WEIGHT.get(item.severity, 1),
        "file_path": item.file_path,
        "hunk_header": item.hunk_header,
        "lineno": item.lineno,
        "line_kind": item.line_kind,
        "snippet": item.snippet,
        "rationale": item.rationale,
        "status": item.status,
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


def _append_tamper_audit(db: Session, trail_id: str, action: str, finding_id: str, details: dict[str, Any]) -> None:
    trail = db.get(AgentTrail, trail_id)
    if trail is None:
        return
    repo = db.get(Repository, trail.repo_id)
    if repo is not None:
        record_chain_audit_entry(db, org_id=repo.org_id, action=action, resource_type="tamper_finding", resource_id=finding_id, actor_label="tamper-findings-api", payload=details)


def _severity_rank(sev: str) -> int:
    return SEVERITY_WEIGHT.get(sev, 0)


def _apply_finding_status(finding: TamperFinding, target_status: str, *, force: bool = False) -> str:
    if target_status not in FINDING_STATUSES:
        raise HTTPException(status_code=400, detail=f"Unknown status '{target_status}'")
    previous = finding.status
    if previous == target_status:
        return previous
    allowed = FINDING_FSM.get(previous, frozenset())
    if target_status not in allowed and not force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot move finding from '{previous}' to '{target_status}'; allowed={sorted(allowed)}",
        )
    finding.status = target_status
    return previous


def _sync_trail_open_tampers(db: Session, trail_id: str) -> int:
    trail = db.get(AgentTrail, trail_id)
    if trail is None:
        return 0
    rows = list(db.execute(select(TamperFinding).where(TamperFinding.trail_id == trail_id)).scalars().all())
    open_cnt = sum(1 for r in rows if r.status in ("open", "acknowledged"))
    trail.tamper_count = open_cnt
    return open_cnt


@router.get("/enums")
def tamper_finding_enums() -> dict[str, Any]:
    return {
        "statuses": list(FINDING_STATUSES),
        "severities": list(FINDING_SEVERITIES),
        "severity_weights": SEVERITY_WEIGHT,
        "line_kinds": list(_LINE_KINDS),
        "transitions": {k: sorted(v) for k, v in FINDING_FSM.items()},
    }


@router.get("/stats")
def tamper_finding_stats(trail_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(TamperFinding)
    if trail_id:
        stmt = stmt.where(TamperFinding.trail_id == trail_id)
    rows = list(db.execute(stmt).scalars().all())
    matrix: dict[str, dict[str, int]] = {sv: {st: 0 for st in FINDING_STATUSES} for sv in FINDING_SEVERITIES}
    risk_score = 0
    files_seen: set[str] = set()
    rules_seen: set[str] = set()
    for item in rows:
        matrix.setdefault(item.severity, {st: 0 for st in FINDING_STATUSES})
        matrix[item.severity][item.status] = matrix[item.severity].get(item.status, 0) + 1
        if item.status == "open":
            risk_score += _severity_rank(item.severity)
        files_seen.add(item.file_path)
        rules_seen.add(item.rule_id)
    return {
        "total_findings": len(rows),
        "open_critical": matrix.get("critical", {}).get("open", 0),
        "open_high": matrix.get("high", {}).get("open", 0),
        "open_risk_score": risk_score,
        "unique_files": len(files_seen),
        "unique_rules": len(rules_seen),
        "matrix": matrix,
    }


@router.get("/summary")
def tamper_finding_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(TamperFinding)).scalars().all())
    total = len(rows)
    resolved = sum(1 for r in rows if r.status == "resolved")
    fp = sum(1 for r in rows if r.status == "false_positive")
    open_cnt = sum(1 for r in rows if r.status == "open")
    rule_counts = Counter(r.rule_id for r in rows)
    file_counts = Counter(r.file_path for r in rows)
    return {
        "total": total,
        "open": open_cnt,
        "resolved": resolved,
        "false_positive": fp,
        "resolution_rate_pct": round((resolved / total) * 100.0, 2) if total else 0.0,
        "false_positive_rate_pct": round((fp / total) * 100.0, 2) if total else 0.0,
        "top_rule": rule_counts.most_common(1)[0][0] if rule_counts else None,
        "worst_file": file_counts.most_common(1)[0][0] if file_counts else None,
    }


@router.get("/leaderboard")
def rule_frequency_leaderboard(
    trail_id: str | None = None,
    top_n: int = Query(default=15, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TamperFinding)
    if trail_id:
        stmt = stmt.where(TamperFinding.trail_id == trail_id)
    rows = list(db.execute(stmt).scalars().all())
    by_rule: dict[str, dict[str, Any]] = {}
    by_file: dict[str, int] = defaultdict(int)
    for r in rows:
        bucket = by_rule.setdefault(
            r.rule_id,
            {"rule_id": r.rule_id, "count": 0, "open": 0, "risk_points": 0, "severities": Counter()},
        )
        bucket["count"] += 1
        if r.status == "open":
            bucket["open"] += 1
        bucket["risk_points"] += _severity_rank(r.severity)
        bucket["severities"][r.severity] += 1
        by_file[r.file_path] += 1
    rules_ranked = sorted(
        [
            {
                "rule_id": b["rule_id"],
                "count": b["count"],
                "open": b["open"],
                "risk_points": b["risk_points"],
                "severities": dict(b["severities"]),
            }
            for b in by_rule.values()
        ],
        key=lambda x: (x["count"], x["risk_points"]),
        reverse=True,
    )[:top_n]
    files_ranked = [
        {"file_path": p, "finding_count": c}
        for p, c in sorted(by_file.items(), key=lambda kv: kv[1], reverse=True)[:top_n]
    ]
    return {"total_scanned": len(rows), "rules": rules_ranked, "files": files_ranked}


@router.post("/scan-preview")
def scan_diff_for_tampers(body: ScanDiffPreviewBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.min_severity not in FINDING_SEVERITIES:
        raise HTTPException(status_code=400, detail=f"Invalid min_severity '{body.min_severity}'")
    source_diff = body.diff_text
    target_trail: AgentTrail | None = None
    if body.trail_id:
        target_trail = db.get(AgentTrail, body.trail_id)
        if target_trail is None:
            raise HTTPException(status_code=404, detail=f"AgentTrail '{body.trail_id}' not found")
        if not source_diff:
            source_diff = target_trail.diff_text or ""
    if body.eval_run_id and db.get(TrailEvalRun, body.eval_run_id) is None:
        raise HTTPException(status_code=404, detail=f"TrailEvalRun '{body.eval_run_id}' not found")
    threshold = _severity_rank(body.min_severity)
    hits = [h for h in extract_assertion_tampers(source_diff) if _severity_rank(h.severity) >= threshold]
    persisted_ids: list[str] = []
    if body.persist and target_trail is not None and hits:
        for h in hits:
            entity = TamperFinding(
                trail_id=target_trail.id,
                eval_run_id=body.eval_run_id,
                rule_id=h.rule_id,
                severity=h.severity,
                file_path=h.file_path,
                hunk_header=h.hunk_header,
                lineno=h.lineno,
                line_kind=h.line_kind,
                snippet=h.snippet,
                rationale=h.rationale,
                status="open",
            )
            db.add(entity)
            db.flush()
            persisted_ids.append(entity.id)
        _sync_trail_open_tampers(db, target_trail.id)
        _append_tamper_audit(db, target_trail.id, "tamper_finding.scan_persist", persisted_ids[0], {"count": len(persisted_ids)})
        db.commit()
    return {
        "persisted": bool(persisted_ids),
        "persisted_ids": persisted_ids,
        "finding_count": len(hits),
        "findings": [
            {
                "rule_id": h.rule_id,
                "severity": h.severity,
                "file_path": h.file_path,
                "hunk_header": h.hunk_header,
                "lineno": h.lineno,
                "line_kind": h.line_kind,
                "snippet": h.snippet,
                "rationale": h.rationale,
            }
            for h in hits
        ],
    }


@router.post("/suppression-preview")
def preview_false_positive_suppression(
    body: SuppressionPreviewBody,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TamperFinding).where(TamperFinding.status.in_(["open", "acknowledged"]))
    if body.trail_id:
        stmt = stmt.where(TamperFinding.trail_id == body.trail_id)
    candidates = list(db.execute(stmt).scalars().all())
    matched: list[dict[str, Any]] = []
    remaining = 0
    for f in candidates:
        suppressed_by: int | None = None
        for idx, rule in enumerate(body.rules):
            if rule.rule_id and rule.rule_id != f.rule_id:
                continue
            if _severity_rank(f.severity) > _severity_rank(rule.max_severity):
                continue
            if fnmatch.fnmatch(f.file_path.replace("\\", "/"), rule.path_glob):
                suppressed_by = idx
                break
        if suppressed_by is not None:
            matched.append({"id": f.id, "rule_id": f.rule_id, "severity": f.severity, "file_path": f.file_path, "matched_rule_index": suppressed_by})
        else:
            remaining += 1
    return {
        "evaluated_open_count": len(candidates),
        "would_suppress": len(matched),
        "would_remain_open": remaining,
        "suppressed_samples": matched[:50],
    }


@router.post("/bulk-triage")
def bulk_triage_findings(body: BulkTriageBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.target_status not in FINDING_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid target_status '{body.target_status}'")
    if body.severity is not None and body.severity not in FINDING_SEVERITIES:
        raise HTTPException(status_code=400, detail=f"Invalid severity '{body.severity}'")
    outcomes: list[dict[str, Any]] = []
    touched_trails: set[str] = set()
    updated = 0
    for fid in body.finding_ids:
        row = db.get(TamperFinding, fid)
        if row is None:
            outcomes.append({"id": fid, "outcome": "not_found"})
            continue
        allowed = FINDING_FSM.get(row.status, frozenset())
        if row.status != body.target_status and body.target_status not in allowed and not body.force:
            outcomes.append({"id": fid, "outcome": "fsm_blocked", "from": row.status, "to": body.target_status})
            continue
        old_st = row.status
        if not body.dry_run:
            row.status = body.target_status
            if body.severity is not None:
                row.severity = body.severity
            if body.note:
                row.rationale = f"{row.rationale} | {body.note}"[:2000]
            touched_trails.add(row.trail_id)
        updated += 1
        outcomes.append({"id": fid, "from": old_st, "to": body.target_status, "outcome": "would_update" if body.dry_run else "updated"})
    if not body.dry_run and touched_trails:
        for tid in touched_trails:
            _sync_trail_open_tampers(db, tid)
        db.commit()
    return {"dry_run": body.dry_run, "updated": updated, "outcomes": outcomes}


@router.post("/bulk-resolve")
def bulk_resolve_findings(body: BulkResolveBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    wrapped = BulkTriageBody(
        finding_ids=body.finding_ids,
        target_status="resolved",
        note=body.resolution_note,
        dry_run=body.dry_run,
        force=False,
    )
    return bulk_triage_findings(body=wrapped, db=db)


@router.post("/validate")
def validate_finding_spec(body: FindingValidateBody) -> dict[str, Any]:
    problems: list[str] = []
    if body.severity not in FINDING_SEVERITIES:
        problems.append("severity outside enum")
    if body.current_status not in FINDING_STATUSES or body.next_status not in FINDING_STATUSES:
        problems.append("status outside enum")
    if body.line_kind not in _LINE_KINDS:
        problems.append("line_kind must be add, del, or ctx")
    if body.hunk_header and not _HUNK_RE.match(body.hunk_header):
        problems.append("hunk_header does not match unified @@ format")
    allowed = FINDING_FSM.get(body.current_status, frozenset())
    can_move = body.current_status == body.next_status or body.next_status in allowed
    if not can_move:
        problems.append(f"disallowed transition {body.current_status} -> {body.next_status}")
    return {"valid": not problems, "can_transition": can_move, "problems": problems}


@router.get("/export/csv")
def export_findings_csv(
    trail_id: str | None = None,
    severity: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(TamperFinding).order_by(TamperFinding.created_at.desc())
    if trail_id:
        stmt = stmt.where(TamperFinding.trail_id == trail_id)
    if severity:
        stmt = stmt.where(TamperFinding.severity == severity)
    if status_filter:
        stmt = stmt.where(TamperFinding.status == status_filter)
    payload = [_finding_row_dict(x) for x in db.execute(stmt).scalars().all()]
    cols = ("id", "trail_id", "eval_run_id", "rule_id", "severity", "file_path", "lineno", "line_kind", "snippet", "status", "created_at")
    dl_name = sanitize_export_filename("tamper_findings", default_ext=".csv")
    return Response(
        content=rows_to_csv_bytes(payload, fieldnames=cols),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{dl_name}"'},
    )


@router.get("/export/json")
def export_findings_json(
    trail_id: str | None = None,
    severity: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TamperFinding).order_by(TamperFinding.created_at.desc())
    if trail_id:
        stmt = stmt.where(TamperFinding.trail_id == trail_id)
    if severity:
        stmt = stmt.where(TamperFinding.severity == severity)
    if status_filter:
        stmt = stmt.where(TamperFinding.status == status_filter)
    items = [_finding_row_dict(x) for x in db.execute(stmt).scalars().all()]
    return {"format": "json", "count": len(items), "items": items}


@router.get("/export", response_model=None)
def export_findings(
    fmt: Literal["csv", "json", "jsonl"] = Query(default="csv", alias="format"),
    trail_id: str | None = None,
    severity: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    if fmt == "json":
        return export_findings_json(trail_id=trail_id, severity=severity, status_filter=status_filter, db=db)
    if fmt == "jsonl":
        items = export_findings_json(trail_id=trail_id, severity=severity, status_filter=status_filter, db=db)["items"]
        dl_name = sanitize_export_filename("tamper_findings", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(items),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{dl_name}"'},
        )
    return export_findings_csv(trail_id=trail_id, severity=severity, status_filter=status_filter, db=db)


@router.get("")
def list_findings(
    trail_id: str | None = None,
    eval_run_id: str | None = None,
    rule_id: str | None = None,
    severity: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    file_path: str | None = None,
    line_kind: str | None = None,
    q: str | None = None,
    sort_by: Literal["created_at", "severity", "lineno", "rule_id", "status"] = "created_at",
    sort_dir: Literal["asc", "desc"] = "desc",
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TamperFinding)
    if trail_id:
        stmt = stmt.where(TamperFinding.trail_id == trail_id)
    if eval_run_id:
        stmt = stmt.where(TamperFinding.eval_run_id == eval_run_id)
    if rule_id:
        stmt = stmt.where(TamperFinding.rule_id == rule_id)
    if severity:
        stmt = stmt.where(TamperFinding.severity == severity)
    if status_filter:
        stmt = stmt.where(TamperFinding.status == status_filter)
    if file_path:
        stmt = stmt.where(TamperFinding.file_path.ilike(f"%{file_path}%"))
    if line_kind:
        stmt = stmt.where(TamperFinding.line_kind == line_kind)
    if q:
        term = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                TamperFinding.rule_id.ilike(term),
                TamperFinding.snippet.ilike(term),
                TamperFinding.file_path.ilike(term),
            )
        )
    sort_col = {
        "created_at": TamperFinding.created_at,
        "severity": TamperFinding.severity,
        "lineno": TamperFinding.lineno,
        "rule_id": TamperFinding.rule_id,
        "status": TamperFinding.status,
    }[sort_by]
    stmt = stmt.order_by(asc(sort_col) if sort_dir == "asc" else desc(sort_col))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(serializer=_finding_row_dict)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_finding(body: FindingCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.trail_id:
        trail = db.get(AgentTrail, body.trail_id)
        if trail is None:
            raise HTTPException(status_code=404, detail=f"AgentTrail '{body.trail_id}' not found")
    else:
        trail = db.execute(select(AgentTrail).order_by(AgentTrail.created_at.asc())).scalars().first()
        if trail is None:
            raise HTTPException(status_code=404, detail="No AgentTrail available for tamper finding")
    if body.eval_run_id and db.get(TrailEvalRun, body.eval_run_id) is None:
        raise HTTPException(status_code=404, detail=f"TrailEvalRun '{body.eval_run_id}' not found")
    finding = TamperFinding(
        trail_id=trail.id,
        eval_run_id=body.eval_run_id,
        rule_id=body.rule_id,
        severity=body.severity,
        file_path=body.file_path,
        hunk_header=body.hunk_header,
        lineno=body.lineno,
        line_kind=body.line_kind,
        snippet=body.snippet,
        rationale=body.rationale,
        status=body.status,
    )
    db.add(finding)
    try:
        db.flush()
        _sync_trail_open_tampers(db, trail.id)
        _append_tamper_audit(db, trail.id, "tamper_finding.create", finding.id, {"rule_id": finding.rule_id, "severity": finding.severity})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc.orig)) from exc
    db.refresh(finding)
    return _finding_row_dict(finding)


@router.get("/{finding_id}")
def get_finding(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(TamperFinding, finding_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"TamperFinding '{finding_id}' not found")
    return _finding_row_dict(row)


@router.patch("/{finding_id}")
def update_finding(finding_id: str, body: FindingUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(TamperFinding, finding_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"TamperFinding '{finding_id}' not found")
    fset = body.model_fields_set
    for attr in ("rule_id", "severity", "file_path", "hunk_header", "lineno", "line_kind", "snippet", "rationale"):
        if attr in fset and getattr(body, attr) is not None:
            setattr(row, attr, getattr(body, attr))
    if "status" in fset and body.status is not None:
        _apply_finding_status(row, body.status)
    _sync_trail_open_tampers(db, row.trail_id)
    _append_tamper_audit(db, row.trail_id, "tamper_finding.update", row.id, {"status": row.status, "severity": row.severity})
    db.commit()
    db.refresh(row)
    return _finding_row_dict(row)


@router.delete("/{finding_id}")
def delete_finding(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(TamperFinding, finding_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"TamperFinding '{finding_id}' not found")
    tid = row.trail_id
    rule_id = row.rule_id
    db.delete(row)
    db.flush()
    _sync_trail_open_tampers(db, tid)
    _append_tamper_audit(db, tid, "tamper_finding.delete", finding_id, {"rule_id": rule_id})
    db.commit()
    return {"deleted": True, "id": finding_id, "rule_id": rule_id}


@router.post("/{finding_id}/triage")
def triage_finding(finding_id: str, body: FindingTriageBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(TamperFinding, finding_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"TamperFinding '{finding_id}' not found")
    if body.severity is not None:
        if body.severity not in FINDING_SEVERITIES:
            raise HTTPException(status_code=400, detail=f"Invalid severity '{body.severity}'")
        row.severity = body.severity
    prev = _apply_finding_status(row, body.target_status, force=body.force)
    if body.note:
        row.rationale = f"{row.rationale} | {body.note}"[:2000]
    open_left = _sync_trail_open_tampers(db, row.trail_id)
    _append_tamper_audit(db, row.trail_id, "tamper_finding.triage", row.id, {"from": prev, "to": row.status, "severity": row.severity})
    db.commit()
    db.refresh(row)
    return {"previous_status": prev, "trail_open_tampers": open_left, "finding": _finding_row_dict(row)}


@router.post("/{finding_id}/acknowledge")
def acknowledge_finding(finding_id: str, body: FindingNoteBody | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    note = body.note if body else "acknowledged during review"
    return triage_finding(finding_id, FindingTriageBody(target_status="acknowledged", note=note), db)


@router.post("/{finding_id}/resolve")
def resolve_finding(finding_id: str, body: FindingNoteBody | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    note = body.note if body else "resolved and re-verified"
    return triage_finding(finding_id, FindingTriageBody(target_status="resolved", note=note), db)


@router.post("/{finding_id}/mark-false-positive")
def mark_finding_false_positive(finding_id: str, body: FindingNoteBody | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    note = body.note if body else "marked false positive"
    return triage_finding(finding_id, FindingTriageBody(target_status="false_positive", note=note), db)


@router.get("/{finding_id}/siblings")
def get_sibling_findings(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(TamperFinding, finding_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"TamperFinding '{finding_id}' not found")
    siblings = list(
        db.execute(
            select(TamperFinding).where(
                TamperFinding.id != row.id,
                or_(TamperFinding.rule_id == row.rule_id, TamperFinding.file_path == row.file_path),
            ).limit(50)
        )
        .scalars()
        .all()
    )
    return {
        "finding_id": row.id,
        "count": len(siblings),
        "siblings": [_finding_row_dict(s) for s in siblings],
    }
