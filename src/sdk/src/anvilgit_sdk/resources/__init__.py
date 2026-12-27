"""Typed synchronous resource clients for AnvilGit v1 core REST endpoints."""

from .audit_logs import (
    AuditCheckpoint,
    AuditLogEntry,
    AuditLogsResource,
    ChainVerificationReport,
    ImmutableAuditLogError,
)
from .base import (
    AsyncTypedBridge,
    BaseSyncResource,
    BulkOperationReport,
    ExportArtifact,
    FilterBuilder,
    RequestRecorder,
    RequestTrace,
    ValidationReport,
)
from .bisect_runs import BisectRunRecord, BisectRunsResource, BisectStepEntry
from .branches import BranchComparison, BranchesResource, BranchRecord, FastForwardPlan
from .commits import ChurnHeatmapEntry, CommitRecordModel, CommitsResource, SignatureAuditSummary
from .merge_queue import MergeQueueResource, PositionEtaReport, QueueItemRecord
from .mirrors import MirrorRecord, MirrorsResource, RefSyncDeltaPlan
from .packages import DependencyRequirement, PackageRecordModel, PackagesResource, PackageVersionEntry
from .pipelines import PipelineRunRecord, PipelinesResource
from .repositories import (
    CloneDescriptor,
    DiskUsageReport,
    ObjectVerificationResult,
    RepoCreateSpec,
    RepositoriesResource,
    RepositoryRecord,
)
from .runners import (
    JobPlacementSpec,
    PlacementCandidateScore,
    PoolCapacitySummary,
    RunnerCapacityProfile,
    RunnerRecord,
    RunnersResource,
)
from .stacks import DiffStackRecord, StackHealthReport, StackLayerSummary, StacksResource
from .tamper_findings import TamperFindingRecord, TamperFindingsResource, TamperRiskDigest
from .trails import AgentTrailDetail, TrailEvaluationVerdict, TrailsResource
from .webhooks import (
    SecretRotationWindow,
    WebhookDeliveryRecord,
    WebhookRecord,
    WebhookSlaSummary,
    WebhooksResource,
)
from .worktrees import ConflictCheckReport, WorktreeLease, WorktreesResource

__all__ = [
    "AgentTrailDetail",
    "AsyncTypedBridge",
    "AuditCheckpoint",
    "AuditLogEntry",
    "AuditLogsResource",
    "BaseSyncResource",
    "BisectRunRecord",
    "BisectRunsResource",
    "BisectStepEntry",
    "BranchComparison",
    "BranchRecord",
    "BranchesResource",
    "BulkOperationReport",
    "ChainVerificationReport",
    "ChurnHeatmapEntry",
    "CloneDescriptor",
    "CommitRecordModel",
    "CommitsResource",
    "ConflictCheckReport",
    "DependencyRequirement",
    "DiffStackRecord",
    "DiskUsageReport",
    "ExportArtifact",
    "FastForwardPlan",
    "FilterBuilder",
    "ImmutableAuditLogError",
    "JobPlacementSpec",
    "MergeQueueResource",
    "MirrorRecord",
    "MirrorsResource",
    "ObjectVerificationResult",
    "PackageRecordModel",
    "PackageVersionEntry",
    "PackagesResource",
    "PipelineRunRecord",
    "PipelinesResource",
    "PlacementCandidateScore",
    "PoolCapacitySummary",
    "PositionEtaReport",
    "QueueItemRecord",
    "RefSyncDeltaPlan",
    "RepoCreateSpec",
    "RepositoriesResource",
    "RepositoryRecord",
    "RequestRecorder",
    "RequestTrace",
    "RunnerCapacityProfile",
    "RunnerRecord",
    "RunnersResource",
    "SecretRotationWindow",
    "SignatureAuditSummary",
    "StackHealthReport",
    "StackLayerSummary",
    "StacksResource",
    "TamperFindingRecord",
    "TamperFindingsResource",
    "TamperRiskDigest",
    "TrailEvaluationVerdict",
    "TrailsResource",
    "ValidationReport",
    "WebhookDeliveryRecord",
    "WebhookRecord",
    "WebhookSlaSummary",
    "WebhooksResource",
    "WorktreeLease",
    "WorktreesResource",
]
