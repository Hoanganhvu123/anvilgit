"""Commit records API router: ledger CRUD, DAG ancestry walk, velocity, signatures, and churn heatmap."""

from __future__ import annotations

import hashlib
import re
import uuid
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import asc, desc, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import generate_change_id
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.db.models import (
    AgentTrail,
    Branch,
    BranchProtectionRule,
    ChangeIdRecord,
    CommitRecord,
    GitTag,
    Repository,
)
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/commit-records", tags=["commit-records"])

_HEX_OID_RE = re.compile(r"^[0-9a-f]{40}$|^[0-9a-f]{64}$")
HEATMAP_BUCKETS = ("day", "hour", "author")
AUDIT_GRADES = ("A", "B", "C", "D", "F")
COMMIT_SORT_COLUMNS = {
    "authored_at": CommitRecord.authored_at,
    "created_at": CommitRecord.created_at,
    "additions": CommitRecord.additions,
    "deletions": CommitRecord.deletions,
    "files_changed": CommitRecord.files_changed,
    "author_email": CommitRecord.author_email,
}


class CommitCreatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    sha: str | None = None
    tree_sha: str | None = None
    parent_shas_json: list[str] | None = None
    change_id: str | None = None
    author_name: str = "AnvilBot"
    author_email: str = "bot@anvil-labs.example"
    subject: str | None = None
    body: str = ""
    additions: int = Field(default=0, ge=0)
    deletions: int = Field(default=0, ge=0)
    files_changed: int = Field(default=0, ge=0)
    is_signed: bool = False
    authored_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_commit_create(self) -> CommitCreatePayload:
        if "sha" in self.model_fields_set and self.sha is not None and not _HEX_OID_RE.match(self.sha.strip().lower()):
            raise ValueError("sha must be a 40-char or 64-char hex OID")
        if "tree_sha" in self.model_fields_set and self.tree_sha:
            if not _HEX_OID_RE.match(self.tree_sha.strip().lower()):
                raise ValueError("tree_sha must be a 40-char or 64-char hex OID")
        return self


class CommitUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    subject: str | None = None
    body: str | None = None
    change_id: str | None = None
    additions: int | None = Field(default=None, ge=0)
    deletions: int | None = Field(default=None, ge=0)
    files_changed: int | None = Field(default=None, ge=0)
    is_signed: bool | None = None

    @model_validator(mode="after")
    def _validate_commit_update(self) -> CommitUpdatePayload:
        if "subject" in self.model_fields_set and self.subject is not None and not self.subject.strip():
            raise ValueError("subject cannot be empty")
        return self


class BulkCommitPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    commits: list[CommitCreatePayload] = Field(default_factory=list, max_length=100)
    dry_run: bool = False


class DiffStatsRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    diff_text: str = ""
    repo_id: str | None = None
    commit_shas: list[str] = Field(default_factory=list)


class VerifySignaturePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    mark_signed: bool | None = None


def _grade_coverage(pct: float) -> str:
    if pct >= 95.0:
        return "A"
    if pct >= 80.0:
        return "B"
    if pct >= 60.0:
        return "C"
    if pct >= 40.0:
        return "D"
    return "F"


def _classify_commit_kind(subject: str, parent_count: int) -> str:
    if parent_count > 1:
        return "merge"
    low = subject.lower().strip()
    for prefix in ("feat", "fix", "perf", "refactor", "docs", "test", "chore", "ci", "security"):
        if low.startswith(f"{prefix}:") or low.startswith(f"{prefix}("):
            return prefix
    return "other"


def _commit_dict(row: CommitRecord) -> dict[str, Any]:
    parents = list(row.parent_shas_json or [])
    churn = row.additions + row.deletions
    return {
        "id": row.id,
        "repo_id": row.repo_id,
        "sha": row.sha,
        "short_sha": row.sha[:10],
        "tree_sha": row.tree_sha,
        "parent_shas": parents,
        "is_merge": len(parents) > 1,
        "is_root": len(parents) == 0,
        "change_id": row.change_id,
        "author_name": row.author_name,
        "author_email": row.author_email,
        "subject": row.subject,
        "body": row.body,
        "commit_kind": _classify_commit_kind(row.subject, len(parents)),
        "additions": row.additions,
        "deletions": row.deletions,
        "net_lines": row.additions - row.deletions,
        "total_churn": churn,
        "files_changed": row.files_changed,
        "is_signed": row.is_signed,
        "authored_at": row.authored_at.isoformat() if row.authored_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _pick_repo(db: Session, repo_id: str | None) -> Repository:
    stmt = select(Repository).where(Repository.id == repo_id) if repo_id is not None else select(Repository).order_by(Repository.created_at.asc()).limit(1)
    target = db.execute(stmt).scalars().first()
    if target is None:
        detail = f"Repository '{repo_id}' not found" if repo_id is not None else "No repository exists to attach commit"
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)
    return target


def _parse_unified_diff_metrics(diff_text: str) -> dict[str, Any]:
    files_touched: list[str] = []
    hunks = 0
    added = 0
    deleted = 0
    test_lines = 0
    current_file = ""
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:].strip()
            if current_file and current_file not in files_touched:
                files_touched.append(current_file)
        elif line.startswith("@@ "):
            hunks += 1
        elif line.startswith("+") and not line.startswith("+++"):
            added += 1
            if "test" in current_file.lower():
                test_lines += 1
        elif line.startswith("-") and not line.startswith("---"):
            deleted += 1
            if "test" in current_file.lower():
                test_lines += 1
    total_changed = added + deleted
    return {
        "files_changed": len(files_touched),
        "files": files_touched[:100],
        "hunks": hunks,
        "additions": added,
        "deletions": deleted,
        "net_lines": added - deleted,
        "total_churn": total_changed,
        "test_ratio": round(test_lines / total_changed, 4) if total_changed else 0.0,
    }


def _rows_for_commit_export(db: Session, repo_id: str | None) -> list[dict[str, Any]]:
    stmt = select(CommitRecord).order_by(CommitRecord.authored_at.desc())
    if repo_id:
        stmt = stmt.where(CommitRecord.repo_id == repo_id)
    records = list(db.execute(stmt).scalars().all())
    return [
        {
            "id": c.id,
            "repo_id": c.repo_id,
            "sha": c.sha,
            "change_id": c.change_id or "",
            "author_name": c.author_name,
            "author_email": c.author_email,
            "subject": c.subject,
            "additions": c.additions,
            "deletions": c.deletions,
            "files_changed": c.files_changed,
            "is_signed": c.is_signed,
            "parent_count": len(c.parent_shas_json or []),
            "authored_at": c.authored_at.isoformat() if c.authored_at else "",
        }
        for c in records
    ]


@router.get("/enums")
def get_commit_enums() -> dict[str, Any]:
    return {"heatmap_buckets": list(HEATMAP_BUCKETS), "audit_grades": list(AUDIT_GRADES), "sort_columns": sorted(COMMIT_SORT_COLUMNS.keys())}


@router.get("/stats")
def get_commit_stats(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(CommitRecord)
    if repo_id:
        stmt = stmt.where(CommitRecord.repo_id == repo_id)
    commits = list(db.execute(stmt).scalars().all())
    total = len(commits)
    add_sum = sum(c.additions for c in commits)
    del_sum = sum(c.deletions for c in commits)
    files_sum = sum(c.files_changed for c in commits)
    signed_cnt = sum(1 for c in commits if c.is_signed)
    merge_cnt = sum(1 for c in commits if len(c.parent_shas_json or []) > 1)
    with_change_id = sum(1 for c in commits if c.change_id)
    kind_counts: dict[str, int] = defaultdict(int)
    for c in commits:
        kind_counts[_classify_commit_kind(c.subject, len(c.parent_shas_json or []))] += 1
    return {
        "total_commits": total,
        "total_additions": add_sum,
        "total_deletions": del_sum,
        "net_lines": add_sum - del_sum,
        "total_files_changed": files_sum,
        "signed_count": signed_cnt,
        "signed_ratio": round(signed_cnt / total, 4) if total else 0.0,
        "merge_commit_count": merge_cnt,
        "change_id_coverage_ratio": round(with_change_id / total, 4) if total else 0.0,
        "avg_churn_per_commit": round((add_sum + del_sum) / total, 2) if total else 0.0,
        "by_kind": dict(sorted(kind_counts.items())),
    }


@router.get("/author-velocity")
def get_author_velocity(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(CommitRecord)
    if repo_id:
        stmt = stmt.where(CommitRecord.repo_id == repo_id)
    commits = list(db.execute(stmt).scalars().all())
    buckets: dict[str, dict[str, Any]] = {}
    for c in commits:
        key = c.author_email.lower()
        entry = buckets.setdefault(
            key,
            {
                "author_email": c.author_email,
                "author_name": c.author_name,
                "commits": 0,
                "additions": 0,
                "deletions": 0,
                "files_changed": 0,
                "signed_commits": 0,
                "first_at": c.authored_at,
                "last_at": c.authored_at,
            },
        )
        entry["commits"] += 1
        entry["additions"] += c.additions
        entry["deletions"] += c.deletions
        entry["files_changed"] += c.files_changed
        entry["signed_commits"] += int(c.is_signed)
        if c.authored_at and (entry["first_at"] is None or c.authored_at < entry["first_at"]):
            entry["first_at"] = c.authored_at
        if c.authored_at and (entry["last_at"] is None or c.authored_at > entry["last_at"]):
            entry["last_at"] = c.authored_at
    leaderboard: list[dict[str, Any]] = []
    for item in buckets.values():
        cnt = item["commits"]
        first_at = item["first_at"]
        last_at = item["last_at"]
        span_hours = round((last_at - first_at).total_seconds() / 3600.0, 2) if (first_at and last_at and last_at >= first_at) else 0.0
        leaderboard.append(
            {
                "author_email": item["author_email"],
                "author_name": item["author_name"],
                "commits": cnt,
                "additions": item["additions"],
                "deletions": item["deletions"],
                "net_lines": item["additions"] - item["deletions"],
                "avg_churn": round((item["additions"] + item["deletions"]) / cnt, 2) if cnt else 0.0,
                "files_changed": item["files_changed"],
                "signed_pct": round((item["signed_commits"] / cnt) * 100.0, 2) if cnt else 0.0,
                "active_span_hours": span_hours,
                "first_commit_at": first_at.isoformat() if first_at else None,
                "last_commit_at": last_at.isoformat() if last_at else None,
            }
        )
    leaderboard.sort(key=lambda x: (-x["commits"], -(x["additions"] + x["deletions"])))
    return {"author_count": len(leaderboard), "authors": leaderboard}


@router.get("/signature-audit")
def get_signature_audit(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(CommitRecord)
    if repo_id:
        stmt = stmt.where(CommitRecord.repo_id == repo_id)
    commits = list(db.execute(stmt).scalars().all())
    unsigned = [c for c in commits if not c.is_signed]
    total = len(commits)
    signed = total - len(unsigned)
    pct = round((signed / total) * 100.0, 2) if total else 100.0
    per_repo: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "signed": 0})
    for c in commits:
        per_repo[c.repo_id]["total"] += 1
        per_repo[c.repo_id]["signed"] += int(c.is_signed)
    repo_report = [
        {
            "repo_id": rid,
            "total": counts["total"],
            "signed": counts["signed"],
            "coverage_pct": round((counts["signed"] / counts["total"]) * 100.0, 2) if counts["total"] else 0.0,
        }
        for rid, counts in sorted(per_repo.items())
    ]
    return {
        "total_commits": total,
        "signed_commits": signed,
        "unsigned_commits": len(unsigned),
        "coverage_pct": pct,
        "grade": _grade_coverage(pct),
        "by_repo": repo_report,
        "unsigned_samples": [{"id": u.id, "sha": u.sha[:10], "author_email": u.author_email, "subject": u.subject} for u in unsigned[:25]],
    }


@router.get("/churn-heatmap")
def get_churn_heatmap(
    repo_id: str | None = Query(default=None),
    bucket: str = Query(default="day"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if bucket not in HEATMAP_BUCKETS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"bucket must be one of {HEATMAP_BUCKETS}")
    stmt = select(CommitRecord)
    if repo_id:
        stmt = stmt.where(CommitRecord.repo_id == repo_id)
    commits = list(db.execute(stmt).scalars().all())
    agg: dict[str, dict[str, int]] = defaultdict(lambda: {"commits": 0, "additions": 0, "deletions": 0, "files": 0})
    for c in commits:
        ts = c.authored_at or c.created_at or datetime.now(timezone.utc)
        if bucket == "day":
            key = ts.strftime("%Y-%m-%d")
        elif bucket == "hour":
            key = f"{ts.hour:02d}:00"
        else:
            key = c.author_email.lower()
        agg[key]["commits"] += 1
        agg[key]["additions"] += c.additions
        agg[key]["deletions"] += c.deletions
        agg[key]["files"] += c.files_changed
    max_churn = max((v["additions"] + v["deletions"] for v in agg.values()), default=1) or 1
    cells = [
        {
            "bucket": key,
            "commits": val["commits"],
            "additions": val["additions"],
            "deletions": val["deletions"],
            "files_changed": val["files"],
            "churn": val["additions"] + val["deletions"],
            "intensity": round(((val["additions"] + val["deletions"]) / max_churn) * 100.0, 2),
        }
        for key, val in sorted(agg.items())
    ]
    return {"bucket_mode": bucket, "cell_count": len(cells), "max_churn": max_churn, "cells": cells}


@router.get("/change-id-map")
def get_change_id_correlation(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    c_stmt = select(CommitRecord).where(CommitRecord.change_id.is_not(None))
    r_stmt = select(ChangeIdRecord)
    if repo_id:
        c_stmt = c_stmt.where(CommitRecord.repo_id == repo_id)
        r_stmt = r_stmt.where(ChangeIdRecord.repo_id == repo_id)
    commits = list(db.execute(c_stmt).scalars().all())
    change_records = list(db.execute(r_stmt).scalars().all())
    by_change: dict[str, list[CommitRecord]] = defaultdict(list)
    for c in commits:
        if c.change_id:
            by_change[c.change_id].append(c)
    record_lookup = {rec.change_id: rec for rec in change_records}
    groups: list[dict[str, Any]] = []
    divergent_count = 0
    for cid, items in sorted(by_change.items()):
        rec = record_lookup.get(cid)
        is_div = bool(rec.is_divergent) if rec else len(items) > 1
        if is_div:
            divergent_count += 1
        groups.append(
            {
                "change_id": cid,
                "commit_count": len(items),
                "shas": [i.sha[:10] for i in items],
                "has_change_record": rec is not None,
                "is_divergent": is_div,
                "rewrite_count": rec.rewrite_count if rec else max(0, len(items) - 1),
            }
        )
    orphan_records = [r.change_id for r in change_records if r.change_id not in by_change]
    return {"correlated_groups": len(groups), "divergent_groups": divergent_count, "orphan_change_records": orphan_records, "groups": groups}


@router.get("/export")
@router.get("/export/csv")
def export_commits_csv(
    repo_id: str | None = Query(default=None),
    signed_only: bool = Query(default=False),
    author_email: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    rows = _rows_for_commit_export(db, repo_id)
    if signed_only:
        rows = [c for c in rows if c["is_signed"]]
    if author_email:
        needle = author_email.strip().lower()
        rows = [c for c in rows if needle in str(c["author_email"]).lower()]
    total_churn = sum(int(r["additions"]) + int(r["deletions"]) for r in rows)
    cols = ("id", "repo_id", "sha", "change_id", "author_name", "author_email", "subject", "additions", "deletions", "files_changed", "is_signed", "parent_count", "authored_at")
    fname = sanitize_export_filename("anvilgit_commits.csv", default_ext=".csv")
    return Response(content=rows_to_csv_bytes(rows, fieldnames=cols), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"', "X-Commit-Export-Count": str(len(rows)), "X-Total-Churn": str(total_churn)})


@router.get("/export/json", response_model=None)
def export_commits_json(
    repo_id: str | None = Query(default=None),
    signed_only: bool = Query(default=False),
    as_jsonl: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Any:
    rows = _rows_for_commit_export(db, repo_id)
    if signed_only:
        rows = [c for c in rows if c["is_signed"]]
    if as_jsonl:
        fname = sanitize_export_filename("anvilgit_commits.jsonl", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes(rows), media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    total_churn = sum(int(r["additions"]) + int(r["deletions"]) for r in rows)
    return {"count": len(rows), "total_churn": total_churn, "items": rows}


@router.post("/diff-stats")
def compute_diff_stats(payload: DiffStatsRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    if payload.diff_text.strip():
        return {"source": "unified_diff", **_parse_unified_diff_metrics(payload.diff_text)}
    stmt = select(CommitRecord)
    if payload.repo_id:
        stmt = stmt.where(CommitRecord.repo_id == payload.repo_id)
    if payload.commit_shas:
        stmt = stmt.where(CommitRecord.sha.in_(payload.commit_shas))
    matched = list(db.execute(stmt).scalars().all())
    add_total = sum(m.additions for m in matched)
    del_total = sum(m.deletions for m in matched)
    return {
        "source": "database_commits",
        "commit_count": len(matched),
        "additions": add_total,
        "deletions": del_total,
        "net_lines": add_total - del_total,
        "total_churn": add_total + del_total,
        "files_changed": sum(m.files_changed for m in matched),
    }


@router.post("/bulk-create", status_code=status.HTTP_201_CREATED)
def bulk_create_commits(payload: BulkCommitPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    base_repo = _pick_repo(db, payload.repo_id)
    ingested: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for idx, item in enumerate(payload.commits):
        repo = _pick_repo(db, item.repo_id) if item.repo_id else base_repo
        sha = (item.sha or hashlib.sha1(f"{repo.id}:{uuid.uuid4().hex}".encode("utf-8"), usedforsecurity=False).hexdigest()).lower()
        exists = db.execute(select(CommitRecord.id).where(CommitRecord.repo_id == repo.id, CommitRecord.sha == sha)).scalars().first()
        if exists is not None:
            skipped.append({"index": idx, "sha": sha, "reason": "duplicate_sha"})
            continue
        cid = item.change_id or generate_change_id(seed=sha)
        if payload.dry_run:
            ingested.append({"index": idx, "sha": sha, "change_id": cid})
            continue
        rec = CommitRecord(
            repo_id=repo.id,
            sha=sha,
            tree_sha=item.tree_sha or hashlib.sha1(f"tree:{sha}".encode("utf-8"), usedforsecurity=False).hexdigest(),
            parent_shas_json=list(item.parent_shas_json or []),
            change_id=cid,
            author_name=item.author_name,
            author_email=item.author_email,
            subject=(item.subject or f"chore: bulk commit {idx + 1}")[:280],
            body=item.body,
            additions=item.additions,
            deletions=item.deletions,
            files_changed=item.files_changed,
            is_signed=item.is_signed,
            authored_at=item.authored_at or datetime.now(timezone.utc),
        )
        db.add(rec)
        db.flush()
        ingested.append(_commit_dict(rec))
    if not payload.dry_run and ingested:
        db.commit()
    return {"dry_run": payload.dry_run, "ingested_count": len(ingested), "ingested": ingested, "skipped": skipped}


@router.get("")
def list_commit_records(
    repo_id: str | None = Query(default=None),
    author_email: str | None = Query(default=None),
    author_name: str | None = Query(default=None),
    change_id: str | None = Query(default=None),
    is_signed: bool | None = Query(default=None),
    sha_prefix: str | None = Query(default=None),
    search: str | None = Query(default=None),
    min_additions: int | None = Query(default=None, ge=0),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    sort_by: str = Query(default="authored_at"),
    sort_dir: str = Query(default="desc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(CommitRecord)
    if repo_id:
        stmt = stmt.where(CommitRecord.repo_id == repo_id)
    if author_email:
        stmt = stmt.where(CommitRecord.author_email.ilike(f"%{author_email.strip()}%"))
    if author_name:
        stmt = stmt.where(CommitRecord.author_name.ilike(f"%{author_name.strip()}%"))
    if change_id:
        stmt = stmt.where(CommitRecord.change_id == change_id.strip())
    if is_signed is not None:
        stmt = stmt.where(CommitRecord.is_signed.is_(is_signed))
    if sha_prefix:
        stmt = stmt.where(CommitRecord.sha.like(f"{sha_prefix.strip().lower()}%"))
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(CommitRecord.subject.ilike(term), CommitRecord.body.ilike(term)))
    if min_additions is not None:
        stmt = stmt.where(CommitRecord.additions >= min_additions)
    if since is not None:
        stmt = stmt.where(CommitRecord.authored_at >= since)
    if until is not None:
        stmt = stmt.where(CommitRecord.authored_at <= until)
    col = COMMIT_SORT_COLUMNS.get(sort_by, CommitRecord.authored_at)
    stmt = stmt.order_by(asc(col) if sort_dir.lower() == "asc" else desc(col))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(serializer=_commit_dict)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_commit_record(payload: CommitCreatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = _pick_repo(db, payload.repo_id)
    nonce = uuid.uuid4().hex
    if payload.sha:
        sha = payload.sha.strip().lower()
    elif repo.object_format == "sha256":
        sha = hashlib.sha256(f"{repo.slug}:{nonce}".encode("utf-8")).hexdigest()
    else:
        sha = hashlib.sha1(f"{repo.slug}:{nonce}".encode("utf-8"), usedforsecurity=False).hexdigest()
    tree_sha = payload.tree_sha.strip().lower() if payload.tree_sha else hashlib.sha1(f"tree:{sha}".encode("utf-8"), usedforsecurity=False).hexdigest()
    if payload.parent_shas_json is None:
        tip = db.execute(select(CommitRecord.sha).where(CommitRecord.repo_id == repo.id).order_by(CommitRecord.authored_at.desc()).limit(1)).scalars().first()
        parents = [tip] if tip else []
    else:
        parents = [p.strip().lower() for p in payload.parent_shas_json if p.strip()]
    record = CommitRecord(
        repo_id=repo.id,
        sha=sha,
        tree_sha=tree_sha,
        parent_shas_json=parents,
        change_id=payload.change_id or generate_change_id(seed=sha),
        author_name=payload.author_name,
        author_email=payload.author_email,
        subject=(payload.subject or f"chore: recorded commit {sha[:8]}")[:280],
        body=payload.body,
        additions=payload.additions,
        deletions=payload.deletions,
        files_changed=payload.files_changed,
        is_signed=payload.is_signed,
        authored_at=payload.authored_at or datetime.now(timezone.utc),
    )
    db.add(record)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Commit '{sha}' already exists in repo") from exc
    db.refresh(record)
    return _commit_dict(record)


@router.get("/{commit_id}")
def get_commit_record(commit_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    commit = db.get(CommitRecord, commit_id)
    if commit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Commit record '{commit_id}' not found")
    data = _commit_dict(commit)
    siblings = list(db.execute(select(CommitRecord).where(CommitRecord.repo_id == commit.repo_id)).scalars().all())
    children = [s.sha for s in siblings if commit.sha in (s.parent_shas_json or [])]
    branches = [b.name for b in db.execute(select(Branch).where(Branch.repo_id == commit.repo_id, Branch.head_sha == commit.sha)).scalars().all()]
    tags = [t.name for t in db.execute(select(GitTag).where(GitTag.repo_id == commit.repo_id, GitTag.target_sha == commit.sha)).scalars().all()]
    data["children_shas"] = children
    data["branches_at_commit"] = branches
    data["tags_at_commit"] = tags
    return data


@router.patch("/{commit_id}")
def update_commit_record(commit_id: str, payload: CommitUpdatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    commit = db.get(CommitRecord, commit_id)
    if commit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Commit record '{commit_id}' not found")
    for attr in ("subject", "body", "change_id", "additions", "deletions", "files_changed", "is_signed"):
        if attr in payload.model_fields_set:
            val = getattr(payload, attr)
            if val is not None or attr == "change_id":
                setattr(commit, attr, val)
    db.commit()
    db.refresh(commit)
    return _commit_dict(commit)


@router.delete("/{commit_id}")
def delete_commit_record(commit_id: str, force: bool = Query(default=False), db: Session = Depends(get_db)) -> dict[str, Any]:
    commit = db.get(CommitRecord, commit_id)
    if commit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Commit record '{commit_id}' not found")
    prot_branch = db.execute(select(Branch.name).where(Branch.repo_id == commit.repo_id, Branch.head_sha == commit.sha, Branch.is_protected.is_(True))).scalars().first()
    tag_ref = db.execute(select(GitTag.name).where(GitTag.repo_id == commit.repo_id, GitTag.target_sha == commit.sha)).scalars().first()
    if (prot_branch or tag_ref) and not force:
        refs = [label for label in (f"protected branch '{prot_branch}'" if prot_branch else "", f"tag '{tag_ref}'" if tag_ref else "") if label]
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Commit is referenced by {' and '.join(refs)}")
    db.delete(commit)
    db.commit()
    return {"deleted": True, "id": commit_id, "sha": commit.sha}


@router.get("/{commit_id}/ancestry")
def walk_commit_ancestry(
    commit_id: str,
    max_depth: int = Query(default=10, ge=1, le=50),
    direction: str = Query(default="ancestors"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    commit = db.get(CommitRecord, commit_id)
    if commit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Commit record '{commit_id}' not found")
    if direction not in ("ancestors", "descendants", "both"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="direction must be ancestors, descendants, or both")
    all_rows = list(db.execute(select(CommitRecord).where(CommitRecord.repo_id == commit.repo_id)).scalars().all())
    by_sha = {r.sha: r for r in all_rows}
    children_idx: dict[str, list[str]] = defaultdict(list)
    for r in all_rows:
        for p in r.parent_shas_json or []:
            children_idx[p].append(r.sha)
    visited: dict[str, int] = {commit.sha: 0}
    edges: list[dict[str, str]] = []
    queue: deque[tuple[str, int]] = deque([(commit.sha, 0)])
    while queue:
        cur_sha, depth = queue.popleft()
        if depth >= max_depth:
            continue
        cur = by_sha.get(cur_sha)
        if direction in ("ancestors", "both") and cur is not None:
            for p_sha in cur.parent_shas_json or []:
                edges.append({"from": cur_sha[:10], "to": p_sha[:10], "relation": "parent"})
                if p_sha not in visited:
                    visited[p_sha] = depth + 1
                    queue.append((p_sha, depth + 1))
        if direction in ("descendants", "both"):
            for ch_sha in children_idx.get(cur_sha, []):
                edges.append({"from": cur_sha[:10], "to": ch_sha[:10], "relation": "child"})
                if ch_sha not in visited:
                    visited[ch_sha] = depth + 1
                    queue.append((ch_sha, depth + 1))
    nodes = [
        {
            "sha": s,
            "short_sha": s[:10],
            "depth": d,
            "subject": by_sha[s].subject if s in by_sha else "<external-parent>",
            "present_in_db": s in by_sha,
        }
        for s, d in sorted(visited.items(), key=lambda kv: (kv[1], kv[0]))
    ]
    return {"root_sha": commit.sha, "direction": direction, "max_depth": max_depth, "node_count": len(nodes), "nodes": nodes, "edges": edges}


@router.get("/{commit_id}/change-history")
def get_commit_change_history(commit_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    commit = db.get(CommitRecord, commit_id)
    if commit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Commit record '{commit_id}' not found")
    if not commit.change_id:
        return {"commit_id": commit.id, "change_id": None, "history": [], "record": None}
    history = list(db.execute(select(CommitRecord).where(CommitRecord.repo_id == commit.repo_id, CommitRecord.change_id == commit.change_id).order_by(CommitRecord.authored_at.asc())).scalars().all())
    cid_rec = db.execute(select(ChangeIdRecord).where(ChangeIdRecord.repo_id == commit.repo_id, ChangeIdRecord.change_id == commit.change_id)).scalars().first()
    return {
        "commit_id": commit.id,
        "change_id": commit.change_id,
        "history": [_commit_dict(h) for h in history],
        "record": (
            {"current_sha": cid_rec.current_sha, "rewrite_count": cid_rec.rewrite_count, "is_divergent": cid_rec.is_divergent, "previous_shas": list(cid_rec.previous_shas_json or [])}
            if cid_rec
            else None
        ),
    }


@router.post("/{commit_id}/verify-signature")
def verify_commit_signature(commit_id: str, payload: VerifySignaturePayload | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    commit = db.get(CommitRecord, commit_id)
    if commit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Commit record '{commit_id}' not found")
    body = payload or VerifySignaturePayload()
    if body.mark_signed is not None:
        commit.is_signed = body.mark_signed
        db.commit()
    sig_rules = list(db.execute(select(BranchProtectionRule.pattern).where(BranchProtectionRule.repo_id == commit.repo_id, BranchProtectionRule.is_enabled.is_(True), BranchProtectionRule.require_signed_commits.is_(True))).scalars().all())
    compliant = commit.is_signed or len(sig_rules) == 0
    return {"commit_id": commit.id, "sha": commit.sha, "is_signed": commit.is_signed, "signed_policy_patterns": sig_rules, "compliant": compliant}


@router.get("/{commit_id}/diff-summary")
def get_commit_diff_summary(commit_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    commit = db.get(CommitRecord, commit_id)
    if commit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Commit record '{commit_id}' not found")
    churn = commit.additions + commit.deletions
    if churn >= 500:
        size_tier = "xlarge"
    elif churn >= 200:
        size_tier = "large"
    elif churn >= 50:
        size_tier = "medium"
    else:
        size_tier = "small"
    ratio = round(commit.additions / max(1, commit.deletions), 2)
    trail = db.execute(select(AgentTrail).where(AgentTrail.repo_id == commit.repo_id, AgentTrail.head_sha == commit.sha)).scalars().first()
    return {
        "commit_id": commit.id,
        "sha": commit.sha,
        "size_tier": size_tier,
        "additions": commit.additions,
        "deletions": commit.deletions,
        "total_churn": churn,
        "files_changed": commit.files_changed,
        "add_to_delete_ratio": ratio,
        "linked_trail_code": trail.trail_code if trail else None,
        "linked_trail_status": trail.status if trail else None,
    }
