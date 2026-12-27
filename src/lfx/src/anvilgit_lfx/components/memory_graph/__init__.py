"""MemoryGraph components: Commit-bound agent memory graph nodes."""

NODES: tuple[str, ...] = ("session_link", "prompt_digest", "trace_attach", "edge_query", "lineage_walk", "rebase_carry", "prune_expired", "graph_export")
