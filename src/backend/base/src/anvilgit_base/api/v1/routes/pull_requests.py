"""API v1 router for GitHub-style Pull Requests, review quorum, Trail/Train linking, and merge FSM."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.pr_community_engine import (
    PR_STATE_TRANSITIONS,
    PrWorkflowError,
    apply_pr_review,
    evaluate_review_quorum,
    execute_pr_merge,
    link_pr_to_trail_and_train,
    transition_pr_state,
)
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.github_ai_mappers import (
    build_gh_export_response,
    delete_gh_row_with_audit,
    make_gh_code,
    map_pull_request,
    next_pr_number,
    resolve_gh_record_404,
    resolve_scope_pair,
    summarize_pr_trail_train_matrix,
    validate_pr_fk_bundle,
)
from anvilgit_base.api.v1.schemas.github_ai import (
    PrBulkStateRequest,
    PrLinkRequest,
    PrMergeRequest,
    PrReviewRequest,
    PullRequestCreate,
    PullRequestUpdate,
)
from anvilgit_base.db.models import AgentTrail, DiffStack, MergeTrainCar, PullRequestRecord, User
from anvilgit_base.db.models_github_ai import GITHUB_AI_STATUS_ENUMS, format_pr_merge_ref
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/pull-requests", tags=["pull-requests"])

_PR_EXPORT_COLS: tuple[str, ...] = (
    "id",
    "repo_id",
    "pr_number",
    "pr_code",
    "title",
    "state",
    "review_decision",
    "merge_method",
    "source_branch",
    "target_branch",
    "approval_count",
    "required_approvals",
    "change_requests_count",
    "additions",
    "deletions",
    "changed_files_count",
    "linked_trail_id",
    "linked_merge_train_car_id",
    "merged_at",
)


def _pr_filter_stmt(
    *,
    org_id: str | None = None,
    repo_id: str | None = None,
    state_filter: str | None = None,
    review_decision: str | None = None,
    is_draft: bool | None = None,
    is_cross_fork: bool | None = None,
    linked_trail_id: str | None = None,
    linked_merge_train_car_id: str | None = None,
    author_id: str | None = None,
    search: str | None = None,
) -> Any:
    stmt = select(PullRequestRecord)
    for col, val in (
        (PullRequestRecord.org_id, org_id),
        (PullRequestRecord.repo_id, repo_id),
        (PullRequestRecord.linked_trail_id, linked_trail_id),
        (PullRequestRecord.linked_merge_train_car_id, linked_merge_train_car_id),
        (PullRequestRecord.author_id, author_id),
    ):
        if val:
            stmt = stmt.where(col == val)
    if state_filter:
        stmt = stmt.where(PullRequestRecord.state == state_filter.strip().lower())
    if review_decision:
        stmt = stmt.where(PullRequestRecord.review_decision == review_decision.strip().lower())
    if is_draft is not None:
        stmt = stmt.where(PullRequestRecord.is_draft.is_(is_draft))
    if is_cross_fork is not None:
        stmt = stmt.where(PullRequestRecord.is_cross_fork.is_(is_cross_fork))
    if search and search.strip():
        needle = f"%{search.strip()}%"
        stmt = stmt.where(
            PullRequestRecord.title.ilike(needle)
            | PullRequestRecord.pr_code.ilike(needle)
            | PullRequestRecord.source_branch.ilike(needle)
        )
    return stmt


def _author_login_for_pr(db: Session, pr_row: PullRequestRecord, override: str = "") -> str:
    if override.strip():
        return override.strip()
    if pr_row.author_id:
        user = db.execute(select(User).where(User.id == pr_row.author_id)).scalars().first()
        if user is not None:
            return user.username
    return pr_row.author_id or "author"


def _compute_pr_quorum_snapshot(db: Session, pr_row: PullRequestRecord, author_override: str = "") -> dict[str, Any]:
    trail = db.execute(select(AgentTrail).where(AgentTrail.id == pr_row.linked_trail_id)).scalars().first() if pr_row.linked_trail_id else None
    car = (
        db.execute(select(MergeTrainCar).where(MergeTrainCar.id == pr_row.linked_merge_train_car_id)).scalars().first()
        if pr_row.linked_merge_train_car_id
        else None
    )
    return evaluate_review_quorum(
        author_login=_author_login_for_pr(db, pr_row, author_override),
        reviews=pr_row.reviews_json or [],
        required_approvals=pr_row.required_approvals,
        is_draft=pr_row.is_draft,
        status_checks=pr_row.status_checks_json or [],
        trail_gate_decision=trail.gate_decision if trail else None,
        trail_tamper_count=trail.tamper_count if trail else 0,
        merge_train_status=car.status if car else None,
        merge_method=pr_row.merge_method,
    )


def _apply_pr_sort(stmt: Any, sort_by: str) -> Any:
    key = (sort_by or "updated_desc").strip().lower()
    if key == "number_asc":
        return stmt.order_by(asc(PullRequestRecord.pr_number))
    if key == "number_desc":
        return stmt.order_by(desc(PullRequestRecord.pr_number))
    if key == "churn_desc":
        return stmt.order_by(desc(PullRequestRecord.additions + PullRequestRecord.deletions))
    if key == "created_desc":
        return stmt.order_by(desc(PullRequestRecord.created_at))
    return stmt.order_by(desc(PullRequestRecord.updated_at), desc(PullRequestRecord.pr_number))


@router.get("")
def list_pull_requests(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    state_filter: str | None = Query(default=None, alias="state"),
    review_decision: str | None = Query(default=None),
    is_draft: bool | None = Query(default=None),
    is_cross_fork: bool | None = Query(default=None),
    linked_trail_id: str | None = Query(default=None),
    linked_merge_train_car_id: str | None = Query(default=None),
    author_id: str | None = Query(default=None),
    label: str | None = Query(default=None),
    search: str | None = Query(default=None),
    sort_by: str = Query(default="updated_desc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List pull requests with review, Trail, MergeTrain, label, and text filters."""
    stmt = _apply_pr_sort(
        _pr_filter_stmt(
            org_id=org_id,
            repo_id=repo_id,
            state_filter=state_filter,
            review_decision=review_decision,
            is_draft=is_draft,
            is_cross_fork=is_cross_fork,
            linked_trail_id=linked_trail_id,
            linked_merge_train_car_id=linked_merge_train_car_id,
            author_id=author_id,
            search=search,
        ),
        sort_by,
    )
    if not label:
        return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_pull_request)
    needle = label.strip().lower()
    rows = [
        r
        for r in db.execute(stmt).scalars().all()
        if needle in {str(tok).strip().lower() for tok in (r.labels_json or [])}
    ]
    sliced = rows[offset : offset + limit]
    return {
        "items": [map_pull_request(r) for r in sliced],
        "total": len(rows),
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(sliced)) < len(rows),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_pull_request(
    payload: PullRequestCreate = Body(default_factory=PullRequestCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a PullRequestRecord (empty {} accepted) with FK validation and audit trail."""
    org, repo = resolve_scope_pair(db, payload.org_id, payload.repo_id)
    fks = validate_pr_fk_bundle(
        db,
        source_repo_id=payload.source_repo_id,
        linked_trail_id=payload.linked_trail_id,
        linked_merge_train_car_id=payload.linked_merge_train_car_id,
        linked_stack_id=payload.linked_stack_id,
        linked_issue_id=payload.linked_issue_id,
        author_id=payload.author_id,
    )
    code = (payload.pr_code or make_gh_code("PR")).strip().upper()
    dup = db.execute(
        select(PullRequestRecord).where(PullRequestRecord.repo_id == repo.id, PullRequestRecord.pr_code == code)
    ).scalars().first()
    if dup is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"PR code '{code}' already exists in repo '{repo.id}'")
    pr_num = next_pr_number(db, repo.id)
    initial_state = "draft" if payload.is_draft and "state" not in payload.model_fields_set else payload.state
    row = PullRequestRecord(
        org_id=org.id,
        repo_id=repo.id,
        source_repo_id=fks["source_repo_id"],
        linked_trail_id=fks["linked_trail_id"],
        linked_merge_train_car_id=fks["linked_merge_train_car_id"],
        linked_stack_id=fks["linked_stack_id"],
        linked_issue_id=fks["linked_issue_id"],
        author_id=fks["author_id"],
        pr_number=pr_num,
        pr_code=code,
        title=payload.title.strip() or f"Pull Request #{pr_num}",
        body=payload.body,
        state=initial_state,
        merge_method=payload.merge_method,
        source_branch=payload.source_branch,
        target_branch=payload.target_branch,
        head_sha=payload.head_sha,
        base_sha=payload.base_sha,
        is_draft=payload.is_draft or initial_state == "draft",
        is_locked=payload.is_locked,
        is_cross_fork=payload.is_cross_fork or bool(fks["source_repo_id"] and fks["source_repo_id"] != repo.id),
        required_approvals=payload.required_approvals,
        additions=payload.additions,
        deletions=payload.deletions,
        changed_files_count=payload.changed_files_count,
        labels_json=list(payload.labels_json or []),
        requested_reviewers_json=list(payload.requested_reviewers_json or []),
        status_checks_json=list(payload.status_checks_json or []),
        auto_merge_enabled=payload.auto_merge_enabled,
        auto_merge_method=payload.auto_merge_method,
    )
    db.add(row)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="pull_request.create",
        resource_type="pull_request",
        resource_id=row.id,
        payload={"pr_code": row.pr_code, "pr_number": pr_num, "state": row.state},
    )
    db.commit()
    db.refresh(row)
    return map_pull_request(row)


@router.get("/stats")
def get_pull_request_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute pull request lifecycle counts, churn totals, review health, and Trail linkage."""
    rows = list(db.execute(_pr_filter_stmt(org_id=org_id, repo_id=repo_id)).scalars().all())
    by_state = Counter(r.state for r in rows)
    by_decision = Counter(r.review_decision for r in rows)
    by_method = Counter(r.merge_method for r in rows)
    additions = sum(int(r.additions or 0) for r in rows)
    deletions = sum(int(r.deletions or 0) for r in rows)
    cross_fork_cnt = sum(1 for r in rows if r.is_cross_fork)
    auto_merge_cnt = sum(1 for r in rows if r.auto_merge_enabled)
    avg_approvals = round(sum(int(r.approval_count or 0) for r in rows) / len(rows), 2) if rows else 0.0
    matrix = summarize_pr_trail_train_matrix(db, repo_id=repo_id)
    return {
        "total_prs": len(rows),
        "open_count": sum(1 for r in rows if r.state not in ("merged", "closed")),
        "merged_count": by_state.get("merged", 0),
        "draft_count": sum(1 for r in rows if r.is_draft),
        "cross_fork_count": cross_fork_cnt,
        "auto_merge_count": auto_merge_cnt,
        "avg_approvals": avg_approvals,
        "churn_totals": {"additions": additions, "deletions": deletions, "net": additions - deletions},
        "by_state": dict(by_state),
        "by_review_decision": dict(by_decision),
        "by_merge_method": dict(by_method),
        "trail_train_coverage_pct": matrix["trail_coverage_pct"],
    }


@router.get("/export", response_model=None)
def export_pull_requests(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    state_filter: str | None = Query(default=None, alias="state"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export filtered pull requests as OWASP-neutralized CSV, JSONL, or JSON."""
    stmt = _pr_filter_stmt(org_id=org_id, repo_id=repo_id, state_filter=state_filter).order_by(asc(PullRequestRecord.pr_number))
    rows = list(db.execute(stmt).scalars().all())
    return build_gh_export_response(rows, map_pull_request, _PR_EXPORT_COLS, fmt=fmt, basename="pull_requests_export")


@router.get("/open")
def list_open_pull_requests(
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return active non-terminal pull requests ordered by most recent update."""
    stmt = (
        select(PullRequestRecord)
        .where(PullRequestRecord.state.notin_(("merged", "closed")))
        .order_by(desc(PullRequestRecord.updated_at))
        .limit(limit)
    )
    if repo_id:
        stmt = stmt.where(PullRequestRecord.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "items": [map_pull_request(r) for r in rows]}


@router.get("/mergeable")
def list_mergeable_pull_requests(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Evaluate active PRs and return those passing review quorum and Trail Gate checks."""
    stmt = select(PullRequestRecord).where(PullRequestRecord.state.notin_(("merged", "closed")))
    if repo_id:
        stmt = stmt.where(PullRequestRecord.repo_id == repo_id)
    ready: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    for pr in db.execute(stmt).scalars().all():
        quorum = _compute_pr_quorum_snapshot(db, pr)
        entry = {"id": pr.id, "pr_code": pr.pr_code, "title": pr.title, "state": pr.state, "quorum": quorum}
        if quorum["mergeable"]:
            ready.append(entry)
        else:
            blocked.append(entry)
    return {"ready_count": len(ready), "blocked_count": len(blocked), "ready": ready, "blocked": blocked}


@router.post("/bulk-state")
def bulk_update_pr_states(
    payload: PrBulkStateRequest = Body(default_factory=PrBulkStateRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Transition multiple PRs through PR_STATE_TRANSITIONS with optional dry-run preview."""
    updated: list[str] = []
    rejected: list[dict[str, str]] = []
    missing: list[str] = []
    now = datetime.now(timezone.utc)
    for pr_id in dict.fromkeys(payload.pr_ids):
        pr = db.execute(select(PullRequestRecord).where(PullRequestRecord.id == pr_id)).scalars().first()
        if pr is None:
            missing.append(pr_id)
            continue
        try:
            next_state = transition_pr_state(pr.state, payload.target_state)
        except PrWorkflowError as exc:
            rejected.append({"id": pr.id, "pr_code": pr.pr_code, "reason": str(exc)})
            continue
        if not payload.dry_run:
            pr.state = next_state
            pr.is_draft = next_state == "draft"
            pr.closed_at = now if next_state == "closed" else None
        updated.append(pr.id)
    if not payload.dry_run and updated:
        db.commit()
    return {
        "dry_run": payload.dry_run,
        "target_state": payload.target_state,
        "updated_ids": updated,
        "rejected": rejected,
        "missing_ids": missing,
    }


@router.get("/{pr_id}")
def get_pull_request(pr_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a single PR enriched with live review quorum and Trail/Train metadata."""
    pr = resolve_gh_record_404(db, PullRequestRecord, pr_id, "PullRequest")
    data = map_pull_request(pr)
    data["quorum"] = _compute_pr_quorum_snapshot(db, pr)
    if pr.linked_trail_id:
        trail = db.execute(select(AgentTrail).where(AgentTrail.id == pr.linked_trail_id)).scalars().first()
        data["linked_trail_summary"] = (
            {"trail_code": trail.trail_code, "status": trail.status, "gate_decision": trail.gate_decision, "tamper_count": trail.tamper_count}
            if trail is not None
            else None
        )
    if pr.linked_merge_train_car_id:
        car = db.execute(select(MergeTrainCar).where(MergeTrainCar.id == pr.linked_merge_train_car_id)).scalars().first()
        data["linked_train_summary"] = (
            {"car_code": car.car_code, "status": car.status, "position": car.position}
            if car is not None
            else None
        )
    return data


@router.patch("/{pr_id}")
def update_pull_request(
    pr_id: str,
    payload: PullRequestUpdate = Body(default_factory=PullRequestUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Partially update a PullRequestRecord enforcing FSM rules unless force_transition=True."""
    pr = resolve_gh_record_404(db, PullRequestRecord, pr_id, "PullRequest")
    fields = payload.model_fields_set
    if "state" in fields and payload.state is not None and payload.state != pr.state:
        if not payload.force_transition:
            try:
                transition_pr_state(pr.state, payload.state)
            except PrWorkflowError as exc:
                raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        pr.state = payload.state
        if payload.state == "closed":
            pr.closed_at = datetime.now(timezone.utc)
    if "title" in fields and payload.title is not None:
        if not payload.title.strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="PR title cannot be blank")
        pr.title = payload.title.strip()
    for attr in (
        "body",
        "merge_method",
        "is_draft",
        "is_locked",
        "required_approvals",
        "additions",
        "deletions",
        "changed_files_count",
        "auto_merge_enabled",
        "auto_merge_method",
    ):
        if attr in fields and getattr(payload, attr) is not None:
            setattr(pr, attr, getattr(payload, attr))
    for list_attr in ("labels_json", "requested_reviewers_json", "status_checks_json"):
        if list_attr in fields and getattr(payload, list_attr) is not None:
            setattr(pr, list_attr, list(getattr(payload, list_attr)))
    record_chain_audit_entry(
        db,
        org_id=pr.org_id,
        action="pull_request.update",
        resource_type="pull_request",
        resource_id=pr.id,
        payload={"changed_fields": sorted(fields), "state": pr.state},
    )
    db.commit()
    db.refresh(pr)
    return map_pull_request(pr)


@router.delete("/{pr_id}")
def delete_pull_request(pr_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a pull request and append an immutable audit log entry."""
    return delete_gh_row_with_audit(
        db,
        model=PullRequestRecord,
        obj_id=pr_id,
        label="PullRequest",
        action="pull_request.delete",
        resource_type="pull_request",
        code_attr="pr_code",
    )


@router.post("/{pr_id}/reviews")
def submit_pr_review(
    pr_id: str,
    payload: PrReviewRequest = Body(default_factory=PrReviewRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Submit a PR review enforcing draft, lock, and self-approval prohibitions."""
    pr = resolve_gh_record_404(db, PullRequestRecord, pr_id, "PullRequest")
    try:
        quorum = apply_pr_review(
            db,
            pr,
            reviewer_login=payload.reviewer_login,
            verdict=payload.verdict,
            body=payload.body,
            author_login=_author_login_for_pr(db, pr, payload.author_login),
        )
    except PrWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    record_chain_audit_entry(
        db,
        org_id=pr.org_id,
        action="pull_request.review",
        resource_type="pull_request",
        resource_id=pr.id,
        payload={"reviewer": payload.reviewer_login, "verdict": payload.verdict, "decision": quorum["review_decision"]},
    )
    db.commit()
    db.refresh(pr)
    return {"quorum": quorum, "pull_request": map_pull_request(pr)}


@router.get("/{pr_id}/quorum")
def get_pr_quorum(pr_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Evaluate live review quorum, failed checks, and AgentTrail tamper vetoes for a PR."""
    pr = resolve_gh_record_404(db, PullRequestRecord, pr_id, "PullRequest")
    return {"pr_id": pr.id, "pr_code": pr.pr_code, "quorum": _compute_pr_quorum_snapshot(db, pr)}


@router.post("/{pr_id}/merge")
def merge_pull_request(
    pr_id: str,
    payload: PrMergeRequest = Body(default_factory=PrMergeRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Merge a PR only when review quorum, status checks, and AgentTrail gate all pass."""
    pr = resolve_gh_record_404(db, PullRequestRecord, pr_id, "PullRequest")
    if payload.merged_by_id:
        resolve_gh_record_404(db, User, payload.merged_by_id, "User")
    try:
        outcome = execute_pr_merge(
            db,
            pr,
            merged_by_id=payload.merged_by_id,
            author_login=_author_login_for_pr(db, pr, payload.author_login),
            merge_method=payload.merge_method,
        )
    except PrWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    record_chain_audit_entry(
        db,
        org_id=pr.org_id,
        action="pull_request.merge",
        resource_type="pull_request",
        resource_id=pr.id,
        payload={"merge_method": outcome["merge_method"], "merge_commit_sha": outcome["merge_commit_sha"]},
    )
    db.commit()
    db.refresh(pr)
    return {"merge": outcome, "pull_request": map_pull_request(pr)}


@router.post("/{pr_id}/link")
def link_pull_request_entities(
    pr_id: str,
    payload: PrLinkRequest = Body(default_factory=PrLinkRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cross-link a PR with an AgentTrail, MergeTrainCar, DiffStack, or IssueItem."""
    pr = resolve_gh_record_404(db, PullRequestRecord, pr_id, "PullRequest")
    fks = validate_pr_fk_bundle(
        db,
        linked_trail_id=payload.linked_trail_id,
        linked_merge_train_car_id=payload.linked_merge_train_car_id,
        linked_stack_id=payload.linked_stack_id,
        linked_issue_id=payload.linked_issue_id,
    )
    trail = db.execute(select(AgentTrail).where(AgentTrail.id == fks["linked_trail_id"])).scalars().first() if fks["linked_trail_id"] else None
    car = db.execute(select(MergeTrainCar).where(MergeTrainCar.id == fks["linked_merge_train_car_id"])).scalars().first() if fks["linked_merge_train_car_id"] else None
    stack = db.execute(select(DiffStack).where(DiffStack.id == fks["linked_stack_id"])).scalars().first() if fks["linked_stack_id"] else None
    if fks["linked_issue_id"]:
        pr.linked_issue_id = fks["linked_issue_id"]
    summary = link_pr_to_trail_and_train(db, pr, trail=trail, car=car, stack=stack)
    db.commit()
    db.refresh(pr)
    return {"link_summary": summary, "pull_request": map_pull_request(pr)}


@router.post("/{pr_id}/transition")
def transition_single_pr(
    pr_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Move a PR along PR_STATE_TRANSITIONS and record lifecycle metadata."""
    pr = resolve_gh_record_404(db, PullRequestRecord, pr_id, "PullRequest")
    target = str(body.get("target_state") or body.get("state") or "").strip().lower()
    if target not in GITHUB_AI_STATUS_ENUMS["pr_state"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid PR state: {target!r}")
    prev = pr.state
    try:
        pr.state = transition_pr_state(prev, target)
    except PrWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    pr.is_draft = pr.state == "draft"
    pr.closed_at = datetime.now(timezone.utc) if pr.state == "closed" else None
    record_chain_audit_entry(
        db,
        org_id=pr.org_id,
        action="pull_request.transition",
        resource_type="pull_request",
        resource_id=pr.id,
        payload={"from": prev, "to": pr.state},
    )
    db.commit()
    db.refresh(pr)
    return {"previous_state": prev, "allowed_next_states": sorted(PR_STATE_TRANSITIONS.get(pr.state, frozenset())), "pull_request": map_pull_request(pr)}


@router.post("/{pr_id}/close")
def close_single_pr(pr_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Close an open or draft pull request."""
    pr = resolve_gh_record_404(db, PullRequestRecord, pr_id, "PullRequest")
    try:
        pr.state = transition_pr_state(pr.state, "closed")
    except PrWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    pr.closed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(pr)
    return {"closed": True, "pull_request": map_pull_request(pr)}


@router.post("/{pr_id}/reopen")
def reopen_single_pr(pr_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Reopen a previously closed pull request."""
    pr = resolve_gh_record_404(db, PullRequestRecord, pr_id, "PullRequest")
    try:
        pr.state = transition_pr_state(pr.state, "open")
    except PrWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    pr.closed_at = None
    pr.is_draft = False
    db.commit()
    db.refresh(pr)
    return {"reopened": True, "pull_request": map_pull_request(pr)}


@router.get("/{pr_id}/diff-summary")
def get_pr_diff_summary(pr_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Expose PR git ref names, churn metrics, and risk sizing band."""
    pr = resolve_gh_record_404(db, PullRequestRecord, pr_id, "PullRequest")
    churn = int(pr.additions or 0) + int(pr.deletions or 0)
    size_band = "xs" if churn < 20 else ("sm" if churn < 100 else ("md" if churn < 350 else ("lg" if churn < 800 else "xl")))
    return {
        "pr_id": pr.id,
        "pr_code": pr.pr_code,
        "head_ref": format_pr_merge_ref(pr.pr_number, kind="head"),
        "merge_ref": format_pr_merge_ref(pr.pr_number, kind="merge"),
        "source_branch": pr.source_branch,
        "target_branch": pr.target_branch,
        "additions": pr.additions,
        "deletions": pr.deletions,
        "total_churn": churn,
        "changed_files_count": pr.changed_files_count,
        "size_band": size_band,
    }
