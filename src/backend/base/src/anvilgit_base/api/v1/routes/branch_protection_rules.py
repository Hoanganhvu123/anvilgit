"""Branch protection rules API router wired to hook_guard policy evaluator and fnmatch coverage."""

from __future__ import annotations

import fnmatch
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import asc, desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.db.models import DOMAIN_STATUS_ENUMS, Branch, BranchProtectionRule, Repository
from anvilgit_base.db.session import get_db
from anvilgit_base.git_core.hook_guard import (
    PROTECTED_SYSTEM_PATHS,
    BranchRule,
    check_protected_paths,
    evaluate_branch_protection,
    match_branch_rule,
)
from anvilgit_base.git_core.pkt_line import PushCommand

router = APIRouter(prefix="/branch-protection-rules", tags=["branch-protection-rules"])

VALID_ROLES = DOMAIN_STATUS_ENUMS["role_name"]
PUSH_ACTIONS = ("update", "force_push", "delete", "create")
RULE_SORT_COLS = {
    "created_at": BranchProtectionRule.created_at,
    "pattern": BranchProtectionRule.pattern,
    "min_eval_score": BranchProtectionRule.min_eval_score,
}

POLICY_PRESETS: dict[str, dict[str, Any]] = {
    "strict": {
        "description": "Zero-tolerance production protection with Trail Gate, signed commits, and tamper blocking",
        "rules": [
            {"pattern": "main", "block_force_push": True, "block_delete": True, "require_trail_gate": True, "min_eval_score": 90.0, "block_assertion_tamper": True, "require_signed_commits": True, "allowed_roles_json": ["admin"], "required_checks_json": ["lint-ruff", "unit-pytest", "security-scan", "trail-gate"]},
            {"pattern": "release/*", "block_force_push": True, "block_delete": True, "require_trail_gate": True, "min_eval_score": 92.0, "block_assertion_tamper": True, "require_signed_commits": True, "allowed_roles_json": ["maintainer", "admin"], "required_checks_json": ["unit-pytest", "security-scan", "trail-gate"]},
        ],
    },
    "standard": {
        "description": "Balanced engineering guardrails protecting main and release branches",
        "rules": [
            {"pattern": "main", "block_force_push": True, "block_delete": True, "require_trail_gate": True, "min_eval_score": 80.0, "block_assertion_tamper": True, "require_signed_commits": False, "allowed_roles_json": ["maintainer", "admin"], "required_checks_json": ["lint-ruff", "unit-pytest", "trail-gate"]},
            {"pattern": "release/*", "block_force_push": True, "block_delete": True, "require_trail_gate": True, "min_eval_score": 80.0, "block_assertion_tamper": True, "require_signed_commits": False, "allowed_roles_json": ["maintainer", "admin"], "required_checks_json": ["unit-pytest"]},
        ],
    },
    "agent-sandbox": {
        "description": "Guardrails tailored for concurrent autonomous AI agent stacks",
        "rules": [
            {"pattern": "main", "block_force_push": True, "block_delete": True, "require_trail_gate": True, "min_eval_score": 85.0, "block_assertion_tamper": True, "require_signed_commits": False, "allowed_roles_json": ["maintainer", "admin"], "required_checks_json": ["trail-gate", "edit-radius", "secret-scan"]},
            {"pattern": "stack/*", "block_force_push": False, "block_delete": False, "require_trail_gate": True, "min_eval_score": 70.0, "block_assertion_tamper": True, "require_signed_commits": False, "allowed_roles_json": ["developer", "maintainer", "admin"], "required_checks_json": ["secret-scan"]},
        ],
    },
    "release-freeze": {
        "description": "Temporary freeze locking all release branches to admins only",
        "rules": [
            {"pattern": "release/*", "block_force_push": True, "block_delete": True, "require_trail_gate": True, "min_eval_score": 95.0, "block_assertion_tamper": True, "require_signed_commits": True, "allowed_roles_json": ["admin"], "required_checks_json": ["release-approval", "security-scan", "trail-gate"]},
        ],
    },
}


class ProtectionRuleCreatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    pattern: str | None = None
    block_force_push: bool = True
    block_delete: bool = True
    require_trail_gate: bool = True
    min_eval_score: float = Field(default=80.0, ge=0.0, le=100.0)
    block_assertion_tamper: bool = True
    require_signed_commits: bool = False
    allowed_roles_json: list[str] = Field(default_factory=lambda: ["maintainer", "admin"])
    required_checks_json: list[str] = Field(default_factory=list)
    is_enabled: bool = True

    @model_validator(mode="after")
    def _validate_rule_create(self) -> ProtectionRuleCreatePayload:
        if "pattern" in self.model_fields_set and self.pattern is not None and not self.pattern.strip():
            raise ValueError("pattern cannot be empty")
        return self


class ProtectionRuleUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    pattern: str | None = None
    block_force_push: bool | None = None
    block_delete: bool | None = None
    require_trail_gate: bool | None = None
    min_eval_score: float | None = Field(default=None, ge=0.0, le=100.0)
    block_assertion_tamper: bool | None = None
    require_signed_commits: bool | None = None
    allowed_roles_json: list[str] | None = None
    required_checks_json: list[str] | None = None
    is_enabled: bool | None = None


class ApplyPresetPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    preset: str = "standard"
    dry_run: bool = False


class EvaluatePushPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    branch_name: str = "main"
    action: str = "update"
    actor_role: str = "developer"
    trail_gate_passed: bool = True
    eval_score: float = Field(default=85.0, ge=0.0, le=100.0)
    assertion_tamper_detected: bool = False
    commits_signed: bool = False
    passed_checks: list[str] = Field(default_factory=list)
    changed_paths: list[str] = Field(default_factory=list)


class MatchPatternPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    pattern: str | None = None
    branches: list[str] = Field(default_factory=list)


class BulkTogglePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    rule_ids: list[str] = Field(default_factory=list, max_length=100)
    is_enabled: bool = True


class BulkRuleCreatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    rules: list[ProtectionRuleCreatePayload] = Field(default_factory=list, max_length=50)
    dry_run: bool = False


class ToggleRulePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    is_enabled: bool | None = None


class CloneRulePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    target_repo_id: str | None = None
    new_pattern: str


def _strictness_score(rule: BranchProtectionRule) -> int:
    score = 0
    if rule.block_force_push:
        score += 20
    if rule.block_delete:
        score += 20
    if rule.require_trail_gate:
        score += 20
    if rule.block_assertion_tamper:
        score += 15
    if rule.require_signed_commits:
        score += 15
    if rule.min_eval_score >= 85.0:
        score += 10
    elif rule.min_eval_score >= 70.0:
        score += 5
    return min(100, score)


def _to_hook_rule(rule: BranchProtectionRule) -> BranchRule:
    roles = tuple(rule.allowed_roles_json or ("maintainer", "admin"))
    return BranchRule(
        pattern=rule.pattern,
        block_force_push=rule.block_force_push,
        block_delete=rule.block_delete,
        require_trail_gate=rule.require_trail_gate,
        require_signed_commits=rule.require_signed_commits,
        allowed_roles=roles,
    )


def _serialize_rule(rule: BranchProtectionRule) -> dict[str, Any]:
    return {
        "id": rule.id,
        "repo_id": rule.repo_id,
        "pattern": rule.pattern,
        "block_force_push": rule.block_force_push,
        "block_delete": rule.block_delete,
        "require_trail_gate": rule.require_trail_gate,
        "min_eval_score": rule.min_eval_score,
        "block_assertion_tamper": rule.block_assertion_tamper,
        "require_signed_commits": rule.require_signed_commits,
        "allowed_roles": list(rule.allowed_roles_json or []),
        "required_checks": list(rule.required_checks_json or []),
        "is_enabled": rule.is_enabled,
        "strictness_score": _strictness_score(rule),
        "created_at": rule.created_at.isoformat() if rule.created_at else None,
    }


def _repo_or_first(db: Session, repo_id: str | None) -> Repository:
    if repo_id is not None:
        clean_id = repo_id.strip()
        repo = db.execute(select(Repository).where(Repository.id == clean_id)).scalars().first()
        if repo is None:
            repo = db.execute(select(Repository).where(Repository.slug == clean_id)).scalars().first()
        if repo is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{clean_id}' not found")
        return repo
    first = db.execute(select(Repository).order_by(Repository.slug.asc()).limit(1)).scalars().first()
    if first is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No repository exists for protection rules")
    return first


def _resync_repo_branches(db: Session, repo_id: str) -> int:
    enabled = list(db.execute(select(BranchProtectionRule).where(BranchProtectionRule.repo_id == repo_id, BranchProtectionRule.is_enabled.is_(True))).scalars().all())
    branches = list(db.execute(select(Branch).where(Branch.repo_id == repo_id)).scalars().all())
    changed = 0
    for br in branches:
        protected = any(fnmatch.fnmatch(br.name, r.pattern) for r in enabled)
        if br.is_protected != protected:
            br.is_protected = protected
            changed += 1
    return changed


def _build_push_command(branch_name: str, action: str) -> tuple[PushCommand, bool]:
    ref = branch_name if branch_name.startswith("refs/heads/") else f"refs/heads/{branch_name}"
    zero = "0" * 40
    old_oid = "a" * 40
    new_oid = "b" * 40
    if action == "create":
        return PushCommand(old_oid=zero, new_oid=new_oid, ref_name=ref), True
    if action == "delete":
        return PushCommand(old_oid=old_oid, new_oid=zero, ref_name=ref), False
    if action == "force_push":
        return PushCommand(old_oid=old_oid, new_oid=new_oid, ref_name=ref), False
    return PushCommand(old_oid=old_oid, new_oid=new_oid, ref_name=ref), True


def _run_policy_eval(db_rule: BranchProtectionRule, payload: EvaluatePushPayload) -> dict[str, Any]:
    cmd, is_ff = _build_push_command(payload.branch_name, payload.action)
    violations = [
        {"gate": v.gate, "severity": v.severity, "ref_name": v.ref_name, "message": v.message}
        for v in evaluate_branch_protection(
            cmd,
            [_to_hook_rule(db_rule)],
            is_fast_forward=is_ff,
            actor_role=payload.actor_role,
            trail_gate_passed=payload.trail_gate_passed,
            commits_signed=payload.commits_signed,
        )
    ]
    if db_rule.require_trail_gate and payload.eval_score < db_rule.min_eval_score:
        violations.append({"gate": "min_eval_score", "severity": "high", "ref_name": cmd.ref_name, "message": f"Eval score {payload.eval_score:.1f} below minimum {db_rule.min_eval_score:.1f}"})
    if db_rule.block_assertion_tamper and payload.assertion_tamper_detected:
        violations.append({"gate": "assertion_tamper", "severity": "critical", "ref_name": cmd.ref_name, "message": "Assertion tamper detected in test hunks"})
    missing_checks = [chk for chk in (db_rule.required_checks_json or []) if chk not in payload.passed_checks]
    if missing_checks:
        violations.append({"gate": "required_checks", "severity": "high", "ref_name": cmd.ref_name, "message": f"Missing required CI checks: {', '.join(missing_checks)}"})
    if payload.changed_paths:
        for pv in check_protected_paths(payload.changed_paths, actor_role=payload.actor_role):
            violations.append({"gate": pv.gate, "severity": pv.severity, "ref_name": cmd.ref_name, "message": pv.message})
    return {"allowed": len(violations) == 0, "matched_pattern": db_rule.pattern, "strictness_score": _strictness_score(db_rule), "missing_checks": missing_checks, "violations": violations}


def _export_rule_rows(db: Session, repo_id: str | None) -> list[dict[str, Any]]:
    stmt = select(BranchProtectionRule).order_by(BranchProtectionRule.repo_id.asc(), BranchProtectionRule.pattern.asc())
    if repo_id:
        stmt = stmt.where(BranchProtectionRule.repo_id == repo_id)
    rules = list(db.execute(stmt).scalars().all())
    return [
        {
            "id": r.id,
            "repo_id": r.repo_id,
            "pattern": r.pattern,
            "is_enabled": r.is_enabled,
            "block_force_push": r.block_force_push,
            "block_delete": r.block_delete,
            "require_trail_gate": r.require_trail_gate,
            "min_eval_score": r.min_eval_score,
            "block_assertion_tamper": r.block_assertion_tamper,
            "require_signed_commits": r.require_signed_commits,
            "allowed_roles": r.allowed_roles_json or [],
            "required_checks": r.required_checks_json or [],
            "strictness_score": _strictness_score(r),
        }
        for r in rules
    ]


@router.get("/enums")
def get_protection_enums() -> dict[str, Any]:
    return {"roles": list(VALID_ROLES), "push_actions": list(PUSH_ACTIONS), "presets": sorted(POLICY_PRESETS.keys()), "protected_system_paths": list(PROTECTED_SYSTEM_PATHS)}


@router.get("/presets")
def list_policy_presets() -> dict[str, Any]:
    return {"preset_count": len(POLICY_PRESETS), "presets": POLICY_PRESETS}


@router.get("/stats")
def get_protection_stats(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(BranchProtectionRule)
    if repo_id:
        stmt = stmt.where(BranchProtectionRule.repo_id == repo_id)
    rules = list(db.execute(stmt).scalars().all())
    total = len(rules)
    enabled = sum(1 for r in rules if r.is_enabled)
    avg_min = round(sum(r.min_eval_score for r in rules) / total, 2) if total else 0.0
    avg_strict = round(sum(_strictness_score(r) for r in rules) / total, 2) if total else 0.0
    return {
        "total_rules": total,
        "enabled_rules": enabled,
        "disabled_rules": total - enabled,
        "block_force_push_count": sum(1 for r in rules if r.block_force_push),
        "block_delete_count": sum(1 for r in rules if r.block_delete),
        "require_trail_gate_count": sum(1 for r in rules if r.require_trail_gate),
        "require_signed_commits_count": sum(1 for r in rules if r.require_signed_commits),
        "block_assertion_tamper_count": sum(1 for r in rules if r.block_assertion_tamper),
        "avg_min_eval_score": avg_min,
        "avg_strictness_score": avg_strict,
    }


@router.get("/coverage")
def get_protection_coverage_matrix(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    repo_stmt = select(Repository)
    if repo_id:
        repo_stmt = repo_stmt.where(Repository.id == repo_id)
    repos = list(db.execute(repo_stmt).scalars().all())
    report: list[dict[str, Any]] = []
    for repo in repos:
        rules = list(db.execute(select(BranchProtectionRule).where(BranchProtectionRule.repo_id == repo.id, BranchProtectionRule.is_enabled.is_(True))).scalars().all())
        branches = list(db.execute(select(Branch).where(Branch.repo_id == repo.id)).scalars().all())
        matrix = []
        covered = 0
        gaps = []
        for br in branches:
            matched = [r.pattern for r in rules if fnmatch.fnmatch(br.name, r.pattern)]
            if matched:
                covered += 1
            elif br.is_default or br.name.startswith("release/"):
                gaps.append(br.name)
            matrix.append({"branch": br.name, "is_default": br.is_default, "matched_patterns": matched, "covered": bool(matched), "db_flag_drift": br.is_protected != bool(matched)})
        pct = round((covered / len(branches)) * 100.0, 2) if branches else 0.0
        report.append({"repo_id": repo.id, "repo_slug": repo.slug, "branch_count": len(branches), "covered_count": covered, "coverage_pct": pct, "critical_gaps": gaps, "branches": matrix})
    return {"repo_count": len(report), "repositories": report}


@router.get("/export")
@router.get("/export/csv")
def export_protection_csv(
    repo_id: str | None = Query(default=None),
    enabled_only: bool = Query(default=False),
    require_trail_gate: bool | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    rows = _export_rule_rows(db, repo_id)
    if enabled_only:
        rows = [item for item in rows if item["is_enabled"]]
    if require_trail_gate is not None:
        rows = [item for item in rows if item["require_trail_gate"] is require_trail_gate]
    avg_strict = round(sum(r["strictness_score"] for r in rows) / len(rows), 2) if rows else 0.0
    fields = ("id", "repo_id", "pattern", "is_enabled", "block_force_push", "block_delete", "require_trail_gate", "min_eval_score", "block_assertion_tamper", "require_signed_commits", "allowed_roles", "required_checks", "strictness_score")
    fname = sanitize_export_filename("anvilgit_protection_rules.csv", default_ext=".csv")
    return Response(content=rows_to_csv_bytes(rows, fieldnames=fields), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"', "X-Policy-Rule-Count": str(len(rows)), "X-Avg-Strictness": str(avg_strict)})


@router.get("/export/json", response_model=None)
def export_protection_json(
    repo_id: str | None = Query(default=None),
    enabled_only: bool = Query(default=False),
    as_jsonl: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Any:
    rows = _export_rule_rows(db, repo_id)
    if enabled_only:
        rows = [item for item in rows if item["is_enabled"]]
    if as_jsonl:
        fname = sanitize_export_filename("anvilgit_protection_rules.jsonl", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes(rows), media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    avg_strict = round(sum(r["strictness_score"] for r in rows) / len(rows), 2) if rows else 0.0
    return {"count": len(rows), "avg_strictness_score": avg_strict, "items": rows}


@router.post("/apply-preset")
def apply_policy_preset(payload: ApplyPresetPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    if payload.preset not in POLICY_PRESETS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown preset '{payload.preset}'; choose from {sorted(POLICY_PRESETS)}")
    repo = _repo_or_first(db, payload.repo_id)
    spec = POLICY_PRESETS[payload.preset]["rules"]
    applied: list[dict[str, Any]] = []
    for entry in spec:
        existing = db.execute(select(BranchProtectionRule).where(BranchProtectionRule.repo_id == repo.id, BranchProtectionRule.pattern == entry["pattern"])).scalars().first()
        if payload.dry_run:
            applied.append({"pattern": entry["pattern"], "operation": "update" if existing else "create"})
            continue
        if existing is None:
            new_rule = BranchProtectionRule(repo_id=repo.id, is_enabled=True, **entry)
            db.add(new_rule)
            applied.append({"pattern": entry["pattern"], "operation": "create"})
        else:
            for k, v in entry.items():
                setattr(existing, k, v)
            existing.is_enabled = True
            applied.append({"pattern": entry["pattern"], "operation": "update"})
    synced = 0
    if not payload.dry_run:
        db.flush()
        synced = _resync_repo_branches(db, repo.id)
        db.commit()
    return {"repo_id": repo.id, "preset": payload.preset, "dry_run": payload.dry_run, "applied": applied, "branches_resynced": synced}


@router.post("/evaluate-push")
def evaluate_push_policy(payload: EvaluatePushPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    if payload.action not in PUSH_ACTIONS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"action must be one of {PUSH_ACTIONS}")
    repo = _repo_or_first(db, payload.repo_id)
    enabled_rules = list(db.execute(select(BranchProtectionRule).where(BranchProtectionRule.repo_id == repo.id, BranchProtectionRule.is_enabled.is_(True))).scalars().all())
    hook_rules = [_to_hook_rule(r) for r in enabled_rules]
    matched_hook = match_branch_rule(payload.branch_name, hook_rules)
    if matched_hook is None:
        return {"repo_id": repo.id, "branch_name": payload.branch_name, "allowed": True, "matched_pattern": None, "violations": [], "note": "No enabled protection rule matched branch"}
    matched_db = next(r for r in enabled_rules if r.pattern == matched_hook.pattern)
    res = _run_policy_eval(matched_db, payload)
    return {"repo_id": repo.id, "branch_name": payload.branch_name, "action": payload.action, **res}


@router.post("/match-pattern")
def test_pattern_matching(payload: MatchPatternPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = _repo_or_first(db, payload.repo_id)
    names = payload.branches or [b.name for b in db.execute(select(Branch).where(Branch.repo_id == repo.id)).scalars().all()]
    if payload.pattern:
        hits = [n for n in names if fnmatch.fnmatch(n, payload.pattern)]
        return {"pattern": payload.pattern, "tested_count": len(names), "matched_branches": hits}
    rules = list(db.execute(select(BranchProtectionRule).where(BranchProtectionRule.repo_id == repo.id, BranchProtectionRule.is_enabled.is_(True))).scalars().all())
    mapping = {n: [r.pattern for r in rules if fnmatch.fnmatch(n, r.pattern)] for n in names}
    return {"repo_id": repo.id, "tested_count": len(names), "matches": mapping}


@router.post("/bulk-toggle")
def bulk_toggle_rules(payload: BulkTogglePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    touched_repos: set[str] = set()
    updated_ids: list[str] = []
    for rid in payload.rule_ids:
        rule = db.get(BranchProtectionRule, rid)
        if rule is None:
            continue
        rule.is_enabled = payload.is_enabled
        touched_repos.add(rule.repo_id)
        updated_ids.append(rid)
    resynced = sum(_resync_repo_branches(db, repo_id) for repo_id in touched_repos)
    if updated_ids:
        db.commit()
    return {"updated_count": len(updated_ids), "updated_ids": updated_ids, "is_enabled": payload.is_enabled, "branches_resynced": resynced}


@router.post("/bulk-create", status_code=status.HTTP_201_CREATED)
def bulk_create_rules(payload: BulkRuleCreatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    default_repo = _repo_or_first(db, payload.repo_id)
    created: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    touched: set[str] = set()
    for idx, item in enumerate(payload.rules):
        repo = _repo_or_first(db, item.repo_id) if item.repo_id else default_repo
        pat = (item.pattern or f"guarded/{uuid.uuid4().hex[:6]}/*").strip()
        dup = db.execute(select(BranchProtectionRule.id).where(BranchProtectionRule.repo_id == repo.id, BranchProtectionRule.pattern == pat)).scalars().first()
        if dup is not None:
            skipped.append({"index": idx, "pattern": pat, "reason": "duplicate_pattern"})
            continue
        if payload.dry_run:
            created.append({"index": idx, "pattern": pat})
            continue
        row = BranchProtectionRule(
            repo_id=repo.id,
            pattern=pat,
            block_force_push=item.block_force_push,
            block_delete=item.block_delete,
            require_trail_gate=item.require_trail_gate,
            min_eval_score=item.min_eval_score,
            block_assertion_tamper=item.block_assertion_tamper,
            require_signed_commits=item.require_signed_commits,
            allowed_roles_json=list(item.allowed_roles_json),
            required_checks_json=list(item.required_checks_json),
            is_enabled=item.is_enabled,
        )
        db.add(row)
        db.flush()
        touched.add(repo.id)
        created.append(_serialize_rule(row))
    if not payload.dry_run and created:
        for rid in touched:
            _resync_repo_branches(db, rid)
        db.commit()
    return {"dry_run": payload.dry_run, "created_count": len(created), "created": created, "skipped": skipped}


@router.get("")
def list_protection_rules(
    repo_id: str | None = Query(default=None),
    is_enabled: bool | None = Query(default=None),
    require_trail_gate: bool | None = Query(default=None),
    require_signed_commits: bool | None = Query(default=None),
    min_eval_score: float | None = Query(default=None, ge=0.0, le=100.0),
    pattern_search: str | None = Query(default=None),
    sort_by: str = Query(default="created_at"),
    sort_dir: str = Query(default="desc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(BranchProtectionRule)
    if repo_id:
        stmt = stmt.where(BranchProtectionRule.repo_id == repo_id)
    if is_enabled is not None:
        stmt = stmt.where(BranchProtectionRule.is_enabled.is_(is_enabled))
    if require_trail_gate is not None:
        stmt = stmt.where(BranchProtectionRule.require_trail_gate.is_(require_trail_gate))
    if require_signed_commits is not None:
        stmt = stmt.where(BranchProtectionRule.require_signed_commits.is_(require_signed_commits))
    if min_eval_score is not None:
        stmt = stmt.where(BranchProtectionRule.min_eval_score >= min_eval_score)
    if pattern_search:
        stmt = stmt.where(BranchProtectionRule.pattern.ilike(f"%{pattern_search.strip()}%"))
    col = RULE_SORT_COLS.get(sort_by, BranchProtectionRule.created_at)
    stmt = stmt.order_by(asc(col) if sort_dir.lower() == "asc" else desc(col))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(serializer=_serialize_rule)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_protection_rule(payload: ProtectionRuleCreatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = _repo_or_first(db, payload.repo_id)
    pattern = (payload.pattern or f"protected/{uuid.uuid4().hex[:6]}/*").strip()
    rule = BranchProtectionRule(
        repo_id=repo.id,
        pattern=pattern,
        block_force_push=payload.block_force_push,
        block_delete=payload.block_delete,
        require_trail_gate=payload.require_trail_gate,
        min_eval_score=payload.min_eval_score,
        block_assertion_tamper=payload.block_assertion_tamper,
        require_signed_commits=payload.require_signed_commits,
        allowed_roles_json=list(payload.allowed_roles_json),
        required_checks_json=list(payload.required_checks_json),
        is_enabled=payload.is_enabled,
    )
    db.add(rule)
    try:
        db.flush()
        resynced = _resync_repo_branches(db, repo.id) if rule.is_enabled else 0
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Protection rule pattern '{pattern}' already exists for repo") from exc
    out = _serialize_rule(rule)
    out["branches_resynced"] = resynced
    return out


@router.get("/{rule_id}")
def get_protection_rule(rule_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    rule = db.get(BranchProtectionRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Protection rule '{rule_id}' not found")
    data = _serialize_rule(rule)
    branches = [b.name for b in db.execute(select(Branch).where(Branch.repo_id == rule.repo_id)).scalars().all() if fnmatch.fnmatch(b.name, rule.pattern)]
    data["matching_branches"] = branches
    return data


@router.patch("/{rule_id}")
def update_protection_rule(rule_id: str, payload: ProtectionRuleUpdatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    rule = db.get(BranchProtectionRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Protection rule '{rule_id}' not found")
    for field_name in payload.model_fields_set:
        val = getattr(payload, field_name)
        if val is not None:
            setattr(rule, field_name, val)
    try:
        db.flush()
        resynced = _resync_repo_branches(db, rule.repo_id)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Updated pattern conflicts with existing rule") from exc
    out = _serialize_rule(rule)
    out["branches_resynced"] = resynced
    return out


@router.delete("/{rule_id}")
def delete_protection_rule(rule_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    rule = db.get(BranchProtectionRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Protection rule '{rule_id}' not found")
    repo_id = rule.repo_id
    pattern = rule.pattern
    db.delete(rule)
    db.flush()
    resynced = _resync_repo_branches(db, repo_id)
    db.commit()
    return {"deleted": True, "id": rule_id, "pattern": pattern, "branches_resynced": resynced}


@router.post("/{rule_id}/toggle")
def toggle_protection_rule(rule_id: str, payload: ToggleRulePayload | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    rule = db.get(BranchProtectionRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Protection rule '{rule_id}' not found")
    body = payload or ToggleRulePayload()
    rule.is_enabled = (not rule.is_enabled) if body.is_enabled is None else body.is_enabled
    db.flush()
    resynced = _resync_repo_branches(db, rule.repo_id)
    db.commit()
    out = _serialize_rule(rule)
    out["branches_resynced"] = resynced
    return out


@router.post("/{rule_id}/dry-run")
def dry_run_single_rule(rule_id: str, payload: EvaluatePushPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    rule = db.get(BranchProtectionRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Protection rule '{rule_id}' not found")
    if payload.action not in PUSH_ACTIONS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"action must be one of {PUSH_ACTIONS}")
    matches = fnmatch.fnmatch(payload.branch_name, rule.pattern)
    eval_res = _run_policy_eval(rule, payload) if matches else {"allowed": True, "matched_pattern": None, "violations": [], "missing_checks": []}
    return {"rule_id": rule.id, "branch_name": payload.branch_name, "pattern_matched": matches, **eval_res}


@router.post("/{rule_id}/clone", status_code=status.HTTP_201_CREATED)
def clone_protection_rule(rule_id: str, payload: CloneRulePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    source = db.get(BranchProtectionRule, rule_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Protection rule '{rule_id}' not found")
    target_repo = _repo_or_first(db, payload.target_repo_id or source.repo_id)
    cloned = BranchProtectionRule(
        repo_id=target_repo.id,
        pattern=payload.new_pattern.strip(),
        block_force_push=source.block_force_push,
        block_delete=source.block_delete,
        require_trail_gate=source.require_trail_gate,
        min_eval_score=source.min_eval_score,
        block_assertion_tamper=source.block_assertion_tamper,
        require_signed_commits=source.require_signed_commits,
        allowed_roles_json=list(source.allowed_roles_json or []),
        required_checks_json=list(source.required_checks_json or []),
        is_enabled=source.is_enabled,
    )
    db.add(cloned)
    try:
        db.flush()
        _resync_repo_branches(db, target_repo.id)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Rule pattern '{payload.new_pattern}' already exists in target repo") from exc
    return _serialize_rule(cloned)


@router.get("/{rule_id}/matching-branches")
def get_rule_matching_branches(rule_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    rule = db.get(BranchProtectionRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Protection rule '{rule_id}' not found")
    branches = list(db.execute(select(Branch).where(Branch.repo_id == rule.repo_id)).scalars().all())
    matched = [
        {"id": b.id, "name": b.name, "is_default": b.is_default, "is_protected": b.is_protected, "sync_drift": rule.is_enabled and not b.is_protected}
        for b in branches
        if fnmatch.fnmatch(b.name, rule.pattern)
    ]
    return {"rule_id": rule.id, "pattern": rule.pattern, "is_enabled": rule.is_enabled, "matched_count": len(matched), "branches": matched}
