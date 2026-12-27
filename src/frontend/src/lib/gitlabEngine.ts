import type {
  AgentFlowRunDto,
  AgentFlowStage,
  CiValidationStatus,
  ContainerHelmArtifactDto,
  EpicRecordDto,
  IssueBoardDto,
  IssueItemDto,
  MergeTrainCarDto,
  ProjectMilestoneDto,
  WikiPageDto,
} from "./api";
import { clientCheckSsrfUrl, type SsrfVerdict } from "./gitProtocol";

export const FLOW_STAGES: AgentFlowStage[] = [
  "issue",
  "plan",
  "worktree",
  "patch",
  "trail_gate",
  "merge_train",
  "completed",
];

export const FLOW_STAGE_TRANSITIONS: Record<AgentFlowStage, AgentFlowStage[]> = {
  issue: ["plan"],
  plan: ["worktree"],
  worktree: ["patch"],
  patch: ["trail_gate"],
  trail_gate: ["merge_train", "patch"],
  merge_train: ["completed"],
  completed: [],
};

export const REMOTE_SSRF_PRESETS: string[] = [
  "http://169.254.169.254/latest/meta-data",
  "http://0x7f000001/ci.yml",
  "http://[::ffff:127.0.0.1]/base.yml",
  "https://gitlab.example.com/ci/base.yml",
];

export const CI_RESERVED_KEYS = new Set([
  "stages",
  "variables",
  "include",
  "default",
  "workflow",
  "image",
  "services",
  "before_script",
  "after_script",
  "cache",
]);

export const MAX_TRAIN_LENGTH = 20;
export const MAX_MATRIX_JOBS = 128;
export const BUDGET_WARN_PCT = 80;

export interface ParsedCiJob {
  name: string;
  stage: string;
  needs: string[];
  extendsRef: string;
  matrixCount: number;
  hasRules: boolean;
  allowFailure: boolean;
}

export interface ParsedCiInclude {
  kind: "remote" | "local" | "template";
  value: string;
  ssrf: SsrfVerdict | null;
}

export interface ClientCiCompileResult {
  status: CiValidationStatus;
  stages: string[];
  includes: ParsedCiInclude[];
  jobs: ParsedCiJob[];
  dagLevels: string[][];
  hasCycle: boolean;
  errors: string[];
  warnings: string[];
  matrixJobsTotal: number;
  criticalPathDepth: number;
}

export interface CascadePreviewResult {
  ejectCode: string;
  upstreamSafe: string[];
  downstreamRebase: string[];
  fileOverlaps: Array<{ pair: string; files: string[] }>;
}

export interface EpicRollupResult {
  totalWeight: number;
  doneWeight: number;
  issueCount: number;
  pct: number;
}

export interface WipColumnStatus {
  col: string;
  count: number;
  limit: number | null;
  exceeded: boolean;
  atCapacity: boolean;
}

export interface BurndownPointCoord {
  x: number;
  y: number;
  date: string;
  ideal: number;
  actual: number;
}

export interface BurndownChartModel {
  maxWeight: number;
  width: number;
  height: number;
  pad: number;
  idealPoints: string;
  actualPoints: string;
  coords: BurndownPointCoord[];
  scopeDelta: number;
  remainingWeight: number;
}

export interface FlowBudgetStatus {
  budgetPct: number;
  tokenPct: number;
  stepPct: number;
  anyWarn: boolean;
  anyExceeded: boolean;
}

export interface RegistryPostureSummary {
  total: number;
  verifiedCount: number;
  unsignedCount: number;
  immutableCount: number;
  criticalVulns: number;
  highVulns: number;
  avgRiskScore: number;
}

export interface WikiResolutionResult {
  page: WikiPageDto | null;
  redirectedFrom: string | null;
  canonicalSlug: string;
}

export function normalizeWikiSlugLocal(raw: string): string {
  const cleaned = (raw || "").trim().toLowerCase().replace(/\\/g, "/");
  const segments: string[] = [];
  for (const part of cleaned.split("/")) {
    const normalized = part
      .replace(/[^a-z0-9._-]+/g, "-")
      .replace(/^[.-]+|[.-]+$/g, "");
    if (!normalized || normalized === "." || normalized === "..") continue;
    segments.push(normalized);
  }
  return segments.join("/") || "home";
}

export function resolveWikiBySlugOrAlias(
  pages: WikiPageDto[],
  query: string,
): WikiResolutionResult {
  const normalized = normalizeWikiSlugLocal(query);
  const direct = pages.find((w) => w.canonical_slug === normalized);
  if (direct) {
    return { page: direct, redirectedFrom: null, canonicalSlug: direct.canonical_slug };
  }
  const viaAlias = pages.find((w) =>
    w.alias_slugs_json.some((a) => normalizeWikiSlugLocal(a) === normalized),
  );
  if (viaAlias) {
    return {
      page: viaAlias,
      redirectedFrom: normalized,
      canonicalSlug: viaAlias.canonical_slug,
    };
  }
  return { page: null, redirectedFrom: null, canonicalSlug: normalized };
}

function parseYamlInlineList(raw: string): string[] {
  const inner = raw.trim().replace(/^\[|\]$/g, "");
  if (!inner) return [];
  return inner
    .split(",")
    .map((entry) => entry.trim().replace(/^['"]|['"]$/g, ""))
    .filter(Boolean);
}

function stripInlineYamlComment(line: string): string {
  let inSingle = false;
  let inDouble = false;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (ch === "'" && !inDouble) inSingle = !inSingle;
    else if (ch === '"' && !inSingle) inDouble = !inDouble;
    else if (ch === "#" && !inSingle && !inDouble && (i === 0 || /\s/.test(line[i - 1]))) {
      return line.slice(0, i);
    }
  }
  return line;
}

function detectExtendsCycles(
  jobs: Map<string, ParsedCiJob>,
  hiddenExtends: Map<string, string>,
): string[] {
  const errors: string[] = [];
  for (const startName of jobs.keys()) {
    const seen = new Set<string>([startName]);
    let cursor = jobs.get(startName)?.extendsRef ?? "";
    while (cursor) {
      if (seen.has(cursor)) {
        errors.push(`Cyclic 'extends:' chain detected involving '${cursor}'`);
        break;
      }
      seen.add(cursor);
      cursor = jobs.get(cursor)?.extendsRef ?? hiddenExtends.get(cursor) ?? "";
    }
  }
  return errors;
}

export function lintGitLabCiYaml(rawYaml: string): ClientCiCompileResult {
  const errors: string[] = [];
  const warnings: string[] = [];
  const stages: string[] = [];
  const includes: ParsedCiInclude[] = [];
  const hiddenJobs = new Set<string>();
  const hiddenExtends = new Map<string, string>();
  const jobMap = new Map<string, ParsedCiJob>();
  const secretVarRe = /(?:TOKEN|SECRET|PASSWORD|PRIVATE_KEY|API_KEY|ACCESS_KEY|CREDENTIAL)/i;
  const unsafeTagRe = /!!(?:python|ruby|perl|java|js|binary|exec)\b/i;

  let section = "";
  let currentJob = "";
  let subKey = "";
  let matrixDim = 1;
  let matrixRows = 0;

  const lines = rawYaml.replace(/\r\n/g, "\n").split("\n");
  for (let idx = 0; idx < lines.length; idx += 1) {
    const rawLine = lines[idx];
    if (unsafeTagRe.test(rawLine)) {
      errors.push(`Line ${idx + 1}: unsafe YAML deserialization tag blocked`);
    }
    const stripped = stripInlineYamlComment(rawLine);
    const trimmed = stripped.trim();
    if (!trimmed) continue;
    const indent = stripped.length - stripped.trimStart().length;

    if (indent === 0 && trimmed.includes(":")) {
      const colon = trimmed.indexOf(":");
      const key = trimmed.slice(0, colon).trim();
      const rest = trimmed.slice(colon + 1).trim();
      subKey = "";
      if (CI_RESERVED_KEYS.has(key)) {
        section = key;
        currentJob = "";
        if (key === "stages" && rest.startsWith("[")) {
          stages.push(...parseYamlInlineList(rest));
        }
      } else {
        section = "job";
        currentJob = key;
        if (key.startsWith(".")) {
          hiddenJobs.add(key);
        } else {
          jobMap.set(key, {
            name: key,
            stage: "test",
            needs: [],
            extendsRef: "",
            matrixCount: 1,
            hasRules: false,
            allowFailure: false,
          });
        }
      }
      continue;
    }

    if (section === "stages" && trimmed.startsWith("-")) {
      const val = trimmed.slice(1).trim().replace(/^['"]|['"]$/g, "");
      if (val) stages.push(val);
      continue;
    }
    if (section === "variables" && trimmed.includes(":")) {
      const colon = trimmed.indexOf(":");
      const vk = trimmed.slice(0, colon).trim();
      const vv = trimmed.slice(colon + 1).trim().replace(/^['"]|['"]$/g, "");
      if (secretVarRe.test(vk) && vv.length >= 6 && !vv.startsWith("$")) {
        warnings.push(`Variable '${vk}' resembles a plaintext secret; use masked CI variables`);
      }
      continue;
    }
    if (section === "include") {
      const incMatch = /^-\s*(remote|local|template)\s*:\s*(.+)$/i.exec(trimmed);
      if (incMatch) {
        const kind = incMatch[1].toLowerCase() as ParsedCiInclude["kind"];
        const value = incMatch[2].trim().replace(/^['"]|['"]$/g, "");
        if (kind === "remote") {
          const ssrf = clientCheckSsrfUrl(value);
          includes.push({ kind, value, ssrf });
          if (!ssrf.allowed) {
            errors.push(`SSRF 400 blocked remote include '${value}' (${ssrf.threatClass})`);
          }
        } else if (kind === "local" && (value.includes("..") || value.startsWith("/"))) {
          errors.push(`Path traversal blocked on local include '${value}'`);
          includes.push({ kind, value, ssrf: null });
        } else {
          includes.push({ kind, value, ssrf: null });
        }
      }
      continue;
    }
    if (section === "job" && currentJob.startsWith(".") && indent === 2 && trimmed.startsWith("extends:")) {
      const target = trimmed.slice(8).trim().replace(/^['"]|['"]$/g, "");
      if (target) hiddenExtends.set(currentJob, target);
      continue;
    }
    if (section === "job" && currentJob && !currentJob.startsWith(".")) {
      const job = jobMap.get(currentJob);
      if (!job) continue;
      if (indent === 2 && trimmed.includes(":")) {
        const colon = trimmed.indexOf(":");
        const jk = trimmed.slice(0, colon).trim();
        const jv = trimmed.slice(colon + 1).trim().replace(/^['"]|['"]$/g, "");
        subKey = jk;
        if (jk === "stage" && jv) job.stage = jv;
        else if (jk === "extends" && jv) job.extendsRef = jv;
        else if (jk === "needs" && jv.startsWith("[")) job.needs.push(...parseYamlInlineList(jv));
        else if (jk === "rules") job.hasRules = true;
        else if (jk === "allow_failure" && jv === "true") job.allowFailure = true;
        else if (jk === "parallel") {
          matrixDim = 1;
          matrixRows = 0;
        }
      } else if (subKey === "needs" && trimmed.startsWith("-")) {
        const dep = trimmed.slice(1).trim().replace(/^['"]|['"]$/g, "");
        if (dep) job.needs.push(dep);
      } else if (subKey === "parallel" && trimmed.includes("[") && trimmed.includes("]")) {
        const listPart = trimmed.slice(trimmed.indexOf("["));
        const count = Math.max(1, parseYamlInlineList(listPart).length);
        matrixDim *= count;
        matrixRows += 1;
        if (matrixRows > 0) job.matrixCount = Math.min(MAX_MATRIX_JOBS * 2, matrixDim);
      }
    }
  }

  const jobs = [...jobMap.values()];
  const effectiveStages = stages.length > 0 ? stages : [...new Set(jobs.map((j) => j.stage))];
  for (const job of jobs) {
    if (!effectiveStages.includes(job.stage)) {
      warnings.push(`Job '${job.name}' uses undeclared stage '${job.stage}'`);
    }
    if (job.extendsRef && !hiddenJobs.has(job.extendsRef) && !jobMap.has(job.extendsRef)) {
      errors.push(`Job '${job.name}' extends unknown template '${job.extendsRef}'`);
    }
    if (job.matrixCount > MAX_MATRIX_JOBS) {
      errors.push(`Job '${job.name}' matrix expands to ${job.matrixCount} variants (cap ${MAX_MATRIX_JOBS})`);
    }
  }
  errors.push(...detectExtendsCycles(jobMap, hiddenExtends));

  const indeg = new Map<string, number>();
  const adj = new Map<string, string[]>();
  for (const job of jobs) {
    indeg.set(job.name, 0);
    adj.set(job.name, []);
  }
  for (const job of jobs) {
    for (const dep of job.needs) {
      if (!jobMap.has(dep)) {
        errors.push(`Job '${job.name}' needs missing job '${dep}'`);
        continue;
      }
      adj.get(dep)!.push(job.name);
      indeg.set(job.name, (indeg.get(job.name) ?? 0) + 1);
    }
  }
  const dagLevels: string[][] = [];
  const visited = new Set<string>();
  let frontier = [...indeg.entries()].filter(([, d]) => d === 0).map(([k]) => k);
  while (frontier.length > 0) {
    dagLevels.push(frontier);
    const next: string[] = [];
    for (const node of frontier) {
      visited.add(node);
      for (const nxt of adj.get(node) ?? []) {
        const rem = (indeg.get(nxt) ?? 1) - 1;
        indeg.set(nxt, rem);
        if (rem === 0) next.push(nxt);
      }
    }
    frontier = next;
  }
  const hasCycle = visited.size !== jobs.length;
  if (hasCycle) errors.push("Cyclic 'needs:' dependency graph detected across CI jobs");

  const hasSsrf = includes.some((inc) => inc.kind === "remote" && inc.ssrf && !inc.ssrf.allowed);
  const status: CiValidationStatus = hasSsrf
    ? "blocked_ssrf"
    : errors.length > 0
      ? "invalid"
      : warnings.length > 0
        ? "warning"
        : "valid";

  return {
    status,
    stages: effectiveStages,
    includes,
    jobs,
    dagLevels,
    hasCycle,
    errors,
    warnings,
    matrixJobsTotal: jobs.reduce((acc, j) => acc + j.matrixCount, 0),
    criticalPathDepth: dagLevels.length,
  };
}

export function computeTrainCascadePreview(
  cars: MergeTrainCarDto[],
  ejectCarId: string,
): CascadePreviewResult {
  const ordered = [...cars]
    .filter((c) => c.status !== "cancelled")
    .sort((a, b) => a.position - b.position || a.car_code.localeCompare(b.car_code));
  const target = ordered.find((c) => c.id === ejectCarId);
  const targetPos = target?.position ?? Number.MAX_SAFE_INTEGER;
  const upstreamSafe = ordered
    .filter((c) => c.id !== ejectCarId && c.position < targetPos)
    .map((c) => c.car_code);
  const downstreamRebase = ordered
    .filter((c) => c.id !== ejectCarId && c.position >= targetPos && c.status !== "merged" && c.status !== "ejected")
    .map((c) => c.car_code);
  const fileOverlaps: Array<{ pair: string; files: string[] }> = [];
  for (let i = 0; i < ordered.length; i += 1) {
    for (let j = i + 1; j < ordered.length; j += 1) {
      const a = ordered[i];
      const b = ordered[j];
      const shared = a.changed_files_json.filter((f) => b.changed_files_json.includes(f));
      if (shared.length > 0) {
        fileOverlaps.push({ pair: `${a.car_code} <-> ${b.car_code}`, files: shared });
      }
    }
  }
  return {
    ejectCode: target?.car_code ?? ejectCarId.slice(0, 8),
    upstreamSafe,
    downstreamRebase,
    fileOverlaps,
  };
}

export function computeEpicRollup(
  epic: EpicRecordDto,
  epics: EpicRecordDto[],
  issues: IssueItemDto[],
): EpicRollupResult {
  const visited = new Set<string>();
  const collect = (id: string): { total: number; done: number; count: number } => {
    if (visited.has(id)) return { total: 0, done: 0, count: 0 };
    visited.add(id);
    const linked = issues.filter((i) => i.epic_id === id);
    let total = linked.reduce((acc, i) => acc + i.weight, 0);
    let done = linked.filter((i) => i.state === "closed").reduce((acc, i) => acc + i.weight, 0);
    let count = linked.length;
    for (const child of epics.filter((e) => e.parent_epic_id === id)) {
      const sub = collect(child.id);
      total += sub.total;
      done += sub.done;
      count += sub.count;
    }
    return { total, done, count };
  };
  const agg = collect(epic.id);
  const totalWeight = agg.total > 0 ? agg.total : epic.weight_total;
  const doneWeight = agg.total > 0 ? agg.done : epic.completed_weight;
  const pct =
    totalWeight > 0 ? Math.round((Math.min(doneWeight, totalWeight) * 10000) / totalWeight) / 100 : 0;
  return { totalWeight, doneWeight, issueCount: agg.count || epic.issue_count, pct };
}

export function computeBoardWipStatuses(
  board: IssueBoardDto | null,
  issues: IssueItemDto[],
): WipColumnStatus[] {
  if (!board) return [];
  return board.columns_json.map((col) => {
    const count = issues.filter((i) => i.board_column === col).length;
    const rawLimit = board.wip_limits_json[col];
    const limit = typeof rawLimit === "number" && rawLimit > 0 ? rawLimit : null;
    return {
      col,
      count,
      limit,
      exceeded: limit !== null && count > limit,
      atCapacity: limit !== null && count === limit,
    };
  });
}

export function detectIssueBlockerCycles(issues: IssueItemDto[]): string[][] {
  const byCode = new Map(issues.map((i) => [i.issue_code, i]));
  const cycles: string[][] = [];
  const visiting = new Set<string>();
  const done = new Set<string>();

  const dfs = (code: string, stack: string[]) => {
    if (done.has(code)) return;
    if (visiting.has(code)) {
      const start = stack.indexOf(code);
      if (start >= 0) cycles.push([...stack.slice(start), code]);
      return;
    }
    visiting.add(code);
    stack.push(code);
    const node = byCode.get(code);
    for (const dep of node?.blocked_by_codes_json ?? []) {
      if (byCode.has(dep)) dfs(dep, stack);
    }
    stack.pop();
    visiting.delete(code);
    done.add(code);
  };

  for (const code of byCode.keys()) dfs(code, []);
  return cycles;
}

export function buildBurndownChartModel(milestone: ProjectMilestoneDto): BurndownChartModel {
  const pts = milestone.burndown_snapshot_json;
  const maxWeight = Math.max(
    milestone.total_weight,
    ...pts.map((p) => Math.max(p.ideal_remaining_weight, p.actual_remaining_weight)),
    1,
  );
  const width = 440;
  const height = 152;
  const pad = 26;
  const toX = (idx: number) => pad + (idx / Math.max(1, pts.length - 1)) * (width - pad * 2);
  const toY = (val: number) => height - pad - (val / maxWeight) * (height - pad * 2);
  const coords = pts.map((p, i) => ({
    x: Number(toX(i).toFixed(1)),
    y: Number(toY(p.actual_remaining_weight).toFixed(1)),
    date: p.date,
    ideal: p.ideal_remaining_weight,
    actual: p.actual_remaining_weight,
  }));
  const last = pts[pts.length - 1];
  const remainingWeight = last ? last.actual_remaining_weight : Math.max(0, milestone.total_weight - milestone.completed_weight);
  const scopeDelta = last ? Number((last.actual_remaining_weight - last.ideal_remaining_weight).toFixed(1)) : 0;
  return {
    maxWeight,
    width,
    height,
    pad,
    idealPoints: coords.map((c) => `${c.x},${toY(c.ideal).toFixed(1)}`).join(" "),
    actualPoints: coords.map((c) => `${c.x},${c.y}`).join(" "),
    coords,
    scopeDelta,
    remainingWeight,
  };
}

export function computeBudgetPct(used: number, maxCap: number): number {
  if (maxCap <= 0) return 0;
  return Math.min(100, Math.round((Math.max(0, used) * 1000) / maxCap) / 10);
}

export function evaluateFlowBudgetStatus(flow: AgentFlowRunDto): FlowBudgetStatus {
  const budgetPct = flow.budget_utilization_pct ?? computeBudgetPct(flow.spent_budget_usd, flow.max_budget_usd);
  const tokenPct = flow.token_utilization_pct ?? computeBudgetPct(flow.tokens_used, flow.max_tokens);
  const stepPct = flow.step_utilization_pct ?? computeBudgetPct(flow.steps_executed, flow.max_steps);
  const maxPct = Math.max(budgetPct, tokenPct, stepPct);
  return {
    budgetPct,
    tokenPct,
    stepPct,
    anyWarn: maxPct >= BUDGET_WARN_PCT,
    anyExceeded: maxPct >= 100,
  };
}

export function computeArtifactRiskScore(art: ContainerHelmArtifactDto): number {
  const raw = art.vuln_critical * 40 + art.vuln_high * 15 + art.vuln_medium * 4 + art.vuln_low;
  const unsignedPenalty = art.signature_status === "unsigned" || art.signature_status === "cosign_failed" ? 20 : 0;
  return Math.min(100, raw + unsignedPenalty);
}

export function summarizeRegistryPosture(artifacts: ContainerHelmArtifactDto[]): RegistryPostureSummary {
  const total = artifacts.length;
  const verifiedCount = artifacts.filter(
    (a) => a.signature_status === "cosign_verified" || a.signature_status === "kms_signed",
  ).length;
  const unsignedCount = artifacts.filter((a) => a.signature_status === "unsigned").length;
  const immutableCount = artifacts.filter((a) => a.is_immutable).length;
  const criticalVulns = artifacts.reduce((acc, a) => acc + a.vuln_critical, 0);
  const highVulns = artifacts.reduce((acc, a) => acc + a.vuln_high, 0);
  const totalRisk = artifacts.reduce((acc, a) => acc + (a.vuln_risk_score ?? computeArtifactRiskScore(a)), 0);
  return {
    total,
    verifiedCount,
    unsignedCount,
    immutableCount,
    criticalVulns,
    highVulns,
    avgRiskScore: total > 0 ? Math.round((totalRisk * 10) / total) / 10 : 0,
  };
}

export function buildLocalIssueDraft(params: {
  orgId: string;
  repoId: string;
  boardId: string | null;
  epicId: string | null;
  milestoneId: string | null;
  nextIid: number;
  title: string;
  weight: number;
}): IssueItemDto {
  const now = new Date().toISOString();
  const code = `ISS-${String(params.nextIid).padStart(4, "0")}`;
  return {
    id: crypto.randomUUID(),
    org_id: params.orgId,
    repo_id: params.repoId,
    board_id: params.boardId,
    epic_id: params.epicId,
    milestone_id: params.milestoneId,
    linked_trail_id: null,
    worktree_id: null,
    issue_iid: params.nextIid,
    issue_code: code,
    title: params.title,
    description: "Created via AnvilGit Kanban workbench",
    issue_type: "issue",
    state: "opened",
    board_column: "backlog",
    priority: "medium",
    severity: "medium",
    weight: params.weight,
    labels_json: ["triage"],
    confidential: false,
    author_id: null,
    assignee_id: null,
    triage_confidence: 0.72,
    triage_rationale: "Auto-queued in backlog",
    time_estimate_sec: params.weight * 7200,
    time_spent_sec: 0,
    discussion_count: 0,
    upvotes: 0,
    blocked_by_codes_json: [],
    due_date: null,
    closed_at: null,
    created_at: now,
    updated_at: now,
  };
}

export function buildLocalTrainCarDraft(params: {
  orgId: string;
  repoId: string;
  seq: number;
  pos: number;
  sourceBranch: string;
  targetBranch: string;
  parentSha: string;
}): MergeTrainCarDto {
  const code = `CAR-${String(params.seq).padStart(4, "0")}`;
  return {
    id: crypto.randomUUID(),
    org_id: params.orgId,
    repo_id: params.repoId,
    trail_id: null,
    batch_id: null,
    pipeline_run_id: null,
    worktree_id: null,
    car_code: code,
    target_branch: params.targetBranch,
    source_branch: params.sourceBranch,
    source_sha: "77aa88bb99cc00dd11ee22ff3344556677889900",
    target_sha: params.parentSha,
    speculative_sha: `4a11c0001111222233334444555566667777${String(params.pos).padStart(4, "0")}`,
    merged_ref: `refs/merge-requests/${params.targetBranch}/train-${code}-p${params.pos}`,
    position: params.pos,
    status: "waiting",
    changed_files_json: ["src/backend/base/src/anvilgit_base/api/v1/router.py"],
    auto_merge_enabled: true,
    rebase_required: false,
    conflict_detected: false,
    eject_reason: "",
    duration_seconds: 0,
    enqueued_at: new Date().toISOString(),
    started_at: null,
    completed_at: null,
  };
}

export function buildLocalWikiDraft(orgId: string, repoId: string, title: string): WikiPageDto {
  const slug = normalizeWikiSlugLocal(title);
  const now = new Date().toISOString();
  return {
    id: crypto.randomUUID(),
    org_id: orgId,
    repo_id: repoId,
    slug,
    canonical_slug: slug,
    alias_slugs_json: [],
    title,
    format: "markdown",
    content: `# ${title}\n\nCreated in AnvilGit v2.0 Wiki.`,
    content_sha256: "7a11e2d3c4a500112233445566778899aabbccddeeff0011223344556677ffff",
    summary: `Draft wiki page for ${slug}`,
    parent_slug: "home",
    commit_sha: "1a637eab423e703611a950db2fd1923a890dc25c",
    version_number: 1,
    word_count: 8,
    is_home: false,
    is_archived: false,
    created_at: now,
    updated_at: now,
  };
}

export function buildLocalFlowDraft(params: {
  orgId: string;
  repoId: string;
  seq: number;
  issueId: string | null;
  issueCode: string;
  maxBudgetUsd: number;
}): AgentFlowRunDto {
  const now = new Date().toISOString();
  const code = `FLW-${String(params.seq).padStart(4, "0")}`;
  return {
    id: crypto.randomUUID(),
    org_id: params.orgId,
    repo_id: params.repoId,
    issue_id: params.issueId,
    trail_id: null,
    worktree_id: null,
    session_id: null,
    pipeline_run_id: null,
    merge_train_car_id: null,
    flow_code: code,
    flow_kind: "issue_to_merge_train",
    current_stage: "issue",
    status: "queued",
    branch_name: `duo/${params.issueCode.toLowerCase()}-flow`,
    plan_json: { issue_code: params.issueCode, declared_globs: ["src/**"] },
    patch_diff: "",
    stage_history_json: [{ from_stage: "none", to_stage: "issue", status: "queued", timestamp: now }],
    checkpoints_json: [{ checkpoint_id: `chk-${code.toLowerCase()}`, stage: "issue", rollback_ref: "main" }],
    max_budget_usd: params.maxBudgetUsd,
    spent_budget_usd: 0,
    max_tokens: 180000,
    tokens_used: 0,
    max_steps: 20,
    steps_executed: 0,
    rollback_ref: "d2b4ea8a9dfe76c767bfd53b7e7d90b7cae7c5dc",
    error_summary: "",
    started_at: now,
    completed_at: null,
    created_at: now,
    updated_at: now,
  };
}
