"""AuditChain components: SHA-256 hash-chained audit ledger nodes."""

NODES: tuple[str, ...] = ("event_build", "chain_append", "chain_verify", "tamper_locate", "merkle_root", "export_bundle", "retention_plan", "ledger_stats")
