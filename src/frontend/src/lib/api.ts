export const DOMAIN_STATUS_ENUMS = {
  trail_status: ["open", "evaluating", "approved", "blocked", "queued", "merged", "closed"],
  gate_decision: ["pending", "pass", "warn", "fail", "waived"],
  radius_tier: ["low", "medium", "high", "critical"],
  waiver_status: ["pending", "approved", "rejected", "expired"],
  stack_status: ["draft", "active", "ci_running", "queued", "merged", "abandoned"],
  batch_status: ["queued", "running", "bisecting", "merged", "failed", "partial"],
  queue_item_status: ["waiting", "batched", "bisecting", "merged", "ejected", "cancelled"],
  bisect_status: ["running", "culprit_found", "inconclusive", "aborted"],
  conflict_status: ["unresolved", "auto_resolved", "manual_resolved", "waived"],
  pipeline_status: ["queued", "running", "passed", "failed", "cancelled", "skipped"],
  runner_status: ["online", "busy", "draining", "offline"],
  mirror_direction: ["pull", "push", "bidirectional"],
  mirror_status: ["synced", "syncing", "lagging", "error", "paused"],
  finding_severity: ["low", "medium", "high", "critical"],
  finding_status: ["open", "acknowledged", "resolved", "false_positive"],
  delivery_status: ["delivered", "retrying", "failed", "blocked_ssrf"],
  worktree_status: ["active", "locked", "stale", "removed"],
  role_name: ["viewer", "developer", "reviewer", "maintainer", "admin"],
  ecosystem: ["pypi", "npm", "oci", "cargo", "generic"],
} as const;

export const GITLAB_STATUS_ENUMS = {
  epic_status: ["open", "in_progress", "blocked", "closed"],
  milestone_state: ["active", "closed", "planned"],
  issue_type: ["issue", "incident", "task", "test_case", "objective"],
  issue_state: ["opened", "in_progress", "in_review", "blocked", "closed"],
  issue_priority: ["low", "medium", "high", "critical"],
  merge_train_status: ["waiting", "rebasing", "running", "merged", "ejected", "cancelled"],
  ci_validation_status: ["valid", "warning", "invalid", "blocked_ssrf"],
  wiki_format: ["markdown", "rdoc", "asciidoc", "org"],
  snippet_visibility: ["private", "internal", "public"],
  artifact_kind: ["oci_image", "helm_chart", "sbom_bundle", "cosign_sig"],
  artifact_signature_status: ["unsigned", "cosign_verified", "cosign_failed", "kms_signed"],
  agent_flow_stage: ["issue", "plan", "worktree", "patch", "trail_gate", "merge_train", "completed"],
  agent_flow_status: ["queued", "running", "paused", "completed", "failed", "rolled_back", "cancelled"],
} as const;

export const GITHUB_AI_STATUS_ENUMS = {
  pr_state: ["draft", "open", "in_review", "approved", "changes_requested", "queued", "merged", "closed"],
  pr_review_decision: ["pending", "approved", "changes_requested", "dismissed"],
  pr_merge_method: ["squash", "merge_commit", "rebase", "merge_train"],
  fork_sync_status: ["in_sync", "behind", "ahead", "diverged", "conflict"],
  release_status: ["draft", "prerelease", "published", "yanked", "archived"],
  discussion_category: ["q_and_a", "ideas", "announcements", "rfc", "agent_evals", "general"],
  discussion_state: ["open", "answered", "locked", "closed"],
  lfs_object_state: ["pending", "uploading", "verified", "corrupt", "deleted"],
  lfs_lock_state: ["active", "released", "force_unlocked", "expired"],
  gha_validation_status: ["valid", "warning", "invalid", "blocked_ssrf"],
  gha_run_status: ["queued", "in_progress", "completed", "cancelled", "waiting"],
  gha_run_conclusion: ["pending", "success", "failure", "cancelled", "skipped", "timed_out"],
  ssh_key_type: ["ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521"],
  ssh_key_state: ["active", "revoked", "expired", "pending_verify"],
  readiness_grade: ["A+", "A", "B", "C", "D", "F"],
  leaderboard_verification: ["pending", "verified", "flagged", "disqualified"],
} as const;

export type GitHubAiEnumKey = keyof typeof GITHUB_AI_STATUS_ENUMS;
export type PrState = (typeof GITHUB_AI_STATUS_ENUMS.pr_state)[number];
export type PrReviewDecision = (typeof GITHUB_AI_STATUS_ENUMS.pr_review_decision)[number];
export type PrMergeMethod = (typeof GITHUB_AI_STATUS_ENUMS.pr_merge_method)[number];
export type ForkSyncStatus = (typeof GITHUB_AI_STATUS_ENUMS.fork_sync_status)[number];
export type ReleaseStatus = (typeof GITHUB_AI_STATUS_ENUMS.release_status)[number];
export type DiscussionCategory = (typeof GITHUB_AI_STATUS_ENUMS.discussion_category)[number];
export type DiscussionState = (typeof GITHUB_AI_STATUS_ENUMS.discussion_state)[number];
export type LfsObjectState = (typeof GITHUB_AI_STATUS_ENUMS.lfs_object_state)[number];
export type LfsLockState = (typeof GITHUB_AI_STATUS_ENUMS.lfs_lock_state)[number];
export type GhaValidationStatus = (typeof GITHUB_AI_STATUS_ENUMS.gha_validation_status)[number];
export type GhaRunStatus = (typeof GITHUB_AI_STATUS_ENUMS.gha_run_status)[number];
export type GhaRunConclusion = (typeof GITHUB_AI_STATUS_ENUMS.gha_run_conclusion)[number];
export type SshKeyType = (typeof GITHUB_AI_STATUS_ENUMS.ssh_key_type)[number];
export type SshKeyState = (typeof GITHUB_AI_STATUS_ENUMS.ssh_key_state)[number];
export type ReadinessGrade = (typeof GITHUB_AI_STATUS_ENUMS.readiness_grade)[number];
export type LeaderboardVerification = (typeof GITHUB_AI_STATUS_ENUMS.leaderboard_verification)[number];

export type GitLabEnumKey = keyof typeof GITLAB_STATUS_ENUMS;
export type EpicStatus = (typeof GITLAB_STATUS_ENUMS.epic_status)[number];
export type MilestoneState = (typeof GITLAB_STATUS_ENUMS.milestone_state)[number];
export type IssueType = (typeof GITLAB_STATUS_ENUMS.issue_type)[number];
export type IssueState = (typeof GITLAB_STATUS_ENUMS.issue_state)[number];
export type IssuePriority = (typeof GITLAB_STATUS_ENUMS.issue_priority)[number];
export type MergeTrainStatus = (typeof GITLAB_STATUS_ENUMS.merge_train_status)[number];
export type CiValidationStatus = (typeof GITLAB_STATUS_ENUMS.ci_validation_status)[number];
export type WikiFormat = (typeof GITLAB_STATUS_ENUMS.wiki_format)[number];
export type SnippetVisibility = (typeof GITLAB_STATUS_ENUMS.snippet_visibility)[number];
export type ArtifactKind = (typeof GITLAB_STATUS_ENUMS.artifact_kind)[number];
export type ArtifactSignatureStatus = (typeof GITLAB_STATUS_ENUMS.artifact_signature_status)[number];
export type AgentFlowStage = (typeof GITLAB_STATUS_ENUMS.agent_flow_stage)[number];
export type AgentFlowStatus = (typeof GITLAB_STATUS_ENUMS.agent_flow_status)[number];

export type DomainEnumKey = keyof typeof DOMAIN_STATUS_ENUMS;
export type TrailStatus = (typeof DOMAIN_STATUS_ENUMS.trail_status)[number];
export type GateDecision = (typeof DOMAIN_STATUS_ENUMS.gate_decision)[number];
export type RadiusTier = (typeof DOMAIN_STATUS_ENUMS.radius_tier)[number];
export type WaiverStatus = (typeof DOMAIN_STATUS_ENUMS.waiver_status)[number];
export type StackStatus = (typeof DOMAIN_STATUS_ENUMS.stack_status)[number];
export type BatchStatus = (typeof DOMAIN_STATUS_ENUMS.batch_status)[number];
export type QueueItemStatus = (typeof DOMAIN_STATUS_ENUMS.queue_item_status)[number];
export type BisectStatus = (typeof DOMAIN_STATUS_ENUMS.bisect_status)[number];
export type ConflictStatus = (typeof DOMAIN_STATUS_ENUMS.conflict_status)[number];
export type PipelineStatus = (typeof DOMAIN_STATUS_ENUMS.pipeline_status)[number];
export type RunnerStatus = (typeof DOMAIN_STATUS_ENUMS.runner_status)[number];
export type MirrorDirection = (typeof DOMAIN_STATUS_ENUMS.mirror_direction)[number];
export type MirrorStatus = (typeof DOMAIN_STATUS_ENUMS.mirror_status)[number];
export type FindingSeverity = (typeof DOMAIN_STATUS_ENUMS.finding_severity)[number];
export type FindingStatus = (typeof DOMAIN_STATUS_ENUMS.finding_status)[number];
export type DeliveryStatus = (typeof DOMAIN_STATUS_ENUMS.delivery_status)[number];
export type WorktreeStatus = (typeof DOMAIN_STATUS_ENUMS.worktree_status)[number];
export type RoleName = (typeof DOMAIN_STATUS_ENUMS.role_name)[number];
export type PackageEcosystem = (typeof DOMAIN_STATUS_ENUMS.ecosystem)[number];

export interface OrganizationDto {
  id: string; slug: string; name: string; description: string; plan_tier: string;
  max_stack_depth: number; default_branch: string; is_active: boolean; created_at: string | null;
}
export interface RepositoryDto {
  id: string; org_id: string; org_slug?: string; slug: string; name: string; description: string;
  visibility: string; default_branch: string; object_format: string; disk_path: string;
  language: string; size_kb: number; is_archived: boolean; max_stack_depth: number; created_at: string | null;
}
export interface BranchDto {
  id: string; repo_id: string; name: string; head_sha: string; is_default: boolean; is_protected: boolean;
  ahead_count: number; behind_count: number; last_commit_message: string; updated_at: string | null;
}
export interface CommitRecordDto {
  id: string; repo_id: string; sha: string; tree_sha: string; parent_shas: string[]; change_id: string;
  author_name: string; author_email: string; subject: string; body: string;
  additions: number; deletions: number; files_changed: number; is_signed: boolean; authored_at: string | null;
}
export interface GitTagDto {
  id: string; repo_id: string; name: string; target_sha: string; tag_type: string;
  tagger_name: string; message: string; is_release: boolean;
}
export interface WorktreeDto {
  id: string; repo_id: string; worktree_key: string; branch_name: string; base_ref: string;
  disk_path: string; agent_id: string; session_id: string | null; head_sha: string; status: WorktreeStatus;
  is_locked: boolean; lock_reason: string; dirty_files: string[]; lease_expires_at: string | null;
}
export interface BranchProtectionRuleDto {
  id: string; repo_id: string; pattern: string; block_force_push: boolean; block_delete: boolean;
  require_trail_gate: boolean; min_eval_score: number; block_assertion_tamper: boolean;
  require_signed_commits: boolean; allowed_roles: string[]; required_checks: string[]; is_enabled: boolean;
}
export interface AgentSessionDto {
  id: string; org_id: string; repo_id: string; agent_name: string; agent_kind: string; model_name: string;
  prompt_summary: string; status: string; token_count: number; cost_usd: number; tool_calls_count: number;
  trace_ref: string; metadata_json: Record<string, unknown>; started_at: string | null; ended_at: string | null;
}
export interface MemoryEdgeDto {
  id: string; repo_id: string; session_id: string; source_type: string; source_id: string;
  relation: string; target_type: string; target_id: string; weight: number;
  evidence_json: Record<string, unknown>; created_at: string | null;
}
export interface AgentTrailDto {
  id: string; repo_id: string; session_id: string | null; trail_code: string; title: string;
  description: string; source_branch: string; target_branch: string; head_sha: string; base_sha: string;
  change_id: string; status: TrailStatus; gate_decision: GateDecision; eval_score: number; slop_score: number;
  tamper_count: number; radius_tier: RadiusTier; declared_globs_json: string[]; diff_bytes?: number;
  diff_text?: string; created_by: string | null; created_at: string | null; updated_at: string | null;
}
export interface TrailEvalRunDto {
  id: string; trail_id: string; evaluator_version: string; overall_score: number; ast_quality_score: number;
  test_integrity_score: number; scope_discipline_score: number; security_score: number; verdict: GateDecision;
  rubric_json: Record<string, unknown>; duration_ms: number; executed_at: string | null;
}
export interface TamperFindingDto {
  id: string; trail_id: string; eval_run_id: string | null; rule_id: string; severity: FindingSeverity;
  file_path: string; hunk_header: string; lineno: number; line_kind: string; snippet: string;
  rationale: string; status: FindingStatus; created_at: string | null;
}
export interface EditRadiusReportDto {
  id: string; trail_id: string; declared_globs_json: string[]; in_scope_files_json: string[];
  collateral_files_json: string[]; high_risk_files_json: string[]; collateral_ratio: number;
  radius_score: number; risk_tier: RadiusTier; total_additions: number; total_deletions: number;
}
export interface ReviewWaiverDto {
  id: string; trail_id: string; requested_by: string; approved_by: string | null; waiver_type: string;
  justification: string; status: WaiverStatus; expires_at: string | null; created_at: string | null; decided_at: string | null;
}
export interface TrailCommentDto {
  id: string; trail_id: string; author_id: string | null; author_label: string; file_path: string;
  lineno: number; body: string; is_resolved: boolean; created_at: string | null;
}
export interface DiffStackDto {
  id: string; repo_id: string; stack_code: string; title: string; base_branch: string;
  depth: number; max_depth: number; status: StackStatus; auto_rebase: boolean; owner_id: string | null; created_at: string | null;
}
export interface StackLayerDto {
  id: string; stack_id: string; trail_id: string | null; layer_order: number; branch_name: string;
  commit_sha: string; change_id: string; title: string; ci_status: PipelineStatus; gate_status: GateDecision;
}
export interface ChangeIdRecordDto {
  id: string; repo_id: string; change_id: string; current_sha: string; previous_shas_json: string[];
  parent_change_id: string | null; description: string; rewrite_count: number; is_divergent: boolean;
}
export interface MergeBatchDto {
  id: string; repo_id: string; batch_code: string; target_branch: string; base_sha: string;
  speculative_sha: string; status: BatchStatus; item_count: number; bisect_depth: number;
  failure_summary: string; started_at: string | null; completed_at: string | null;
}
export interface MergeQueueItemDto {
  id: string; repo_id: string; trail_id: string; stack_id: string | null; batch_id: string | null;
  target_branch: string; priority: number; position: number; status: QueueItemStatus; is_culprit: boolean; enqueued_at: string | null;
}
export interface BisectStepRecord {
  step: number; left: string[] | number; right: string[] | number;
  left_ok?: boolean; right_ok?: boolean; left_passed?: boolean; right_passed?: boolean;
}
export interface BisectRunDto {
  id: string; batch_id: string; bisect_code: string; status: BisectStatus; steps_json: BisectStepRecord[];
  culprit_item_id: string | null; left_branch_passed: boolean | null; right_branch_passed: boolean | null;
  iterations: number; summary: string; completed_at: string | null;
}
export interface ConflictResolutionDto {
  id: string; repo_id: string; trail_id: string; stack_layer_id: string | null; file_path: string;
  strategy: string; status: ConflictStatus; base_content: string; ours_content: string;
  theirs_content: string; resolved_content: string;
}
export interface CiRunnerDto {
  id: string; org_id: string; name: string; runner_kind: string; labels_json: string[];
  status: RunnerStatus; cpu_cores: number; memory_mb: number; active_jobs: number; last_heartbeat_at: string | null;
}
export interface PipelineRunDto {
  id: string; repo_id: string; trail_id: string | null; batch_id: string | null; run_code: string;
  trigger_mode: string; branch_name: string; commit_sha: string; status: PipelineStatus;
  dag_spec_json: Record<string, unknown>; duration_seconds: number; started_at: string | null; completed_at: string | null;
}
export interface PipelineStageDto {
  id: string; pipeline_run_id: string; name: string; stage_order: number; depends_on_json: string[];
  status: PipelineStatus; is_skipped: boolean; duration_seconds: number;
}
export interface PipelineJobDto {
  id: string; stage_id: string; runner_id: string | null; name: string; command: string;
  status: PipelineStatus; exit_code: number | null; log_excerpt: string; duration_seconds: number;
}
export interface ArtifactRecordDto {
  id: string; pipeline_run_id: string; name: string; artifact_type: string; digest_sha256: string;
  size_bytes: number; storage_uri: string; expires_at: string | null;
}
export interface PackageRecordDto {
  id: string; org_id: string; repo_id: string | null; ecosystem: PackageEcosystem; name: string;
  description: string; latest_version: string; download_count: number; is_public: boolean;
}
export interface PackageVersionDto {
  id: string; package_id: string; version: string; digest_sha256: string; size_bytes: number;
  commit_sha: string; is_yanked: boolean; published_at: string | null;
}
export interface RepoMirrorDto {
  id: string; repo_id: string; provider: string; direction: MirrorDirection; remote_url: string;
  branch_filter: string; status: MirrorStatus; sync_interval_minutes: number;
  last_synced_sha: string; last_error: string; last_synced_at: string | null;
}
export interface SecretScanFindingDto {
  id: string; repo_id: string; commit_sha: string; rule_id: string; severity: FindingSeverity;
  file_path: string; lineno: number; preview: string; entropy_bits: number; fingerprint: string; status: FindingStatus;
}
export interface WebhookEndpointDto {
  id: string; org_id: string; repo_id: string | null; name: string; target_url: string;
  events_json: string[]; is_active: boolean; failure_count: number; last_delivery_at: string | null;
}
export interface WebhookDeliveryDto {
  id: string; endpoint_id: string; event_type: string; request_payload_json: Record<string, unknown>;
  signature_header: string; response_status: number | null; response_body: string;
  duration_ms: number; status: DeliveryStatus; attempt_number: number; delivered_at: string | null;
}
export interface AuditLogDto {
  id: string; org_id: string; sequence: number; actor_id: string | null; actor_label: string;
  action: string; resource_type: string; resource_id: string; payload_json: Record<string, unknown>;
  prev_hash: string; entry_hash: string; ip_address: string; created_at: string | null;
}
export interface McpToolSpecDto {
  name: string; category: string; description: string; risk_tier: string;
  read_only: boolean; input_schema: Record<string, unknown>;
}
export interface McpToolInvocationDto {
  id: string; org_id: string; session_id: string | null; tool_name: string;
  arguments_json: Record<string, unknown>; result_summary_json?: Record<string, unknown>;
  status: string; duration_ms: number; invoked_at: string | null;
}

export interface EpicRecordDto {
  id: string; org_id: string; repo_id: string | null; parent_epic_id: string | null;
  epic_code: string; title: string; description: string; status: EpicStatus;
  color_hex: string; labels_json: string[]; weight_total: number; completed_weight: number;
  remaining_weight?: number; issue_count: number; closed_issue_count: number; progress_pct: number;
  overdue?: boolean; confidential: boolean; author_id?: string | null;
  start_date: string | null; due_date: string | null; metadata_json: Record<string, unknown>;
  created_at: string | null; updated_at: string | null;
}
export interface ProjectMilestoneDto {
  id: string; org_id: string; repo_id: string; milestone_code: string; title: string;
  description: string; state: MilestoneState; start_date: string | null; due_date: string | null;
  days_remaining?: number | null; total_issues: number; closed_issues: number;
  total_weight: number; completed_weight: number; issue_progress_pct?: number; weight_progress_pct?: number;
  burndown_snapshot_json: Array<{ day: number; date: string; ideal_remaining_weight: number; actual_remaining_weight: number }>;
  owner_id?: string | null; created_at: string | null; updated_at: string | null;
}
export interface IssueBoardDto {
  id: string; org_id: string; repo_id: string; milestone_id: string | null; board_code: string;
  name: string; description: string; columns_json: string[]; column_count?: number;
  wip_limits_json: Record<string, number>; total_wip_cap?: number;
  labels_filter_json: string[]; assignee_filter: string | null; sort_order: string; is_default: boolean;
  created_by?: string | null; created_at: string | null; updated_at: string | null;
}
export interface IssueItemDto {
  id: string; org_id: string; repo_id: string; board_id: string | null; epic_id: string | null;
  milestone_id: string | null; linked_trail_id: string | null; worktree_id: string | null;
  issue_iid: number; issue_code: string; title: string; description: string; issue_type: IssueType;
  state: IssueState; board_column: string; priority: IssuePriority; severity: string; weight: number;
  priority_score?: number; labels_json: string[]; confidential: boolean;
  author_id: string | null; assignee_id: string | null; triage_confidence: number; triage_rationale: string;
  time_estimate_sec: number; time_spent_sec: number; time_overrun_sec?: number;
  discussion_count: number; upvotes: number; blocked_by_codes_json: string[]; is_blocked?: boolean;
  due_date: string | null; closed_at: string | null; metadata_json?: Record<string, unknown>;
  created_at: string | null; updated_at: string | null;
}
export interface MergeTrainCarDto {
  id: string; org_id: string; repo_id: string; trail_id: string | null; batch_id: string | null;
  pipeline_run_id: string | null; worktree_id: string | null; author_id?: string | null; car_code: string;
  target_branch: string; source_branch: string; source_sha: string; target_sha: string;
  speculative_sha: string; merged_ref: string; position: number; status: MergeTrainStatus;
  changed_files_json: string[]; changed_file_count?: number; auto_merge_enabled: boolean;
  rebase_required: boolean; conflict_detected: boolean; eject_reason: string; duration_seconds: number;
  is_terminal?: boolean; enqueued_at: string | null; started_at: string | null; completed_at: string | null;
  created_at?: string | null; updated_at?: string | null;
}
export interface GitLabCiConfigDto {
  id: string; org_id: string; repo_id: string; pipeline_run_id: string | null; created_by?: string | null;
  config_code: string; ref_name: string; file_path: string; raw_yaml: string; content_sha256: string;
  stages_json: string[]; variables_json: Record<string, string>;
  includes_json: Array<Record<string, unknown>>; compiled_dag_json: Record<string, unknown>;
  validation_status: CiValidationStatus; validation_errors_json: string[];
  validation_warnings_json: string[]; error_count?: number; warning_count?: number;
  include_count: number; job_count: number; version_number: number; is_active: boolean;
  created_at: string | null; updated_at: string | null;
}
export interface WikiPageDto {
  id: string; org_id: string; repo_id: string; author_id?: string | null; last_editor_id?: string | null;
  slug: string; canonical_slug: string; alias_slugs_json: string[]; title: string; format: WikiFormat;
  content: string; content_sha256: string; summary: string; parent_slug: string | null;
  hierarchy_depth?: number; commit_sha: string; front_matter_json?: Record<string, unknown>;
  version_number: number; word_count: number; reading_time_min?: number; is_home: boolean; is_archived: boolean;
  created_at: string | null; updated_at: string | null;
}
export interface CodeSnippetDto {
  id: string; org_id: string; repo_id: string | null; author_id?: string | null; snippet_code: string;
  title: string; description: string; file_name: string; language: string; content: string;
  content_sha256: string; visibility: SnippetVisibility; files_json?: Array<Record<string, unknown>>;
  file_count?: number; labels_json: string[]; line_count: number; byte_size: number;
  fork_count: number; view_count: number; secret_flagged: boolean; is_archived: boolean;
  created_at: string | null; updated_at: string | null;
}
export interface ContainerHelmArtifactDto {
  id: string; org_id: string; repo_id: string; pipeline_run_id: string | null; published_by?: string | null;
  artifact_code: string; artifact_kind: ArtifactKind; repository_path: string; tag: string;
  pull_ref?: string; digest_sha256: string; media_type: string; architecture: string; os_name: string;
  size_bytes: number; size_mb?: number; layer_count: number;
  manifest_json?: Record<string, unknown>; chart_metadata_json?: Record<string, unknown>;
  vuln_critical: number; vuln_high: number; vuln_medium: number; vuln_low: number;
  total_vulns?: number; vuln_risk_score?: number; signature_status: ArtifactSignatureStatus;
  sbom_uri: string; is_immutable: boolean; pull_count: number;
  expires_at: string | null; pushed_at: string | null; created_at?: string | null;
}
export interface AgentFlowRunDto {
  id: string; org_id: string; repo_id: string; issue_id: string | null; trail_id: string | null;
  worktree_id: string | null; session_id: string | null; pipeline_run_id: string | null;
  merge_train_car_id: string | null; triggered_by?: string | null; flow_code: string; flow_kind: string;
  current_stage: AgentFlowStage; status: AgentFlowStatus; branch_name: string;
  plan_json: Record<string, unknown>; patch_diff: string; patch_line_count?: number;
  stage_history_json: Array<Record<string, unknown>>; checkpoints_json: Array<Record<string, unknown>>;
  max_budget_usd: number; spent_budget_usd: number; budget_utilization_pct?: number;
  max_tokens: number; tokens_used: number; token_utilization_pct?: number;
  max_steps: number; steps_executed: number; step_utilization_pct?: number;
  rollback_ref: string; error_summary: string;
  started_at: string | null; completed_at: string | null; created_at: string | null; updated_at: string | null;
}

export interface PullRequestRecordDto {
  id: string; org_id: string; repo_id: string; source_repo_id: string | null;
  linked_trail_id: string | null; linked_merge_train_car_id: string | null;
  linked_stack_id: string | null; linked_issue_id: string | null;
  author_id: string | null; merged_by_id: string | null;
  pr_number: number; pr_code: string; title: string; body: string; state: PrState;
  merge_method: PrMergeMethod; source_branch: string; target_branch: string;
  head_sha: string; base_sha: string; merge_commit_sha: string;
  is_draft: boolean; is_locked: boolean; is_cross_fork: boolean;
  review_decision: PrReviewDecision; required_approvals: number;
  approval_count: number; change_requests_count: number; comment_count: number;
  additions: number; deletions: number; changed_files_count: number; total_churn?: number;
  head_ref?: string; merge_ref?: string; allowed_next_states?: string[];
  labels_json: string[]; requested_reviewers_json: string[]; approvers_json: string[];
  reviews_json: Array<{ reviewer: string; state: string; body: string; submitted_at: string }>;
  status_checks_json: Array<{ name: string; conclusion: string }>;
  auto_merge_enabled: boolean; auto_merge_method: string;
  merged_at: string | null; closed_at: string | null; created_at: string | null; updated_at: string | null;
}
export interface RepoStarDto {
  id: string; org_id: string; repo_id: string; user_id: string | null;
  actor_login: string; source_surface: string; list_bucket: string;
  is_active: boolean; starred_at: string | null; created_at: string | null;
}
export interface RepoForkDto {
  id: string; org_id: string; source_repo_id: string; fork_repo_id: string;
  forked_by_id: string | null; fork_code: string; default_branch: string;
  sync_status: ForkSyncStatus; ahead_by: number; behind_by: number; divergence_total?: number;
  last_synced_sha: string; upstream_head_sha: string; auto_sync_enabled: boolean;
  last_synced_at: string | null; created_at: string | null; updated_at: string | null;
}
export interface ReleaseRecordDto {
  id: string; org_id: string; repo_id: string; tag_id: string | null; author_id: string | null;
  release_code: string; tag_name: string; target_commitish: string; name: string; body_markdown: string;
  semver?: string; semver_major: number; semver_minor: number; semver_patch: number; semver_prerelease: string;
  status: ReleaseStatus; is_draft: boolean; is_prerelease: boolean; is_latest: boolean;
  assets_json: Array<{ name: string; size_bytes: number; sha256: string; content_type: string; download_url: string; downloads: number }>;
  asset_count?: number; checksum_manifest_sha256: string; sbom_uri: string; download_count: number;
  published_at: string | null; created_at: string | null; updated_at: string | null;
}
export interface DiscussionThreadDto {
  id: string; org_id: string; repo_id: string; author_id: string | null; answered_by_id: string | null;
  linked_pr_id: string | null; linked_issue_id: string | null;
  discussion_number: number; discussion_code: string; category: DiscussionCategory;
  title: string; body_markdown: string; state: DiscussionState;
  is_pinned: boolean; is_locked: boolean; is_answered: boolean; answer_body: string;
  upvote_count: number; comment_count: number; hotness_score?: number; labels_json: string[];
  replies_json: Array<{ reply_id: string; author: string; body: string; is_answer: boolean; created_at: string }>;
  answered_at: string | null; created_at: string | null; updated_at: string | null;
}
export interface LfsObjectDto {
  id: string; org_id: string; repo_id: string; uploaded_by_id: string | null;
  oid: string; hash_algo: string; size_bytes: number; size_mb?: number; storage_backend: string;
  storage_uri: string; content_type: string; chunk_count: number; chunk_size_bytes: number;
  planned_chunks?: Array<Record<string, unknown>>; verified: boolean; pointer_version: string;
  pointer_text?: string; state: LfsObjectState; download_count: number;
  last_verified_at: string | null; created_at: string | null; updated_at: string | null;
}
export interface LfsLockDto {
  id: string; org_id: string; repo_id: string; owner_id: string | null; unlocked_by_id: string | null;
  lock_code: string; path: string; refspec: string; owner_name: string; state: LfsLockState; is_expired?: boolean;
  reason: string; locked_at: string | null; expires_at: string | null; unlocked_at: string | null;
  created_at: string | null; updated_at: string | null;
}
export interface GitHubActionWorkflowDto {
  id: string; org_id: string; repo_id: string; created_by_id: string | null;
  workflow_code: string; name: string; file_path: string; ref_name: string;
  raw_yaml: string; content_sha256: string; triggers_json: string[];
  permissions_json: Record<string, string>; env_json: Record<string, string>;
  jobs_json: Array<Record<string, unknown>>; matrix_summary_json: Record<string, unknown>;
  compiled_dag_json: Record<string, unknown>; validation_status: GhaValidationStatus;
  validation_errors_json: string[]; validation_warnings_json: string[];
  error_count?: number; warning_count?: number; job_count: number; is_active: boolean; version_number: number;
  created_at: string | null; updated_at: string | null;
}
export interface GitHubActionRunDto {
  id: string; org_id: string; repo_id: string; workflow_id: string;
  triggered_by_id: string | null; linked_pr_id: string | null; linked_pipeline_run_id: string | null;
  run_number: number; run_code: string; event_name: string; head_branch: string; head_sha: string;
  status: GhaRunStatus; conclusion: GhaRunConclusion; is_dry_run: boolean;
  inputs_json: Record<string, unknown>; matrix_plan_json: Array<Record<string, unknown>>;
  job_results_json: Array<Record<string, unknown>>; job_count?: number; passed_job_count?: number;
  artifacts_json: Array<Record<string, unknown>>;
  logs_excerpt: string; duration_seconds: number; attempt_number: number;
  started_at: string | null; completed_at: string | null; created_at: string | null; updated_at: string | null;
}
export interface SshKeyRecordDto {
  id: string; org_id: string; user_id: string | null; key_code: string; title: string;
  key_type: SshKeyType; public_key: string; fingerprint_sha256: string; fingerprint_display?: string;
  comment: string; bit_length: number; scopes_json: string[]; authorized_command: string;
  is_agent_key: boolean; is_signing_key: boolean; state: SshKeyState; is_usable?: boolean;
  usage_count: number; last_used_at: string | null; expires_at: string | null;
  revoked_at: string | null; revoke_reason: string; created_at: string | null; updated_at: string | null;
}
export interface AgentRepoCardDto {
  id: string; org_id: string; repo_id: string; updated_by_id: string | null;
  card_code: string; source_file: string; raw_markdown: string; content_sha256: string;
  model_or_agent_name: string; primary_task: string; license_spdx: string;
  capabilities_json: string[]; tools_json: string[]; frameworks_json: string[];
  safety_notes_json: string[]; eval_claims_json: Array<{ metric: string; value: number; unit: string; notes: string }>;
  ai_readiness_score: number; readiness_grade: ReadinessGrade;
  rubric_breakdown_json: Record<string, number>; missing_sections_json: string[];
  has_agents_md: boolean; has_skill_md: boolean; has_model_card: boolean; is_verified: boolean;
  created_at: string | null; updated_at: string | null;
}
export interface EvalLeaderboardEntryDto {
  id: string; org_id: string; repo_id: string; agent_card_id: string | null;
  trail_eval_run_id: string | null; submitted_by_id: string | null;
  entry_code: string; benchmark_suite: string; model_name: string; agent_harness: string;
  version_tag: string; overall_score: number; pass_rate_pct: number; pass_rate_ci_95?: [number, number] | null;
  tamper_block_rate_pct: number; avg_latency_sec: number; avg_cost_usd: number;
  cost_efficiency?: number; tokens_per_task: number; tasks_total: number; tasks_passed: number;
  rank_position: number; previous_rank: number | null; rank_delta: number;
  verification_status: LeaderboardVerification; anomalies?: string[]; evidence_uri: string;
  metadata_json: Record<string, unknown>; evaluated_at: string | null;
  created_at: string | null; updated_at: string | null;
}

export interface WorkspaceSnapshot {
  mode: "live" | "fallback";
  latencyMs: number;
  loadedAt: string;
  errors: string[];
  organizations: OrganizationDto[];
  repositories: RepositoryDto[];
  branches: BranchDto[];
  commits: CommitRecordDto[];
  tags: GitTagDto[];
  worktrees: WorktreeDto[];
  protectionRules: BranchProtectionRuleDto[];
  sessions: AgentSessionDto[];
  memoryEdges: MemoryEdgeDto[];
  trails: AgentTrailDto[];
  evalRuns: TrailEvalRunDto[];
  tamperFindings: TamperFindingDto[];
  editRadii: EditRadiusReportDto[];
  waivers: ReviewWaiverDto[];
  comments: TrailCommentDto[];
  stacks: DiffStackDto[];
  stackLayers: StackLayerDto[];
  changeIds: ChangeIdRecordDto[];
  mergeBatches: MergeBatchDto[];
  mergeQueue: MergeQueueItemDto[];
  bisectRuns: BisectRunDto[];
  conflicts: ConflictResolutionDto[];
  runners: CiRunnerDto[];
  pipelines: PipelineRunDto[];
  stages: PipelineStageDto[];
  jobs: PipelineJobDto[];
  artifacts: ArtifactRecordDto[];
  packages: PackageRecordDto[];
  packageVersions: PackageVersionDto[];
  mirrors: RepoMirrorDto[];
  secrets: SecretScanFindingDto[];
  webhooks: WebhookEndpointDto[];
  deliveries: WebhookDeliveryDto[];
  auditLogs: AuditLogDto[];
  mcpTools: McpToolSpecDto[];
  mcpInvocations: McpToolInvocationDto[];
  epics: EpicRecordDto[];
  milestones: ProjectMilestoneDto[];
  issueBoards: IssueBoardDto[];
  issues: IssueItemDto[];
  mergeTrainCars: MergeTrainCarDto[];
  gitlabCiConfigs: GitLabCiConfigDto[];
  wikiPages: WikiPageDto[];
  codeSnippets: CodeSnippetDto[];
  containerHelmArtifacts: ContainerHelmArtifactDto[];
  agentFlowRuns: AgentFlowRunDto[];
  pullRequests: PullRequestRecordDto[];
  repoStars: RepoStarDto[];
  repoForks: RepoForkDto[];
  releases: ReleaseRecordDto[];
  discussions: DiscussionThreadDto[];
  lfsObjects: LfsObjectDto[];
  lfsLocks: LfsLockDto[];
  actionWorkflows: GitHubActionWorkflowDto[];
  actionRuns: GitHubActionRunDto[];
  sshKeys: SshKeyRecordDto[];
  agentCards: AgentRepoCardDto[];
  evalLeaderboard: EvalLeaderboardEntryDto[];
}

export const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isValidUuid(value: unknown): value is string {
  return typeof value === "string" && UUID_PATTERN.test(value.trim());
}

export function assertUuid(value: unknown, fieldName: string): string {
  if (!isValidUuid(value)) {
    throw new Error(
      `Invalid UUID for "${fieldName}": got "${String(value ?? "")}". Display codes are rejected on mutations.`,
    );
  }
  return value.trim();
}

export function isCanonicalEnumValue<K extends DomainEnumKey>(
  domain: K,
  value: string,
): boolean {
  return (DOMAIN_STATUS_ENUMS[domain] as readonly string[]).includes(value);
}

export class ApiError extends Error {
  readonly status: number;
  readonly endpoint: string;
  readonly detail: string;

  constructor(status: number, endpoint: string, detail: string) {
    super(`HTTP ${status} on ${endpoint}: ${detail}`);
    this.name = "ApiError";
    this.status = status;
    this.endpoint = endpoint;
    this.detail = detail;
  }
}

const TOKEN_STORAGE_KEY = "anvilgit_auth_token";

export function readStoredAuthToken(): string {
  try {
    return globalThis.sessionStorage?.getItem(TOKEN_STORAGE_KEY) ?? "";
  } catch {
    return "";
  }
}

export function saveStoredAuthToken(token: string): void {
  try {
    if (!token.trim()) {
      globalThis.sessionStorage?.removeItem(TOKEN_STORAGE_KEY);
    } else {
      globalThis.sessionStorage?.setItem(TOKEN_STORAGE_KEY, token.trim());
    }
  } catch {
    /* sessionStorage unavailable in restricted context */
  }
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  timeoutMs?: number;
  apiBase?: string;
  token?: string;
}

export async function requestJson<T>(
  endpoint: string,
  options: RequestOptions = {},
): Promise<T> {
  const method = options.method ?? "GET";
  const base = options.apiBase ?? "";
  const url = `${base}${endpoint}`;
  const controller = new AbortController();
  const timer = globalThis.setTimeout(
    () => controller.abort(),
    options.timeoutMs ?? 6000,
  );
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = (options.token ?? readStoredAuthToken()).trim();
  if (token) {
    if (token.startsWith("ag_")) headers["X-API-Key"] = token;
    else headers.Authorization = `Bearer ${token}`;
  }
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  try {
    const res = await fetch(url, {
      method,
      headers,
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
      signal: controller.signal,
    });
    const rawText = await res.text();
    let parsed: unknown = null;
    if (rawText) {
      try {
        parsed = JSON.parse(rawText);
      } catch {
        parsed = rawText;
      }
    }
    if (!res.ok) {
      const detail =
        typeof parsed === "object" && parsed !== null && "detail" in parsed
          ? String((parsed as { detail: unknown }).detail)
          : typeof parsed === "string" && parsed.length > 0
            ? parsed.slice(0, 240)
            : res.statusText || "Request failed";
      throw new ApiError(res.status, endpoint, detail);
    }
    return parsed as T;
  } finally {
    globalThis.clearTimeout(timer);
  }
}

export function unwrapItems<T>(payload: unknown): T[] {
  if (Array.isArray(payload)) return payload as T[];
  if (payload && typeof payload === "object") {
    const record = payload as Record<string, unknown>;
    if (Array.isArray(record.items)) return record.items as T[];
    if (Array.isArray(record.tools)) return record.tools as T[];
    if (Array.isArray(record.results)) return record.results as T[];
  }
  return [];
}

function guardBodyUuids(body: Record<string, unknown>, keys: string[]): void {
  for (const key of keys) {
    const val = body[key];
    if (val !== undefined && val !== null && val !== "") {
      assertUuid(val, key);
    }
  }
}

export const anvilApi = {
  health: () => requestJson<{ status: string; version?: string }>("/health"),
  listOrgs: () => requestJson<unknown>("/api/v1/organizations").then(unwrapItems<OrganizationDto>),
  listRepos: () => requestJson<unknown>("/api/v1/repositories").then(unwrapItems<RepositoryDto>),
  listBranches: () => requestJson<unknown>("/api/v1/branches").then(unwrapItems<BranchDto>),
  listCommits: () => requestJson<unknown>("/api/v1/commit-records").then(unwrapItems<CommitRecordDto>),
  listTags: () => requestJson<unknown>("/api/v1/git-tags").then(unwrapItems<GitTagDto>),
  listWorktrees: () => requestJson<unknown>("/api/v1/worktrees").then(unwrapItems<WorktreeDto>),
  listProtections: () => requestJson<unknown>("/api/v1/branch-protection-rules").then(unwrapItems<BranchProtectionRuleDto>),
  listSessions: () => requestJson<unknown>("/api/v1/agent-sessions").then(unwrapItems<AgentSessionDto>),
  listMemoryEdges: () => requestJson<unknown>("/api/v1/memory-edges").then(unwrapItems<MemoryEdgeDto>),
  listTrails: () => requestJson<unknown>("/api/v1/agent-trails").then(unwrapItems<AgentTrailDto>),
  getTrail: (trailId: string) =>
    requestJson<AgentTrailDto>(`/api/v1/agent-trails/${assertUuid(trailId, "trail_id")}`),
  evaluateTrail: (trailId: string, body: Record<string, unknown> = {}) =>
    requestJson<Record<string, unknown>>(`/api/v1/agent-trails/${assertUuid(trailId, "trail_id")}/evaluate`, { method: "POST", body }),
  transitionTrail: (
    trailId: string,
    body: { target_status: TrailStatus; gate_decision?: GateDecision; reason?: string; force?: boolean },
  ) =>
    requestJson<AgentTrailDto>(`/api/v1/agent-trails/${assertUuid(trailId, "trail_id")}/transition`, { method: "POST", body }),
  listEvalRuns: () => requestJson<unknown>("/api/v1/trail-eval-runs").then(unwrapItems<TrailEvalRunDto>),
  listTamperFindings: () => requestJson<unknown>("/api/v1/tamper-findings").then(unwrapItems<TamperFindingDto>),
  resolveTamperFinding: (findingId: string, body: Record<string, unknown> = {}) =>
    requestJson<TamperFindingDto>(`/api/v1/tamper-findings/${assertUuid(findingId, "finding_id")}/resolve`, { method: "POST", body }),
  listEditRadii: () => requestJson<unknown>("/api/v1/edit-radius-reports").then(unwrapItems<EditRadiusReportDto>),
  listWaivers: () => requestJson<unknown>("/api/v1/review-waivers").then(unwrapItems<ReviewWaiverDto>),
  createWaiver: (body: { trail_id: string; waiver_type: string; justification: string; requested_by?: string }) => {
    guardBodyUuids(body as Record<string, unknown>, ["trail_id", "requested_by"]);
    return requestJson<ReviewWaiverDto>("/api/v1/review-waivers", { method: "POST", body });
  },
  approveWaiver: (
    waiverId: string,
    body: { rationale: string; reviewer_id?: string | null; sync_trail_gate?: boolean },
  ) => {
    guardBodyUuids(body as Record<string, unknown>, ["reviewer_id"]);
    if ((body.rationale ?? "").trim().length < 5) {
      throw new Error("Waiver approval requires a rationale of at least 5 characters");
    }
    return requestJson<ReviewWaiverDto>(`/api/v1/review-waivers/${assertUuid(waiverId, "waiver_id")}/approve`, {
      method: "POST",
      body: {
        rationale: body.rationale.trim(),
        reviewer_id: body.reviewer_id ?? null,
        sync_trail_gate: body.sync_trail_gate ?? true,
      },
    });
  },
  listComments: () => requestJson<unknown>("/api/v1/trail-comments").then(unwrapItems<TrailCommentDto>),
  listStacks: () => requestJson<unknown>("/api/v1/stacks").then(unwrapItems<DiffStackDto>),
  enqueueStack: (stackId: string) =>
    requestJson<Record<string, unknown>>(`/api/v1/stacks/${assertUuid(stackId, "stack_id")}/enqueue`, { method: "POST", body: {} }),
  rebaseStack: (stackId: string) =>
    requestJson<Record<string, unknown>>(`/api/v1/stacks/${assertUuid(stackId, "stack_id")}/rebase`, { method: "POST", body: {} }),
  listStackLayers: () => requestJson<unknown>("/api/v1/stack-layers").then(unwrapItems<StackLayerDto>),
  listChangeIds: () => requestJson<unknown>("/api/v1/change-ids").then(unwrapItems<ChangeIdRecordDto>),
  listMergeBatches: () => requestJson<unknown>("/api/v1/merge-batches").then(unwrapItems<MergeBatchDto>),
  listMergeQueue: () => requestJson<unknown>("/api/v1/merge-queue").then(unwrapItems<MergeQueueItemDto>),
  enqueueMergeItem: (body: { repo_id: string; trail_id: string; stack_id?: string | null; target_branch?: string; priority?: number }) => {
    guardBodyUuids(body as Record<string, unknown>, ["repo_id", "trail_id", "stack_id"]);
    return requestJson<MergeQueueItemDto>("/api/v1/merge-queue", { method: "POST", body });
  },
  ejectQueueItem: (itemId: string, reason = "Manual reviewer ejection") =>
    requestJson<MergeQueueItemDto>(`/api/v1/merge-queue/${assertUuid(itemId, "item_id")}/eject`, { method: "POST", body: { reason } }),
  listBisectRuns: () => requestJson<unknown>("/api/v1/bisect-runs").then(unwrapItems<BisectRunDto>),
  ejectBisectCulprit: (bisectId: string) =>
    requestJson<Record<string, unknown>>(`/api/v1/bisect-runs/${assertUuid(bisectId, "bisect_id")}/eject-culprit`, { method: "POST", body: {} }),
  simulateBatch: (body: Record<string, unknown>) =>
    requestJson<Record<string, unknown>>("/api/v2/queue/simulate", { method: "POST", body }),
  listConflicts: () => requestJson<unknown>("/api/v1/conflict-resolutions").then(unwrapItems<ConflictResolutionDto>),
  listRunners: () => requestJson<unknown>("/api/v1/runners").then(unwrapItems<CiRunnerDto>),
  listPipelines: () => requestJson<unknown>("/api/v1/pipelines").then(unwrapItems<PipelineRunDto>),
  retryPipeline: (runId: string) =>
    requestJson<PipelineRunDto>(`/api/v1/pipelines/${assertUuid(runId, "run_id")}/retry`, { method: "POST", body: {} }),
  listStages: () => requestJson<unknown>("/api/v1/pipeline-stages").then(unwrapItems<PipelineStageDto>),
  listJobs: () => requestJson<unknown>("/api/v1/pipeline-jobs").then(unwrapItems<PipelineJobDto>),
  listArtifacts: () => requestJson<unknown>("/api/v1/artifacts").then(unwrapItems<ArtifactRecordDto>),
  listPackages: () => requestJson<unknown>("/api/v1/packages").then(unwrapItems<PackageRecordDto>),
  listPackageVersions: () => requestJson<unknown>("/api/v1/package-versions").then(unwrapItems<PackageVersionDto>),
  listMirrors: () => requestJson<unknown>("/api/v1/mirrors").then(unwrapItems<RepoMirrorDto>),
  syncMirror: (mirrorId: string) =>
    requestJson<Record<string, unknown>>(`/api/v1/mirrors/${assertUuid(mirrorId, "mirror_id")}/sync`, { method: "POST", body: {} }),
  listSecrets: () => requestJson<unknown>("/api/v1/secret-scans").then(unwrapItems<SecretScanFindingDto>),
  listWebhooks: () => requestJson<unknown>("/api/v1/webhooks").then(unwrapItems<WebhookEndpointDto>),
  listDeliveries: () => requestJson<unknown>("/api/v1/webhook-deliveries").then(unwrapItems<WebhookDeliveryDto>),
  listAuditLogs: () => requestJson<unknown>("/api/v1/audit-logs").then(unwrapItems<AuditLogDto>),
  verifyAuditChain: (orgId?: string) => {
    if (orgId) assertUuid(orgId, "org_id");
    return requestJson<Record<string, unknown>>("/api/v2/security/audit/verify-chain", {
      method: "POST",
      body: { org_id: orgId ?? null, include_anomalies: true },
    });
  },
  validateSsrfUrl: (url: string, allowHttp = true) =>
    requestJson<Record<string, unknown>>("/api/v2/security/ssrf/validate-url", {
      method: "POST",
      body: { url, allow_http: allowHttp },
    }),
  listMcpTools: () => requestJson<unknown>("/api/v2/mcp/tools").then(unwrapItems<McpToolSpecDto>),
  listMcpInvocations: () => requestJson<unknown>("/api/v1/mcp-tool-invocations").then(unwrapItems<McpToolInvocationDto>),
  invokeMcpTool: (body: {
    tool_name: string; arguments: Record<string, unknown>; org_id?: string | null; session_id?: string | null; dry_run?: boolean;
  }) => {
    guardBodyUuids(body as Record<string, unknown>, ["org_id", "session_id"]);
    return requestJson<Record<string, unknown>>("/api/v2/mcp/invoke", { method: "POST", body });
  },
  listEpics: () => requestJson<unknown>("/api/v1/epics").then(unwrapItems<EpicRecordDto>),
  listMilestones: () => requestJson<unknown>("/api/v1/project-milestones").then(unwrapItems<ProjectMilestoneDto>),
  listIssueBoards: () => requestJson<unknown>("/api/v1/issue-boards").then(unwrapItems<IssueBoardDto>),
  listIssues: () => requestJson<unknown>("/api/v1/issues").then(unwrapItems<IssueItemDto>),
  createIssue: (body: Partial<IssueItemDto>) => {
    guardBodyUuids(body as Record<string, unknown>, ["org_id", "repo_id", "board_id", "epic_id", "milestone_id", "linked_trail_id"]);
    return requestJson<IssueItemDto>("/api/v1/issues", { method: "POST", body });
  },
  moveIssueColumn: (issueId: string, body: { target_column: string; board_id?: string | null; allow_wip_override?: boolean }) => {
    guardBodyUuids(body as Record<string, unknown>, ["board_id"]);
    return requestJson<IssueItemDto>(`/api/v1/issues/${assertUuid(issueId, "issue_id")}/move-board`, { method: "POST", body });
  },
  listMergeTrainCars: () => requestJson<unknown>("/api/v1/merge-trains").then(unwrapItems<MergeTrainCarDto>),
  enqueueMergeTrainCar: (body: { repo_id: string; source_branch: string; target_branch?: string; trail_id?: string | null; changed_files_json?: string[] }) => {
    guardBodyUuids(body as Record<string, unknown>, ["repo_id", "trail_id"]);
    return requestJson<MergeTrainCarDto>("/api/v1/merge-trains/admit", { method: "POST", body });
  },
  ejectMergeTrainCar: (carId: string, reason = "Ejected by reviewer") =>
    requestJson<Record<string, unknown>>(`/api/v1/merge-trains/${assertUuid(carId, "car_id")}/eject`, { method: "POST", body: { reason } }),
  advanceMergeTrain: (repoId: string, targetBranch = "main") => {
    assertUuid(repoId, "repo_id");
    return requestJson<Record<string, unknown>>("/api/v1/merge-trains/advance", { method: "POST", body: { repo_id: repoId, target_branch: targetBranch } });
  },
  listGitLabCiConfigs: () => requestJson<unknown>("/api/v1/gitlab-ci").then(unwrapItems<GitLabCiConfigDto>),
  compileGitLabCi: (body: { raw_yaml: string; ref_name?: string; changed_files?: string[] }) =>
    requestJson<Record<string, unknown>>("/api/v1/gitlab-ci/lint", { method: "POST", body }),
  validateCiInclude: (url: string) =>
    requestJson<Record<string, unknown>>("/api/v1/gitlab-ci/validate-include", { method: "POST", body: { url } }),
  getGitLabV2Overview: () =>
    requestJson<Record<string, unknown>>("/api/v2/gitlab/overview"),
  listWikiPages: () => requestJson<unknown>("/api/v1/wiki-pages").then(unwrapItems<WikiPageDto>),
  createWikiPage: (body: { repo_id: string; title: string; slug?: string; content: string; format?: WikiFormat }) => {
    guardBodyUuids(body as Record<string, unknown>, ["repo_id"]);
    return requestJson<WikiPageDto>("/api/v1/wiki-pages", { method: "POST", body });
  },
  listCodeSnippets: () => requestJson<unknown>("/api/v1/code-snippets").then(unwrapItems<CodeSnippetDto>),
  createCodeSnippet: (body: { repo_id?: string | null; title: string; file_name: string; language: string; content: string; visibility?: SnippetVisibility }) => {
    guardBodyUuids(body as Record<string, unknown>, ["repo_id"]);
    return requestJson<CodeSnippetDto>("/api/v1/code-snippets", { method: "POST", body });
  },
  listContainerHelmArtifacts: () => requestJson<unknown>("/api/v1/container-helm").then(unwrapItems<ContainerHelmArtifactDto>),
  listAgentFlowRuns: () => requestJson<unknown>("/api/v1/agent-flows").then(unwrapItems<AgentFlowRunDto>),
  startAgentFlow: (body: { repo_id: string; issue_id?: string | null; max_budget_usd?: number; max_tokens?: number; max_steps?: number }) => {
    guardBodyUuids(body as Record<string, unknown>, ["repo_id", "issue_id"]);
    return requestJson<AgentFlowRunDto>("/api/v1/agent-flows", { method: "POST", body });
  },
  advanceAgentFlow: (flowId: string, body: Record<string, unknown> = {}) =>
    requestJson<Record<string, unknown>>(`/api/v1/agent-flows/${assertUuid(flowId, "flow_id")}/advance`, { method: "POST", body }),
  rollbackAgentFlow: (flowId: string, reason = "Manual operator rollback") =>
    requestJson<Record<string, unknown>>(`/api/v1/agent-flows/${assertUuid(flowId, "flow_id")}/rollback`, { method: "POST", body: { reason } }),
  listPullRequests: () => requestJson<unknown>("/api/v1/pull-requests").then(unwrapItems<PullRequestRecordDto>),
  createPullRequest: (body: { repo_id: string; title: string; source_branch: string; target_branch?: string; body?: string; is_draft?: boolean; merge_method?: PrMergeMethod; linked_trail_id?: string | null }) => {
    guardBodyUuids(body as Record<string, unknown>, ["repo_id", "linked_trail_id"]);
    return requestJson<PullRequestRecordDto>("/api/v1/pull-requests", { method: "POST", body });
  },
  submitPrReview: (prId: string, body: { reviewer_login: string; verdict: string; body?: string; author_login?: string }) =>
    requestJson<PullRequestRecordDto>(`/api/v1/pull-requests/${assertUuid(prId, "pr_id")}/reviews`, { method: "POST", body }),
  getPrQuorum: (prId: string) =>
    requestJson<Record<string, unknown>>(`/api/v1/pull-requests/${assertUuid(prId, "pr_id")}/quorum`),
  mergePullRequest: (prId: string, body: { merge_method?: PrMergeMethod; merged_by_id?: string | null; author_login?: string } = {}) => {
    guardBodyUuids(body as Record<string, unknown>, ["merged_by_id"]);
    return requestJson<Record<string, unknown>>(`/api/v1/pull-requests/${assertUuid(prId, "pr_id")}/merge`, { method: "POST", body });
  },
  listRepoStars: () => requestJson<unknown>("/api/v1/repo-stars").then(unwrapItems<RepoStarDto>),
  toggleRepoStar: (body: { repo_id: string; actor_login?: string; source_surface?: string; list_bucket?: string }) => {
    guardBodyUuids(body as Record<string, unknown>, ["repo_id"]);
    return requestJson<Record<string, unknown>>("/api/v1/repo-stars/toggle", { method: "POST", body });
  },
  listRepoForks: () => requestJson<unknown>("/api/v1/repo-forks").then(unwrapItems<RepoForkDto>),
  createRepoFork: (body: { source_repo_id: string; fork_repo_id?: string }) => {
    guardBodyUuids(body as Record<string, unknown>, ["source_repo_id", "fork_repo_id"]);
    return requestJson<RepoForkDto>("/api/v1/repo-forks", { method: "POST", body });
  },
  listReleases: () => requestJson<unknown>("/api/v1/releases").then(unwrapItems<ReleaseRecordDto>),
  createRelease: (body: { repo_id: string; tag_name: string; name: string; body_markdown?: string; is_draft?: boolean; is_prerelease?: boolean }) => {
    guardBodyUuids(body as Record<string, unknown>, ["repo_id"]);
    return requestJson<ReleaseRecordDto>("/api/v1/releases", { method: "POST", body });
  },
  publishRelease: (releaseId: string) =>
    requestJson<ReleaseRecordDto>(`/api/v1/releases/${assertUuid(releaseId, "release_id")}/publish`, { method: "POST", body: {} }),
  yankRelease: (releaseId: string) =>
    requestJson<ReleaseRecordDto>(`/api/v1/releases/${assertUuid(releaseId, "release_id")}/yank`, { method: "POST", body: {} }),
  listDiscussions: () => requestJson<unknown>("/api/v1/discussions").then(unwrapItems<DiscussionThreadDto>),
  createDiscussion: (body: { repo_id: string; category?: DiscussionCategory; title: string; body_markdown?: string }) => {
    guardBodyUuids(body as Record<string, unknown>, ["repo_id"]);
    return requestJson<DiscussionThreadDto>("/api/v1/discussions", { method: "POST", body });
  },
  addDiscussionReply: (discussionId: string, body: { author_label: string; body: string; mark_as_answer?: boolean; answered_by_id?: string | null }) => {
    guardBodyUuids(body as Record<string, unknown>, ["answered_by_id"]);
    return requestJson<DiscussionThreadDto>(`/api/v1/discussions/${assertUuid(discussionId, "discussion_id")}/replies`, { method: "POST", body });
  },
  upvoteDiscussion: (discussionId: string) =>
    requestJson<DiscussionThreadDto>(`/api/v1/discussions/${assertUuid(discussionId, "discussion_id")}/upvote`, { method: "POST", body: {} }),
  listLfsObjects: () => requestJson<unknown>("/api/v1/lfs-objects").then(unwrapItems<LfsObjectDto>),
  registerLfsObject: (body: { repo_id: string; oid: string; size_bytes: number; storage_backend?: string; content_type?: string }) => {
    guardBodyUuids(body as Record<string, unknown>, ["repo_id"]);
    return requestJson<LfsObjectDto>("/api/v1/lfs-objects", { method: "POST", body });
  },
  verifyLfsObject: (objectId: string) =>
    requestJson<LfsObjectDto>(`/api/v1/lfs-objects/${assertUuid(objectId, "object_id")}/verify`, { method: "POST", body: {} }),
  parseLfsPointer: (pointer_text: string) =>
    requestJson<Record<string, unknown>>("/api/v1/lfs-objects/parse-pointer", { method: "POST", body: { pointer_text } }),
  buildLfsPointer: (oid: string, size_bytes: number) =>
    requestJson<Record<string, unknown>>("/api/v1/lfs-objects/build-pointer", { method: "POST", body: { oid, size_bytes } }),
  listLfsLocks: () => requestJson<unknown>("/api/v1/lfs-locks").then(unwrapItems<LfsLockDto>),
  acquireLfsLock: (body: { repo_id: string; path: string; refspec?: string; owner_name?: string; reason?: string }) => {
    guardBodyUuids(body as Record<string, unknown>, ["repo_id"]);
    return requestJson<LfsLockDto>("/api/v1/lfs-locks", { method: "POST", body });
  },
  unlockLfsLock: (lockId: string, body: { actor_name?: string; force?: boolean } = {}) =>
    requestJson<LfsLockDto>(`/api/v1/lfs-locks/${assertUuid(lockId, "lock_id")}/unlock`, { method: "POST", body }),
  forceUnlockLfsLock: (lockId: string, body: { actor_name?: string } = {}) =>
    requestJson<LfsLockDto>(`/api/v1/lfs-locks/${assertUuid(lockId, "lock_id")}/force-unlock`, { method: "POST", body }),
  listActionWorkflows: () => requestJson<unknown>("/api/v1/github-actions").then(unwrapItems<GitHubActionWorkflowDto>),
  validateActionWorkflow: (body: { raw_yaml: string }) =>
    requestJson<Record<string, unknown>>("/api/v1/github-actions/lint", { method: "POST", body }),
  validateActionUrl: (url: string) =>
    requestJson<Record<string, unknown>>("/api/v1/github-actions/validate-url", { method: "POST", body: { url } }),
  dryRunActionWorkflow: (body: { raw_yaml: string; event_name?: string; ref_name?: string; actor?: string; repository?: string; inputs?: Record<string, unknown>; fail_job_ids?: string[] }) =>
    requestJson<Record<string, unknown>>("/api/v1/github-actions/dry-run", { method: "POST", body }),
  listActionRuns: () => requestJson<unknown>("/api/v1/github-action-runs").then(unwrapItems<GitHubActionRunDto>),
  dispatchActionWorkflow: (workflowId: string, body: { event_name?: string; head_branch?: string; inputs?: Record<string, unknown> } = {}) =>
    requestJson<GitHubActionRunDto>(`/api/v1/github-actions/${assertUuid(workflowId, "workflow_id")}/dispatch`, { method: "POST", body }),
  listSshKeys: () => requestJson<unknown>("/api/v1/ssh-keys").then(unwrapItems<SshKeyRecordDto>),
  parseSshKey: (public_key: string) =>
    requestJson<Record<string, unknown>>("/api/v1/ssh-keys/parse", { method: "POST", body: { public_key } }),
  createSshKey: (body: { title: string; public_key: string; scopes_json?: string[]; is_agent_key?: boolean; is_signing_key?: boolean }) =>
    requestJson<SshKeyRecordDto>("/api/v1/ssh-keys", { method: "POST", body }),
  revokeSshKey: (keyId: string, reason = "Revoked by operator") =>
    requestJson<SshKeyRecordDto>(`/api/v1/ssh-keys/${assertUuid(keyId, "key_id")}/revoke`, { method: "POST", body: { reason } }),
  listAgentCards: () => requestJson<unknown>("/api/v1/agent-cards").then(unwrapItems<AgentRepoCardDto>),
  gradeAgentCard: (body: { agents_md?: string; skill_md?: string; model_card_md?: string }) =>
    requestJson<Record<string, unknown>>("/api/v1/agent-cards/grade", { method: "POST", body }),
  gradeAgentCardPreview: (body: { agents_md?: string; skill_md?: string; model_card_md?: string }) =>
    requestJson<Record<string, unknown>>("/api/v2/github-ai/agent-cards/grade-preview", { method: "POST", body }),
  listEvalLeaderboard: () => requestJson<unknown>("/api/v1/eval-leaderboard").then(unwrapItems<EvalLeaderboardEntryDto>),
  submitEvalEntry: (body: { repo_id: string; benchmark_suite: string; model_name: string; agent_harness?: string; overall_score: number; pass_rate_pct?: number; tamper_block_rate_pct?: number; avg_cost_usd?: number }) => {
    guardBodyUuids(body as Record<string, unknown>, ["repo_id"]);
    return requestJson<EvalLeaderboardEntryDto>("/api/v1/eval-leaderboard", { method: "POST", body });
  },
  semanticCodeSearch: (body: { query: string; repo_id?: string | null; limit?: number }) => {
    guardBodyUuids(body as Record<string, unknown>, ["repo_id"]);
    return requestJson<Record<string, unknown>>("/api/v2/github-ai/search/code", { method: "POST", body });
  },
  getExploreTrending: (language?: string) =>
    requestJson<Record<string, unknown>>(`/api/v2/github-ai/explore/trending${language ? `?language=${encodeURIComponent(language)}` : ""}`),
  getPrTrailTrainRollup: (repoId?: string) =>
    requestJson<Record<string, unknown>>(`/api/v2/github-ai/pr-trail-train/rollup${repoId ? `?repo_id=${assertUuid(repoId, "repo_id")}` : ""}`),
  getLfsSshHealth: () =>
    requestJson<Record<string, unknown>>("/api/v2/github-ai/lfs-ssh/health"),
  getGithubAiOverview: () =>
    requestJson<Record<string, unknown>>("/api/v2/github-ai/overview"),
};

export async function loadWorkspaceSnapshot(fallback: WorkspaceSnapshot): Promise<WorkspaceSnapshot> {
  const started = performance.now();
  const errors: string[] = [];
  let liveCount = 0;

  async function settle<T>(label: string, fn: () => Promise<T[]>, fb: T[]): Promise<T[]> {
    try {
      const data = await fn();
      liveCount += 1;
      return data.length > 0 ? data : fb;
    } catch (err) {
      errors.push(`${label}: ${err instanceof Error ? err.message : String(err)}`);
      return fb;
    }
  }

  const [
    organizations, repositories, branches, commits, tags, worktrees, protectionRules,
    sessions, memoryEdges, trails, evalRuns, tamperFindings, editRadii, waivers, comments,
    stacks, stackLayers, changeIds, mergeBatches, mergeQueue, bisectRuns, conflicts,
    runners, pipelines, stages, jobs, artifacts, packages, packageVersions,
    mirrors, secrets, webhooks, deliveries, auditLogs, mcpTools, mcpInvocations,
    epics, milestones, issueBoards, issues, mergeTrainCars, gitlabCiConfigs,
    wikiPages, codeSnippets, containerHelmArtifacts, agentFlowRuns,
    pullRequests, repoStars, repoForks, releases, discussions,
    lfsObjects, lfsLocks, actionWorkflows, actionRuns, sshKeys,
    agentCards, evalLeaderboard,
  ] = await Promise.all([
    settle("orgs", anvilApi.listOrgs, fallback.organizations),
    settle("repos", anvilApi.listRepos, fallback.repositories),
    settle("branches", anvilApi.listBranches, fallback.branches),
    settle("commits", anvilApi.listCommits, fallback.commits),
    settle("tags", anvilApi.listTags, fallback.tags),
    settle("worktrees", anvilApi.listWorktrees, fallback.worktrees),
    settle("protections", anvilApi.listProtections, fallback.protectionRules),
    settle("sessions", anvilApi.listSessions, fallback.sessions),
    settle("memoryEdges", anvilApi.listMemoryEdges, fallback.memoryEdges),
    settle("trails", anvilApi.listTrails, fallback.trails),
    settle("evalRuns", anvilApi.listEvalRuns, fallback.evalRuns),
    settle("tampers", anvilApi.listTamperFindings, fallback.tamperFindings),
    settle("radii", anvilApi.listEditRadii, fallback.editRadii),
    settle("waivers", anvilApi.listWaivers, fallback.waivers),
    settle("comments", anvilApi.listComments, fallback.comments),
    settle("stacks", anvilApi.listStacks, fallback.stacks),
    settle("stackLayers", anvilApi.listStackLayers, fallback.stackLayers),
    settle("changeIds", anvilApi.listChangeIds, fallback.changeIds),
    settle("mergeBatches", anvilApi.listMergeBatches, fallback.mergeBatches),
    settle("mergeQueue", anvilApi.listMergeQueue, fallback.mergeQueue),
    settle("bisectRuns", anvilApi.listBisectRuns, fallback.bisectRuns),
    settle("conflicts", anvilApi.listConflicts, fallback.conflicts),
    settle("runners", anvilApi.listRunners, fallback.runners),
    settle("pipelines", anvilApi.listPipelines, fallback.pipelines),
    settle("stages", anvilApi.listStages, fallback.stages),
    settle("jobs", anvilApi.listJobs, fallback.jobs),
    settle("artifacts", anvilApi.listArtifacts, fallback.artifacts),
    settle("packages", anvilApi.listPackages, fallback.packages),
    settle("packageVersions", anvilApi.listPackageVersions, fallback.packageVersions),
    settle("mirrors", anvilApi.listMirrors, fallback.mirrors),
    settle("secrets", anvilApi.listSecrets, fallback.secrets),
    settle("webhooks", anvilApi.listWebhooks, fallback.webhooks),
    settle("deliveries", anvilApi.listDeliveries, fallback.deliveries),
    settle("auditLogs", anvilApi.listAuditLogs, fallback.auditLogs),
    settle("mcpTools", anvilApi.listMcpTools, fallback.mcpTools),
    settle("mcpInvocations", anvilApi.listMcpInvocations, fallback.mcpInvocations),
    settle("epics", anvilApi.listEpics, fallback.epics),
    settle("milestones", anvilApi.listMilestones, fallback.milestones),
    settle("issueBoards", anvilApi.listIssueBoards, fallback.issueBoards),
    settle("issues", anvilApi.listIssues, fallback.issues),
    settle("mergeTrainCars", anvilApi.listMergeTrainCars, fallback.mergeTrainCars),
    settle("gitlabCiConfigs", anvilApi.listGitLabCiConfigs, fallback.gitlabCiConfigs),
    settle("wikiPages", anvilApi.listWikiPages, fallback.wikiPages),
    settle("codeSnippets", anvilApi.listCodeSnippets, fallback.codeSnippets),
    settle("containerHelmArtifacts", anvilApi.listContainerHelmArtifacts, fallback.containerHelmArtifacts),
    settle("agentFlowRuns", anvilApi.listAgentFlowRuns, fallback.agentFlowRuns),
    settle("pullRequests", anvilApi.listPullRequests, fallback.pullRequests),
    settle("repoStars", anvilApi.listRepoStars, fallback.repoStars),
    settle("repoForks", anvilApi.listRepoForks, fallback.repoForks),
    settle("releases", anvilApi.listReleases, fallback.releases),
    settle("discussions", anvilApi.listDiscussions, fallback.discussions),
    settle("lfsObjects", anvilApi.listLfsObjects, fallback.lfsObjects),
    settle("lfsLocks", anvilApi.listLfsLocks, fallback.lfsLocks),
    settle("actionWorkflows", anvilApi.listActionWorkflows, fallback.actionWorkflows),
    settle("actionRuns", anvilApi.listActionRuns, fallback.actionRuns),
    settle("sshKeys", anvilApi.listSshKeys, fallback.sshKeys),
    settle("agentCards", anvilApi.listAgentCards, fallback.agentCards),
    settle("evalLeaderboard", anvilApi.listEvalLeaderboard, fallback.evalLeaderboard),
  ]);

  return {
    mode: liveCount >= 10 ? "live" : "fallback",
    latencyMs: Math.max(1, Math.round(performance.now() - started)),
    loadedAt: new Date().toISOString(),
    errors,
    organizations, repositories, branches, commits, tags, worktrees, protectionRules,
    sessions, memoryEdges, trails, evalRuns, tamperFindings, editRadii, waivers, comments,
    stacks, stackLayers, changeIds, mergeBatches, mergeQueue, bisectRuns, conflicts,
    runners, pipelines, stages, jobs, artifacts, packages, packageVersions,
    mirrors, secrets, webhooks, deliveries, auditLogs, mcpTools, mcpInvocations,
    epics, milestones, issueBoards, issues, mergeTrainCars, gitlabCiConfigs,
    wikiPages, codeSnippets, containerHelmArtifacts, agentFlowRuns,
    pullRequests, repoStars, repoForks, releases, discussions,
    lfsObjects, lfsLocks, actionWorkflows, actionRuns, sshKeys,
    agentCards, evalLeaderboard,
  };
}
