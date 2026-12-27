"""MergeQueue components: Speculative batch merge queue nodes."""

NODES: tuple[str, ...] = ("enqueue_trail", "build_batch", "assign_lane", "promote_ff", "eject_item", "priority_sort", "queue_pause", "lane_status")
