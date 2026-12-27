"""CiDag components: Selective DAG pipeline compilation nodes."""

NODES: tuple[str, ...] = ("parse_spec", "select_tier", "build_edges", "matrix_expand", "cache_key", "stage_gate", "artifact_pass", "dag_summary")
