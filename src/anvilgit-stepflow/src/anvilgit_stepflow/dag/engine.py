"""Pure-Python DAG validation and topological ordering for AnvilGit StepFlow."""

from __future__ import annotations

from collections import deque


def topological_layers(nodes: list[str], edges: list[tuple[str, str]]) -> list[list[str]]:
    """Return parallelizable topological execution layers or raise ValueError on cycle."""
    node_set = set(nodes)
    indegree: dict[str, int] = {n: 0 for n in nodes}
    children: dict[str, list[str]] = {n: [] for n in nodes}

    for src, dst in edges:
        if src not in node_set or dst not in node_set:
            raise ValueError(f"Edge references unknown node: {src} -> {dst}")
        children[src].append(dst)
        indegree[dst] += 1

    queue: deque[str] = deque(sorted(n for n, deg in indegree.items() if deg == 0))
    layers: list[list[str]] = []
    visited = 0

    while queue:
        level = list(queue)
        queue.clear()
        layers.append(level)
        visited += len(level)
        next_ready: list[str] = []
        for node in level:
            for child in children[node]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    next_ready.append(child)
        for node in sorted(next_ready):
            queue.append(node)

    if visited != len(node_set):
        raise ValueError("Cycle detected in StepFlow DAG")
    return layers
