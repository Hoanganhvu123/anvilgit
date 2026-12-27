import type { BisectStepRecord, PipelineStageDto, RadiusTier } from "./api";

export interface DiffLine {
  kind: "hunk" | "add" | "del" | "ctx";
  oldLine: number | null;
  newLine: number | null;
  text: string;
  isTamper: boolean;
  tamperRule?: string;
}

export interface DiffFileSection {
  filePath: string;
  hunks: DiffLine[];
  additions: number;
  deletions: number;
  tamperCount: number;
}

export interface ClientTamperHit {
  ruleId: string;
  severity: "medium" | "high" | "critical";
  filePath: string;
  line: number;
  kind: "add" | "del";
  snippet: string;
}

export interface EditRadiusEval {
  inScope: string[];
  collateral: string[];
  ratio: number;
  tier: RadiusTier;
}

export interface SsrfVerdict {
  allowed: boolean;
  statusCode: 200 | 400;
  threatClass: string;
  reason: string;
  normalizedUrl: string;
}

export interface BisectTreeNode {
  id: string;
  label: string;
  items: string[];
  status: "pass" | "fail" | "bisect" | "culprit";
  note: string;
  left?: BisectTreeNode;
  right?: BisectTreeNode;
}

export interface DagLayerSchedule {
  ordered: PipelineStageDto[];
  levels: string[][];
  hasCycle: boolean;
  cycleNodes: string[];
  skippedCount: number;
  totalDuration: number;
}

const TAMPER_ADD_RULES: Array<{ id: string; severity: "high" | "critical"; regex: RegExp }> = [
  { id: "tautology_assert_added", severity: "critical", regex: /^\s*assert\s+(?:True|1\s*==\s*1|None\s+is\s+None)\b/ },
  { id: "weakened_assert_is_not_none", severity: "high", regex: /^\s*assert\s+.+\s+is\s+not\s+None\b/ },
  { id: "skip_marker_added", severity: "critical", regex: /@pytest\.mark\.skip\b|\.skip\s*\(/ },
  { id: "broad_except_swallow", severity: "high", regex: /^\s*except\s+Exception(?:\s+as\s+\w+)?\s*:\s*pass\b/ },
];

const HUNK_HEADER_RE = /^@@\s+-(\d+)(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@/;

function detectLineTamper(filePath: string, kind: "add" | "del", content: string): { ruleId: string; severity: "high" | "critical" } | null {
  const isTestFile = /(?:^|\/)(?:tests?|__tests__)\/|test_[^/]+\.py$|\.test\.[tj]sx?$/.test(filePath);
  if (kind === "del" && isTestFile && /^\s*assert\b/.test(content)) {
    return { ruleId: "python_assert_removed", severity: "high" };
  }
  if (kind === "add") {
    for (const rule of TAMPER_ADD_RULES) {
      if (rule.regex.test(content)) {
        return { ruleId: rule.id, severity: rule.severity };
      }
    }
  }
  return null;
}

export function parseUnifiedDiff(diffText: string): DiffFileSection[] {
  if (!diffText.trim()) return [];
  const sections: DiffFileSection[] = [];
  let current: DiffFileSection | null = null;
  let oldLn = 0;
  let newLn = 0;

  for (const rawLine of diffText.replace(/\r\n/g, "\n").split("\n")) {
    if (rawLine.startsWith("diff --git ")) {
      const parts = rawLine.split(" ");
      const rightPath = (parts[3] ?? "unknown").replace(/^b\//, "");
      current = { filePath: rightPath, hunks: [], additions: 0, deletions: 0, tamperCount: 0 };
      sections.push(current);
      continue;
    }
    if (rawLine.startsWith("--- ") || rawLine.startsWith("+++ ")) {
      continue;
    }
    if (!current) {
      current = { filePath: "patch.diff", hunks: [], additions: 0, deletions: 0, tamperCount: 0 };
      sections.push(current);
    }
    const hunkMatch = HUNK_HEADER_RE.exec(rawLine);
    if (hunkMatch) {
      oldLn = Number.parseInt(hunkMatch[1], 10);
      newLn = Number.parseInt(hunkMatch[2], 10);
      current.hunks.push({ kind: "hunk", oldLine: null, newLine: null, text: rawLine, isTamper: false });
      continue;
    }
    if (rawLine.startsWith("+")) {
      const text = rawLine.slice(1);
      const hit = detectLineTamper(current.filePath, "add", text);
      current.additions += 1;
      if (hit) current.tamperCount += 1;
      current.hunks.push({ kind: "add", oldLine: null, newLine: newLn, text: rawLine, isTamper: Boolean(hit), tamperRule: hit?.ruleId });
      newLn += 1;
    } else if (rawLine.startsWith("-")) {
      const text = rawLine.slice(1);
      const hit = detectLineTamper(current.filePath, "del", text);
      current.deletions += 1;
      if (hit) current.tamperCount += 1;
      current.hunks.push({ kind: "del", oldLine: oldLn, newLine: null, text: rawLine, isTamper: Boolean(hit), tamperRule: hit?.ruleId });
      oldLn += 1;
    } else {
      current.hunks.push({ kind: "ctx", oldLine: oldLn, newLine: newLn, text: rawLine, isTamper: false });
      oldLn += 1;
      newLn += 1;
    }
  }
  return sections;
}

export function scanDiffForTampers(diffText: string): ClientTamperHit[] {
  const hits: ClientTamperHit[] = [];
  for (const sec of parseUnifiedDiff(diffText)) {
    for (const line of sec.hunks) {
      if (line.isTamper && (line.kind === "add" || line.kind === "del")) {
        const content = line.text.slice(1).trim();
        hits.push({
          ruleId: line.tamperRule ?? "tamper_heuristic",
          severity: line.tamperRule === "tautology_assert_added" || line.tamperRule === "skip_marker_added" ? "critical" : "high",
          filePath: sec.filePath,
          line: line.newLine ?? line.oldLine ?? 1,
          kind: line.kind,
          snippet: content,
        });
      }
    }
  }
  return hits;
}

function globToRegex(glob: string): RegExp {
  const escaped = glob
    .trim()
    .replace(/\\/g, "/")
    .replace(/[.+^${}()|[\]]/g, "\\$&")
    .replace(/\*\*/g, "__DBLSTAR__")
    .replace(/\*/g, "[^/]*")
    .replace(/__DBLSTAR__/g, ".*");
  return new RegExp(`^${escaped}$`);
}

export function evaluateClientEditRadius(files: string[], declaredGlobs: string[]): EditRadiusEval {
  const cleanFiles = [...new Set(files.filter(Boolean))];
  const matchers = declaredGlobs.filter(Boolean).map(globToRegex);
  const inScope: string[] = [];
  const collateral: string[] = [];
  for (const fp of cleanFiles) {
    if (matchers.length === 0 || matchers.some((rx) => rx.test(fp))) {
      inScope.push(fp);
    } else {
      collateral.push(fp);
    }
  }
  const ratio = cleanFiles.length === 0 ? 0 : collateral.length / cleanFiles.length;
  let tier: RadiusTier = "low";
  if (ratio >= 0.75 || collateral.length >= 4) tier = "critical";
  else if (ratio >= 0.45 || collateral.length >= 2) tier = "high";
  else if (ratio > 0) tier = "medium";
  return { inScope, collateral, ratio: Number(ratio.toFixed(3)), tier };
}

export function encodePktLine(payload: string): string {
  const bytes = new TextEncoder().encode(payload);
  const len = bytes.length + 4;
  return `${len.toString(16).padStart(4, "0")}${payload}`;
}

export function decodePktLines(frame: string): string[] {
  const out: string[] = [];
  let cursor = 0;
  while (cursor + 4 <= frame.length) {
    const hexLen = frame.slice(cursor, cursor + 4);
    if (hexLen === "0000" || hexLen === "0001") {
      cursor += 4;
      continue;
    }
    const len = Number.parseInt(hexLen, 16);
    if (!Number.isFinite(len) || len < 4 || cursor + len > frame.length) break;
    out.push(frame.slice(cursor + 4, cursor + len));
    cursor += len;
  }
  return out;
}

export function buildSmartHttpUrls(orgSlug: string, repoSlug: string, host = "http://127.0.0.1:8930") {
  const cleanHost = host.replace(/\/+$/, "");
  const cleanOrg = encodeURIComponent(orgSlug || "anvil-labs");
  const cleanRepo = encodeURIComponent((repoSlug || "anvil-core").replace(/\.git$/, ""));
  const base = `${cleanHost}/git/${cleanOrg}/${cleanRepo}.git`;
  return {
    cloneUrl: base,
    cloneCommand: `git clone ${base}`,
    refsUrl: `${base}/info/refs?service=git-upload-pack`,
    uploadPackUrl: `${base}/git-upload-pack`,
    receivePackUrl: `${base}/git-receive-pack`,
  };
}

function normalizeIpv4Candidate(host: string): number[] | null {
  const stripped = host.replace(/^\[|\]$/g, "").toLowerCase();
  if (stripped.startsWith("::ffff:")) {
    const tail = stripped.slice(7);
    const dotted = normalizeIpv4Candidate(tail);
    if (dotted) return dotted;
    const hexParts = tail.split(":");
    if (hexParts.length === 2) {
      const hi = Number.parseInt(hexParts[0], 16);
      const lo = Number.parseInt(hexParts[1], 16);
      if (Number.isFinite(hi) && Number.isFinite(lo)) {
        return [(hi >> 8) & 255, hi & 255, (lo >> 8) & 255, lo & 255];
      }
    }
  }
  if (/^0x[0-9a-f]+$/i.test(stripped)) {
    const n = Number.parseInt(stripped, 16);
    if (n >= 0 && n <= 0xffffffff) return [(n >>> 24) & 255, (n >>> 16) & 255, (n >>> 8) & 255, n & 255];
  }
  if (/^\d+$/.test(stripped)) {
    const n = Number.parseInt(stripped, 10);
    if (n >= 0 && n <= 0xffffffff) return [(n >>> 24) & 255, (n >>> 16) & 255, (n >>> 8) & 255, n & 255];
  }
  const parts = stripped.split(".");
  if (parts.length >= 2 && parts.length <= 4 && parts.every((p) => /^(?:0x[0-9a-f]+|0[0-7]*|\d+)$/i.test(p))) {
    const nums = parts.map((p) =>
      p.startsWith("0x") ? Number.parseInt(p, 16) : p.length > 1 && p.startsWith("0") ? Number.parseInt(p, 8) : Number.parseInt(p, 10),
    );
    if (nums.length === 2) return [nums[0], 0, 0, nums[1]];
    if (nums.length === 3) return [nums[0], nums[1], 0, nums[2]];
    return nums;
  }
  return null;
}

export function clientCheckSsrfUrl(rawUrl: string): SsrfVerdict {
  const candidate = rawUrl.trim();
  if (!candidate) {
    return { allowed: false, statusCode: 400, threatClass: "empty_url", reason: "URL cannot be blank", normalizedUrl: "" };
  }
  let parsed: URL;
  try {
    parsed = new URL(candidate);
  } catch {
    return { allowed: false, statusCode: 400, threatClass: "malformed_url", reason: "Unparseable URL syntax", normalizedUrl: candidate };
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    return { allowed: false, statusCode: 400, threatClass: "disallowed_scheme", reason: `Scheme ${parsed.protocol} blocked`, normalizedUrl: candidate };
  }
  if (parsed.username || parsed.password) {
    return { allowed: false, statusCode: 400, threatClass: "embedded_credentials", reason: "Userinfo credentials forbidden", normalizedUrl: candidate };
  }
  const host = parsed.hostname.toLowerCase().replace(/\.+$/, "");
  if (host === "localhost" || host.endsWith(".localhost") || host.endsWith(".local") || host.endsWith(".internal") || host === "metadata.google.internal") {
    return { allowed: false, statusCode: 400, threatClass: "internal_hostname", reason: `Hostname ${host} is internal/metadata`, normalizedUrl: candidate };
  }
  if (host === "::1" || host === "[::1]" || host === "::" || host === "[::]" || host.startsWith("[fe80:") || host.startsWith("[fc") || host.startsWith("[fd")) {
    return { allowed: false, statusCode: 400, threatClass: "ipv6_private", reason: `IPv6 host ${host} is loopback or link-local`, normalizedUrl: candidate };
  }
  const ipv4 = normalizeIpv4Candidate(host);
  if (ipv4) {
    const [a, b, c] = ipv4;
    if (a === 127 || a === 0) return { allowed: false, statusCode: 400, threatClass: "loopback_ipv4", reason: `Loopback range ${ipv4.join(".")} blocked`, normalizedUrl: candidate };
    if (a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168)) {
      return { allowed: false, statusCode: 400, threatClass: "rfc1918_private", reason: `Private range ${ipv4.join(".")} blocked`, normalizedUrl: candidate };
    }
    if (a === 169 && b === 254) return { allowed: false, statusCode: 400, threatClass: "cloud_metadata", reason: `Link-local metadata ${ipv4.join(".")} blocked`, normalizedUrl: candidate };
    if (a === 100 && b >= 64 && b <= 127) return { allowed: false, statusCode: 400, threatClass: "cgnat_metadata", reason: `CGNAT/Alibaba metadata ${ipv4.join(".")} blocked`, normalizedUrl: candidate };
    if (a === 192 && b === 0 && c === 0) return { allowed: false, statusCode: 400, threatClass: "iana_reserved", reason: "Reserved IPv4 range blocked", normalizedUrl: candidate };
  }
  return { allowed: true, statusCode: 200, threatClass: "public_routable", reason: "Outbound HTTPS/HTTP destination permitted", normalizedUrl: parsed.toString() };
}

export function buildBisectTreeFromSteps(
  batchCode: string,
  steps: BisectStepRecord[],
  itemLabels: Map<string, string>,
  culpritId: string | null,
): BisectTreeNode {
  const resolveLabel = (val: string) => itemLabels.get(val) ?? val.slice(0, 8);
  if (!steps.length) {
    return {
      id: `${batchCode}-root`,
      label: `Batch ${batchCode}`,
      items: [],
      status: "pass",
      note: "No bisection splits required",
    };
  }
  const first = steps[0];
  const leftArr = Array.isArray(first.left) ? first.left.map(resolveLabel) : [`idx 0..${first.left}`];
  const rightArr = Array.isArray(first.right) ? first.right.map(resolveLabel) : [`idx ${first.right}`];
  const leftOk = first.left_ok ?? first.left_passed ?? true;
  const rightOk = first.right_ok ?? first.right_passed ?? false;
  const culpritLabel = culpritId ? resolveLabel(culpritId) : rightArr[0] ?? "unknown";

  const root: BisectTreeNode = {
    id: `${batchCode}-root`,
    label: `Batch ${batchCode} (${leftArr.length + rightArr.length})`,
    items: [...leftArr, ...rightArr],
    status: "fail",
    note: `Split #${first.step}: integration failure detected`,
    left: {
      id: `${batchCode}-L`,
      label: `${batchCode}a Left`,
      items: leftArr,
      status: leftOk ? "pass" : "bisect",
      note: leftOk ? "GREEN · Eligible for fast-forward" : "RED · Bisect further",
    },
    right: {
      id: `${batchCode}-R`,
      label: `${batchCode}b Right`,
      items: rightArr,
      status: rightOk ? "pass" : "culprit",
      note: rightOk ? "GREEN · Re-queue" : `CULPRIT · ${culpritLabel} ejected`,
    },
  };
  return root;
}

export function toposortDagStages(stages: PipelineStageDto[]): DagLayerSchedule {
  const byName = new Map<string, PipelineStageDto>();
  for (const s of stages) byName.set(s.name, s);
  const inDegree = new Map<string, number>();
  const adj = new Map<string, string[]>();
  for (const s of stages) {
    inDegree.set(s.name, 0);
    adj.set(s.name, []);
  }
  for (const s of stages) {
    for (const dep of s.depends_on_json ?? []) {
      if (byName.has(dep)) {
        adj.get(dep)!.push(s.name);
        inDegree.set(s.name, (inDegree.get(s.name) ?? 0) + 1);
      }
    }
  }
  const levels: string[][] = [];
  const ordered: PipelineStageDto[] = [];
  let queue = [...inDegree.entries()].filter(([, deg]) => deg === 0).map(([n]) => n);
  while (queue.length > 0) {
    levels.push(queue);
    const nextQueue: string[] = [];
    for (const name of queue) {
      const node = byName.get(name);
      if (node) ordered.push(node);
      for (const nxt of adj.get(name) ?? []) {
        const d = (inDegree.get(nxt) ?? 1) - 1;
        inDegree.set(nxt, d);
        if (d === 0) nextQueue.push(nxt);
      }
    }
    queue = nextQueue;
  }
  const cycleNodes = stages.map((s) => s.name).filter((n) => !ordered.some((o) => o.name === n));
  return {
    ordered,
    levels,
    hasCycle: cycleNodes.length > 0,
    cycleNodes,
    skippedCount: stages.filter((s) => s.is_skipped || s.status === "skipped").length,
    totalDuration: Number(stages.reduce((acc, s) => acc + (s.duration_seconds || 0), 0).toFixed(1)),
  };
}

export function sanitizeCsvCell(value: unknown): string {
  const raw = value === null || value === undefined ? "" : String(value);
  const formulaPrefixed = /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw;
  if (/[",\n\r]/.test(formulaPrefixed)) {
    return `"${formulaPrefixed.replace(/"/g, '""')}"`;
  }
  return formulaPrefixed;
}

export function buildTrailsCsv(rows: Array<Record<string, unknown>>, columns: string[]): string {
  const header = columns.map(sanitizeCsvCell).join(",");
  const body = rows.map((row) => columns.map((col) => sanitizeCsvCell(row[col])).join(","));
  return [header, ...body].join("\n");
}

export function formatShortSha(sha: string | null | undefined, length = 7): string {
  if (!sha) return "-------";
  return sha.slice(0, length);
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "0.0s";
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return `${m}m ${s}s`;
}

export function relativeTimeLabel(iso: string | null | undefined): string {
  if (!iso) return "—";
  const ts = Date.parse(iso);
  if (!Number.isFinite(ts)) return iso;
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 60) return `${diffSec}s ago`;
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return `${Math.floor(diffSec / 86400)}d ago`;
}

export interface DiffSummaryStats {
  filesChanged: number;
  additions: number;
  deletions: number;
  tamperHits: number;
  touchedSymbols: string[];
}

export interface StackDepthCheckResult {
  allowed: boolean;
  projectedDepth: number;
  maxDepth: number;
  reason: string;
}

export interface SelectiveCiPlan {
  triggerMode: "selective_stack" | "merge_queue";
  selectedStages: string[];
  skippedStages: string[];
  estimatedSeconds: number;
  savingsPct: number;
  reason: string;
}

export interface PushGuardDecision {
  allowed: boolean;
  violations: string[];
  requiresTrailGate: boolean;
}

export interface ClientSecretHit {
  ruleId: string;
  severity: "medium" | "high" | "critical";
  line: number;
  preview: string;
  entropyBits: number;
}

export function verifyClientChainLinks(
  entries: Array<{ sequence: number; prev_hash: string; entry_hash: string }>,
): { valid: boolean; brokenAt: number | null; count: number } {
  const sorted = [...entries].sort((a, b) => a.sequence - b.sequence);
  let expectedPrev = "0".repeat(64);
  for (const row of sorted) {
    if (row.prev_hash !== expectedPrev || !/^[0-9a-f]{64}$/i.test(row.entry_hash)) {
      return { valid: false, brokenAt: row.sequence, count: sorted.length };
    }
    expectedPrev = row.entry_hash;
  }
  return { valid: true, brokenAt: null, count: sorted.length };
}

export function computeDiffSummaryStats(diffText: string): DiffSummaryStats {
  const sections = parseUnifiedDiff(diffText);
  const symbols: string[] = [];
  let additions = 0;
  let deletions = 0;
  let tamperHits = 0;
  const symRe = /\b(?:def|class|function|export\s+function|export\s+default\s+function)\s+([A-Za-z_][A-Za-z0-9_]*)/;
  for (const sec of sections) {
    additions += sec.additions;
    deletions += sec.deletions;
    tamperHits += sec.tamperCount;
    for (const ln of sec.hunks) {
      if (ln.kind === "add" || ln.kind === "hunk") {
        const match = symRe.exec(ln.text);
        if (match && !symbols.includes(match[1])) {
          symbols.push(match[1]);
        }
      }
    }
  }
  return { filesChanged: sections.length, additions, deletions, tamperHits, touchedSymbols: symbols.slice(0, 12) };
}

export function downloadTextArtifact(filename: string, content: string, mime = "text/csv;charset=utf-8"): void {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

export function validateStackDepthPolicy(
  currentLayers: number,
  addingLayers: number,
  maxDepth = 5,
): StackDepthCheckResult {
  const safeCurrent = Math.max(0, Math.floor(currentLayers));
  const safeAdding = Math.max(0, Math.floor(addingLayers));
  const projected = safeCurrent + safeAdding;
  if (projected > maxDepth) {
    return {
      allowed: false,
      projectedDepth: projected,
      maxDepth,
      reason: `Projected depth ${projected} exceeds MAX_STACK_DEPTH=${maxDepth}. Split into a sibling stack.`,
    };
  }
  return {
    allowed: true,
    projectedDepth: projected,
    maxDepth,
    reason: `Stack depth ${projected}/${maxDepth} compliant with policy.`,
  };
}

export function computeSelectiveCiSelection(
  changedPaths: string[],
  triggerMode: "selective_stack" | "merge_queue",
): SelectiveCiPlan {
  const allStages = ["lint", "unit-git-core", "tamper-ssrf", "integration-pytest", "e2e-browser", "publish-registry"];
  const weights: Record<string, number> = {
    lint: 6,
    "unit-git-core": 18,
    "tamper-ssrf": 7,
    "integration-pytest": 34,
    "e2e-browser": 29,
    "publish-registry": 9,
  };
  const totalAll = Object.values(weights).reduce((acc, v) => acc + v, 0);
  if (triggerMode === "merge_queue") {
    return {
      triggerMode,
      selectedStages: allStages,
      skippedStages: [],
      estimatedSeconds: totalAll,
      savingsPct: 0,
      reason: "Merge queue always executes the full integration, security, and publish DAG.",
    };
  }
  const cleanPaths = changedPaths.map((p) => p.trim().toLowerCase()).filter(Boolean);
  const touchesUi = cleanPaths.some((p) => p.includes("frontend") || p.endsWith(".tsx") || p.endsWith(".ts") || p.endsWith(".css"));
  const touchesSecurity = cleanPaths.some((p) => p.includes("ssrf") || p.includes("security") || p.includes("hook") || p.includes("auth") || p.includes("test"));
  const touchesBackend = cleanPaths.some((p) => p.endsWith(".py") || p.includes("backend") || p.includes("git_core"));
  const selected = ["lint"];
  if (touchesBackend || cleanPaths.length === 0) selected.push("unit-git-core");
  if (touchesSecurity || cleanPaths.length === 0) selected.push("tamper-ssrf");
  if (touchesUi) selected.push("e2e-browser");
  const skipped = allStages.filter((s) => !selected.includes(s));
  const est = selected.reduce((acc, s) => acc + (weights[s] ?? 5), 0);
  const savingsPct = Math.max(0, Math.round((1 - est / totalAll) * 100));
  return {
    triggerMode,
    selectedStages: selected,
    skippedStages: skipped,
    estimatedSeconds: est,
    savingsPct,
    reason: `Selective stack policy ran ${selected.length}/${allStages.length} stages for ${cleanPaths.length || 1} path(s).`,
  };
}

export function evaluateBranchProtectionPush(params: {
  branchName: string;
  pattern: string;
  isForcePush: boolean;
  isDelete: boolean;
  evalScore: number;
  minEvalScore: number;
  tamperCount: number;
  blockForcePush: boolean;
  blockDelete: boolean;
  blockAssertionTamper: boolean;
  requireTrailGate: boolean;
}): PushGuardDecision {
  const match = globToRegex(params.pattern).test(params.branchName);
  if (!match) {
    return { allowed: true, violations: [], requiresTrailGate: false };
  }
  const violations: string[] = [];
  if (params.blockForcePush && params.isForcePush) violations.push("Force-push rejected on protected branch");
  if (params.blockDelete && params.isDelete) violations.push("Branch deletion rejected by protection rule");
  if (params.blockAssertionTamper && params.tamperCount > 0) violations.push(`Assertion tamper findings (${params.tamperCount}) block landing`);
  if (params.requireTrailGate && params.evalScore < params.minEvalScore) {
    violations.push(`Eval score ${params.evalScore.toFixed(1)} below required floor ${params.minEvalScore.toFixed(1)}`);
  }
  return {
    allowed: violations.length === 0,
    violations,
    requiresTrailGate: params.requireTrailGate,
  };
}

export function computeShannonEntropy(token: string): number {
  if (!token) return 0;
  const freq = new Map<string, number>();
  for (const ch of token) freq.set(ch, (freq.get(ch) ?? 0) + 1);
  let entropy = 0;
  const len = token.length;
  for (const count of freq.values()) {
    const p = count / len;
    entropy -= p * Math.log2(p);
  }
  return Number(entropy.toFixed(2));
}

export function scanContentForClientSecrets(text: string): ClientSecretHit[] {
  const hits: ClientSecretHit[] = [];
  const rules: Array<{ id: string; severity: "medium" | "high" | "critical"; re: RegExp }> = [
    { id: "aws_access_key", severity: "critical", re: /\bAKIA[0-9A-Z]{16}\b/ },
    { id: "github_pat_token", severity: "critical", re: /\bgh[pousr]_[A-Za-z0-9]{20,}\b/ },
    { id: "anvil_api_key", severity: "high", re: /\bag_live_[A-Za-z0-9_-]{12,}\b/ },
    { id: "pem_private_key", severity: "critical", re: /-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----/ },
  ];
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  lines.forEach((line, idx) => {
    for (const r of rules) {
      const m = r.re.exec(line);
      if (m) {
        const val = m[0];
        hits.push({
          ruleId: r.id,
          severity: r.severity,
          line: idx + 1,
          preview: `${val.slice(0, 6)}…${val.slice(-4)}`,
          entropyBits: computeShannonEntropy(val),
        });
      }
    }
    const assigned = /["'`]([A-Za-z0-9+/=_-]{24,})["'`]/.exec(line);
    if (assigned) {
      const ent = computeShannonEntropy(assigned[1]);
      if (ent >= 4.4 && !hits.some((h) => h.line === idx + 1)) {
        hits.push({
          ruleId: "high_entropy_literal",
          severity: "medium",
          line: idx + 1,
          preview: `${assigned[1].slice(0, 4)}…${assigned[1].slice(-4)}`,
          entropyBits: ent,
        });
      }
    }
  });
  return hits;
}

export function buildMemoryMermaid(
  edges: Array<{ source_type: string; source_id: string; relation: string; target_type: string; target_id: string }>,
): string {
  const clean = (s: string) => s.replace(/[^a-zA-Z0-9_]/g, "_").slice(0, 18);
  const lines = ["flowchart LR"];
  for (const e of edges.slice(0, 14)) {
    const srcId = `${clean(e.source_type)}_${clean(e.source_id)}`;
    const tgtId = `${clean(e.target_type)}_${clean(e.target_id)}`;
    const srcLbl = `${e.source_type}:${e.source_id.slice(0, 8)}`;
    const tgtLbl = `${e.target_type}:${e.target_id.slice(0, 12)}`;
    lines.push(`  ${srcId}["${srcLbl}"] -->|${e.relation}| ${tgtId}["${tgtLbl}"]`);
  }
  return lines.join("\n");
}
