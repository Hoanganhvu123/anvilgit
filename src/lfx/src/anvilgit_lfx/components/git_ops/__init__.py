"""GitOps components: Bare repository and ref manipulation nodes."""

NODES: tuple[str, ...] = ("repo_init", "ref_lookup", "commit_read", "tree_walk", "blob_fetch", "tag_create", "branch_diff", "gc_trigger")
