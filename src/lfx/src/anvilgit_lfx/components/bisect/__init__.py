"""Bisect components: Deterministic binary bisection nodes."""

NODES: tuple[str, ...] = ("split_batch", "pick_midpoint", "test_left", "test_right", "isolate_culprit", "emit_trace", "reset_bisect", "bisect_summary")
