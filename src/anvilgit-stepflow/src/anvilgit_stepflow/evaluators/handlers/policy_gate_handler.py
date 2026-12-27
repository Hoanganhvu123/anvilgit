"""Handler wrapper for `evaluators.policy_gate`."""

from __future__ import annotations

from ..policy_gate import EvaluatorsPolicyGate


def handle_evaluators_policy_gate(context: dict[str, object] | None = None) -> dict[str, object]:
    """Invoke `EvaluatorsPolicyGate` with the provided execution context."""
    return EvaluatorsPolicyGate().run(context)
