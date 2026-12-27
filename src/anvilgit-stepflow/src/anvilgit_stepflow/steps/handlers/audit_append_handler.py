"""Handler wrapper for `steps.audit_append`."""

from __future__ import annotations

from ..audit_append import StepsAuditAppend


def handle_steps_audit_append(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `StepsAuditAppend` with the provided execution context."""
    return StepsAuditAppend().run(context)
