"""Runners components: Ephemeral CI runner leasing and health nodes."""

NODES: tuple[str, ...] = ("lease_acquire", "lease_release", "heartbeat_send", "drain_runner", "quota_check", "sandbox_boot", "log_stream", "runner_probe")
