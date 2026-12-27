"""API v2 GitLab-Parity Control Hub uniting planning, CI lint/SSRF, merge trains, knowledge search, registry posture, and Duo flows."""

from __future__ import annotations

import secrets
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines import duo_agent_flow_engine as flow_eng
from anvilgit_base.api.utils.engines import gitlab_ci_parser_engine as ci_eng
from anvilgit_base.api.utils.engines import issue_board_engine as board_eng
from anvilgit_base.api.utils.engines import merge_train_engine as train_eng
from anvilgit_base.api.utils.engines import webhooks_ssrf_engine as ssrf_eng
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, sanitize_export_filename
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.git_mappers import ensure_org_or_404, ensure_repo_or_404
from anvilgit_base.api.v1.mappers.gitlab_mappers import (
    aggregate_registry_security_posture,
    build_board_kanban_columns,
    build_wiki_navigation_tree,
    ensure_issue_or_none,
    generate_gitlab_entity_code,
    map_agent_flow_run,
    map_ci_config,
    map_code_snippet,
    map_epic,
    map_issue,
    map_merge_train_car,
    map_milestone,
    map_wiki_page,
)
from anvilgit_base.api.v1.schemas.gitlab_parity import (
    GitLabCiIncludeCheckRequest,
    GitLabCiLintRequest,
)
from anvilgit_base.db.models import (
    AgentFlowRun,
    CodeSnippet,
    ContainerHelmArtifact,
    EpicRecord,
    GitLabCiConfig,
    IssueBoard,
    IssueItem,
    MergeTrainCar,
    Organization,
    ProjectMilestone,
    Repository,
    WikiPage,
)
from anvilgit_base.db.models_gitlab import GITLAB_STATUS_ENUMS, collect_gitlab_row_counts
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/gitlab", tags=["v2-gitlab-parity"])


class V2TrainSimulateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    target_branch: str = "main"
    base_sha: str = ""


class V2CascadeEjectRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    car_id: str | None = None
    target_branch: str = "main"
    base_sha: str = ""
    reason: str = "Simulated speculative CI regression"
    persist: bool = False


class V2DuoLaunchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = None
    repo_id: str | None = None
    issue_id: str | None = None
    max_budget_usd: float = Field(default=5.0, ge=0.0, le=500.0)
    max_tokens: int = Field(default=200000, ge=0, le=10000000)
    max_steps: int = Field(default=24, ge=1, le=200)
    flow_kind: str = "issue_to_merge_train"


class V2QuickBoardCardRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    board_id: str | None = None
    issue_id: str | None = None
    target_column: str = "in_progress"
    allow_wip_override: bool = False


def _validate_optional_scope(db: Session, org_id: str | None, repo_id: str | None) -> tuple[Organization | None, Repository | None]:
    org = ensure_org_or_404(db, org_id) if org_id else None
    repo = ensure_repo_or_404(db, repo_id) if repo_id else None
    return org, repo


def _verify_ci_remote_includes_400(raw_yaml: str) -> list[str]:
    try:
        parsed = ci_eng.parse_gitlab_ci_yaml(raw_yaml)
    except ci_eng.GitLabCiParseError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    checked: list[str] = []
    for inc in ci_eng.normalize_includes(parsed.get("include")):
        if inc.kind == "remote" and inc.location:
            safe = ssrf_eng.enforce_safe_url(inc.location, allow_http=True)
            ci_eng.validate_remote_include_url(safe)
            checked.append(safe)
    return checked


@router.get("/overview")
def gitlab_parity_overview(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Unified executive KPI snapshot spanning all 10 GitLab-parity domain tables."""
    _validate_optional_scope(db, org_id, repo_id)
    row_counts = collect_gitlab_row_counts(db)
    issue_stmt = select(IssueItem)
    car_stmt = select(MergeTrainCar)
    flow_stmt = select(AgentFlowRun)
    art_stmt = select(ContainerHelmArtifact)
    if org_id:
        issue_stmt = issue_stmt.where(IssueItem.org_id == org_id)
        car_stmt = car_stmt.where(MergeTrainCar.org_id == org_id)
        flow_stmt = flow_stmt.where(AgentFlowRun.org_id == org_id)
        art_stmt = art_stmt.where(ContainerHelmArtifact.org_id == org_id)
    if repo_id:
        issue_stmt = issue_stmt.where(IssueItem.repo_id == repo_id)
        car_stmt = car_stmt.where(MergeTrainCar.repo_id == repo_id)
        flow_stmt = flow_stmt.where(AgentFlowRun.repo_id == repo_id)
        art_stmt = art_stmt.where(ContainerHelmArtifact.repo_id == repo_id)
    issues = list(db.execute(issue_stmt).scalars().all())
    cars = list(db.execute(car_stmt).scalars().all())
    flows = list(db.execute(flow_stmt).scalars().all())
    artifacts = list(db.execute(art_stmt).scalars().all())
    return {
        "surface": "gitlab_parity_v2",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "table_counts": row_counts,
        "total_gitlab_rows": sum(row_counts.values()),
        "enum_groups": len(GITLAB_STATUS_ENUMS),
        "issue_states": dict(Counter(i.state for i in issues)),
        "merge_train_telemetry": train_eng.compute_train_telemetry(cars),
        "duo_flow_telemetry": flow_eng.summarize_flow_telemetry(flows),
        "registry_posture": aggregate_registry_security_posture(artifacts),
    }


@router.get("/enums")
def get_gitlab_parity_enums() -> dict[str, Any]:
    """Expose all 13 canonical GitLab-parity status enums for frontend parity checks."""
    return {"count": len(GITLAB_STATUS_ENUMS), "enums": {k: list(v) for k, v in GITLAB_STATUS_ENUMS.items()}}


@router.get("/planning/summary")
def gitlab_planning_summary(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aggregate Epics, Milestones, Boards, Issue labels, and blocker cycles for planning views."""
    if repo_id:
        ensure_repo_or_404(db, repo_id)
    ep_stmt = select(EpicRecord).where(EpicRecord.repo_id == repo_id) if repo_id else select(EpicRecord)
    ms_stmt = select(ProjectMilestone).where(ProjectMilestone.repo_id == repo_id) if repo_id else select(ProjectMilestone)
    bd_stmt = select(IssueBoard).where(IssueBoard.repo_id == repo_id) if repo_id else select(IssueBoard)
    is_stmt = select(IssueItem).where(IssueItem.repo_id == repo_id) if repo_id else select(IssueItem)
    epics = list(db.execute(ep_stmt).scalars().all())
    milestones = list(db.execute(ms_stmt).scalars().all())
    boards = list(db.execute(bd_stmt).scalars().all())
    issues = list(db.execute(is_stmt).scalars().all())
    rollups = board_eng.compute_label_and_weight_rollups(issues)
    cycles = board_eng.detect_blocker_cycles(issues)
    stale = board_eng.find_stale_issues(issues, stale_after_days=14)
    return {
        "repo_id": repo_id,
        "epic_count": len(epics),
        "milestone_count": len(milestones),
        "board_count": len(boards),
        "issue_count": len(issues),
        "label_weight_rollups": rollups,
        "blocker_cycles": cycles,
        "stale_issue_codes": [getattr(item, "issue_code", "") for item in stale[:25]],
        "epics": [map_epic(e) for e in epics[:20]],
        "milestones": [map_milestone(m) for m in milestones[:20]],
    }


@router.get("/boards/{board_id}/snapshot")
def get_v2_board_snapshot(board_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return full Kanban board snapshot enriched with WIP alerts and priority rollups."""
    board = db.execute(select(IssueBoard).where(IssueBoard.id == board_id)).scalars().first()
    if board is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"IssueBoard '{board_id}' not found")
    issues = list(db.execute(select(IssueItem).where(IssueItem.repo_id == board.repo_id)).scalars().all())
    kanban = build_board_kanban_columns(board, issues)
    return {
        **kanban,
        "label_rollups": board_eng.compute_label_and_weight_rollups(issues),
    }


@router.post("/boards/move")
def v2_move_board_card(
    payload: V2QuickBoardCardRequest = Body(default_factory=V2QuickBoardCardRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Move an issue between Kanban board columns enforcing WIP limits unless overridden."""
    board = (
        db.execute(select(IssueBoard).where(IssueBoard.id == payload.board_id)).scalars().first()
        if payload.board_id
        else db.execute(select(IssueBoard).order_by(IssueBoard.created_at.asc())).scalars().first()
    )
    if board is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No IssueBoard found")
    issue = (
        db.execute(select(IssueItem).where(IssueItem.id == payload.issue_id)).scalars().first()
        if payload.issue_id
        else db.execute(select(IssueItem).where(IssueItem.repo_id == board.repo_id)).scalars().first()
    )
    if issue is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No IssueItem found")
    try:
        moved = board_eng.move_issue_on_board(
            db,
            board_id=board.id,
            issue_id=issue.id,
            target_column=payload.target_column,
            allow_wip_override=payload.allow_wip_override,
        )
    except board_eng.BoardWipLimitError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    db.commit()
    return {"moved": moved}


@router.post("/ci/lint")
def v2_ci_lint(
    payload: GitLabCiLintRequest = Body(default_factory=GitLabCiLintRequest),
) -> dict[str, Any]:
    """Compile .gitlab-ci.yml through the v2 control hub with strict SSRF HTTP 400 validation."""
    checked = _verify_ci_remote_includes_400(payload.raw_yaml)
    try:
        compiled = ci_eng.compile_gitlab_ci(
            payload.raw_yaml,
            context_vars={"CI_COMMIT_BRANCH": payload.ref_name},
            changed_files=tuple(payload.changed_files or ()),
            existing_files=tuple(payload.existing_files or ()),
            local_files=payload.local_files or None,
        )
    except (ci_eng.GitLabCiParseError, ci_eng.GitLabCiCycleError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {**compiled.to_dict(), "ssrf_checked_urls": checked}


@router.post("/ci/validate-include")
def v2_ci_validate_include(
    payload: GitLabCiIncludeCheckRequest = Body(default_factory=GitLabCiIncludeCheckRequest),
) -> dict[str, Any]:
    """Validate remote CI include URLs under strict SSRF policy (HTTP 400 on blocked targets)."""
    validated: list[str] = []
    if payload.url and payload.url.strip():
        safe = ssrf_eng.enforce_safe_url(payload.url.strip(), allow_http=True)
        ci_eng.validate_remote_include_url(safe)
        validated.append(safe)
    if payload.raw_yaml and payload.raw_yaml.strip():
        validated.extend(_verify_ci_remote_includes_400(payload.raw_yaml))
    if not validated:
        validated.append(ssrf_eng.enforce_safe_url("https://gitlab.example.com/ci/base.yml", allow_http=True))
    return {"allowed": True, "validated_urls": validated}


@router.get("/ci/configs")
def v2_list_active_ci_configs(
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return active compiled .gitlab-ci.yml configurations across repositories."""
    stmt = select(GitLabCiConfig).where(GitLabCiConfig.is_active.is_(True))
    if repo_id:
        ensure_repo_or_404(db, repo_id)
        stmt = stmt.where(GitLabCiConfig.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(GitLabCiConfig.updated_at)).limit(limit)).scalars().all())
    return {"count": len(rows), "items": [map_ci_config(r, include_yaml=False) for r in rows]}


@router.post("/merge-trains/simulate")
def v2_simulate_merge_train(
    payload: V2TrainSimulateRequest = Body(default_factory=V2TrainSimulateRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Build speculative merge train SHA chain and overlap matrix for a branch."""
    if payload.repo_id:
        ensure_repo_or_404(db, payload.repo_id)
    stmt = select(MergeTrainCar).where(MergeTrainCar.target_branch == payload.target_branch)
    if payload.repo_id:
        stmt = stmt.where(MergeTrainCar.repo_id == payload.repo_id)
    cars = list(db.execute(stmt.order_by(MergeTrainCar.position.asc())).scalars().all())
    active_cars = [c for c in cars if c.status in train_eng.ACTIVE_TRAIN_STATUSES]
    base_sha = payload.base_sha or (active_cars[0].target_sha if active_cars and active_cars[0].target_sha else "a" * 40)
    chain = train_eng.build_speculative_chain(active_cars, target_branch=payload.target_branch, base_sha=base_sha)
    return {
        "target_branch": payload.target_branch,
        "base_sha": base_sha,
        "active_car_count": len(active_cars),
        "speculative_chain": [node.to_dict() for node in chain],
        "fast_forward_plan": train_eng.plan_fast_forward_promotion(active_cars),
        "telemetry": train_eng.compute_train_telemetry(cars),
    }


@router.post("/merge-trains/cascade-eject")
def v2_cascade_eject_car(
    payload: V2CascadeEjectRequest = Body(default_factory=V2CascadeEjectRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Simulate or execute car ejection and downstream cascading rebase on a merge train."""
    if payload.repo_id:
        ensure_repo_or_404(db, payload.repo_id)
    stmt = select(MergeTrainCar).where(MergeTrainCar.target_branch == payload.target_branch)
    if payload.repo_id:
        stmt = stmt.where(MergeTrainCar.repo_id == payload.repo_id)
    cars = list(db.execute(stmt.order_by(MergeTrainCar.position.asc())).scalars().all())
    active_cars = [c for c in cars if c.status in train_eng.ACTIVE_TRAIN_STATUSES]
    if not active_cars:
        return {"empty_train": True, "rebased_cars": [], "preserved_cars": []}
    target_car = (
        db.execute(select(MergeTrainCar).where(MergeTrainCar.id == payload.car_id)).scalars().first()
        if payload.car_id
        else active_cars[0]
    )
    if payload.car_id and target_car is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MergeTrainCar '{payload.car_id}' not found")
    base_sha = payload.base_sha or target_car.target_sha or "b" * 40
    if payload.persist:
        plan = train_eng.eject_car_and_cascade(
            db,
            repo_id=target_car.repo_id,
            target_branch=target_car.target_branch,
            eject_car_id=target_car.id,
            base_sha=base_sha,
            reason=payload.reason,
        )
        db.commit()
    else:
        plan = train_eng.simulate_car_ejection_cascade(
            active_cars,
            eject_car_id=target_car.id,
            target_branch=target_car.target_branch,
            base_sha=base_sha,
            reason=payload.reason,
        )
    return {"persisted": payload.persist, "plan": plan.to_dict()}


@router.post("/duo-flows/launch", status_code=status.HTTP_201_CREATED)
def v2_launch_duo_flow(
    payload: V2DuoLaunchRequest = Body(default_factory=V2DuoLaunchRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Start a GitLab Duo autonomous flow run directly from the v2 control hub."""
    org = ensure_org_or_404(db, payload.org_id)
    repo = ensure_repo_or_404(db, payload.repo_id)
    issue = ensure_issue_or_none(db, payload.issue_id)
    code = generate_gitlab_entity_code("FLO", seed=secrets.token_hex(4))
    flow = flow_eng.start_agent_flow(
        db,
        org_id=org.id,
        repo_id=repo.id,
        flow_code=code,
        issue=issue,
        flow_kind=payload.flow_kind,
        max_budget_usd=payload.max_budget_usd,
        max_tokens=payload.max_tokens,
        max_steps=payload.max_steps,
        rollback_ref=f"refs/heads/{repo.default_branch}",
    )
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="v2_duo_flow.launched",
        resource_type="agent_flow_run",
        resource_id=flow.id,
        payload={"flow_code": flow.flow_code, "issue_id": flow.issue_id},
    )
    db.commit()
    db.refresh(flow)
    return map_agent_flow_run(flow)


@router.get("/duo-flows/telemetry")
def v2_duo_flow_telemetry(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aggregate Duo Agent Flow completion rate, rollback count, and spend across repos."""
    stmt = select(AgentFlowRun)
    if repo_id:
        ensure_repo_or_404(db, repo_id)
        stmt = stmt.where(AgentFlowRun.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return flow_eng.summarize_flow_telemetry(rows)


@router.get("/registry/posture")
def v2_registry_posture(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return OCI + Helm signing coverage, immutable tags, and weighted CVE posture."""
    _validate_optional_scope(db, org_id, repo_id)
    stmt = select(ContainerHelmArtifact)
    if org_id:
        stmt = stmt.where(ContainerHelmArtifact.org_id == org_id)
    if repo_id:
        stmt = stmt.where(ContainerHelmArtifact.repo_id == repo_id)
    artifacts = list(db.execute(stmt).scalars().all())
    return aggregate_registry_security_posture(artifacts)


@router.get("/knowledge/search")
def v2_knowledge_search(
    q: str = Query(default=""),
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Search across wiki pages, code snippets, issues, and epics in one unified query."""
    needle = f"%{q.strip()}%" if q.strip() else "%"
    wiki_stmt = select(WikiPage).where(WikiPage.title.ilike(needle) | WikiPage.content.ilike(needle))
    snip_stmt = select(CodeSnippet).where(CodeSnippet.title.ilike(needle) | CodeSnippet.file_name.ilike(needle))
    iss_stmt = select(IssueItem).where(IssueItem.title.ilike(needle) | IssueItem.issue_code.ilike(needle))
    if repo_id:
        ensure_repo_or_404(db, repo_id)
        wiki_stmt = wiki_stmt.where(WikiPage.repo_id == repo_id)
        snip_stmt = snip_stmt.where(CodeSnippet.repo_id == repo_id)
        iss_stmt = iss_stmt.where(IssueItem.repo_id == repo_id)
    wikis = list(db.execute(wiki_stmt.limit(limit)).scalars().all())
    snippets = list(db.execute(snip_stmt.limit(limit)).scalars().all())
    issues = list(db.execute(iss_stmt.limit(limit)).scalars().all())
    return {
        "query": q,
        "wiki_count": len(wikis),
        "snippet_count": len(snippets),
        "issue_count": len(issues),
        "wiki_tree": build_wiki_navigation_tree(wikis),
        "wiki_pages": [map_wiki_page(w, include_content=False) for w in wikis],
        "snippets": [map_code_snippet(s, include_content=False) for s in snippets],
        "issues": [map_issue(i) for i in issues],
    }


@router.get("/exports/gitlab-csv")
def v2_export_gitlab_dataset(
    dataset: str = Query(default="issues"),
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> Response:
    """Export any GitLab-parity domain dataset as OWASP formula-neutralized CSV."""
    key = dataset.strip().lower()
    if key == "issues":
        stmt = select(IssueItem).where(IssueItem.repo_id == repo_id) if repo_id else select(IssueItem)
        rows = [map_issue(r) for r in db.execute(stmt.limit(limit)).scalars().all()]
        cols = ("id", "issue_code", "title", "state", "priority", "weight", "board_column")
    elif key == "merge_trains":
        stmt = select(MergeTrainCar).where(MergeTrainCar.repo_id == repo_id) if repo_id else select(MergeTrainCar)
        rows = [map_merge_train_car(r) for r in db.execute(stmt.limit(limit)).scalars().all()]
        cols = ("id", "car_code", "target_branch", "source_branch", "position", "status", "merged_ref")
    elif key == "agent_flows":
        stmt = select(AgentFlowRun).where(AgentFlowRun.repo_id == repo_id) if repo_id else select(AgentFlowRun)
        rows = [map_agent_flow_run(r) for r in db.execute(stmt.limit(limit)).scalars().all()]
        cols = ("id", "flow_code", "current_stage", "status", "spent_budget_usd", "max_budget_usd", "tokens_used")
    elif key == "wiki_pages":
        stmt = select(WikiPage).where(WikiPage.repo_id == repo_id) if repo_id else select(WikiPage)
        rows = [map_wiki_page(r, include_content=False) for r in db.execute(stmt.limit(limit)).scalars().all()]
        cols = ("id", "canonical_slug", "title", "format", "version_number", "word_count")
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported dataset '{dataset}'. Choose from: issues, merge_trains, agent_flows, wiki_pages",
        )
    fname = sanitize_export_filename(f"gitlab_{key}.csv", default_ext=".csv")
    total_count = int(db.execute(select(func.count()).select_from(IssueItem)).scalar_one() or 0)
    return Response(
        content=rows_to_csv_bytes(rows, fieldnames=cols),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"', "X-GitLab-Issues-Total": str(total_count)},
    )


@router.get("/release-readiness")
def v2_gitlab_release_readiness(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Evaluate cross-domain ship readiness across issues, CI configs, merge trains, and OCI artifacts."""
    if repo_id:
        ensure_repo_or_404(db, repo_id)
    i_stmt = select(IssueItem).where(IssueItem.repo_id == repo_id) if repo_id else select(IssueItem)
    c_stmt = select(GitLabCiConfig).where(GitLabCiConfig.repo_id == repo_id, GitLabCiConfig.is_active.is_(True)) if repo_id else select(GitLabCiConfig).where(GitLabCiConfig.is_active.is_(True))
    m_stmt = select(MergeTrainCar).where(MergeTrainCar.repo_id == repo_id) if repo_id else select(MergeTrainCar)
    a_stmt = select(ContainerHelmArtifact).where(ContainerHelmArtifact.repo_id == repo_id) if repo_id else select(ContainerHelmArtifact)
    issues = list(db.execute(i_stmt).scalars().all())
    ci_cfgs = list(db.execute(c_stmt).scalars().all())
    cars = list(db.execute(m_stmt).scalars().all())
    artifacts = list(db.execute(a_stmt).scalars().all())
    critical_open = sum(1 for i in issues if i.priority == "critical" and i.state != "closed")
    ci_invalid = sum(1 for c in ci_cfgs if c.validation_status in {"invalid", "blocked_ssrf"})
    conflicts = sum(1 for car in cars if car.conflict_detected and car.status in train_eng.ACTIVE_TRAIN_STATUSES)
    crit_cves = sum(a.vuln_critical for a in artifacts)
    blockers: list[str] = []
    if critical_open > 0:
        blockers.append(f"{critical_open} critical open issue(s)")
    if ci_invalid > 0:
        blockers.append(f"{ci_invalid} invalid/SSRF-blocked CI config(s)")
    if conflicts > 0:
        blockers.append(f"{conflicts} active merge train conflict(s)")
    if crit_cves > 0:
        blockers.append(f"{crit_cves} critical container/Helm CVE(s)")
    score = max(0, 100 - critical_open * 15 - ci_invalid * 25 - conflicts * 10 - crit_cves * 20)
    return {
        "repo_id": repo_id,
        "ready": not blockers,
        "readiness_score": score,
        "blockers": blockers,
        "signals": {
            "critical_open_issues": critical_open,
            "invalid_ci_configs": ci_invalid,
            "train_conflicts": conflicts,
            "critical_cves": crit_cves,
        },
    }


@router.post("/duo-flows/simulate-budget")
def v2_simulate_duo_flow_budget(
    payload: V2DuoLaunchRequest = Body(default_factory=V2DuoLaunchRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Estimate token/cost envelope for a Duo Agent Flow without creating a database row."""
    issue = ensure_issue_or_none(db, payload.issue_id)
    plan = flow_eng.build_flow_plan(
        issue_code=issue.issue_code if issue else "ISS-ESTIMATE",
        title=issue.title if issue else "Planned feature change",
        description=issue.description if issue else "",
        weight=issue.weight if issue else 3,
        priority=issue.priority if issue else "medium",
    )
    fits_usd = plan.estimated_cost_usd <= payload.max_budget_usd
    fits_tokens = plan.estimated_tokens <= payload.max_tokens
    return {
        "plan": plan.to_dict(),
        "fits_budget_usd": fits_usd,
        "fits_token_cap": fits_tokens,
        "recommended_max_budget_usd": max(payload.max_budget_usd, round(plan.estimated_cost_usd * 1.5, 2)),
        "safe_to_launch": fits_usd and fits_tokens,
    }


@router.get("/ci/templates")
def v2_ci_templates_catalog() -> dict[str, Any]:
    """Expose built-in GitLab CI templates available for local includes in v2 Hub."""
    return {"templates": sorted(ci_eng.BUILTIN_CI_TEMPLATES.keys()), "count": len(ci_eng.BUILTIN_CI_TEMPLATES)}


@router.get("/merge-trains/status")
def v2_merge_train_status(target_branch: str = Query(default="main"), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Summarize merge train occupancy across all repositories for a target branch."""
    cars = list(db.execute(select(MergeTrainCar).where(MergeTrainCar.target_branch == target_branch)).scalars().all())
    return {"target_branch": target_branch, **train_eng.compute_train_telemetry(cars)}


@router.get("/issues/priority-matrix")
def v2_issues_priority_matrix(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Group issue counts by priority x state for executive planning heatmaps."""
    stmt = select(IssueItem).where(IssueItem.repo_id == repo_id) if repo_id else select(IssueItem)
    matrix: dict[str, dict[str, int]] = {}
    for iss in db.execute(stmt).scalars().all():
        matrix.setdefault(iss.priority, {})[iss.state] = matrix.get(iss.priority, {}).get(iss.state, 0) + 1
    return {"repo_id": repo_id, "matrix": matrix}


@router.get("/epics/health")
def v2_epics_health(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return epic completion averages and overdue epic counts."""
    stmt = select(EpicRecord).where(EpicRecord.org_id == org_id) if org_id else select(EpicRecord)
    epics = [map_epic(e) for e in db.execute(stmt).scalars().all()]
    avg_pct = round(sum(e["progress_pct"] for e in epics) / len(epics), 2) if epics else 0.0
    return {"epic_count": len(epics), "avg_progress_pct": avg_pct, "overdue_count": sum(1 for e in epics if e["overdue"])}


@router.get("/milestones/summary")
def v2_milestones_summary(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Summarize active, planned, and closed repository milestones."""
    stmt = select(ProjectMilestone).where(ProjectMilestone.repo_id == repo_id) if repo_id else select(ProjectMilestone)
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "by_state": dict(Counter(r.state for r in rows)), "milestones": [map_milestone(r) for r in rows[:20]]}


@router.get("/wiki/stats")
def v2_wiki_stats(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return wiki page totals, word counts, and home-page coverage."""
    stmt = select(WikiPage).where(WikiPage.repo_id == repo_id) if repo_id else select(WikiPage)
    rows = list(db.execute(stmt).scalars().all())
    return {"page_count": len(rows), "home_count": sum(1 for r in rows if r.is_home), "total_words": sum(r.word_count for r in rows)}


@router.get("/snippets/stats")
def v2_snippets_stats(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return code snippet totals, secret-flagged counts, and language breakdown."""
    stmt = select(CodeSnippet).where(CodeSnippet.org_id == org_id) if org_id else select(CodeSnippet)
    rows = list(db.execute(stmt).scalars().all())
    return {"snippet_count": len(rows), "secret_flagged": sum(1 for r in rows if r.secret_flagged), "by_language": dict(Counter(r.language for r in rows))}


@router.get("/registry/risk-leaders")
def v2_registry_risk_leaders(limit: int = Query(default=10, ge=1, le=50), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return top OCI/Helm artifacts ordered by critical and high CVE severity."""
    rows = list(db.execute(select(ContainerHelmArtifact).order_by(desc(ContainerHelmArtifact.vuln_critical), desc(ContainerHelmArtifact.vuln_high)).limit(limit)).scalars().all())
    return {"count": len(rows), "items": [{"pull_ref": f"{r.repository_path}:{r.tag}", "critical": r.vuln_critical, "high": r.vuln_high, "signature_status": r.signature_status} for r in rows]}


@router.get("/duo-flows/active-summary")
def v2_duo_flows_active_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Summarize currently running, queued, and paused Duo Agent Flows."""
    rows = list(db.execute(select(AgentFlowRun).where(AgentFlowRun.status.in_(("queued", "running", "paused")))).scalars().all())
    return {"active_count": len(rows), "by_stage": dict(Counter(r.current_stage for r in rows)), "by_status": dict(Counter(r.status for r in rows))}


@router.get("/parity-checklist")
def v2_gitlab_parity_checklist() -> dict[str, Any]:
    """Expose AnvilGit v2.0.0 GitLab-parity capability checklist and API coverage."""
    return {
        "version": "2.0.0",
        "capabilities": {
            "issues_boards_epics_milestones": True,
            "merge_trains_speculative_refs": True,
            "gitlab_ci_yaml_compiler_ssrf_400": True,
            "wiki_slug_aliases_and_toc": True,
            "snippets_secret_scanning": True,
            "oci_helm_registry_cosign": True,
            "duo_agent_flow_runner": True,
            "mcp_80_tools": True,
            "sdk_20_resources": True,
        },
    }


@router.get("/health")
def v2_gitlab_hub_health(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Verify all 10 GitLab-parity tables are queryable and SSRF CI guard blocks metadata IPs."""
    counts = collect_gitlab_row_counts(db)
    ssrf_blocked = not ssrf_eng.audit_outbound_url("http://169.254.169.254/latest/meta-data/").allowed
    return {"status": "ok" if ssrf_blocked else "degraded", "table_count": len(counts), "ssrf_blocked": ssrf_blocked}


@router.get("/audit-summary")
def v2_gitlab_audit_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Aggregate high-level security signals across CI SSRF blocks, snippets, and registry signatures."""
    ci_blocked = int(db.execute(select(func.count()).select_from(GitLabCiConfig).where(GitLabCiConfig.validation_status == "blocked_ssrf")).scalar_one() or 0)
    snips_flagged = int(db.execute(select(func.count()).select_from(CodeSnippet).where(CodeSnippet.secret_flagged.is_(True))).scalar_one() or 0)
    unsigned = int(db.execute(select(func.count()).select_from(ContainerHelmArtifact).where(ContainerHelmArtifact.signature_status.in_(("unsigned", "cosign_failed")))).scalar_one() or 0)
    return {"ci_ssrf_blocked": ci_blocked, "snippets_secret_flagged": snips_flagged, "unsigned_artifacts": unsigned}
