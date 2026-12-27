"""Worktrees components: Parallel agent worktree lifecycle nodes."""

NODES: tuple[str, ...] = ("worktree_create", "worktree_lock", "worktree_unlock", "worktree_status", "worktree_prune", "lease_renew", "conflict_probe", "stale_reap")
