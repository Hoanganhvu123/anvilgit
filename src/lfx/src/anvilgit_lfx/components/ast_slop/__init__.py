"""AstSlop components: AST quality and dead-code slop detectors."""

NODES: tuple[str, ...] = ("empty_except", "unused_symbol", "stub_body", "broad_catch", "todo_density", "dup_block", "cyclomatic_cap", "slop_score")
