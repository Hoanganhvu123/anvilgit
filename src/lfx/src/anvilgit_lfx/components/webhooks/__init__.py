"""Webhooks components: SSRF-hardened HMAC webhook nodes."""

NODES: tuple[str, ...] = ("ssrf_screen", "hmac_sign", "hmac_verify", "header_build", "retry_delay", "dlq_route", "event_filter", "delivery_log")
