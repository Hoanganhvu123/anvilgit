"""Core StepFlowPipeline DAG runtime with checkpoints, retries, cancel propagation, dry-run, and telemetry."""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import threading
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

from anvilgit_stepflow.dag.engine import topological_layers
from anvilgit_stepflow.dag.graph import DagGraph
from anvilgit_stepflow.dag.layers import DagLayers
from anvilgit_stepflow.dag.serializer import DagSerializer
from anvilgit_stepflow.executor.cancel_token import ExecutorCancelToken
from anvilgit_stepflow.executor.checkpoints import ExecutorCheckpoints
from anvilgit_stepflow.executor.dry_run import ExecutorDryRun
from anvilgit_stepflow.executor.retry_policy import ExecutorRetryPolicy
from anvilgit_stepflow.executor.runner import ExecutorRunner


class ErrorPolicy(str, Enum):
    """Error handling mode governing downstream DAG execution after a step failure."""

    FAIL_FAST = "fail_fast"
    CONTINUE_ON_ERROR = "continue_on_error"
    ALLOW_PARTIAL = "allow_partial"


class PipelineCancelledError(RuntimeError):
    """Raised when execution observes a triggered cancellation token."""


def utc_iso_now() -> str:
    """Return current UTC ISO-8601 timestamp."""
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def compute_digest(payload: Any) -> str:
    """Compute canonical SHA-256 hex digest for JSON-compatible payload."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_hash_chain_digest(entries: list[dict[str, Any]], *, genesis: str = "0" * 64) -> dict[str, Any]:
    """Chain audit event payloads using iterative SHA-256 hashing."""
    prev = genesis
    chain: list[dict[str, Any]] = []
    for idx, entry in enumerate(entries):
        body = {"index": idx, "prev_hash": prev, "entry": entry}
        curr = compute_digest(body)
        chain.append({"index": idx, "prev_hash": prev, "hash": curr, "entry": copy.deepcopy(entry)})
        prev = curr
    return {"genesis": genesis, "head_hash": prev, "length": len(chain), "entries": chain}


class CancelToken:
    """Thread-safe cooperative cancellation token bridged to ExecutorCancelToken."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._reason = ""
        self._lock = threading.Lock()
        self._component = ExecutorCancelToken()

    def cancel(self, reason: str = "cancelled by caller") -> None:
        """Mark token cancelled with diagnostic reason."""
        with self._lock:
            if not self._event.is_set():
                self._reason = reason
                self._event.set()
                self._component.run({"cancelled": True, "reason": reason})

    @property
    def cancelled(self) -> bool:
        """Return True when cancellation has been requested."""
        return self._event.is_set()

    @property
    def reason(self) -> str:
        """Return recorded cancellation reason."""
        with self._lock:
            return self._reason

    def raise_if_cancelled(self) -> None:
        """Raise PipelineCancelledError if cancellation was triggered."""
        if self.cancelled:
            raise PipelineCancelledError(self.reason or "Pipeline cancelled")


@dataclass(frozen=True, slots=True)
class RetrySpec:
    """Deterministic exponential retry specification (simulated without sleeping)."""

    max_attempts: int = 1
    base_delay_ms: int = 100
    backoff_factor: float = 2.0
    max_delay_ms: int = 30_000
    jitter_seed: int = 0
    jitter_ratio: float = 0.0
    retryable_exceptions: tuple[type[BaseException], ...] = (RuntimeError, ValueError, TimeoutError, ConnectionError)

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if self.base_delay_ms < 0 or self.max_delay_ms < 0:
            raise ValueError("retry delays must be non-negative")
        if self.backoff_factor < 1.0:
            raise ValueError("backoff_factor must be >= 1.0")
        if not 0.0 <= self.jitter_ratio <= 0.5:
            raise ValueError("jitter_ratio must be in [0.0, 0.5]")

    def delay_for_retry(self, retry_index: int) -> int:
        """Return deterministic backoff delay in ms for 1-based retry_index."""
        raw = self.base_delay_ms * (self.backoff_factor ** max(0, retry_index - 1))
        capped = min(float(self.max_delay_ms), raw)
        if self.jitter_ratio > 0.0:
            digest = hashlib.sha256(f"{self.jitter_seed}:{retry_index}".encode("utf-8")).digest()
            unit = (int.from_bytes(digest[:4], "big") / 0xFFFFFFFF) * 2.0 - 1.0
            capped = max(0.0, capped * (1.0 + unit * self.jitter_ratio))
        return int(round(capped))

    def schedule(self) -> list[int]:
        """Return full simulated delay list between consecutive retry attempts."""
        return [self.delay_for_retry(idx) for idx in range(1, self.max_attempts)]


@dataclass(slots=True)
class StepNode:
    """Declarative DAG step binding a Python callable and optional StepFlow component."""

    step_id: str
    handler: Callable[[PipelineContext], dict[str, Any]]
    depends_on: tuple[str, ...] = ()
    component_ref: Any | None = None
    condition: Callable[[PipelineContext], bool] | None = None
    retry: RetrySpec = field(default_factory=RetrySpec)
    critical: bool = True
    estimated_duration_ms: int = 10
    tags: tuple[str, ...] = ()
    description: str = ""

    def __post_init__(self) -> None:
        if not self.step_id or not self.step_id.strip():
            raise ValueError("step_id cannot be empty")
        if len(set(self.depends_on)) != len(self.depends_on):
            raise ValueError(f"Duplicate dependency declared on step {self.step_id!r}")
        if self.step_id in self.depends_on:
            raise ValueError(f"Step {self.step_id!r} cannot depend on itself")


@dataclass(slots=True)
class StepOutcome:
    """Execution outcome recorded for a single StepNode."""

    step_id: str
    status: str
    attempts: int
    duration_ms: float
    retry_delays_ms: list[int] = field(default_factory=list)
    outputs: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    error_type: str | None = None
    component_receipt: dict[str, Any] | None = None
    started_at: str = ""
    finished_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize step outcome cleanly."""
        return {
            "step_id": self.step_id,
            "status": self.status,
            "attempts": self.attempts,
            "duration_ms": round(self.duration_ms, 3),
            "retry_delays_ms": list(self.retry_delays_ms),
            "outputs": copy.deepcopy(self.outputs),
            "error": self.error,
            "error_type": self.error_type,
            "component_receipt": copy.deepcopy(self.component_receipt),
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


class PipelineContext:
    """Mutable runtime state passed across ordered StepFlow DAG layers."""

    def __init__(
        self,
        *,
        run_id: str,
        pipeline_name: str,
        inputs: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.run_id = run_id
        self.pipeline_name = pipeline_name
        self.inputs: dict[str, Any] = copy.deepcopy(inputs or {})
        self.metadata: dict[str, Any] = copy.deepcopy(metadata or {})
        self.artifacts: dict[str, Any] = {}
        self.component_receipts: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []

    def get_input(self, key: str, default: Any = None) -> Any:
        """Read input field with default fallback."""
        return self.inputs.get(key, default)

    def put_artifact(self, key: str, value: Any) -> None:
        """Store named artifact produced by a pipeline step."""
        self.artifacts[key] = copy.deepcopy(value)

    def get_artifact(self, key: str, default: Any = None) -> Any:
        """Read named artifact produced by an upstream step."""
        return self.artifacts.get(key, default)

    def record_receipt(self, receipt: dict[str, Any]) -> None:
        """Append StepFlow component execution receipt."""
        self.component_receipts.append(copy.deepcopy(receipt))

    def record_event(self, event_type: str, step_id: str | None = None, **details: Any) -> None:
        """Append structured telemetry event to context."""
        self.events.append({
            "ts": utc_iso_now(),
            "event_type": event_type,
            "run_id": self.run_id,
            "step_id": step_id,
            "details": copy.deepcopy(details),
        })

    def snapshot_state(self) -> dict[str, Any]:
        """Export serializable artifact and receipt snapshot for checkpointing."""
        return {
            "run_id": self.run_id,
            "pipeline_name": self.pipeline_name,
            "artifacts": copy.deepcopy(self.artifacts),
            "component_receipts": copy.deepcopy(self.component_receipts),
            "metadata": copy.deepcopy(self.metadata),
        }

    def restore_state(self, snapshot: dict[str, Any]) -> None:
        """Restore context artifacts and receipts from a validated checkpoint."""
        self.artifacts = copy.deepcopy(snapshot.get("artifacts", {}))
        self.component_receipts = copy.deepcopy(snapshot.get("component_receipts", []))
        if isinstance(snapshot.get("metadata"), dict):
            self.metadata.update(copy.deepcopy(snapshot["metadata"]))


class CheckpointStore:
    """In-memory and JSON-serializable checkpoint store with SHA-256 tamper detection."""

    def __init__(self) -> None:
        self._records: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._component = ExecutorCheckpoints()

    def save(
        self,
        run_id: str,
        *,
        pipeline_name: str,
        layer_index: int,
        completed_steps: list[str],
        outcomes: dict[str, StepOutcome],
        context: PipelineContext,
    ) -> str:
        """Persist checkpoint snapshot and return its deterministic checkpoint_id."""
        payload = {
            "run_id": run_id,
            "pipeline_name": pipeline_name,
            "layer_index": layer_index,
            "completed_steps": sorted(completed_steps),
            "outcomes": {sid: oc.to_dict() for sid, oc in sorted(outcomes.items())},
            "context_state": context.snapshot_state(),
            "saved_at": utc_iso_now(),
        }
        digest = compute_digest(payload)
        checkpoint_id = f"cp-{run_id[:8]}-l{layer_index}-{digest[:8]}"
        entry = {"checkpoint_id": checkpoint_id, "sha256": digest, "payload": payload}
        self._records[run_id].append(entry)
        self._component.run({"run_id": run_id, "checkpoint_id": checkpoint_id, "layer_index": layer_index})
        return checkpoint_id

    def load(self, checkpoint_id: str) -> dict[str, Any]:
        """Load and integrity-verify a specific checkpoint by id."""
        for entries in self._records.values():
            for entry in entries:
                if entry["checkpoint_id"] == checkpoint_id:
                    actual = compute_digest(entry["payload"])
                    if actual != entry["sha256"]:
                        raise ValueError(f"Checkpoint integrity mismatch for {checkpoint_id}")
                    return copy.deepcopy(entry["payload"])
        raise KeyError(f"Unknown checkpoint_id: {checkpoint_id}")

    def latest(self, run_id: str) -> dict[str, Any] | None:
        """Return newest verified checkpoint payload for run_id or None."""
        entries = self._records.get(run_id)
        if not entries:
            return None
        return self.load(entries[-1]["checkpoint_id"])

    def list_checkpoints(self, run_id: str | None = None) -> list[str]:
        """List stored checkpoint ids filtered optionally by run_id."""
        if run_id is not None:
            return [e["checkpoint_id"] for e in self._records.get(run_id, [])]
        return [e["checkpoint_id"] for entries in self._records.values() for e in entries]

    def export_json(self) -> str:
        """Serialize all checkpoints into portable JSON."""
        return json.dumps(dict(self._records), sort_keys=True, separators=(",", ":"), default=str)

    def import_json(self, raw_json: str) -> int:
        """Import and integrity-verify checkpoints from JSON string."""
        parsed = json.loads(raw_json)
        if not isinstance(parsed, dict):
            raise ValueError("Checkpoint bundle must be a JSON object")
        imported = 0
        for run_id, entries in parsed.items():
            for entry in entries:
                expected = entry.get("sha256")
                payload = entry.get("payload")
                if not isinstance(payload, dict) or compute_digest(payload) != expected:
                    raise ValueError(f"Corrupt checkpoint while importing run {run_id}")
                self._records[run_id].append(copy.deepcopy(entry))
                imported += 1
        return imported


@dataclass(slots=True)
class PipelineSpec:
    """Validated declarative DAG specification for a StepFlow pipeline."""

    name: str
    nodes: tuple[StepNode, ...]
    version: str = "1.0.0"
    error_policy: ErrorPolicy = ErrorPolicy.FAIL_FAST
    description: str = ""

    def node_map(self) -> dict[str, StepNode]:
        """Return mapping from step_id to StepNode ensuring uniqueness."""
        mapping: dict[str, StepNode] = {}
        for node in self.nodes:
            if node.step_id in mapping:
                raise ValueError(f"Duplicate step_id in pipeline {self.name!r}: {node.step_id!r}")
            mapping[node.step_id] = node
        return mapping

    def edges(self) -> list[tuple[str, str]]:
        """Return directed (parent, child) dependency edges."""
        return [(dep, node.step_id) for node in self.nodes for dep in node.depends_on]

    def execution_layers(self) -> list[list[str]]:
        """Validate DAG acyclicity and compute parallelizable topological layers."""
        node_ids = [n.step_id for n in self.nodes]
        return topological_layers(node_ids, self.edges())

    def upstream_of(self, step_id: str) -> set[str]:
        """Return all transitive upstream dependency step ids."""
        nmap = self.node_map()
        if step_id not in nmap:
            raise KeyError(f"Unknown step: {step_id}")
        seen: set[str] = set()
        stack = list(nmap[step_id].depends_on)
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(nmap[cur].depends_on)
        return seen

    def downstream_of(self, step_id: str) -> set[str]:
        """Return all transitive downstream dependent step ids."""
        nmap = self.node_map()
        if step_id not in nmap:
            raise KeyError(f"Unknown step: {step_id}")
        children: dict[str, list[str]] = defaultdict(list)
        for src, dst in self.edges():
            children[src].append(dst)
        seen: set[str] = set()
        queue = deque(children.get(step_id, []))
        while queue:
            cur = queue.popleft()
            if cur in seen:
                continue
            seen.add(cur)
            queue.extend(children.get(cur, []))
        return seen

    def to_dict(self) -> dict[str, Any]:
        """Export serializable topology summary."""
        return {
            "name": self.name,
            "version": self.version,
            "error_policy": self.error_policy.value,
            "layers": self.execution_layers(),
            "edges": [list(e) for e in self.edges()],
            "node_count": len(self.nodes),
            "description": self.description,
        }


@dataclass(slots=True)
class PipelineResult:
    """Comprehensive execution report returned by StepFlowPipeline.run."""

    run_id: str
    pipeline_name: str
    status: str
    dry_run: bool
    layers: list[list[str]]
    outcomes: dict[str, StepOutcome]
    artifacts: dict[str, Any]
    component_receipts: list[dict[str, Any]]
    audit_chain_digest: str
    total_duration_ms: float
    checkpoint_ids: list[str] = field(default_factory=list)
    resumed_from_checkpoint: str | None = None
    telemetry_events: list[dict[str, Any]] = field(default_factory=list)

    @property
    def succeeded_steps(self) -> list[str]:
        """Return sorted step ids that succeeded."""
        return sorted(sid for sid, oc in self.outcomes.items() if oc.status == "succeeded")

    @property
    def failed_steps(self) -> list[str]:
        """Return sorted step ids that failed."""
        return sorted(sid for sid, oc in self.outcomes.items() if oc.status == "failed")

    @property
    def skipped_steps(self) -> list[str]:
        """Return sorted step ids that were skipped."""
        return sorted(sid for sid, oc in self.outcomes.items() if oc.status == "skipped")

    def to_dict(self) -> dict[str, Any]:
        """Serialize complete pipeline execution report."""
        return {
            "run_id": self.run_id,
            "pipeline_name": self.pipeline_name,
            "status": self.status,
            "dry_run": self.dry_run,
            "layers": self.layers,
            "succeeded_steps": self.succeeded_steps,
            "failed_steps": self.failed_steps,
            "skipped_steps": self.skipped_steps,
            "outcomes": {sid: oc.to_dict() for sid, oc in sorted(self.outcomes.items())},
            "artifacts": copy.deepcopy(self.artifacts),
            "component_receipts": copy.deepcopy(self.component_receipts),
            "audit_chain_digest": self.audit_chain_digest,
            "total_duration_ms": round(self.total_duration_ms, 3),
            "checkpoint_ids": list(self.checkpoint_ids),
            "resumed_from_checkpoint": self.resumed_from_checkpoint,
            "telemetry_event_count": len(self.telemetry_events),
        }


class StepFlowPipeline:
    """Executes validated PipelineSpec DAGs with checkpoints, retries, cancel, and dry-run support."""

    def __init__(
        self,
        spec: PipelineSpec,
        *,
        checkpoint_store: CheckpointStore | None = None,
        on_step_start: Callable[[str, PipelineContext], None] | None = None,
        on_step_complete: Callable[[StepOutcome, PipelineContext], None] | None = None,
        on_error: Callable[[str, BaseException, PipelineContext], None] | None = None,
    ) -> None:
        self.spec = spec
        self.checkpoint_store = checkpoint_store or CheckpointStore()
        self.on_step_start = on_step_start
        self.on_step_complete = on_step_complete
        self.on_error = on_error
        self._runner = ExecutorRunner()
        self._dry_run_comp = ExecutorDryRun()
        self._retry_comp = ExecutorRetryPolicy()
        self._graph_comp = DagGraph()
        self._layers_comp = DagLayers()
        self._serializer_comp = DagSerializer()

    def plan(self) -> dict[str, Any]:
        """Compute validated execution plan without running any step handlers."""
        layers = self.spec.execution_layers()
        nmap = self.spec.node_map()
        total_est = sum(max(n.estimated_duration_ms for n in (nmap[sid] for sid in layer)) for layer in layers)
        return {
            "pipeline": self.spec.name,
            "version": self.spec.version,
            "error_policy": self.spec.error_policy.value,
            "layers": layers,
            "critical_estimate_ms": total_est,
            "steps": [
                {"step_id": sid, "depends_on": list(nmap[sid].depends_on), "critical": nmap[sid].critical, "max_attempts": nmap[sid].retry.max_attempts}
                for layer in layers
                for sid in layer
            ],
        }

    def run(
        self,
        inputs: dict[str, Any] | None = None,
        *,
        run_id: str | None = None,
        dry_run: bool = False,
        cancel_token: CancelToken | None = None,
        resume_from: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> PipelineResult:
        """Execute pipeline layers deterministically returning full PipelineResult."""
        t0 = time.perf_counter()
        rid = run_id or uuid.uuid4().hex[:16]
        layers = self.spec.execution_layers()
        nmap = self.spec.node_map()
        ctx = PipelineContext(run_id=rid, pipeline_name=self.spec.name, inputs=inputs, metadata=metadata)
        outcomes: dict[str, StepOutcome] = {}
        checkpoint_ids: list[str] = []
        prior_completed: set[str] = set()

        ctx.record_receipt(self._graph_comp.run({"pipeline": self.spec.name, "node_count": len(nmap)}))
        ctx.record_receipt(self._layers_comp.run({"layer_count": len(layers)}))
        ctx.record_receipt(self._runner.run({"run_id": rid, "dry_run": dry_run, "pipeline": self.spec.name}))
        ctx.record_receipt(self._serializer_comp.run({"edges": len(self.spec.edges())}))
        if dry_run:
            ctx.record_receipt(self._dry_run_comp.run({"pipeline": self.spec.name, "planned_steps": len(nmap)}))

        if resume_from is not None:
            cp_payload = self.checkpoint_store.load(resume_from)
            if cp_payload.get("pipeline_name") != self.spec.name:
                raise ValueError("Checkpoint pipeline_name does not match this pipeline")
            ctx.restore_state(cp_payload["context_state"])
            prior_completed = set(cp_payload.get("completed_steps", []))
            for sid, raw_oc in cp_payload.get("outcomes", {}).items():
                if sid in prior_completed:
                    outcomes[sid] = StepOutcome(
                        step_id=raw_oc["step_id"],
                        status=raw_oc["status"],
                        attempts=raw_oc["attempts"],
                        duration_ms=raw_oc["duration_ms"],
                        retry_delays_ms=list(raw_oc.get("retry_delays_ms", [])),
                        outputs=copy.deepcopy(raw_oc.get("outputs", {})),
                        component_receipt=copy.deepcopy(raw_oc.get("component_receipt")),
                        started_at=raw_oc.get("started_at", ""),
                        finished_at=raw_oc.get("finished_at", ""),
                    )
            ctx.record_event("resumed", checkpoint_id=resume_from, completed=sorted(prior_completed))

        failed_critical = False
        failed_any: set[str] = set()
        cancelled = False

        for layer_idx, layer in enumerate(layers):
            for step_id in layer:
                if step_id in prior_completed:
                    continue
                node = nmap[step_id]
                if cancel_token is not None and cancel_token.cancelled:
                    cancelled = True
                    oc = StepOutcome(step_id=step_id, status="cancelled", attempts=0, duration_ms=0.0, error=cancel_token.reason)
                    outcomes[step_id] = oc
                    ctx.record_event("step_cancelled", step_id=step_id, reason=cancel_token.reason)
                    continue
                upstream_failed = any(dep in failed_any for dep in node.depends_on)
                if failed_critical and self.spec.error_policy == ErrorPolicy.FAIL_FAST:
                    outcomes[step_id] = StepOutcome(step_id=step_id, status="skipped", attempts=0, duration_ms=0.0, error="upstream fail_fast abort")
                    ctx.record_event("step_skipped", step_id=step_id, reason="fail_fast")
                    continue
                if upstream_failed and self.spec.error_policy != ErrorPolicy.CONTINUE_ON_ERROR:
                    outcomes[step_id] = StepOutcome(step_id=step_id, status="skipped", attempts=0, duration_ms=0.0, error="upstream dependency failed")
                    ctx.record_event("step_skipped", step_id=step_id, reason="upstream_failed")
                    continue
                if dry_run:
                    receipt = node.component_ref.run({"step_id": step_id, "dry_run": True}) if node.component_ref is not None else None
                    if receipt is not None:
                        ctx.record_receipt(receipt)
                    oc = StepOutcome(step_id=step_id, status="dry_run", attempts=0, duration_ms=0.0, outputs={"planned": True}, component_receipt=receipt)
                    outcomes[step_id] = oc
                    ctx.record_event("step_dry_run", step_id=step_id)
                    continue
                if node.condition is not None and not node.condition(ctx):
                    outcomes[step_id] = StepOutcome(step_id=step_id, status="skipped", attempts=0, duration_ms=0.0, outputs={"reason": "condition_false"})
                    ctx.record_event("step_skipped", step_id=step_id, reason="condition_false")
                    continue
                oc = self._execute_node(node, ctx, cancel_token)
                outcomes[step_id] = oc
                if oc.status == "cancelled":
                    cancelled = True
                elif oc.status == "failed":
                    failed_any.add(step_id)
                    if node.critical:
                        failed_critical = True
            if not dry_run and not cancelled:
                done_now = [sid for sid, oc in outcomes.items() if oc.status == "succeeded"]
                cp_id = self.checkpoint_store.save(
                    rid,
                    pipeline_name=self.spec.name,
                    layer_index=layer_idx,
                    completed_steps=done_now,
                    outcomes=outcomes,
                    context=ctx,
                )
                checkpoint_ids.append(cp_id)

        if dry_run:
            final_status = "dry_run"
        elif cancelled:
            final_status = "cancelled"
        elif failed_any:
            final_status = "partial" if self.spec.error_policy == ErrorPolicy.ALLOW_PARTIAL and not failed_critical else "failed"
        else:
            final_status = "succeeded"

        audit_entries = [{"step_id": sid, "status": outcomes[sid].status, "attempts": outcomes[sid].attempts, "error": outcomes[sid].error} for layer in layers for sid in layer if sid in outcomes]
        chain = build_hash_chain_digest(audit_entries)
        total_ms = (time.perf_counter() - t0) * 1000.0
        return PipelineResult(
            run_id=rid,
            pipeline_name=self.spec.name,
            status=final_status,
            dry_run=dry_run,
            layers=layers,
            outcomes=outcomes,
            artifacts=copy.deepcopy(ctx.artifacts),
            component_receipts=copy.deepcopy(ctx.component_receipts),
            audit_chain_digest=chain["head_hash"],
            total_duration_ms=total_ms,
            checkpoint_ids=checkpoint_ids,
            resumed_from_checkpoint=resume_from,
            telemetry_events=copy.deepcopy(ctx.events),
        )

    def _execute_node(self, node: StepNode, ctx: PipelineContext, cancel_token: CancelToken | None) -> StepOutcome:
        started_at = utc_iso_now()
        step_t0 = time.perf_counter()
        if self.on_step_start is not None:
            self.on_step_start(node.step_id, ctx)
        ctx.record_event("step_start", step_id=node.step_id)
        retry_delays: list[int] = []
        last_exc: BaseException | None = None
        for attempt in range(1, node.retry.max_attempts + 1):
            if cancel_token is not None and cancel_token.cancelled:
                return StepOutcome(step_id=node.step_id, status="cancelled", attempts=attempt - 1, duration_ms=(time.perf_counter() - step_t0) * 1000.0, retry_delays_ms=retry_delays, error=cancel_token.reason, started_at=started_at, finished_at=utc_iso_now())
            try:
                outputs = node.handler(ctx)
                if not isinstance(outputs, dict):
                    outputs = {"result": outputs}
                receipt = None
                if node.component_ref is not None:
                    receipt = node.component_ref.run({"step_id": node.step_id, "run_id": ctx.run_id, "attempt": attempt, "keys": sorted(outputs.keys())})
                    ctx.record_receipt(receipt)
                duration = (time.perf_counter() - step_t0) * 1000.0
                oc = StepOutcome(step_id=node.step_id, status="succeeded", attempts=attempt, duration_ms=duration, retry_delays_ms=retry_delays, outputs=outputs, component_receipt=receipt, started_at=started_at, finished_at=utc_iso_now())
                ctx.record_event("step_succeeded", step_id=node.step_id, attempt=attempt)
                if self.on_step_complete is not None:
                    self.on_step_complete(oc, ctx)
                return oc
            except PipelineCancelledError as exc:
                return StepOutcome(step_id=node.step_id, status="cancelled", attempts=attempt, duration_ms=(time.perf_counter() - step_t0) * 1000.0, retry_delays_ms=retry_delays, error=str(exc), error_type=type(exc).__name__, started_at=started_at, finished_at=utc_iso_now())
            except node.retry.retryable_exceptions as exc:
                last_exc = exc
                if attempt < node.retry.max_attempts:
                    delay_ms = node.retry.delay_for_retry(attempt)
                    retry_delays.append(delay_ms)
                    ctx.record_receipt(self._retry_comp.run({"step_id": node.step_id, "attempt": attempt, "delay_ms": delay_ms}))
                    ctx.record_event("step_retry", step_id=node.step_id, attempt=attempt, delay_ms=delay_ms, error=str(exc))
                    continue
                break
            except Exception as exc:
                last_exc = exc
                break
        duration = (time.perf_counter() - step_t0) * 1000.0
        if last_exc is not None and self.on_error is not None:
            self.on_error(node.step_id, last_exc, ctx)
        oc = StepOutcome(
            step_id=node.step_id,
            status="failed",
            attempts=min(node.retry.max_attempts, len(retry_delays) + 1),
            duration_ms=duration,
            retry_delays_ms=retry_delays,
            error=str(last_exc) if last_exc else "unknown error",
            error_type=type(last_exc).__name__ if last_exc else "Error",
            started_at=started_at,
            finished_at=utc_iso_now(),
        )
        ctx.record_event("step_failed", step_id=node.step_id, error=oc.error, attempts=oc.attempts)
        if self.on_step_complete is not None:
            self.on_step_complete(oc, ctx)
        return oc
