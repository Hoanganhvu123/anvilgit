"""Commit-bound memory graph edges with BFS/DFS traversal, shortest path, and orphan checks."""

from __future__ import annotations

import heapq
import math
import uuid
from collections import defaultdict, deque
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import asc, desc, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.db.models import (
    AgentSession,
    AgentTrail,
    CommitRecord,
    MemoryEdge,
    Repository,
    ReviewWaiver,
    TamperFinding,
    TrailEvalRun,
)
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/memory-edges", tags=["memory-edges"])

CANONICAL_NODE_TYPES: tuple[str, ...] = ("commit", "session", "eval_run", "trail", "finding", "file", "branch", "waiver")
NODE_TYPE_ALIASES: dict[str, str] = {
    "commit_sha": "commit", "commit": "commit", "agent_session": "session", "session": "session",
    "trail_eval_run": "eval_run", "eval_run": "eval_run", "agent_trail": "trail", "trail": "trail",
    "tamper_finding": "finding", "finding": "finding", "file": "file", "branch": "branch",
    "review_waiver": "waiver", "waiver": "waiver",
}
RELATION_VOCAB: tuple[str, ...] = (
    "authored_commit", "satisfies_trail", "inspected_file", "evaluated_by", "flagged_finding",
    "derived_from", "waived_by", "belongs_to_session", "modified_symbol", "linked_to",
)


class EdgeCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    session_id: str | None = None
    source_type: str = "session"
    source_id: str | None = None
    relation: str = "linked_to"
    target_type: str = "commit"
    target_id: str | None = None
    weight: float = Field(default=1.0, ge=0.0, le=10.0)
    evidence_json: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def verify_explicit_endpoints(self) -> EdgeCreate:
        if "source_type" in self.model_fields_set and not self.source_type.strip():
            raise ValueError("source_type cannot be blank")
        if "target_type" in self.model_fields_set and not self.target_type.strip():
            raise ValueError("target_type cannot be blank")
        if "relation" in self.model_fields_set and not self.relation.strip():
            raise ValueError("relation cannot be blank")
        return self


class EdgeUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    session_id: str | None = None
    relation: str | None = None
    weight: float | None = Field(default=None, ge=0.0, le=10.0)
    evidence_json: dict[str, Any] | None = None


class EdgeReweightPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    new_weight: float = Field(ge=0.0, le=10.0)
    rationale: str = ""


class TraverseRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    start_type: str
    start_id: str
    algorithm: Literal["bfs", "dfs"] = "bfs"
    direction: Literal["out", "in", "both"] = "both"
    max_depth: int = Field(default=3, ge=1, le=8)
    max_nodes: int = Field(default=100, ge=1, le=500)
    min_weight: float = Field(default=0.0, ge=0.0)
    relations: list[str] | None = None


class ShortestPathRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    source_type: str
    source_id: str
    target_type: str
    target_id: str
    direction: Literal["out", "both"] = "both"
    weighted: bool = False
    max_hops: int = Field(default=8, ge=1, le=12)


class SubgraphRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    seeds: list[dict[str, str]] = Field(default_factory=list)
    hops: int = Field(default=2, ge=0, le=5)
    min_weight: float = Field(default=0.0, ge=0.0)


class BulkEdgeIngestRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    edges: list[EdgeCreate] = Field(default_factory=list)
    deduplicate: bool = True
    dry_run: bool = False


class EdgeValidateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    source_type: str
    source_id: str
    target_type: str
    target_id: str
    relation: str
    weight: float = 1.0


def _normalize_node_type(raw: str) -> str:
    cleaned = (raw or "").strip().lower()
    return NODE_TYPE_ALIASES.get(cleaned, cleaned or "file")


def _node_token(node_type: str, node_id: str) -> str:
    return f"{_normalize_node_type(node_type)}:{node_id}"


def _serialize_edge(edge: MemoryEdge) -> dict[str, Any]:
    return {
        "id": edge.id,
        "repo_id": edge.repo_id,
        "session_id": edge.session_id,
        "source_type": edge.source_type,
        "source_id": edge.source_id,
        "source_key": _node_token(edge.source_type, edge.source_id),
        "relation": edge.relation,
        "target_type": edge.target_type,
        "target_id": edge.target_id,
        "target_key": _node_token(edge.target_type, edge.target_id),
        "weight": round(float(edge.weight), 4),
        "evidence_json": edge.evidence_json or {},
        "created_at": edge.created_at.isoformat() if edge.created_at else None,
    }


def _audit_edge_op(db: Session, repo_id: str, action: str, edge_id: str, details: dict[str, Any]) -> None:
    repo = db.get(Repository, repo_id)
    if repo is not None:
        record_chain_audit_entry(db, org_id=repo.org_id, action=action, resource_type="memory_edge", resource_id=edge_id, actor_label="memory-graph-api", payload=details)


def _load_edges_scoped(db: Session, repo_id: str | None, min_weight: float = 0.0, relations: list[str] | None = None) -> list[MemoryEdge]:
    stmt = select(MemoryEdge)
    if repo_id:
        stmt = stmt.where(MemoryEdge.repo_id == repo_id)
    if min_weight > 0:
        stmt = stmt.where(MemoryEdge.weight >= min_weight)
    if relations:
        stmt = stmt.where(MemoryEdge.relation.in_(relations))
    return list(db.execute(stmt).scalars().all())


def _build_adjacency(edges: list[MemoryEdge], direction: str) -> dict[str, list[tuple[str, MemoryEdge, str]]]:
    adj: dict[str, list[tuple[str, MemoryEdge, str]]] = defaultdict(list)
    for edge in edges:
        src, dst = _node_token(edge.source_type, edge.source_id), _node_token(edge.target_type, edge.target_id)
        if direction in ("out", "both"):
            adj[src].append((dst, edge, "forward"))
        if direction in ("in", "both"):
            adj[dst].append((src, edge, "reverse"))
    return adj


def _traverse_graph(adj: dict[str, list[tuple[str, MemoryEdge, str]]], start_key: str, *, algorithm: str, max_depth: int, max_nodes: int) -> dict[str, Any]:
    visited: dict[str, int] = {start_key: 0}
    ordered_nodes: list[dict[str, Any]] = [{"node": start_key, "depth": 0}]
    traversed_edges: list[dict[str, Any]] = []
    cycles_detected = 0
    frontier: deque[tuple[str, int]] = deque([(start_key, 0)])
    while frontier and len(ordered_nodes) < max_nodes:
        current, depth = frontier.popleft() if algorithm == "bfs" else frontier.pop()
        if depth >= max_depth:
            continue
        neighbors = list(reversed(adj.get(current, []))) if algorithm == "dfs" else adj.get(current, [])
        for nbr, edge, heading in neighbors:
            traversed_edges.append({"edge_id": edge.id, "from": current, "to": nbr, "relation": edge.relation, "direction": heading, "weight": edge.weight})
            if nbr in visited:
                cycles_detected += 1
                continue
            visited[nbr] = depth + 1
            ordered_nodes.append({"node": nbr, "depth": depth + 1})
            frontier.append((nbr, depth + 1))
            if len(ordered_nodes) >= max_nodes:
                break
    return {"start_node": start_key, "algorithm": algorithm, "max_depth": max_depth, "node_count": len(ordered_nodes), "edge_visits": len(traversed_edges), "cycles_detected": cycles_detected, "nodes": ordered_nodes, "edges": traversed_edges}


def _dijkstra_or_bfs_path(adj: dict[str, list[tuple[str, MemoryEdge, str]]], start_key: str, goal_key: str, *, weighted: bool, max_hops: int) -> dict[str, Any]:
    if start_key == goal_key:
        return {"found": True, "hops": 0, "total_cost": 0.0, "nodes": [start_key], "edges": []}
    heap: list[tuple[float, int, str, list[str], list[dict[str, Any]]]] = [(0.0, 0, start_key, [start_key], [])]
    best_cost: dict[str, float] = {start_key: 0.0}
    while heap:
        cost, hops, current, nodes_path, edges_path = heapq.heappop(heap)
        if hops >= max_hops or cost > best_cost.get(current, math.inf):
            continue
        for nbr, edge, heading in adj.get(current, []):
            next_cost = cost + ((1.0 / max(edge.weight, 0.05)) if weighted else 1.0)
            if next_cost < best_cost.get(nbr, math.inf):
                best_cost[nbr] = next_cost
                next_edge = {"edge_id": edge.id, "from": current, "to": nbr, "relation": edge.relation, "direction": heading, "weight": edge.weight}
                if nbr == goal_key:
                    return {"found": True, "hops": hops + 1, "total_cost": round(next_cost, 4), "nodes": [*nodes_path, nbr], "edges": [*edges_path, next_edge]}
                heapq.heappush(heap, (next_cost, hops + 1, nbr, [*nodes_path, nbr], [*edges_path, next_edge]))
    return {"found": False, "hops": -1, "total_cost": None, "nodes": [], "edges": []}


def _endpoint_exists(db: Session, node_type: str, node_id: str) -> bool:
    norm = _normalize_node_type(node_type)
    if norm in ("file", "branch"):
        return bool(node_id.strip())
    table_map = {"session": AgentSession, "eval_run": TrailEvalRun, "finding": TamperFinding, "waiver": ReviewWaiver}
    if norm in table_map:
        return db.get(table_map[norm], node_id) is not None
    if norm == "trail":
        return db.get(AgentTrail, node_id) is not None or db.execute(select(AgentTrail.id).where(AgentTrail.trail_code == node_id)).scalars().first() is not None
    if norm == "commit":
        return db.get(CommitRecord, node_id) is not None or db.execute(select(CommitRecord.id).where(CommitRecord.sha == node_id)).scalars().first() is not None
    return False


def _resolve_repo_for_edge(db: Session, repo_id: str | None, session_id: str | None) -> tuple[Repository, str | None]:
    sess_obj = db.get(AgentSession, session_id) if session_id else None
    if session_id and sess_obj is None:
        raise HTTPException(status_code=404, detail=f"AgentSession '{session_id}' not found")
    repo = db.get(Repository, repo_id) if repo_id else (db.get(Repository, sess_obj.repo_id) if sess_obj else None)
    if repo_id and repo is None:
        raise HTTPException(status_code=404, detail=f"Repository '{repo_id}' not found")
    if repo is None:
        repo = db.execute(select(Repository).order_by(Repository.created_at.asc())).scalars().first()
    if repo is None:
        raise HTTPException(status_code=404, detail="No repository exists for memory edge attachment")
    return repo, (sess_obj.id if sess_obj else None)


@router.get("/enums")
def memory_edge_enums() -> dict[str, Any]:
    return {"canonical_node_types": list(CANONICAL_NODE_TYPES), "aliases": NODE_TYPE_ALIASES, "relations": list(RELATION_VOCAB)}


@router.get("/stats")
def memory_graph_stats(repo_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    edges = _load_edges_scoped(db, repo_id)
    unique_nodes: set[str] = set()
    src_counts: dict[str, int] = defaultdict(int)
    dst_counts: dict[str, int] = defaultdict(int)
    self_loops = 0
    weights: list[float] = []
    for e in edges:
        sk, tk = _node_token(e.source_type, e.source_id), _node_token(e.target_type, e.target_id)
        unique_nodes.update((sk, tk))
        src_counts[_normalize_node_type(e.source_type)] += 1
        dst_counts[_normalize_node_type(e.target_type)] += 1
        self_loops += int(sk == tk)
        weights.append(float(e.weight))
    n = len(unique_nodes)
    return {
        "total_edges": len(edges),
        "unique_nodes": n,
        "self_loops": self_loops,
        "avg_weight": round(sum(weights) / len(weights), 4) if weights else 0.0,
        "graph_density": round(len(edges) / (n * (n - 1)), 5) if n > 1 else 0.0,
        "source_type_counts": dict(sorted(src_counts.items())),
        "target_type_counts": dict(sorted(dst_counts.items())),
    }


@router.get("/relations")
def relation_distribution(repo_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    edges = _load_edges_scoped(db, repo_id)
    buckets: dict[str, list[float]] = defaultdict(list)
    for e in edges:
        buckets[e.relation].append(float(e.weight))
    total = max(1, len(edges))
    breakdown = [
        {"relation": rel, "count": len(vals), "share_pct": round((len(vals) / total) * 100.0, 2), "avg_weight": round(sum(vals) / len(vals), 4), "min_weight": round(min(vals), 4), "max_weight": round(max(vals), 4)}
        for rel, vals in sorted(buckets.items(), key=lambda item: len(item[1]), reverse=True)
    ]
    return {"total_edges": len(edges), "relations": breakdown}


@router.post("/graph/traverse")
def traverse_memory_graph(body: TraverseRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    edges = _load_edges_scoped(db, body.repo_id, min_weight=body.min_weight, relations=body.relations)
    adj = _build_adjacency(edges, body.direction)
    result = _traverse_graph(adj, _node_token(body.start_type, body.start_id), algorithm=body.algorithm, max_depth=body.max_depth, max_nodes=body.max_nodes)
    result.update({"repo_id": body.repo_id, "direction": body.direction})
    return result


@router.post("/graph/path")
def shortest_provenance_path(body: ShortestPathRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    edges = _load_edges_scoped(db, body.repo_id)
    adj = _build_adjacency(edges, body.direction)
    src_k, dst_k = _node_token(body.source_type, body.source_id), _node_token(body.target_type, body.target_id)
    res = _dijkstra_or_bfs_path(adj, src_k, dst_k, weighted=body.weighted, max_hops=body.max_hops)
    res.update({"source": src_k, "target": dst_k, "weighted": body.weighted})
    return res


@router.post("/graph/subgraph")
def extract_subgraph(body: SubgraphRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    edges = _load_edges_scoped(db, body.repo_id, min_weight=body.min_weight)
    adj = _build_adjacency(edges, "both")
    frontier = {_node_token(s.get("type") or s.get("node_type") or "", s.get("id") or s.get("node_id") or "") for s in body.seeds if (s.get("id") or s.get("node_id"))}
    collected, layer = set(frontier), set(frontier)
    for _ in range(body.hops):
        nxt = {nbr for key in layer for nbr, _, _ in adj.get(key, []) if nbr not in collected}
        collected.update(nxt)
        layer = nxt
        if not layer:
            break
    induced = [_serialize_edge(e) for e in edges if _node_token(e.source_type, e.source_id) in collected and _node_token(e.target_type, e.target_id) in collected]
    return {"seed_count": len(frontier), "hops": body.hops, "node_count": len(collected), "nodes": sorted(collected), "edge_count": len(induced), "edges": induced}


@router.get("/orphans")
def detect_orphan_edges(repo_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    edges = _load_edges_scoped(db, repo_id)
    dangling: list[dict[str, Any]] = []
    for e in edges:
        src_ok, dst_ok = _endpoint_exists(db, e.source_type, e.source_id), _endpoint_exists(db, e.target_type, e.target_id)
        if not src_ok or not dst_ok:
            dangling.append({"edge_id": e.id, "repo_id": e.repo_id, "source": _node_token(e.source_type, e.source_id), "source_exists": src_ok, "relation": e.relation, "target": _node_token(e.target_type, e.target_id), "target_exists": dst_ok})
    return {"scanned_edges": len(edges), "dangling_count": len(dangling), "health_ratio": round((len(edges) - len(dangling)) / max(1, len(edges)), 4), "orphans": dangling}


@router.get("/centrality")
def compute_centrality_stats(repo_id: str | None = None, top_k: int = Query(default=20, ge=1, le=200), db: Session = Depends(get_db)) -> dict[str, Any]:
    edges = _load_edges_scoped(db, repo_id)
    in_deg: dict[str, int] = defaultdict(int)
    out_deg: dict[str, int] = defaultdict(int)
    strength: dict[str, float] = defaultdict(float)
    all_nodes: set[str] = set()
    for e in edges:
        sk, tk = _node_token(e.source_type, e.source_id), _node_token(e.target_type, e.target_id)
        all_nodes.update((sk, tk))
        out_deg[sk] += 1
        in_deg[tk] += 1
        strength[sk] += float(e.weight)
        strength[tk] += float(e.weight)
    denom = max(1, len(all_nodes) - 1)
    ranked = sorted(
        [
            {"node": n, "in_degree": in_deg[n], "out_degree": out_deg[n], "total_degree": in_deg[n] + out_deg[n], "weighted_strength": round(strength[n], 4), "degree_centrality": round((in_deg[n] + out_deg[n]) / denom, 4), "role": "hub" if (in_deg[n] and out_deg[n]) else ("origin" if out_deg[n] else "sink")}
            for n in all_nodes
        ],
        key=lambda r: (r["total_degree"], r["weighted_strength"]),
        reverse=True,
    )
    return {"total_nodes": len(all_nodes), "top_k": top_k, "nodes": ranked[:top_k]}


@router.post("/bulk-ingest")
def bulk_ingest_edges(body: BulkEdgeIngestRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    if not body.edges:
        return {"dry_run": body.dry_run, "ingested": 0, "deduped": 0, "errors": []}
    default_repo, _ = _resolve_repo_for_edge(db, body.repo_id, None)
    existing_keys = {(ex.repo_id, ex.source_type, ex.source_id, ex.relation, ex.target_type, ex.target_id) for ex in _load_edges_scoped(db, body.repo_id)} if body.deduplicate else set()
    ingested_ids: list[str] = []
    deduped = 0
    errors: list[dict[str, Any]] = []
    for idx, item in enumerate(body.edges):
        target_repo_id = item.repo_id or default_repo.id
        if item.repo_id and db.get(Repository, item.repo_id) is None:
            errors.append({"index": idx, "error": f"repository '{item.repo_id}' not found"})
            continue
        if item.session_id and db.get(AgentSession, item.session_id) is None:
            errors.append({"index": idx, "error": f"session '{item.session_id}' not found"})
            continue
        src_id, dst_id = item.source_id or f"node-{uuid.uuid4().hex[:8]}", item.target_id or f"node-{uuid.uuid4().hex[:8]}"
        sig = (target_repo_id, item.source_type, src_id, item.relation, item.target_type, dst_id)
        if body.deduplicate and sig in existing_keys:
            deduped += 1
            continue
        existing_keys.add(sig)
        if body.dry_run:
            ingested_ids.append(f"dry-run-{idx}")
            continue
        edge = MemoryEdge(repo_id=target_repo_id, session_id=item.session_id, source_type=item.source_type, source_id=src_id, relation=item.relation, target_type=item.target_type, target_id=dst_id, weight=item.weight, evidence_json=dict(item.evidence_json))
        db.add(edge)
        db.flush()
        ingested_ids.append(edge.id)
    if not body.dry_run and ingested_ids:
        _audit_edge_op(db, default_repo.id, "memory_edge.bulk_ingest", ingested_ids[0], {"count": len(ingested_ids), "deduped": deduped})
        db.commit()
    return {"dry_run": body.dry_run, "ingested": len(ingested_ids), "deduped": deduped, "errors": errors, "ids": ingested_ids}


@router.post("/validate")
def validate_edge_candidate(body: EdgeValidateRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    src_norm, dst_norm = _normalize_node_type(body.source_type), _normalize_node_type(body.target_type)
    warnings: list[str] = []
    if src_norm not in CANONICAL_NODE_TYPES:
        warnings.append(f"non-canonical source_type '{body.source_type}'")
    if dst_norm not in CANONICAL_NODE_TYPES:
        warnings.append(f"non-canonical target_type '{body.target_type}'")
    if body.relation not in RELATION_VOCAB:
        warnings.append(f"custom relation '{body.relation}' outside standard vocabulary")
    is_loop = src_norm == dst_norm and body.source_id == body.target_id
    if is_loop:
        warnings.append("self-loop detected")
    dup = db.execute(select(MemoryEdge.id).where(MemoryEdge.source_id == body.source_id, MemoryEdge.target_id == body.target_id, MemoryEdge.relation == body.relation)).scalars().first()
    return {"valid": 0.0 <= body.weight <= 10.0 and bool(body.source_id) and bool(body.target_id), "canonical_source_type": src_norm, "canonical_target_type": dst_norm, "is_self_loop": is_loop, "duplicate_edge_id": dup, "warnings": warnings}


@router.get("/export/csv")
def export_edges_csv(repo_id: str | None = None, relation: str | None = None, db: Session = Depends(get_db)) -> Response:
    rows = [_serialize_edge(e) for e in _load_edges_scoped(db, repo_id, relations=[relation] if relation else None)]
    cols = ("id", "repo_id", "session_id", "source_type", "source_id", "relation", "target_type", "target_id", "weight", "created_at")
    fname = sanitize_export_filename("memory_edges_export", default_ext=".csv")
    return Response(content=rows_to_csv_bytes(rows, fieldnames=cols), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/export/json")
def export_edges_json(repo_id: str | None = None, relation: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = [_serialize_edge(e) for e in _load_edges_scoped(db, repo_id, relations=[relation] if relation else None)]
    return {"format": "json", "count": len(rows), "items": rows}


@router.get("/export", response_model=None)
def export_edges(fmt: Literal["csv", "json", "jsonl"] = Query(default="csv", alias="format"), repo_id: str | None = None, relation: str | None = None, db: Session = Depends(get_db)) -> Response | dict[str, Any]:
    if fmt == "json":
        return export_edges_json(repo_id=repo_id, relation=relation, db=db)
    if fmt == "jsonl":
        rows = [_serialize_edge(e) for e in _load_edges_scoped(db, repo_id, relations=[relation] if relation else None)]
        fname = sanitize_export_filename("memory_edges_export", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes(rows), media_type="application/x-ndjson; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    return export_edges_csv(repo_id=repo_id, relation=relation, db=db)


@router.get("")
def list_memory_edges(
    repo_id: str | None = None, session_id: str | None = None, source_type: str | None = None,
    source_id: str | None = None, target_type: str | None = None, target_id: str | None = None,
    relation: str | None = None, min_weight: float | None = Query(default=None, ge=0.0), q: str | None = None,
    sort_by: Literal["created_at", "weight", "relation"] = "created_at", sort_dir: Literal["asc", "desc"] = "desc",
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT), offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(MemoryEdge)
    if repo_id:
        stmt = stmt.where(MemoryEdge.repo_id == repo_id)
    if session_id:
        stmt = stmt.where(MemoryEdge.session_id == session_id)
    if source_type:
        stmt = stmt.where(MemoryEdge.source_type == source_type)
    if source_id:
        stmt = stmt.where(MemoryEdge.source_id == source_id)
    if target_type:
        stmt = stmt.where(MemoryEdge.target_type == target_type)
    if target_id:
        stmt = stmt.where(MemoryEdge.target_id == target_id)
    if relation:
        stmt = stmt.where(MemoryEdge.relation == relation)
    if min_weight is not None:
        stmt = stmt.where(MemoryEdge.weight >= min_weight)
    if q:
        pat = f"%{q.strip()}%"
        stmt = stmt.where(or_(MemoryEdge.source_id.ilike(pat), MemoryEdge.target_id.ilike(pat), MemoryEdge.relation.ilike(pat)))
    order_col = {"created_at": MemoryEdge.created_at, "weight": MemoryEdge.weight, "relation": MemoryEdge.relation}[sort_by]
    return paginate_query(db, stmt.order_by(asc(order_col) if sort_dir == "asc" else desc(order_col)), limit=limit, offset=offset).to_dict(serializer=_serialize_edge)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_memory_edge(body: EdgeCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo, sess_id = _resolve_repo_for_edge(db, body.repo_id, body.session_id)
    edge = MemoryEdge(
        repo_id=repo.id,
        session_id=sess_id,
        source_type=body.source_type,
        source_id=body.source_id or sess_id or f"auto-src-{uuid.uuid4().hex[:8]}",
        relation=body.relation,
        target_type=body.target_type,
        target_id=body.target_id or f"auto-dst-{uuid.uuid4().hex[:8]}",
        weight=body.weight,
        evidence_json=dict(body.evidence_json),
    )
    db.add(edge)
    try:
        db.flush()
        _audit_edge_op(db, repo.id, "memory_edge.create", edge.id, {"source": _node_token(edge.source_type, edge.source_id), "target": _node_token(edge.target_type, edge.target_id)})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc.orig)) from exc
    db.refresh(edge)
    return _serialize_edge(edge)


@router.get("/{edge_id}")
def get_memory_edge(edge_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    edge = db.get(MemoryEdge, edge_id)
    if edge is None:
        raise HTTPException(status_code=404, detail=f"MemoryEdge '{edge_id}' not found")
    data = _serialize_edge(edge)
    data["source_exists"] = _endpoint_exists(db, edge.source_type, edge.source_id)
    data["target_exists"] = _endpoint_exists(db, edge.target_type, edge.target_id)
    data["inverse_edge_id"] = db.execute(select(MemoryEdge.id).where(MemoryEdge.repo_id == edge.repo_id, MemoryEdge.source_id == edge.target_id, MemoryEdge.target_id == edge.source_id)).scalars().first()
    return data


@router.patch("/{edge_id}")
def update_memory_edge(edge_id: str, body: EdgeUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    edge = db.get(MemoryEdge, edge_id)
    if edge is None:
        raise HTTPException(status_code=404, detail=f"MemoryEdge '{edge_id}' not found")
    if "session_id" in body.model_fields_set:
        if body.session_id is not None and db.get(AgentSession, body.session_id) is None:
            raise HTTPException(status_code=404, detail=f"AgentSession '{body.session_id}' not found")
        edge.session_id = body.session_id
    if "relation" in body.model_fields_set and body.relation is not None:
        edge.relation = body.relation
    if "weight" in body.model_fields_set and body.weight is not None:
        edge.weight = body.weight
    if "evidence_json" in body.model_fields_set and body.evidence_json is not None:
        edge.evidence_json = dict(body.evidence_json)
    _audit_edge_op(db, edge.repo_id, "memory_edge.update", edge.id, {"weight": edge.weight, "relation": edge.relation})
    db.commit()
    db.refresh(edge)
    return _serialize_edge(edge)


@router.delete("/{edge_id}")
def delete_memory_edge(edge_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    edge = db.get(MemoryEdge, edge_id)
    if edge is None:
        raise HTTPException(status_code=404, detail=f"MemoryEdge '{edge_id}' not found")
    repo_id, rel, endpoints = edge.repo_id, edge.relation, f"{edge.source_type}:{edge.source_id}->{edge.target_type}:{edge.target_id}"
    db.delete(edge)
    _audit_edge_op(db, repo_id, "memory_edge.delete", edge_id, {"relation": rel, "endpoints": endpoints})
    db.commit()
    return {"deleted": True, "id": edge_id, "endpoints": endpoints}


@router.get("/{edge_id}/neighbors")
def get_edge_neighbors(edge_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    edge = db.get(MemoryEdge, edge_id)
    if edge is None:
        raise HTTPException(status_code=404, detail=f"MemoryEdge '{edge_id}' not found")
    related = list(db.execute(select(MemoryEdge).where(MemoryEdge.repo_id == edge.repo_id, MemoryEdge.id != edge.id, or_(MemoryEdge.source_id.in_([edge.source_id, edge.target_id]), MemoryEdge.target_id.in_([edge.source_id, edge.target_id])))).scalars().all())
    return {"edge_id": edge.id, "neighbor_count": len(related), "neighbors": [_serialize_edge(n) for n in related]}


@router.post("/{edge_id}/reweight")
def reweight_memory_edge(edge_id: str, body: EdgeReweightPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    edge = db.get(MemoryEdge, edge_id)
    if edge is None:
        raise HTTPException(status_code=404, detail=f"MemoryEdge '{edge_id}' not found")
    old_w = float(edge.weight)
    edge.weight = body.new_weight
    ev = dict(edge.evidence_json or {})
    ev["reweight_history"] = [*list(ev.get("reweight_history", []))[-9:], {"from": old_w, "to": body.new_weight, "rationale": body.rationale}]
    edge.evidence_json = ev
    _audit_edge_op(db, edge.repo_id, "memory_edge.reweight", edge.id, {"from": old_w, "to": body.new_weight})
    db.commit()
    db.refresh(edge)
    return {"previous_weight": old_w, "delta": round(body.new_weight - old_w, 4), "edge": _serialize_edge(edge)}
