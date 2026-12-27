"""Commit-to-agent provenance graph traversal, centrality, blast-radius, context-packing, and Mermaid/DOT export engine."""

from __future__ import annotations

import math
from collections import Counter, defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.db.models import AgentSession, AgentTrail, CommitRecord, MemoryEdge, TrailEvalRun


@dataclass(frozen=True)
class GraphEdge:
    """Normalized directed relation connecting two AnvilGit provenance nodes."""

    id: str
    source_key: str
    source_type: str
    source_id: str
    target_key: str
    target_type: str
    target_id: str
    relation: str
    weight: float
    evidence: dict[str, Any]


@dataclass
class ProvenanceGraph:
    """In-memory directed multigraph derived from MemoryEdge and linked ORM records."""

    repo_id: str
    nodes: dict[str, dict[str, Any]]
    edges: list[GraphEdge]
    outgoing: dict[str, list[GraphEdge]]
    incoming: dict[str, list[GraphEdge]]

    def neighbors(self, node_key: str, *, direction: str = "both") -> list[tuple[str, GraphEdge]]:
        results: list[tuple[str, GraphEdge]] = []
        if direction in ("out", "both"):
            for edge in self.outgoing.get(node_key, ()):
                results.append((edge.target_key, edge))
        if direction in ("in", "both"):
            for edge in self.incoming.get(node_key, ()):
                results.append((edge.source_key, edge))
        return results


def make_node_key(node_type: str, node_id: str) -> str:
    return f"{node_type.strip().lower()}:{node_id.strip()}"


def _ensure_node(nodes: dict[str, dict[str, Any]], node_type: str, node_id: str, **attrs: Any) -> str:
    key = make_node_key(node_type, node_id)
    if key not in nodes:
        nodes[key] = {"key": key, "type": node_type, "id": node_id, "label": str(node_id)[:40], **attrs}
    else:
        for k, v in attrs.items():
            if v is not None and k not in nodes[key]:
                nodes[key][k] = v
    return key


def load_repo_provenance_graph(db: Session, repo_id: str, *, include_implicit: bool = True) -> ProvenanceGraph:
    """Hydrate a repository provenance graph from MemoryEdge rows plus implicit session/trail/eval links."""
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[GraphEdge] = []
    outgoing: dict[str, list[GraphEdge]] = defaultdict(list)
    incoming: dict[str, list[GraphEdge]] = defaultdict(list)

    def push_edge(eid: str, s_type: str, s_id: str, rel: str, t_type: str, t_id: str, weight: float, evidence: dict[str, Any]) -> None:
        sk = _ensure_node(nodes, s_type, s_id)
        tk = _ensure_node(nodes, t_type, t_id)
        edge = GraphEdge(
            id=eid,
            source_key=sk,
            source_type=s_type,
            source_id=s_id,
            target_key=tk,
            target_type=t_type,
            target_id=t_id,
            relation=rel,
            weight=max(0.01, float(weight)),
            evidence=evidence or {},
        )
        edges.append(edge)
        outgoing[sk].append(edge)
        incoming[tk].append(edge)

    db_edges = list(db.execute(select(MemoryEdge).where(MemoryEdge.repo_id == repo_id)).scalars().all())
    for row in db_edges:
        push_edge(
            row.id,
            row.source_type,
            row.source_id,
            row.relation,
            row.target_type,
            row.target_id,
            row.weight,
            dict(row.evidence_json or {}),
        )

    if include_implicit:
        sessions = list(db.execute(select(AgentSession).where(AgentSession.repo_id == repo_id)).scalars().all())
        for sess in sessions:
            _ensure_node(nodes, "session", sess.id, label=sess.agent_name, status=sess.status, model=sess.model_name)

        commits = list(db.execute(select(CommitRecord).where(CommitRecord.repo_id == repo_id)).scalars().all())
        for com in commits:
            _ensure_node(nodes, "commit", com.sha, label=com.subject[:48], author=com.author_name)
            for parent_sha in com.parent_shas_json or []:
                push_edge(
                    f"implicit:parent:{com.sha[:8]}:{parent_sha[:8]}",
                    "commit",
                    com.sha,
                    "parent_of",
                    "commit",
                    parent_sha,
                    1.0,
                    {"implicit": True},
                )

        trails = list(db.execute(select(AgentTrail).where(AgentTrail.repo_id == repo_id)).scalars().all())
        for trl in trails:
            _ensure_node(nodes, "trail", trl.id, label=f"{trl.trail_code}: {trl.title[:36]}", status=trl.status, eval_score=trl.eval_score)
            if trl.session_id:
                push_edge(
                    f"implicit:sess:{trl.id[:8]}",
                    "session",
                    trl.session_id,
                    "authored_trail",
                    "trail",
                    trl.id,
                    1.5,
                    {"trail_code": trl.trail_code, "implicit": True},
                )
            if trl.head_sha:
                push_edge(
                    f"implicit:head:{trl.id[:8]}",
                    "trail",
                    trl.id,
                    "targets_commit",
                    "commit",
                    trl.head_sha,
                    1.2,
                    {"branch": trl.source_branch, "implicit": True},
                )

        trail_ids = [t.id for t in trails]
        if trail_ids:
            evals = list(db.execute(select(TrailEvalRun).where(TrailEvalRun.trail_id.in_(trail_ids))).scalars().all())
            for ev in evals:
                _ensure_node(nodes, "eval", ev.id, label=f"eval:{ev.verdict}:{ev.overall_score}", verdict=ev.verdict, score=ev.overall_score)
                push_edge(
                    f"implicit:eval:{ev.id[:8]}",
                    "trail",
                    ev.trail_id,
                    "evaluated_by",
                    "eval",
                    ev.id,
                    1.0,
                    {"verdict": ev.verdict, "overall_score": ev.overall_score, "implicit": True},
                )

    return ProvenanceGraph(repo_id=repo_id, nodes=nodes, edges=edges, outgoing=outgoing, incoming=incoming)


def shortest_provenance_path(
    graph: ProvenanceGraph,
    source_key: str,
    target_key: str,
    *,
    directed: bool = False,
    max_depth: int = 8,
) -> dict[str, Any]:
    """Compute shortest BFS path between two nodes in the provenance graph."""
    if source_key not in graph.nodes or target_key not in graph.nodes:
        return {"found": False, "reason": "node_not_found", "path": [], "edges": [], "hops": 0}
    if source_key == target_key:
        return {"found": True, "path": [graph.nodes[source_key]], "edges": [], "hops": 0}

    direction = "out" if directed else "both"
    queue: deque[tuple[str, list[str], list[GraphEdge]]] = deque([(source_key, [source_key], [])])
    visited: set[str] = {source_key}
    while queue:
        current, path_keys, path_edges = queue.popleft()
        if len(path_edges) >= max_depth:
            continue
        for nxt, edge in graph.neighbors(current, direction=direction):
            if nxt in visited:
                continue
            new_keys = [*path_keys, nxt]
            new_edges = [*path_edges, edge]
            if nxt == target_key:
                return {
                    "found": True,
                    "hops": len(new_edges),
                    "path": [graph.nodes[k] for k in new_keys],
                    "edges": [
                        {
                            "id": e.id,
                            "source": e.source_key,
                            "target": e.target_key,
                            "relation": e.relation,
                            "weight": e.weight,
                        }
                        for e in new_edges
                    ],
                }
            visited.add(nxt)
            queue.append((nxt, new_keys, new_edges))
    return {"found": False, "reason": "unreachable", "path": [], "edges": [], "hops": 0}


def extract_k_hop_subgraph(
    graph: ProvenanceGraph,
    root_key: str,
    *,
    depth: int = 2,
    max_nodes: int = 60,
    allowed_relations: Sequence[str] = (),
    direction: str = "both",
) -> dict[str, Any]:
    """Return bounded k-hop ego subgraph centered on a commit, session, trail, or file node."""
    if root_key not in graph.nodes:
        return {"root": root_key, "nodes": [], "edges": [], "truncated": False}
    rel_filter = {r.strip().lower() for r in allowed_relations if r.strip()}
    visited: dict[str, int] = {root_key: 0}
    queue: deque[tuple[str, int]] = deque([(root_key, 0)])
    selected_edges: dict[str, GraphEdge] = {}
    truncated = False

    while queue:
        cur, dist = queue.popleft()
        if dist >= depth:
            continue
        for nxt, edge in graph.neighbors(cur, direction=direction):
            if rel_filter and edge.relation.lower() not in rel_filter:
                continue
            selected_edges[edge.id] = edge
            if nxt not in visited:
                if len(visited) >= max_nodes:
                    truncated = True
                    continue
                visited[nxt] = dist + 1
                queue.append((nxt, dist + 1))

    node_list = [{**graph.nodes[k], "hop": hop} for k, hop in sorted(visited.items(), key=lambda kv: (kv[1], kv[0]))]
    edge_list = [
        {
            "id": e.id,
            "source": e.source_key,
            "target": e.target_key,
            "relation": e.relation,
            "weight": e.weight,
            "evidence": e.evidence,
        }
        for e in selected_edges.values()
        if e.source_key in visited and e.target_key in visited
    ]
    return {"root": root_key, "depth": depth, "nodes": node_list, "edges": edge_list, "truncated": truncated}


def compute_pagerank_centrality(graph: ProvenanceGraph, *, damping: float = 0.85, iterations: int = 20) -> list[dict[str, Any]]:
    """Rank provenance nodes using iterative weighted PageRank centrality."""
    node_keys = list(graph.nodes.keys())
    n = len(node_keys)
    if n == 0:
        return []
    scores = {k: 1.0 / n for k in node_keys}
    base = (1.0 - damping) / n
    out_weights = {k: sum(e.weight for e in graph.outgoing.get(k, ())) for k in node_keys}

    for _ in range(max(1, min(iterations, 60))):
        nxt_scores = {k: base for k in node_keys}
        dangling_sum = sum(scores[k] for k in node_keys if out_weights[k] == 0.0)
        dangling_share = damping * (dangling_sum / n)
        for k in node_keys:
            nxt_scores[k] += dangling_share
        for k in node_keys:
            total_w = out_weights[k]
            if total_w <= 0.0:
                continue
            for edge in graph.outgoing.get(k, ()):
                nxt_scores[edge.target_key] += damping * scores[k] * (edge.weight / total_w)
        scores = nxt_scores

    ranked = [
        {
            "key": k,
            "type": graph.nodes[k]["type"],
            "id": graph.nodes[k]["id"],
            "label": graph.nodes[k].get("label", k),
            "score": round(v, 6),
            "in_degree": len(graph.incoming.get(k, ())),
            "out_degree": len(graph.outgoing.get(k, ())),
        }
        for k, v in scores.items()
    ]
    ranked.sort(key=lambda row: row["score"], reverse=True)
    return ranked


def analyze_connected_components(graph: ProvenanceGraph) -> dict[str, Any]:
    """Identify undirected connected components and isolated orphan nodes."""
    visited: set[str] = set()
    components: list[list[str]] = []
    for key in graph.nodes:
        if key in visited:
            continue
        comp: list[str] = []
        queue: deque[str] = deque([key])
        visited.add(key)
        while queue:
            cur = queue.popleft()
            comp.append(cur)
            for nxt, _ in graph.neighbors(cur, direction="both"):
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        components.append(sorted(comp))
    components.sort(key=len, reverse=True)
    orphans = [c[0] for c in components if len(c) == 1]
    return {
        "component_count": len(components),
        "largest_component_size": len(components[0]) if components else 0,
        "orphan_count": len(orphans),
        "orphan_nodes": orphans[:50],
        "components_preview": [{"size": len(c), "sample_nodes": c[:8]} for c in components[:12]],
    }


def compute_blast_radius(graph: ProvenanceGraph, target_key: str, *, max_depth: int = 3) -> dict[str, Any]:
    """Estimate downstream impact of modifying a commit, file, or session node."""
    sub = extract_k_hop_subgraph(graph, target_key, depth=max_depth, max_nodes=120, direction="both")
    counts = Counter(n["type"] for n in sub["nodes"] if n["key"] != target_key)
    risk_score = min(
        100,
        counts.get("trail", 0) * 14
        + counts.get("commit", 0) * 8
        + counts.get("eval", 0) * 6
        + counts.get("session", 0) * 10
        + len(sub["edges"]) * 2,
    )
    tier = "critical" if risk_score >= 70 else ("high" if risk_score >= 40 else ("medium" if risk_score >= 15 else "low"))
    return {
        "target": target_key,
        "impacted_counts": dict(counts),
        "total_impacted_nodes": max(0, len(sub["nodes"]) - 1),
        "edge_count": len(sub["edges"]),
        "risk_score": risk_score,
        "risk_tier": tier,
        "nodes": sub["nodes"],
    }


def pack_agent_context(graph: ProvenanceGraph, root_key: str, *, token_budget: int = 1200) -> dict[str, Any]:
    """Pack highest-value provenance facts into an agent-ready context budget."""
    budget = max(120, min(token_budget, 16_000))
    sub = extract_k_hop_subgraph(graph, root_key, depth=2, max_nodes=80, direction="both")
    lines: list[str] = [f"ROOT {root_key}"]
    used_tokens = 4
    included_nodes = 0
    for node in sub["nodes"]:
        line = f"NODE[{node['hop']}] {node['type']} {node['id']} ({node.get('label', '')})"
        est = max(1, math.ceil(len(line) / 4))
        if used_tokens + est > budget:
            break
        lines.append(line)
        used_tokens += est
        included_nodes += 1
    included_edges = 0
    for edge in sub["edges"]:
        line = f"EDGE {edge['source']} --{edge['relation']}({edge['weight']:.2f})--> {edge['target']}"
        est = max(1, math.ceil(len(line) / 4))
        if used_tokens + est > budget:
            break
        lines.append(line)
        used_tokens += est
        included_edges += 1
    return {
        "root": root_key,
        "token_budget": budget,
        "estimated_tokens": used_tokens,
        "included_nodes": included_nodes,
        "included_edges": included_edges,
        "context_text": "\n".join(lines),
    }


def export_graph_mermaid(graph: ProvenanceGraph, *, max_edges: int = 40) -> str:
    """Render bounded Mermaid flowchart markup for provenance visualization."""
    alias_map: dict[str, str] = {}

    def node_alias(key: str) -> str:
        if key not in alias_map:
            alias_map[key] = f"N{len(alias_map) + 1}"
        return alias_map[key]

    lines = ["flowchart LR"]
    emitted: set[str] = set()
    for edge in graph.edges[: max(1, min(max_edges, 200))]:
        sa = node_alias(edge.source_key)
        ta = node_alias(edge.target_key)
        if sa not in emitted:
            s_lbl = str(graph.nodes[edge.source_key].get("label", edge.source_id)).replace('"', "'")[:32]
            lines.append(f'    {sa}["{edge.source_type}: {s_lbl}"]')
            emitted.add(sa)
        if ta not in emitted:
            t_lbl = str(graph.nodes[edge.target_key].get("label", edge.target_id)).replace('"', "'")[:32]
            lines.append(f'    {ta}["{edge.target_type}: {t_lbl}"]')
            emitted.add(ta)
        rel = edge.relation.replace("|", "/")
        lines.append(f"    {sa} -->|{rel}| {ta}")
    return "\n".join(lines)


def summarize_graph_stats(graph: ProvenanceGraph) -> dict[str, Any]:
    """Return high-level degree, relation, and node-type distribution metrics."""
    node_types = Counter(n["type"] for n in graph.nodes.values())
    rel_types = Counter(e.relation for e in graph.edges)
    density = 0.0
    n = len(graph.nodes)
    if n > 1:
        density = round(len(graph.edges) / (n * (n - 1)), 4)
    return {
        "repo_id": graph.repo_id,
        "node_count": n,
        "edge_count": len(graph.edges),
        "density": density,
        "node_types": dict(node_types),
        "relation_types": dict(rel_types),
        "top_hubs": compute_pagerank_centrality(graph)[:10],
    }


def detect_graph_cycles(graph: ProvenanceGraph, *, max_cycles: int = 16) -> list[list[str]]:
    """Detect directed provenance cycles via DFS three-color marking."""
    color: dict[str, int] = {}
    stack: list[str] = []
    cycles: list[list[str]] = []

    def dfs(node_key: str) -> None:
        if len(cycles) >= max_cycles:
            return
        color[node_key] = 1
        stack.append(node_key)
        for edge in graph.outgoing.get(node_key, ()):
            nxt = edge.target_key
            state = color.get(nxt, 0)
            if state == 1:
                pos = stack.index(nxt)
                cycles.append([*stack[pos:], nxt])
                if len(cycles) >= max_cycles:
                    break
            elif state == 0:
                dfs(nxt)
        stack.pop()
        color[node_key] = 2

    for key in sorted(graph.nodes.keys()):
        if color.get(key, 0) == 0:
            dfs(key)
            if len(cycles) >= max_cycles:
                break
    return cycles


def export_graph_cytoscape(graph: ProvenanceGraph, *, max_nodes: int = 150) -> dict[str, Any]:
    """Export provenance graph in Cytoscape.js compatible elements format."""
    ranked = compute_pagerank_centrality(graph)
    chosen_keys = {item["key"] for item in ranked[: max(1, min(max_nodes, 500))]}
    rank_lookup = {item["key"]: item["score"] for item in ranked}
    elements_nodes = [
        {
            "data": {
                "id": key,
                "label": graph.nodes[key].get("label", key),
                "node_type": graph.nodes[key]["type"],
                "raw_id": graph.nodes[key]["id"],
                "centrality": rank_lookup.get(key, 0.0),
            }
        }
        for key in sorted(chosen_keys)
    ]
    elements_edges = [
        {
            "data": {
                "id": edge.id,
                "source": edge.source_key,
                "target": edge.target_key,
                "label": edge.relation,
                "weight": edge.weight,
            }
        }
        for edge in graph.edges
        if edge.source_key in chosen_keys and edge.target_key in chosen_keys
    ]
    return {"elements": {"nodes": elements_nodes, "edges": elements_edges}, "node_count": len(elements_nodes), "edge_count": len(elements_edges)}


def export_graph_dot(graph: ProvenanceGraph, *, max_edges: int = 60) -> str:
    """Render Graphviz DOT digraph markup for offline provenance inspection."""
    lines = ["digraph anvilgit_provenance {", "  rankdir=LR;"]
    emitted: set[str] = set()
    for edge in graph.edges[: max(1, min(max_edges, 250))]:
        if edge.source_key not in emitted:
            s_lbl = str(graph.nodes[edge.source_key].get("label", edge.source_id)).replace('"', "'")[:32]
            lines.append(f'  "{edge.source_key}" [label="{edge.source_type}: {s_lbl}"];')
            emitted.add(edge.source_key)
        if edge.target_key not in emitted:
            t_lbl = str(graph.nodes[edge.target_key].get("label", edge.target_id)).replace('"', "'")[:32]
            lines.append(f'  "{edge.target_key}" [label="{edge.target_type}: {t_lbl}"];')
            emitted.add(edge.target_key)
        lines.append(f'  "{edge.source_key}" -> "{edge.target_key}" [label="{edge.relation}"];')
    lines.append("}")
    return "\n".join(lines)


def compute_temporal_relevance(edges: Sequence[MemoryEdge], *, half_life_days: float = 14.0) -> list[dict[str, Any]]:
    """Apply exponential time-decay weighting to persisted MemoryEdge rows."""
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    lam = math.log(2.0) / max(1.0, half_life_days)
    scored: list[dict[str, Any]] = []
    for edge in edges:
        dt = edge.created_at
        if dt is None:
            age_days = 0.0
        else:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            age_days = max(0.0, (now - dt).total_seconds() / 86400.0)
        decay = math.exp(-lam * age_days)
        scored.append(
            {
                "edge_id": edge.id,
                "source": make_node_key(edge.source_type, edge.source_id),
                "target": make_node_key(edge.target_type, edge.target_id),
                "relation": edge.relation,
                "base_weight": edge.weight,
                "age_days": round(age_days, 2),
                "decayed_weight": round(edge.weight * decay, 4),
            }
        )
    scored.sort(key=lambda item: item["decayed_weight"], reverse=True)
    return scored


def audit_orphan_memory_edges(db: Session, repo_id: str) -> dict[str, Any]:
    """Check persisted MemoryEdge records for dangling session references or self-loops."""
    rows = list(db.execute(select(MemoryEdge).where(MemoryEdge.repo_id == repo_id)).scalars().all())
    session_ids = {s.id for s in db.execute(select(AgentSession).where(AgentSession.repo_id == repo_id)).scalars().all()}
    self_loops: list[str] = []
    missing_sessions: list[str] = []
    weak_edges: list[str] = []
    for row in rows:
        if row.source_type == row.target_type and row.source_id == row.target_id:
            self_loops.append(row.id)
        if row.session_id and row.session_id not in session_ids:
            missing_sessions.append(row.id)
        if row.weight < 0.1:
            weak_edges.append(row.id)
    return {
        "repo_id": repo_id,
        "total_edges": len(rows),
        "self_loop_ids": self_loops,
        "missing_session_edge_ids": missing_sessions,
        "weak_edge_ids": weak_edges,
        "healthy": not self_loops and not missing_sessions,
    }
