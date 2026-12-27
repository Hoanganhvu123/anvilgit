"""Agent trails router with TRL-XXXX codes, strict FSM, diff inspection, and dry-run gates."""

from __future__ import annotations

import re
import secrets
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import generate_trail_code
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.db.models import (
    DOMAIN_STATUS_ENUMS,
    AgentSession,
    AgentTrail,
    CommitRecord,
    EditRadiusReport,
    Repository,
    ReviewWaiver,
    TamperFinding,
    TrailEvalRun,
    User,
)
from anvilgit_base.db.session import get_db
from anvilgit_base.git_core.diff_blame import (
    calculate_edit_radius,
    compute_diff_fingerprint,
    extract_assertion_tampers,
    extract_touched_symbols,
    parse_unified_diff,
    summarize_diff_stats,
)

router = APIRouter(prefix="/agent-trails", tags=["agent-trails"])

TRAIL_STATUSES: tuple[str, ...] = DOMAIN_STATUS_ENUMS["trail_status"]
GATE_DECISIONS: tuple[str, ...] = DOMAIN_STATUS_ENUMS["gate_decision"]
RADIUS_TIERS: tuple[str, ...] = DOMAIN_STATUS_ENUMS["radius_tier"]
TRAIL_FSM: dict[str, frozenset[str]] = {
    "open": frozenset({"evaluating", "approved", "blocked", "closed"}),
    "evaluating": frozenset({"approved", "blocked", "open", "closed"}),
    "blocked": frozenset({"open", "evaluating", "approved", "closed"}),
    "approved": frozenset({"queued", "merged", "evaluating", "closed"}),
    "queued": frozenset({"merged", "blocked", "approved", "closed"}),
    "merged": frozenset(),
    "closed": frozenset({"open"}),
}
_TRL_SEQ_RE = re.compile(r"^TRL-(\d+)$")
_HEX_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")


class TrailCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    session_id: str | None = None
    trail_code: str | None = None
    title: str = "Untitled Agent Trail"
    description: str = ""
    source_branch: str = "stack/agent-auto"
    target_branch: str = "main"
    head_sha: str | None = None
    base_sha: str = ""
    change_id: str | None = None
    status: str = "open"
    gate_decision: str = "pending"
    eval_score: float = Field(default=0.0, ge=0.0, le=100.0)
    slop_score: float = Field(default=0.0, ge=0.0, le=100.0)
    tamper_count: int = Field(default=0, ge=0)
    radius_tier: str = "low"
    declared_globs_json: list[str] = Field(default_factory=list)
    diff_text: str = ""
    created_by: str | None = None
    analyze_diff: bool = True

    @model_validator(mode="after")
    def validate_explicit_enums(self) -> TrailCreate:
        if "status" in self.model_fields_set and self.status not in TRAIL_STATUSES:
            raise ValueError(f"status must be one of {TRAIL_STATUSES}")
        if "gate_decision" in self.model_fields_set and self.gate_decision not in GATE_DECISIONS:
            raise ValueError(f"gate_decision must be one of {GATE_DECISIONS}")
        if "radius_tier" in self.model_fields_set and self.radius_tier not in RADIUS_TIERS:
            raise ValueError(f"radius_tier must be one of {RADIUS_TIERS}")
        return self


class TrailUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str | None = None
    description: str | None = None
    source_branch: str | None = None
    target_branch: str | None = None
    head_sha: str | None = None
    base_sha: str | None = None
    change_id: str | None = None
    status: str | None = None
    gate_decision: str | None = None
    eval_score: float | None = Field(default=None, ge=0.0, le=100.0)
    slop_score: float | None = Field(default=None, ge=0.0, le=100.0)
    tamper_count: int | None = Field(default=None, ge=0)
    radius_tier: str | None = None
    declared_globs_json: list[str] | None = None
    diff_text: str | None = None
    force_transition: bool = False

    @model_validator(mode="after")
    def check_update_enums(self) -> TrailUpdate:
        if "status" in self.model_fields_set and self.status is not None and self.status not in TRAIL_STATUSES:
            raise ValueError(f"invalid status '{self.status}'")
        if "gate_decision" in self.model_fields_set and self.gate_decision is not None and self.gate_decision not in GATE_DECISIONS:
            raise ValueError(f"invalid gate_decision '{self.gate_decision}'")
        if "radius_tier" in self.model_fields_set and self.radius_tier is not None and self.radius_tier not in RADIUS_TIERS:
            raise ValueError(f"invalid radius_tier '{self.radius_tier}'")
        return self


class TrailDryRunEval(BaseModel):
    model_config = ConfigDict(extra="ignore")
    diff_text: str = ""
    declared_globs: list[str] = Field(default_factory=list)
    min_eval_score: float = Field(default=80.0, ge=0.0, le=100.0)
    max_tamper_count: int = Field(default=0, ge=0)


class TrailEvaluateAction(BaseModel):
    model_config = ConfigDict(extra="ignore")
    persist: bool = True
    record_eval_run: bool = True
    min_eval_score: float = Field(default=80.0, ge=0.0, le=100.0)
    max_tamper_count: int = Field(default=0, ge=0)
    evaluator_version: str = "v1.0.0"


class TrailTransitionBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    target_status: str
    gate_decision: str | None = None
    reason: str = ""
    force: bool = False


class TrailBulkStatusBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    trail_ids: list[str] = Field(default_factory=list)
    target_status: str = "evaluating"
    gate_decision: str | None = None
    dry_run: bool = False
    force: bool = False


class TrailCloneBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title_suffix: str = " (fork)"
    source_branch: str | None = None
    target_branch: str | None = None


class TrailValidateBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    source_branch: str = "stack/demo"
    target_branch: str = "main"
    head_sha: str = ""
    current_status: str = "open"
    next_status: str = "evaluating"
    declared_globs: list[str] = Field(default_factory=list)


def _trail_dto(row: AgentTrail, *, with_diff: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": row.id,
        "repo_id": row.repo_id,
        "session_id": row.session_id,
        "trail_code": row.trail_code,
        "title": row.title,
        "description": row.description,
        "source_branch": row.source_branch,
        "target_branch": row.target_branch,
        "head_sha": row.head_sha,
        "base_sha": row.base_sha,
        "change_id": row.change_id,
        "status": row.status,
        "gate_decision": row.gate_decision,
        "eval_score": round(float(row.eval_score), 2),
        "slop_score": round(float(row.slop_score), 2),
        "tamper_count": row.tamper_count,
        "radius_tier": row.radius_tier,
        "declared_globs_json": list(row.declared_globs_json or []),
        "diff_bytes": len((row.diff_text or "").encode("utf-8")),
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
    if with_diff:
        out["diff_text"] = row.diff_text or ""
    return out


def _audit_trail_change(db: Session, repo_id: str, action: str, trail_id: str, payload: dict[str, Any]) -> None:
    repo = db.get(Repository, repo_id)
    if repo is not None:
        record_chain_audit_entry(db, org_id=repo.org_id, action=action, resource_type="agent_trail", resource_id=trail_id, actor_label="agent-trails-api", payload=payload)


def _next_trail_code(db: Session, repo_id: str) -> str:
    codes = set(db.execute(select(AgentTrail.trail_code).where(AgentTrail.repo_id == repo_id)).scalars().all())
    max_num = max((int(m.group(1)) for code in codes if (m := _TRL_SEQ_RE.match(code))), default=0)
    candidate_seq = max_num + 1 if max_num > 0 else 1
    for offset in range(100):
        code = generate_trail_code(sequence=candidate_seq + offset)
        if code not in codes:
            return code
    return generate_trail_code(seed=f"{repo_id}:{secrets.token_hex(6)}")


def _evaluate_diff_bundle(diff_text: str, declared_globs: list[str], min_eval_score: float, max_tamper_count: int) -> dict[str, Any]:
    tampers = extract_assertion_tampers(diff_text) if diff_text else []
    radius = calculate_edit_radius(diff_text, declared_globs) if diff_text else None
    stats = summarize_diff_stats(diff_text) if diff_text else {"files_changed": 0, "total_additions": 0, "total_deletions": 0}
    crit_cnt = sum(1 for t in tampers if t.severity == "critical")
    high_cnt = sum(1 for t in tampers if t.severity == "high")
    med_cnt = sum(1 for t in tampers if t.severity == "medium")
    penalties = crit_cnt * 25.0 + high_cnt * 14.0 + med_cnt * 6.0 + ((radius.collateral_ratio * 22.0 + len(radius.high_risk_touched) * 6.0) if radius else 0.0)
    eval_score = round(max(0.0, min(100.0, 98.0 - penalties)), 2)
    slop_score = round(max(0.0, min(100.0, 100.0 - eval_score + crit_cnt * 8.0)), 2)
    decision = "fail" if (len(tampers) > max_tamper_count or eval_score < min_eval_score - 15.0) else ("warn" if (eval_score < min_eval_score or (radius and radius.risk_tier in ("high", "critical"))) else "pass")
    return {
        "eval_score": eval_score,
        "slop_score": slop_score,
        "tamper_count": len(tampers),
        "radius_tier": radius.risk_tier if radius else "low",
        "radius_score": radius.radius_score if radius else 0,
        "collateral_ratio": radius.collateral_ratio if radius else 0.0,
        "recommended_gate": decision,
        "diff_stats": stats,
        "tampers": [{"rule_id": t.rule_id, "severity": t.severity, "file_path": t.file_path, "lineno": t.lineno, "line_kind": t.line_kind, "snippet": t.snippet} for t in tampers],
    }


def _check_trail_fsm(current: str, target: str, force: bool) -> bool:
    if target not in TRAIL_STATUSES:
        raise HTTPException(status_code=400, detail=f"Unknown trail status '{target}'")
    if current == target:
        return False
    allowed = TRAIL_FSM.get(current, frozenset())
    if target not in allowed and not force:
        raise HTTPException(status_code=409, detail={"error": "invalid_trail_transition", "current": current, "target": target, "allowed": sorted(allowed)})
    return True


@router.get("/enums")
def trail_enums() -> dict[str, Any]:
    return {"trail_status": list(TRAIL_STATUSES), "gate_decision": list(GATE_DECISIONS), "radius_tier": list(RADIUS_TIERS), "transitions": {k: sorted(v) for k, v in TRAIL_FSM.items()}}


@router.get("/stats")
def trail_stats(repo_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(AgentTrail).where(AgentTrail.repo_id == repo_id) if repo_id else select(AgentTrail)
    trails = list(db.execute(stmt).scalars().all())
    by_status, by_gate, by_tier = {k: 0 for k in TRAIL_STATUSES}, {k: 0 for k in GATE_DECISIONS}, {k: 0 for k in RADIUS_TIERS}
    for tr in trails:
        by_status[tr.status] = by_status.get(tr.status, 0) + 1
        by_gate[tr.gate_decision] = by_gate.get(tr.gate_decision, 0) + 1
        by_tier[tr.radius_tier] = by_tier.get(tr.radius_tier, 0) + 1
    return {
        "total_trails": len(trails),
        "by_status": by_status,
        "by_gate_decision": by_gate,
        "by_radius_tier": by_tier,
        "avg_eval_score": round(sum(float(t.eval_score) for t in trails) / len(trails), 2) if trails else 0.0,
        "avg_slop_score": round(sum(float(t.slop_score) for t in trails) / len(trails), 2) if trails else 0.0,
        "total_tamper_count": sum(t.tamper_count for t in trails),
    }


@router.get("/summary")
def trail_summary(repo_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(AgentTrail).where(AgentTrail.repo_id == repo_id) if repo_id else select(AgentTrail)
    rows = list(db.execute(stmt).scalars().all())
    total = len(rows)
    return {
        "total": total,
        "gate_pass_rate_pct": round((sum(1 for r in rows if r.gate_decision in ("pass", "waived")) / total) * 100.0, 2) if total else 0.0,
        "blocked_count": sum(1 for r in rows if r.status == "blocked" or r.gate_decision == "fail"),
        "queue_ready_count": sum(1 for r in rows if r.status in ("approved", "queued") and r.gate_decision in ("pass", "waived")),
        "high_radius_count": sum(1 for r in rows if r.radius_tier in ("high", "critical")),
        "tamper_clean_pct": round((sum(1 for r in rows if r.tamper_count == 0) / total) * 100.0, 2) if total else 0.0,
    }


@router.get("/by-code/{trail_code}")
def get_trail_by_code(trail_code: str, repo_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(AgentTrail).where(AgentTrail.trail_code == trail_code.strip().upper())
    tr = db.execute(stmt.where(AgentTrail.repo_id == repo_id) if repo_id else stmt).scalars().first()
    if tr is None:
        raise HTTPException(status_code=404, detail=f"Trail code '{trail_code}' not found")
    return _trail_dto(tr, with_diff=True)


@router.post("/evaluate-dry-run")
def evaluate_diff_dry_run(body: TrailDryRunEval) -> dict[str, Any]:
    report = _evaluate_diff_bundle(body.diff_text, body.declared_globs, body.min_eval_score, body.max_tamper_count)
    report["dry_run"] = True
    report["fingerprint_sha256"] = compute_diff_fingerprint(body.diff_text) if body.diff_text else ""
    return report


@router.post("/bulk-status")
def bulk_transition_trails(body: TrailBulkStatusBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.target_status not in TRAIL_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid target_status '{body.target_status}'")
    if body.gate_decision is not None and body.gate_decision not in GATE_DECISIONS:
        raise HTTPException(status_code=400, detail=f"Invalid gate_decision '{body.gate_decision}'")
    outcomes: list[dict[str, Any]] = []
    changed, blocked = 0, 0
    grouped_repos: dict[str, list[str]] = defaultdict(list)
    for tid in body.trail_ids:
        tr = db.get(AgentTrail, tid)
        if tr is None:
            outcomes.append({"id": tid, "outcome": "not_found"})
            blocked += 1
            continue
        allowed = TRAIL_FSM.get(tr.status, frozenset())
        if tr.status == body.target_status:
            outcomes.append({"id": tid, "outcome": "unchanged", "status": tr.status})
            continue
        if body.target_status not in allowed and not body.force:
            outcomes.append({"id": tid, "outcome": "fsm_rejected", "from": tr.status, "to": body.target_status})
            blocked += 1
            continue
        prev = tr.status
        if not body.dry_run:
            tr.status = body.target_status
            if body.gate_decision is not None:
                tr.gate_decision = body.gate_decision
            tr.updated_at = datetime.now(timezone.utc)
            grouped_repos[tr.repo_id].append(tr.trail_code)
        changed += 1
        outcomes.append({"id": tid, "trail_code": tr.trail_code, "from": prev, "to": body.target_status, "outcome": "would_update" if body.dry_run else "updated"})
    if not body.dry_run and changed > 0:
        for rid, codes in grouped_repos.items():
            _audit_trail_change(db, rid, "agent_trail.bulk_status", codes[0], {"codes": codes, "target_status": body.target_status})
        db.commit()
    return {"dry_run": body.dry_run, "updated": changed, "blocked": blocked, "outcomes": outcomes}


@router.post("/validate")
def validate_trail_spec(body: TrailValidateBody) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    if body.source_branch == body.target_branch:
        errors.append("source_branch and target_branch must differ")
    if body.head_sha and not _HEX_SHA_RE.match(body.head_sha):
        errors.append("head_sha must be 7-64 hexadecimal characters")
    if body.current_status not in TRAIL_STATUSES or body.next_status not in TRAIL_STATUSES:
        errors.append("status value outside DOMAIN_STATUS_ENUMS.trail_status")
    can_move = body.current_status == body.next_status or body.next_status in TRAIL_FSM.get(body.current_status, frozenset())
    if not can_move:
        errors.append(f"disallowed transition {body.current_status} -> {body.next_status}")
    if not body.declared_globs:
        warnings.append("empty declared_globs disables collateral scope detection")
    return {"valid": not errors, "can_transition": can_move, "errors": errors, "warnings": warnings}


@router.get("/export/csv")
def export_trails_csv(repo_id: str | None = None, status_filter: str | None = Query(default=None, alias="status"), db: Session = Depends(get_db)) -> Response:
    stmt = select(AgentTrail).order_by(AgentTrail.created_at.desc())
    if repo_id:
        stmt = stmt.where(AgentTrail.repo_id == repo_id)
    if status_filter:
        stmt = stmt.where(AgentTrail.status == status_filter)
    rows = [_trail_dto(t) for t in db.execute(stmt).scalars().all()]
    headers = ("id", "trail_code", "repo_id", "session_id", "title", "source_branch", "target_branch", "head_sha", "status", "gate_decision", "eval_score", "slop_score", "tamper_count", "radius_tier", "declared_globs_json", "created_at")
    fname = sanitize_export_filename("agent_trails_export", default_ext=".csv")
    return Response(content=rows_to_csv_bytes(rows, fieldnames=headers), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/export/json")
def export_trails_json(repo_id: str | None = None, status_filter: str | None = Query(default=None, alias="status"), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(AgentTrail).order_by(AgentTrail.created_at.desc())
    if repo_id:
        stmt = stmt.where(AgentTrail.repo_id == repo_id)
    if status_filter:
        stmt = stmt.where(AgentTrail.status == status_filter)
    rows = [_trail_dto(t) for t in db.execute(stmt).scalars().all()]
    return {"format": "json", "count": len(rows), "items": rows}


@router.get("/export", response_model=None)
def export_trails(fmt: Literal["csv", "json", "jsonl"] = Query(default="csv", alias="format"), repo_id: str | None = None, status_filter: str | None = Query(default=None, alias="status"), db: Session = Depends(get_db)) -> Response | dict[str, Any]:
    if fmt == "json":
        return export_trails_json(repo_id=repo_id, status_filter=status_filter, db=db)
    if fmt == "jsonl":
        items = export_trails_json(repo_id=repo_id, status_filter=status_filter, db=db)["items"]
        fname = sanitize_export_filename("agent_trails_export", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes(items), media_type="application/x-ndjson; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    return export_trails_csv(repo_id=repo_id, status_filter=status_filter, db=db)


@router.get("")
def list_trails(
    repo_id: str | None = None, session_id: str | None = None, status_filter: str | None = Query(default=None, alias="status"),
    gate_decision: str | None = None, radius_tier: str | None = None, source_branch: str | None = None,
    target_branch: str | None = None, change_id: str | None = None, min_eval_score: float | None = Query(default=None, ge=0.0, le=100.0),
    max_slop_score: float | None = Query(default=None, ge=0.0, le=100.0), has_tampers: bool | None = None, q: str | None = None,
    sort_by: Literal["created_at", "updated_at", "eval_score", "slop_score", "tamper_count", "trail_code"] = "updated_at",
    sort_dir: Literal["asc", "desc"] = "desc", limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT), offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(AgentTrail)
    if repo_id:
        stmt = stmt.where(AgentTrail.repo_id == repo_id)
    if session_id:
        stmt = stmt.where(AgentTrail.session_id == session_id)
    if status_filter:
        stmt = stmt.where(AgentTrail.status == status_filter)
    if gate_decision:
        stmt = stmt.where(AgentTrail.gate_decision == gate_decision)
    if radius_tier:
        stmt = stmt.where(AgentTrail.radius_tier == radius_tier)
    if source_branch:
        stmt = stmt.where(AgentTrail.source_branch == source_branch)
    if target_branch:
        stmt = stmt.where(AgentTrail.target_branch == target_branch)
    if change_id:
        stmt = stmt.where(AgentTrail.change_id == change_id)
    if min_eval_score is not None:
        stmt = stmt.where(AgentTrail.eval_score >= min_eval_score)
    if max_slop_score is not None:
        stmt = stmt.where(AgentTrail.slop_score <= max_slop_score)
    if has_tampers is True:
        stmt = stmt.where(AgentTrail.tamper_count > 0)
    elif has_tampers is False:
        stmt = stmt.where(AgentTrail.tamper_count == 0)
    if q:
        pat = f"%{q.strip()}%"
        stmt = stmt.where(or_(AgentTrail.trail_code.ilike(pat), AgentTrail.title.ilike(pat), AgentTrail.source_branch.ilike(pat)))
    col_lookup = {"created_at": AgentTrail.created_at, "updated_at": AgentTrail.updated_at, "eval_score": AgentTrail.eval_score, "slop_score": AgentTrail.slop_score, "tamper_count": AgentTrail.tamper_count, "trail_code": AgentTrail.trail_code}
    return paginate_query(db, stmt.order_by(asc(col_lookup[sort_by]) if sort_dir == "asc" else desc(col_lookup[sort_by])), limit=limit, offset=offset).to_dict(serializer=_trail_dto)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_trail(body: TrailCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = db.get(Repository, body.repo_id) if body.repo_id else db.execute(select(Repository).order_by(Repository.created_at.asc())).scalars().first()
    if repo is None:
        raise HTTPException(status_code=404, detail=f"Repository '{body.repo_id}' not found" if body.repo_id else "No repository available to attach trail")
    if body.session_id and db.get(AgentSession, body.session_id) is None:
        raise HTTPException(status_code=404, detail=f"AgentSession '{body.session_id}' not found")
    if body.created_by and db.get(User, body.created_by) is None:
        raise HTTPException(status_code=404, detail=f"User '{body.created_by}' not found")
    code = body.trail_code.strip().upper() if body.trail_code else _next_trail_code(db, repo.id)
    head_sha = body.head_sha
    if not head_sha:
        latest_commit = db.execute(select(CommitRecord).where(CommitRecord.repo_id == repo.id).order_by(CommitRecord.authored_at.desc())).scalars().first()
        head_sha = latest_commit.sha if latest_commit else secrets.token_hex(20)
    ev_score, slop, tamp_cnt, tier, gate = body.eval_score, body.slop_score, body.tamper_count, body.radius_tier, body.gate_decision
    if body.analyze_diff and body.diff_text:
        m = _evaluate_diff_bundle(body.diff_text, body.declared_globs_json, 80.0, 0)
        ev_score = body.eval_score if "eval_score" in body.model_fields_set else float(m["eval_score"])
        slop = body.slop_score if "slop_score" in body.model_fields_set else float(m["slop_score"])
        tamp_cnt = body.tamper_count if "tamper_count" in body.model_fields_set else int(m["tamper_count"])
        tier = body.radius_tier if "radius_tier" in body.model_fields_set else str(m["radius_tier"])
        gate = body.gate_decision if "gate_decision" in body.model_fields_set else str(m["recommended_gate"])
    trail = AgentTrail(repo_id=repo.id, session_id=body.session_id, trail_code=code, title=body.title, description=body.description, source_branch=body.source_branch, target_branch=body.target_branch, head_sha=head_sha, base_sha=body.base_sha, change_id=body.change_id, status=body.status, gate_decision=gate, eval_score=ev_score, slop_score=slop, tamper_count=tamp_cnt, radius_tier=tier, declared_globs_json=list(body.declared_globs_json), diff_text=body.diff_text, created_by=body.created_by)
    db.add(trail)
    try:
        db.flush()
        _audit_trail_change(db, repo.id, "agent_trail.create", trail.id, {"trail_code": code, "status": trail.status})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"Trail code conflict: {code}") from exc
    db.refresh(trail)
    return _trail_dto(trail, with_diff=True)


@router.get("/{trail_id}")
def get_trail(trail_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    tr = db.get(AgentTrail, trail_id)
    if tr is None:
        raise HTTPException(status_code=404, detail=f"AgentTrail '{trail_id}' not found")
    data = _trail_dto(tr, with_diff=True)
    data["eval_runs_count"] = int(db.execute(select(func.count()).select_from(TrailEvalRun).where(TrailEvalRun.trail_id == tr.id)).scalar_one() or 0)
    data["tamper_findings_count"] = int(db.execute(select(func.count()).select_from(TamperFinding).where(TamperFinding.trail_id == tr.id)).scalar_one() or 0)
    data["radius_reports_count"] = int(db.execute(select(func.count()).select_from(EditRadiusReport).where(EditRadiusReport.trail_id == tr.id)).scalar_one() or 0)
    data["waivers_count"] = int(db.execute(select(func.count()).select_from(ReviewWaiver).where(ReviewWaiver.trail_id == tr.id)).scalar_one() or 0)
    return data


@router.patch("/{trail_id}")
def update_trail(trail_id: str, body: TrailUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    tr = db.get(AgentTrail, trail_id)
    if tr is None:
        raise HTTPException(status_code=404, detail=f"AgentTrail '{trail_id}' not found")
    fset = body.model_fields_set
    for fld in ("title", "description", "source_branch", "target_branch", "head_sha", "base_sha", "change_id", "gate_decision", "eval_score", "slop_score", "tamper_count", "radius_tier", "diff_text"):
        if fld in fset and getattr(body, fld) is not None:
            setattr(tr, fld, getattr(body, fld))
    if "declared_globs_json" in fset and body.declared_globs_json is not None:
        tr.declared_globs_json = list(body.declared_globs_json)
    if "status" in fset and body.status is not None:
        _check_trail_fsm(tr.status, body.status, body.force_transition)
        tr.status = body.status
    tr.updated_at = datetime.now(timezone.utc)
    try:
        _audit_trail_change(db, tr.repo_id, "agent_trail.update", tr.id, {"fields": sorted(fset), "status": tr.status})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc.orig)) from exc
    db.refresh(tr)
    return _trail_dto(tr, with_diff=True)


@router.delete("/{trail_id}")
def delete_trail(trail_id: str, force: bool = False, db: Session = Depends(get_db)) -> dict[str, Any]:
    tr = db.get(AgentTrail, trail_id)
    if tr is None:
        raise HTTPException(status_code=404, detail=f"AgentTrail '{trail_id}' not found")
    if tr.status == "merged" and not force:
        raise HTTPException(status_code=409, detail="Cannot delete merged trail without force=true")
    rid, code = tr.repo_id, tr.trail_code
    db.delete(tr)
    _audit_trail_change(db, rid, "agent_trail.delete", trail_id, {"trail_code": code, "force": force})
    db.commit()
    return {"deleted": True, "id": trail_id, "trail_code": code}


@router.get("/{trail_id}/diff-inspect")
def inspect_trail_diff(trail_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    tr = db.get(AgentTrail, trail_id)
    if tr is None:
        raise HTTPException(status_code=404, detail=f"AgentTrail '{trail_id}' not found")
    diff_raw = tr.diff_text or ""
    parsed_files = parse_unified_diff(diff_raw)
    tampers = extract_assertion_tampers(diff_raw)
    radius = calculate_edit_radius(diff_raw, list(tr.declared_globs_json or []))
    return {
        "trail_id": tr.id,
        "trail_code": tr.trail_code,
        "fingerprint_sha256": compute_diff_fingerprint(diff_raw) if diff_raw else "",
        "stats": summarize_diff_stats(diff_raw),
        "touched_symbols": extract_touched_symbols(diff_raw),
        "files": [{"path": f.path, "is_test": f.is_test_file, "additions": f.additions, "deletions": f.deletions, "hunks": len(f.hunks)} for f in parsed_files],
        "tampers": [{"rule_id": t.rule_id, "severity": t.severity, "file_path": t.file_path, "lineno": t.lineno, "line_kind": t.line_kind, "snippet": t.snippet, "rationale": t.rationale} for t in tampers],
        "edit_radius": {"declared_globs": list(radius.declared_globs), "in_scope_files": list(radius.in_scope_files), "collateral_files": list(radius.collateral_files), "high_risk_touched": list(radius.high_risk_touched), "collateral_ratio": radius.collateral_ratio, "radius_score": radius.radius_score, "risk_tier": radius.risk_tier},
    }


@router.post("/{trail_id}/evaluate")
def evaluate_trail(trail_id: str, body: TrailEvaluateAction | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    tr = db.get(AgentTrail, trail_id)
    if tr is None:
        raise HTTPException(status_code=404, detail=f"AgentTrail '{trail_id}' not found")
    cfg = body or TrailEvaluateAction()
    report = _evaluate_diff_bundle(tr.diff_text or "", list(tr.declared_globs_json or []), cfg.min_eval_score, cfg.max_tamper_count)
    created_eval_id: str | None = None
    if cfg.persist:
        tr.eval_score, tr.slop_score, tr.tamper_count, tr.radius_tier, tr.gate_decision = float(report["eval_score"]), float(report["slop_score"]), int(report["tamper_count"]), str(report["radius_tier"]), str(report["recommended_gate"])
        if cfg.record_eval_run:
            eval_obj = TrailEvalRun(trail_id=tr.id, evaluator_version=cfg.evaluator_version, overall_score=tr.eval_score, ast_quality_score=round(max(20.0, tr.eval_score - 2.0), 2), test_integrity_score=round(max(0.0, 100.0 - tr.tamper_count * 24.0), 2), scope_discipline_score=round(max(0.0, 100.0 - float(report["collateral_ratio"]) * 70.0), 2), security_score=96.0 if tr.tamper_count == 0 else 72.0, verdict=tr.gate_decision, rubric_json={"min_score": cfg.min_eval_score, "max_tamper": cfg.max_tamper_count}, duration_ms=42)
            db.add(eval_obj)
            db.flush()
            created_eval_id = eval_obj.id
        _audit_trail_change(db, tr.repo_id, "agent_trail.evaluate", tr.id, {"eval_score": tr.eval_score, "gate_decision": tr.gate_decision, "tamper_count": tr.tamper_count})
        db.commit()
    report.update({"trail_id": tr.id, "persisted": cfg.persist, "eval_run_id": created_eval_id})
    return report


@router.post("/{trail_id}/transition")
def transition_trail(trail_id: str, body: TrailTransitionBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    tr = db.get(AgentTrail, trail_id)
    if tr is None:
        raise HTTPException(status_code=404, detail=f"AgentTrail '{trail_id}' not found")
    prev = tr.status
    moved = _check_trail_fsm(prev, body.target_status, body.force)
    tr.status = body.target_status
    if body.gate_decision is not None:
        if body.gate_decision not in GATE_DECISIONS:
            raise HTTPException(status_code=400, detail=f"Invalid gate_decision '{body.gate_decision}'")
        tr.gate_decision = body.gate_decision
    elif body.target_status == "approved" and tr.gate_decision == "pending":
        tr.gate_decision = "pass"
    elif body.target_status == "blocked" and tr.gate_decision != "waived":
        tr.gate_decision = "fail"
    tr.updated_at = datetime.now(timezone.utc)
    _audit_trail_change(db, tr.repo_id, "agent_trail.transition", tr.id, {"from": prev, "to": tr.status, "gate": tr.gate_decision, "reason": body.reason})
    db.commit()
    db.refresh(tr)
    return {"changed": moved, "previous_status": prev, "trail": _trail_dto(tr)}


@router.post("/{trail_id}/clone", status_code=status.HTTP_201_CREATED)
def clone_trail(trail_id: str, body: TrailCloneBody | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    src = db.get(AgentTrail, trail_id)
    if src is None:
        raise HTTPException(status_code=404, detail=f"AgentTrail '{trail_id}' not found")
    opts = body or TrailCloneBody()
    new_code = _next_trail_code(db, src.repo_id)
    fork = AgentTrail(repo_id=src.repo_id, session_id=src.session_id, trail_code=new_code, title=f"{src.title}{opts.title_suffix}"[:240], description=src.description, source_branch=opts.source_branch or f"{src.source_branch}-fork", target_branch=opts.target_branch or src.target_branch, head_sha=src.head_sha, base_sha=src.base_sha, change_id=src.change_id, status="open", gate_decision="pending", eval_score=0.0, slop_score=0.0, tamper_count=0, radius_tier=src.radius_tier, declared_globs_json=list(src.declared_globs_json or []), diff_text=src.diff_text, created_by=src.created_by)
    db.add(fork)
    db.flush()
    _audit_trail_change(db, fork.repo_id, "agent_trail.clone", fork.id, {"source_trail_id": src.id, "trail_code": new_code})
    db.commit()
    db.refresh(fork)
    return {"cloned_from": src.id, "trail": _trail_dto(fork)}


@router.get("/{trail_id}/history-summary")
def trail_history_summary(trail_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    tr = db.get(AgentTrail, trail_id)
    if tr is None:
        raise HTTPException(status_code=404, detail=f"AgentTrail '{trail_id}' not found")
    evals = list(db.execute(select(TrailEvalRun).where(TrailEvalRun.trail_id == tr.id).order_by(TrailEvalRun.executed_at.desc())).scalars().all())
    findings = list(db.execute(select(TamperFinding).where(TamperFinding.trail_id == tr.id)).scalars().all())
    waivers = list(db.execute(select(ReviewWaiver).where(ReviewWaiver.trail_id == tr.id)).scalars().all())
    return {"trail_code": tr.trail_code, "status": tr.status, "gate_decision": tr.gate_decision, "eval_runs": [{"id": e.id, "overall_score": e.overall_score, "verdict": e.verdict} for e in evals], "open_findings": sum(1 for f in findings if f.status == "open"), "total_findings": len(findings), "active_waivers": sum(1 for w in waivers if w.status == "approved"), "total_waivers": len(waivers)}
