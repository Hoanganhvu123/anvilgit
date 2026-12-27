"""API v2 Memory Graph: commit-to-agent provenance traversal, centrality, blast radius, cycles, Mermaid/DOT/Cytoscape export."""

from __future__ import annotations

from collections import Counter
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines import memory_graph_engine as mg_eng
from anvilgit_base.api.v2.schemas import (
    MemoryBlastRadiusRequest,
    MemoryContextPackRequest,
    MemoryEdgeCreateV2,
    MemoryShortestPathRequest,
    MemorySubgraphRequest,
)
from anvilgit_base.api.v2.trails_hub import _fetch_repo_or_404
from anvilgit_base.db.models import AgentSession, AgentTrail, CommitRecord, MemoryEdge, Repository, TrailEvalRun
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/memory-graph", tags=["v2-memory-graph"])


def _require_repo(db: Session, repo_id: str | None) -> Repository | None:
    return _fetch_repo_or_404(db, repo_id)


def _pick_default_root(graph: mg_eng.ProvenanceGraph, preferred_type: str = "trail") -> str | None:
    matching = [key for key, node in graph.nodes.items() if node.get("type") == preferred_type]
    if matching:
        return sorted(matching)[0]
    if graph.nodes:
        return sorted(graph.nodes.keys())[0]
    return None


@router.get("/overview")
def memory_graph_overview(
    repo_id: str | None = Query(default=None),
    include_implicit: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize provenance graph density, node/edge distributions, components, and top hubs."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"repo_id": None, "node_count": 0, "edge_count": 0, "density": 0.0, "top_hubs": []}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=include_implicit)
    stats = mg_eng.summarize_graph_stats(graph)
    comps = mg_eng.analyze_connected_components(graph)
    stats["components"] = comps
    stats["include_implicit"] = include_implicit
    return stats


@router.get("/nodes")
def list_graph_nodes(
    repo_id: str | None = Query(default=None),
    node_type: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=80, ge=1, le=250),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List typed nodes in the repository provenance graph with degree metadata."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"total": 0, "items": []}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    needle = (search or "").strip().lower()
    rows = []
    for key, node in sorted(graph.nodes.items()):
        if node_type and node["type"].lower() != node_type.strip().lower():
            continue
        if needle and needle not in key.lower() and needle not in str(node.get("label", "")).lower():
            continue
        rows.append(
            {
                **node,
                "in_degree": len(graph.incoming.get(key, ())),
                "out_degree": len(graph.outgoing.get(key, ())),
            }
        )
    sliced = rows[offset : offset + limit]
    return {"repo_id": repo.id, "total": len(rows), "limit": limit, "offset": offset, "items": sliced}


@router.get("/edges")
def list_graph_edges(
    repo_id: str | None = Query(default=None),
    relation: str | None = Query(default=None),
    include_implicit: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List directed provenance relations optionally filtered by relation label."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"total": 0, "items": []}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=include_implicit)
    wanted = relation.strip().lower() if relation else None
    matched = [e for e in graph.edges if not wanted or e.relation.lower() == wanted]
    return {
        "repo_id": repo.id,
        "total": len(matched),
        "items": [
            {
                "id": e.id,
                "source": e.source_key,
                "source_type": e.source_type,
                "source_id": e.source_id,
                "relation": e.relation,
                "target": e.target_key,
                "target_type": e.target_type,
                "target_id": e.target_id,
                "weight": e.weight,
                "evidence": e.evidence,
            }
            for e in matched[:limit]
        ],
    }


@router.get("/centrality")
def graph_centrality(
    repo_id: str | None = Query(default=None),
    damping: float = Query(default=0.85, ge=0.1, le=0.99),
    iterations: int = Query(default=20, ge=1, le=60),
    top_k: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Rank provenance hubs using weighted iterative PageRank centrality."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"repo_id": None, "items": []}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    ranked = mg_eng.compute_pagerank_centrality(graph, damping=damping, iterations=iterations)
    return {
        "repo_id": repo.id,
        "damping": damping,
        "iterations": iterations,
        "total_nodes": len(ranked),
        "items": ranked[:top_k],
    }


@router.get("/components")
def graph_components(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return connected component distribution and isolated orphan nodes."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"component_count": 0, "orphan_count": 0, "components_preview": []}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    report = mg_eng.analyze_connected_components(graph)
    report["repo_id"] = repo.id
    return report


@router.get("/cycles")
def graph_cycles(
    repo_id: str | None = Query(default=None),
    max_cycles: int = Query(default=16, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Detect directed cycles in commit/session/trail provenance links."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"cycle_count": 0, "cycles": []}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    cycles = mg_eng.detect_graph_cycles(graph, max_cycles=max_cycles)
    return {"repo_id": repo.id, "cycle_count": len(cycles), "acyclic": len(cycles) == 0, "cycles": cycles}


@router.get("/audit-orphans")
def audit_orphans(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Audit persisted MemoryEdge rows for self-loops, weak weights, and missing sessions."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"total_edges": 0, "healthy": True, "self_loop_ids": [], "missing_session_edge_ids": []}
    return mg_eng.audit_orphan_memory_edges(db, repo.id)


@router.get("/temporal-relevance")
def temporal_relevance(
    repo_id: str | None = Query(default=None),
    half_life_days: float = Query(default=14.0, ge=1.0, le=365.0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Rank persisted MemoryEdge records with exponential recency decay."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"items": []}
    rows = list(db.execute(select(MemoryEdge).where(MemoryEdge.repo_id == repo.id)).scalars().all())
    scored = mg_eng.compute_temporal_relevance(rows, half_life_days=half_life_days)
    return {"repo_id": repo.id, "half_life_days": half_life_days, "count": len(scored), "items": scored[:limit]}


@router.get("/export/mermaid", response_class=PlainTextResponse)
def export_mermaid_endpoint(
    repo_id: str | None = Query(default=None),
    max_edges: int = Query(default=40, ge=1, le=200),
    db: Session = Depends(get_db),
) -> str:
    """Export provenance subgraph as Mermaid flowchart syntax."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return "flowchart LR\n  EMPTY[\"No repositories\"]"
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    return mg_eng.export_graph_mermaid(graph, max_edges=max_edges)


@router.get("/export/dot", response_class=PlainTextResponse)
def export_dot_endpoint(
    repo_id: str | None = Query(default=None),
    max_edges: int = Query(default=60, ge=1, le=250),
    db: Session = Depends(get_db),
) -> str:
    """Export provenance subgraph as Graphviz DOT digraph markup."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return "digraph anvilgit_provenance {}"
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    return mg_eng.export_graph_dot(graph, max_edges=max_edges)


@router.get("/export/cytoscape")
def export_cytoscape_endpoint(
    repo_id: str | None = Query(default=None),
    max_nodes: int = Query(default=120, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Export provenance graph in Cytoscape.js elements format."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"elements": {"nodes": [], "edges": []}, "node_count": 0, "edge_count": 0}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    return mg_eng.export_graph_cytoscape(graph, max_nodes=max_nodes)


@router.get("/relations/summary")
def relations_summary(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Summarize explicit vs implicit provenance relations and average edge weights."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"total_edges": 0, "relations": []}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    rel_counts = Counter(e.relation for e in graph.edges)
    weight_sums: dict[str, float] = {}
    implicit_counts: dict[str, int] = {}
    for edge in graph.edges:
        weight_sums[edge.relation] = weight_sums.get(edge.relation, 0.0) + edge.weight
        if edge.evidence.get("implicit"):
            implicit_counts[edge.relation] = implicit_counts.get(edge.relation, 0) + 1
    relations = [
        {
            "relation": rel,
            "count": cnt,
            "avg_weight": round(weight_sums[rel] / cnt, 3),
            "implicit_count": implicit_counts.get(rel, 0),
            "explicit_count": cnt - implicit_counts.get(rel, 0),
        }
        for rel, cnt in rel_counts.most_common()
    ]
    return {"repo_id": repo.id, "total_edges": len(graph.edges), "relations": relations}


@router.get("/sessions/{session_id}/lineage")
def session_lineage(session_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Trace all trails, eval runs, and commits linked to a single AgentSession."""
    sess = db.get(AgentSession, session_id)
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"AgentSession '{session_id}' not found")
    trails = list(db.execute(select(AgentTrail).where(AgentTrail.session_id == sess.id)).scalars().all())
    trail_ids = [t.id for t in trails]
    evals = (
        list(db.execute(select(TrailEvalRun).where(TrailEvalRun.trail_id.in_(trail_ids))).scalars().all())
        if trail_ids
        else []
    )
    edges = list(db.execute(select(MemoryEdge).where(MemoryEdge.session_id == sess.id)).scalars().all())
    return {
        "session": {
            "id": sess.id,
            "repo_id": sess.repo_id,
            "agent_name": sess.agent_name,
            "agent_kind": sess.agent_kind,
            "model_name": sess.model_name,
            "status": sess.status,
            "token_count": sess.token_count,
            "cost_usd": sess.cost_usd,
        },
        "trails": [{"id": t.id, "trail_code": t.trail_code, "status": t.status, "eval_score": t.eval_score, "head_sha": t.head_sha} for t in trails],
        "eval_runs": [{"id": e.id, "trail_id": e.trail_id, "verdict": e.verdict, "overall_score": e.overall_score} for e in evals],
        "memory_edges": [
            {"id": m.id, "source": f"{m.source_type}:{m.source_id}", "relation": m.relation, "target": f"{m.target_type}:{m.target_id}", "weight": m.weight}
            for m in edges
        ],
    }


@router.get("/commits/{sha}/provenance")
def commit_provenance(sha: str, repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Trace agent sessions, trails, and explicit memory edges attached to a commit SHA."""
    stmt = select(CommitRecord).where(CommitRecord.sha.startswith(sha.strip()))
    if repo_id:
        _require_repo(db, repo_id)
        stmt = stmt.where(CommitRecord.repo_id == repo_id)
    commit = db.execute(stmt.order_by(desc(CommitRecord.authored_at))).scalars().first()
    if commit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Commit '{sha}' not found")
    graph = mg_eng.load_repo_provenance_graph(db, commit.repo_id, include_implicit=True)
    root_key = mg_eng.make_node_key("commit", commit.sha)
    sub = mg_eng.extract_k_hop_subgraph(graph, root_key, depth=2, max_nodes=60)
    return {
        "commit": {
            "id": commit.id,
            "repo_id": commit.repo_id,
            "sha": commit.sha,
            "subject": commit.subject,
            "author_name": commit.author_name,
            "change_id": commit.change_id,
            "is_signed": commit.is_signed,
        },
        "subgraph": sub,
    }


@router.post("/subgraph")
def query_subgraph(payload: MemorySubgraphRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Extract bounded k-hop ego subgraph around a specified or default provenance node."""
    repo = _require_repo(db, payload.repo_id)
    if repo is None:
        return {"root": None, "nodes": [], "edges": [], "truncated": False}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=payload.include_implicit)
    if payload.root_id:
        root_key = mg_eng.make_node_key(payload.root_type, payload.root_id)
    else:
        root_key = _pick_default_root(graph, payload.root_type) or ""
    if not root_key:
        return {"root": None, "nodes": [], "edges": [], "truncated": False}
    return mg_eng.extract_k_hop_subgraph(
        graph,
        root_key,
        depth=payload.depth,
        max_nodes=payload.max_nodes,
        allowed_relations=payload.allowed_relations,
        direction=payload.direction,
    )


@router.post("/shortest-path")
def query_shortest_path(payload: MemoryShortestPathRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Find shortest BFS provenance path connecting two nodes."""
    repo = _require_repo(db, payload.repo_id)
    if repo is None:
        return {"found": False, "hops": 0, "path": [], "edges": []}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    src_key = mg_eng.make_node_key(payload.source_type, payload.source_id) if payload.source_id else (_pick_default_root(graph, payload.source_type) or "")
    dst_key = mg_eng.make_node_key(payload.target_type, payload.target_id) if payload.target_id else (_pick_default_root(graph, payload.target_type) or "")
    if not src_key or not dst_key:
        return {"found": False, "reason": "insufficient_nodes", "hops": 0, "path": [], "edges": []}
    return mg_eng.shortest_provenance_path(graph, src_key, dst_key, directed=payload.directed, max_depth=payload.max_depth)


@router.post("/blast-radius")
def query_blast_radius(payload: MemoryBlastRadiusRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Estimate downstream impact of modifying a commit, trail, or session node."""
    repo = _require_repo(db, payload.repo_id)
    if repo is None:
        return {"target": None, "total_impacted_nodes": 0, "risk_score": 0, "risk_tier": "low", "nodes": []}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    target_key = mg_eng.make_node_key(payload.target_type, payload.target_id) if payload.target_id else (_pick_default_root(graph, payload.target_type) or "")
    if not target_key:
        return {"target": None, "total_impacted_nodes": 0, "risk_score": 0, "risk_tier": "low", "nodes": []}
    return mg_eng.compute_blast_radius(graph, target_key, max_depth=payload.max_depth)


@router.post("/context-pack")
def build_context_pack(payload: MemoryContextPackRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Pack relevant commit/session/eval provenance into a bounded LLM token budget."""
    repo = _require_repo(db, payload.repo_id)
    if repo is None:
        return {"root": None, "token_budget": payload.token_budget, "estimated_tokens": 0, "context_text": ""}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    root_key = mg_eng.make_node_key(payload.root_type, payload.root_id) if payload.root_id else (_pick_default_root(graph, payload.root_type) or "")
    if not root_key:
        return {"root": None, "token_budget": payload.token_budget, "estimated_tokens": 0, "context_text": ""}
    return mg_eng.pack_agent_context(graph, root_key, token_budget=payload.token_budget)


@router.post("/edges", status_code=status.HTTP_201_CREATED)
def create_memory_edge_v2(payload: MemoryEdgeCreateV2, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Persist a directed provenance MemoryEdge validating foreign keys."""
    repo = _require_repo(db, payload.repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No repository available")
    if payload.session_id and db.get(AgentSession, payload.session_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"AgentSession '{payload.session_id}' not found")
    edge = MemoryEdge(
        repo_id=repo.id,
        session_id=payload.session_id,
        source_type=payload.source_type,
        source_id=payload.source_id,
        relation=payload.relation,
        target_type=payload.target_type,
        target_id=payload.target_id,
        weight=payload.weight,
        evidence_json=dict(payload.evidence_json or {}),
    )
    db.add(edge)
    db.commit()
    db.refresh(edge)
    return {
        "id": edge.id,
        "repo_id": edge.repo_id,
        "session_id": edge.session_id,
        "source": f"{edge.source_type}:{edge.source_id}",
        "relation": edge.relation,
        "target": f"{edge.target_type}:{edge.target_id}",
        "weight": edge.weight,
        "evidence_json": edge.evidence_json,
    }


@router.get("/stats/agents")
def agent_graph_contribution_stats(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Summarize agent session counts, token consumption, cost, and authored trails."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"agents": []}
    sessions = list(db.execute(select(AgentSession).where(AgentSession.repo_id == repo.id)).scalars().all())
    trails = list(db.execute(select(AgentTrail).where(AgentTrail.repo_id == repo.id)).scalars().all())
    trails_by_sess: dict[str, int] = Counter(t.session_id for t in trails if t.session_id)
    grouped: dict[str, dict[str, Any]] = {}
    for sess in sessions:
        bucket = grouped.setdefault(
            sess.agent_name,
            {"agent_name": sess.agent_name, "agent_kind": sess.agent_kind, "sessions": 0, "tokens": 0, "cost_usd": 0.0, "trails": 0},
        )
        bucket["sessions"] += 1
        bucket["tokens"] += sess.token_count
        bucket["cost_usd"] = round(bucket["cost_usd"] + sess.cost_usd, 4)
        bucket["trails"] += trails_by_sess.get(sess.id, 0)
    return {"repo_id": repo.id, "agents": sorted(grouped.values(), key=lambda a: a["sessions"], reverse=True)}


@router.get("/neighbors/{node_type}/{node_id}")
def get_node_neighbors(
    node_type: str,
    node_id: str,
    repo_id: str | None = Query(default=None),
    direction: str = Query(default="both"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return direct incoming/outgoing neighbors for a typed provenance node."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"node": None, "neighbors": []}
    eff_dir = direction if direction in ("in", "out", "both") else "both"
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    node_key = mg_eng.make_node_key(node_type, node_id)
    if node_key not in graph.nodes:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Graph node '{node_key}' not found")
    neighbors = []
    for nkey, edge in graph.neighbors(node_key, direction=eff_dir):
        neighbors.append(
            {
                "neighbor_key": nkey,
                "neighbor_type": graph.nodes[nkey]["type"],
                "neighbor_label": graph.nodes[nkey].get("label", nkey),
                "edge_id": edge.id,
                "relation": edge.relation,
                "weight": edge.weight,
                "direction": "out" if edge.source_key == node_key else "in",
            }
        )
    return {
        "node": graph.nodes[node_key],
        "direction": eff_dir,
        "neighbor_count": len(neighbors),
        "neighbors": neighbors,
    }


@router.get("/stats/commits")
def commit_graph_contribution_stats(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize commit counts, signed ratio, churn totals, and author leaderboard."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"commit_count": 0, "authors": []}
    commits = list(db.execute(select(CommitRecord).where(CommitRecord.repo_id == repo.id)).scalars().all())
    by_author: dict[str, dict[str, Any]] = {}
    signed = 0
    for c in commits:
        if c.is_signed:
            signed += 1
        bucket = by_author.setdefault(
            c.author_name,
            {"author": c.author_name, "commits": 0, "additions": 0, "deletions": 0, "signed": 0},
        )
        bucket["commits"] += 1
        bucket["additions"] += c.additions
        bucket["deletions"] += c.deletions
        if c.is_signed:
            bucket["signed"] += 1
    return {
        "repo_id": repo.id,
        "commit_count": len(commits),
        "signed_commit_count": signed,
        "signed_ratio_pct": round((signed / len(commits)) * 100.0, 2) if commits else 0.0,
        "authors": sorted(by_author.values(), key=lambda x: x["commits"], reverse=True),
    }


@router.get("/stats/degree-distribution")
def node_degree_distribution(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute in/out/total degree histogram for provenance graph diagnostics."""
    repo = _require_repo(db, repo_id)
    if repo is None:
        return {"node_count": 0, "histogram": {}}
    graph = mg_eng.load_repo_provenance_graph(db, repo.id, include_implicit=True)
    hist: Counter[int] = Counter()
    max_deg = 0
    total_deg = 0
    for key in graph.nodes:
        deg = len(graph.incoming.get(key, ())) + len(graph.outgoing.get(key, ()))
        hist[deg] += 1
        total_deg += deg
        if deg > max_deg:
            max_deg = deg
    avg_deg = round(total_deg / len(graph.nodes), 2) if graph.nodes else 0.0
    return {
        "repo_id": repo.id,
        "node_count": len(graph.nodes),
        "average_degree": avg_deg,
        "max_degree": max_deg,
        "histogram": {str(k): v for k, v in sorted(hist.items())},
    }
