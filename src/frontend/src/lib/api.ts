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
  };
}
