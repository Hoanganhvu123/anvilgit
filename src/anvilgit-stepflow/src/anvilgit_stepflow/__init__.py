"""AnvilGit StepFlow package facade exporting DAG primitives and flagship pipelines."""

from __future__ import annotations

from anvilgit_stepflow.dag.engine import topological_layers

__version__ = "2.0.0"
from anvilgit_stepflow.pipelines import (
    CancelToken,
    CheckpointStore,
    ErrorPolicy,
    PipelineContext,
    PipelineResult,
    PipelineSpec,
    RetrySpec,
    StepFlowPipeline,
    StepNode,
    StepOutcome,
    build_mirror_sync_pipeline,
    build_selective_ci_pipeline,
    build_speculative_bisect_pipeline,
    build_tamper_audit_pipeline,
    build_trail_eval_pipeline,
    run_mirror_sync,
    run_selective_ci,
    run_speculative_bisect,
    run_tamper_audit,
    run_trail_eval,
)

__all__ = [
    "__version__",
    "CancelToken",
    "CheckpointStore",
    "ErrorPolicy",
    "PipelineContext",
    "PipelineResult",
    "PipelineSpec",
    "RetrySpec",
    "StepFlowPipeline",
    "StepNode",
    "StepOutcome",
    "build_mirror_sync_pipeline",
    "build_selective_ci_pipeline",
    "build_speculative_bisect_pipeline",
    "build_tamper_audit_pipeline",
    "build_trail_eval_pipeline",
    "run_mirror_sync",
    "run_selective_ci",
    "run_speculative_bisect",
    "run_tamper_audit",
    "run_trail_eval",
    "topological_layers",
]
