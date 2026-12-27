"""SecretScan components: Secret regex and Shannon entropy scan nodes."""

NODES: tuple[str, ...] = ("entropy_calc", "token_pattern", "private_key_hit", "allowlist_check", "diff_scan", "history_scan", "mask_value", "scan_report")
