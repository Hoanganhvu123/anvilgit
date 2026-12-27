"""Typed synchronous resource clients for AnvilGit v1 core REST endpoints."""

from .agent_flows import (
    AgentFlowRunRecord,
    AgentFlowsResource,
    FlowBudgetEvaluation,
    FlowCheckpointEntry,
)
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
from .community import (
    CommunityResource,
    DiscussionModel,
    ReleaseModel,
    RepoForkModel,
    RepoStarModel,
)
from .eval_hub import AgentCardModel, EvalHubResource, LeaderboardEntryModel
from .github_actions import ActionRunModel, ActionWorkflowModel, GitHubActionsResource
from .gitlab_ci import (
    CiDagStageSummary,
    CiLintReport,
    GitLabCiConfigRecord,
    GitLabCiResource,
)
from .issues import (
    EpicRecordModel,
    IssueBoardRecord,
    IssueRecord,
    IssuesResource,
    MilestoneRecordModel,
)
from .lfs import LfsAndSshResource, LfsLockModel, LfsObjectModel, SshKeyModel
from .merge_queue import MergeQueueResource, PositionEtaReport, QueueItemRecord
from .merge_trains import (
    MergeTrainCarRecord,
    MergeTrainsResource,
    TrainCascadePlan,
    TrainChainSnapshot,
)
from .mirrors import MirrorRecord, MirrorsResource, RefSyncDeltaPlan
from .packages import DependencyRequirement, PackageRecordModel, PackagesResource, PackageVersionEntry
from .pipelines import PipelineRunRecord, PipelinesResource
from .pull_requests import PrQuorumVerdict, PrReviewPlan, PullRequestModel, PullRequestsResource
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
from .wiki_snippets import (
    CodeSnippetRecord,
    ContainerHelmArtifactRecord,
    WikiPageRecord,
    WikiSnippetsResource,
)
from .worktrees import ConflictCheckReport, WorktreeLease, WorktreesResource

__all__ = [
    "ActionRunModel",
    "ActionWorkflowModel",
    "AgentCardModel",
    "AgentFlowRunRecord",
    "AgentFlowsResource",
    "CommunityResource",
    "DiscussionModel",
    "EvalHubResource",
    "GitHubActionsResource",
    "LeaderboardEntryModel",
    "LfsAndSshResource",
    "LfsLockModel",
    "LfsObjectModel",
    "PrQuorumVerdict",
    "PrReviewPlan",
    "PullRequestModel",
    "PullRequestsResource",
    "ReleaseModel",
    "RepoForkModel",
    "RepoStarModel",
    "SshKeyModel",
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
    "CiDagStageSummary",
    "CiLintReport",
    "CloneDescriptor",
    "CodeSnippetRecord",
    "CommitRecordModel",
    "CommitsResource",
    "ConflictCheckReport",
    "ContainerHelmArtifactRecord",
    "DependencyRequirement",
    "DiffStackRecord",
    "DiskUsageReport",
    "EpicRecordModel",
    "ExportArtifact",
    "FastForwardPlan",
    "FilterBuilder",
    "FlowBudgetEvaluation",
    "FlowCheckpointEntry",
    "GitLabCiConfigRecord",
    "GitLabCiResource",
    "ImmutableAuditLogError",
    "IssueBoardRecord",
    "IssueRecord",
    "IssuesResource",
    "JobPlacementSpec",
    "MergeQueueResource",
    "MergeTrainCarRecord",
    "MergeTrainsResource",
    "MilestoneRecordModel",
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
    "WikiPageRecord",
    "WikiSnippetsResource",
    "TrainCascadePlan",
    "TrainChainSnapshot",
    "WorktreeLease",
    "WorktreesResource",
]
