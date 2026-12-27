import { useMemo, useState } from "react";
import {
  Award,
  Compass,
  FileCode2,
  GitFork,
  Search,
  ShieldAlert,
  Sparkles,
  Star,
  TrendingUp,
  Trophy,
  X,
} from "lucide-react";
import type { SharedViewProps } from "../App";
import {
  ApiError,
  anvilApi,
  assertUuid,
  type AgentRepoCardDto,
  type EvalLeaderboardEntryDto,
  type ReadinessGrade,
  type RepoForkDto,
  type RepositoryDto,
} from "../lib/api";
import { pillClass, statusTone, t } from "../lib/i18n";
import { VIRTUAL_REPO_FILES } from "../lib/seed";

type ExploreSubTab = "trending" | "cards" | "leaderboard" | "search";

interface CardGradeResult {
  score: number;
  grade: ReadinessGrade;
  breakdown: Record<string, number>;
  missing: string[];
  capabilities: string[];
  tools: string[];
  frameworks: string[];
  evalClaims: Array<{ metric: string; value: number; unit: string; notes: string }>;
  safetyHits: string[];
  licenseSpdx: string;
}

interface SearchHit {
  docPath: string;
  language: string;
  symbolName: string;
  symbolKind: string;
  lineNumber: number;
  snippet: string;
  matchToken: string;
  score: number;
}

const RUBRIC_CAPS: Array<{ key: string; label: string; cap: number }> = [
  { key: "architecture_overview", label: "Architecture", cap: 15 },
  { key: "verification_commands", label: "Verify Cmds", cap: 20 },
  { key: "safety_guardrails", label: "Safety", cap: 20 },
  { key: "tooling_and_contracts", label: "Contracts/MCP", cap: 15 },
  { key: "evals_and_benchmarks", label: "Evals", cap: 15 },
  { key: "structure_and_metadata", label: "Metadata", cap: 15 },
];

const REDOS_PRESETS = [
  "regex:/(a+)+$/",
  "regex:/(foo|foobar)+/",
  "lang:python validate_repo",
  "symbol:compute_diff_fingerprint",
];

function scoreToGrade(score: number): ReadinessGrade {
  if (score >= 93) return "A+";
  if (score >= 85) return "A";
  if (score >= 75) return "B";
  if (score >= 60) return "C";
  if (score >= 45) return "D";
  return "F";
}

function gradeAgentMarkdown(raw: string): CardGradeResult {
  const text = raw.replace(/\r\n/g, "\n");
  const fmMatch = /^---\s*\n([\s\S]*?)\n---\s*\n([\s\S]*)$/.exec(text);
  const fmBlock = fmMatch ? fmMatch[1] : "";
  const body = fmMatch ? fmMatch[2] : text;
  const pickList = (key: string): string[] => {
    const m = new RegExp(`^${key}:\\s*\\[([^\\]]*)\\]`, "m").exec(fmBlock);
    return m
      ? m[1].split(",").map((s) => s.trim().replace(/^['"]|['"]$/g, "")).filter(Boolean)
      : [];
  };
  const licMatch = /\b(Apache-2\.0|MIT|BSD-3-Clause|GPL-3\.0|AGPL-3\.0|ISC)\b/.exec(text);
  const capabilities = pickList("capabilities");
  const tools = pickList("tools");
  const frameworks = pickList("frameworks");
  const headings = [...body.matchAll(/^#{1,4}\s+(.+)$/gm)].map((m) => m[1]);
  const hasArch = /architecture|overview|design|topology/i.test(headings.join(" ") + body);
  const cmdMatches = body.match(/\b(pytest|ruff|mypy|vitest|npm\s+test|cargo\s+test|tsc|alembic)\b/gi) ?? [];
  const safetyWords = body.match(/\b(ssrf|traversal|secret|security|rbac|guard|tamper|owasp|sandbox|redos|hmac)\b/gi) ?? [];
  const safetyHits = [...new Set(safetyWords.map((w) => w.toUpperCase()))];
  const toolWords = body.match(/\b(mcp|openapi|sdk|rest\s+api|cli|webhook|lfs|ssh)\b/gi) ?? [];
  const evalRows = [...body.matchAll(/^\|\s*([^|\n]+?)\s*\|\s*([0-9]+(?:\.[0-9]+)?)\s*(%?)\s*\|\s*([^|\n]*)\|/gm)]
    .filter((m) => !/^[-:]+$/.test(m[1].trim()) && !/^(suite|metric|benchmark)$/i.test(m[1].trim()))
    .map((m) => ({ metric: m[1].trim(), value: Number(m[2]), unit: m[3] ? "pct" : "score", notes: m[4].trim() }));
  const evalMention = /\b(benchmark|eval|swe-bench|pass\s*rate|tamper|rubric|score)\b/i.test(body);

  const archScore = hasArch ? (body.length > 180 ? 15 : 11) : 3;
  const cmdScore = Math.min(20, cmdMatches.length * 6 + (body.includes("```") ? 4 : 0));
  const safetyScore = Math.min(20, safetyHits.length * 4.5 + (/never|block|reject/i.test(body) ? 4 : 0));
  const contractScore = Math.min(15, new Set(toolWords.map((x) => x.toLowerCase())).size * 3 + tools.length * 1.5);
  const evalScore = Math.min(15, evalRows.length * 6 + (evalMention ? 5 : 0));
  const metaScore = Math.min(
    15,
    (fmBlock ? 6 : 0) + (licMatch ? 4 : 0) + (capabilities.length > 0 ? 2.5 : 0) + (frameworks.length > 0 ? 2.5 : 0),
  );
  const breakdown: Record<string, number> = {
    architecture_overview: Number(archScore.toFixed(1)),
    verification_commands: Number(cmdScore.toFixed(1)),
    safety_guardrails: Number(safetyScore.toFixed(1)),
    tooling_and_contracts: Number(contractScore.toFixed(1)),
    evals_and_benchmarks: Number(evalScore.toFixed(1)),
    structure_and_metadata: Number(metaScore.toFixed(1)),
  };
  const missing = RUBRIC_CAPS.filter((c) => breakdown[c.key] < c.cap * 0.6).map((c) => c.key);
  const total = Math.min(100, Number(Object.values(breakdown).reduce((a, b) => a + b, 0).toFixed(1)));
  return {
    score: total,
    grade: scoreToGrade(total),
    breakdown,
    missing,
    capabilities,
    tools,
    frameworks,
    evalClaims: evalRows,
    safetyHits,
    licenseSpdx: licMatch ? licMatch[1] : "Unspecified",
  };
}

function checkClientRegexSafety(pattern: string): { safe: boolean; reason: string } {
  if (pattern.length > 256) return { safe: false, reason: "Pattern exceeds 256-character ReDoS safety cap" };
  if (/\((?:[^()\\]|\\.)*[+*](?:[^()\\]|\\.)*\)\s*(?:[+*]|\{\d+,?\d*\})/.test(pattern)) {
    return { safe: false, reason: "Nested quantifier detected (exponential backtracking risk)" };
  }
  if (/\(([^()|]+)\|([^()|]+)\)\s*[+*]/.test(pattern)) {
    const m = /\(([^()|]+)\|([^()|]+)\)\s*[+*]/.exec(pattern);
    if (m && (m[1].startsWith(m[2]) || m[2].startsWith(m[1]))) {
      return { safe: false, reason: "Overlapping alternation inside repeated group (ReDoS risk)" };
    }
  }
  if (/\\[1-9]/.test(pattern)) return { safe: false, reason: "Regex backreferences are disallowed by ReDoS policy" };
  if (/\(\?(?:=|!|<=|<!)/.test(pattern)) return { safe: false, reason: "Lookaround assertions are disallowed by ReDoS policy" };
  const braceHits = [...pattern.matchAll(/\{(\d+)(?:,(\d*))?\}/g)];
  for (const bh of braceHits) {
    const maxVal = Number(bh[2] || bh[1]);
    if (maxVal > 128) return { safe: false, reason: `Quantifier bound {${bh[1]},${bh[2] ?? ""}} exceeds 128` };
  }
  try {
    new RegExp(pattern, "i");
    return { safe: true, reason: "Validated linear-time pattern" };
  } catch (err) {
    return { safe: false, reason: err instanceof Error ? err.message : "Invalid regex syntax" };
  }
}

function extractSymbolFromLine(lang: string, line: string): { name: string; kind: string } | null {
  if (lang === "python") {
    const m = /^\s*(?:async\s+)?(def|class)\s+([A-Za-z_][A-Za-z0-9_]*)/.exec(line);
    return m ? { kind: m[1], name: m[2] } : null;
  }
  const ts = /^\s*(?:export\s+)?(?:async\s+)?(function|class|interface|const)\s+([A-Za-z_$][A-Za-z0-9_$]*)/.exec(line);
  return ts ? { kind: ts[1], name: ts[2] } : null;
}

function computeParetoIds(entries: EvalLeaderboardEntryDto[]): Set<string> {
  const optimal = new Set<string>();
  for (const a of entries) {
    const dominated = entries.some(
      (b) =>
        b.id !== a.id &&
        b.overall_score >= a.overall_score &&
        b.avg_cost_usd <= a.avg_cost_usd &&
        (b.overall_score > a.overall_score || b.avg_cost_usd < a.avg_cost_usd),
    );
    if (!dominated) optimal.add(a.id);
  }
  return optimal;
}

function ParetoScatterSvg({ entries, paretoIds }: { entries: EvalLeaderboardEntryDto[]; paretoIds: Set<string> }) {
  const w = 440;
  const h = 165;
  const pad = 28;
  const maxCost = Math.max(0.1, ...entries.map((e) => e.avg_cost_usd)) * 1.15;
  const minScore = Math.max(0, Math.min(...entries.map((e) => e.overall_score), 60) - 5);
  const maxScore = 100;
  const sx = (c: number) => pad + (c / maxCost) * (w - pad * 2);
  const sy = (s: number) => h - pad - ((s - minScore) / Math.max(1, maxScore - minScore)) * (h - pad * 2);
  const frontier = [...entries]
    .filter((e) => paretoIds.has(e.id))
    .sort((a, b) => a.avg_cost_usd - b.avg_cost_usd);
  const linePts = frontier.map((e) => `${sx(e.avg_cost_usd).toFixed(1)},${sy(e.overall_score).toFixed(1)}`).join(" ");

  return (
    <svg width="100%" height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-label="Pareto frontier cost versus eval score">
      <line x1={pad} y1={pad} x2={pad} y2={h - pad} stroke="#c8d0df" strokeWidth="1.2" />
      <line x1={pad} y1={h - pad} x2={w - pad} y2={h - pad} stroke="#c8d0df" strokeWidth="1.2" />
      <text x="4" y={pad + 4} fontSize="9.5" fill="#6b7280" fontFamily="monospace">100</text>
      <text x="6" y={h - pad} fontSize="9.5" fill="#6b7280" fontFamily="monospace">{Math.round(minScore)}</text>
      <text x={w - pad - 44} y={h - 8} fontSize="9.5" fill="#6b7280" fontFamily="monospace">${maxCost.toFixed(2)}/task</text>
      {frontier.length >= 2 && (
        <polyline fill="none" stroke="#0f766e" strokeWidth="1.6" strokeDasharray="4 3" points={linePts} />
      )}
      {entries.map((entry) => {
        const cx = sx(entry.avg_cost_usd);
        const cy = sy(entry.overall_score);
        const isOpt = paretoIds.has(entry.id);
        return (
          <g key={entry.id}>
            <circle cx={cx} cy={cy} r={isOpt ? 5.5 : 4} fill={isOpt ? "#0f766e" : "#94a3b8"} />
            <text x={Math.min(w - 86, cx + 7)} y={Math.max(12, cy + 3)} fontSize="9" fill="#111827" fontFamily="monospace">
              {entry.model_name.slice(0, 14)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function renderHighlightedSnippet(text: string, token: string) {
  if (!token) return text;
  const idx = text.toLowerCase().indexOf(token.toLowerCase());
  if (idx < 0) return text;
  return (
    <>
      {text.slice(0, idx)}
      <mark style={{ background: "#fde68a", color: "#111827", borderRadius: 2, padding: "0 2px" }}>
        {text.slice(idx, idx + token.length)}
      </mark>
      {text.slice(idx + token.length)}
    </>
  );
}

export default function ExploreHubView({
  snapshot,
  selectedRepoId,
  locale,
  isLoading,
  onPatchSnapshot,
  onAppendLog,
  onToast,
}: SharedViewProps) {
  const [subTab, setSubTab] = useState<ExploreSubTab>("trending");
  const [langFilter, setLangFilter] = useState("all");
  const [repoSearch, setRepoSearch] = useState("");
  const [sortBy, setSortBy] = useState<"velocity" | "stars" | "readiness">("velocity");
  const [forkModalRepo, setForkModalRepo] = useState<RepositoryDto | null>(null);
  const [forkBranchInput, setForkBranchInput] = useState("main");

  const [selectedCardId, setSelectedCardId] = useState(() => snapshot.agentCards[0]?.id ?? "");
  const [cardMarkdown, setCardMarkdown] = useState(() => snapshot.agentCards[0]?.raw_markdown ?? "");
  const [cardSourceFile, setCardSourceFile] = useState("AGENTS.md");
  const [busyCard, setBusyCard] = useState(false);

  const [selectedSuite, setSelectedSuite] = useState("anvil-swe-bench");
  const [evalModalOpen, setEvalModalOpen] = useState(false);
  const [newModelName, setNewModelName] = useState("llama-3.3-70b-instruct");
  const [newHarness, setNewHarness] = useState("anvil-eval-v3");
  const [newOverall, setNewOverall] = useState(86.5);
  const [newCost, setNewCost] = useState(0.11);

  const [codeQuery, setCodeQuery] = useState("lang:python validate_repo");
  const [searchError, setSearchError] = useState("");
  const [searchHits, setSearchHits] = useState<SearchHit[]>([]);
  const [searchExecuted, setSearchExecuted] = useState(false);
  const [searchStatus, setSearchStatus] = useState<number>(200);

  const currentActor = "vanceshelby";
  const repoStarStats = useMemo(() => {
    const map = new Map<string, { count: number; velocity: number; starredByMe: boolean }>();
    const anchor = Date.parse("2026-12-27T12:00:00Z");
    const k = Math.log(2) / 7;
    for (const repo of snapshot.repositories) {
      const active = snapshot.repoStars.filter((s) => s.repo_id === repo.id && s.is_active);
      let vel = 0;
      for (const s of active) {
        const ts = s.starred_at ? Date.parse(s.starred_at) : anchor;
        const ageDays = Math.max(0, (anchor - ts) / 86_400_000);
        vel += Math.exp(-k * ageDays);
      }
      map.set(repo.id, { count: active.length, velocity: Number(vel.toFixed(2)), starredByMe: active.some((s) => s.actor_login === currentActor), });
    }
    return map;
  }, [snapshot.repositories, snapshot.repoStars]);

  const cardByRepo = useMemo(() => {
    const map = new Map<string, AgentRepoCardDto>();
    for (const c of snapshot.agentCards) map.set(c.repo_id, c);
    return map;
  }, [snapshot.agentCards]);

  const rankedRepos = useMemo(() => {
    const q = repoSearch.trim().toLowerCase();
    return snapshot.repositories
      .filter((r) => langFilter === "all" || r.language === langFilter)
      .filter((r) => !q || r.slug.toLowerCase().includes(q) || r.description.toLowerCase().includes(q))
      .sort((a, b) => {
        const sa = repoStarStats.get(a.id) ?? { count: 0, velocity: 0 };
        const sb = repoStarStats.get(b.id) ?? { count: 0, velocity: 0 };
        const ca = cardByRepo.get(a.id)?.ai_readiness_score ?? 0;
        const cb = cardByRepo.get(b.id)?.ai_readiness_score ?? 0;
        if (sortBy === "stars") return sb.count - sa.count;
        if (sortBy === "readiness") return cb - ca;
        return sb.velocity - sa.velocity;
      });
  }, [snapshot.repositories, langFilter, repoSearch, sortBy, repoStarStats, cardByRepo]);

  const activeCard = useMemo(
    () => snapshot.agentCards.find((c) => c.id === selectedCardId) ?? snapshot.agentCards[0] ?? null,
    [snapshot.agentCards, selectedCardId],
  );
  const liveGrade = useMemo(() => gradeAgentMarkdown(cardMarkdown), [cardMarkdown]);

  const suiteEntries = useMemo(
    () =>
      snapshot.evalLeaderboard
        .filter((e) => e.benchmark_suite === selectedSuite)
        .sort((a, b) => b.overall_score - a.overall_score || a.rank_position - b.rank_position),
    [snapshot.evalLeaderboard, selectedSuite],
  );
  const paretoIds = useMemo(() => computeParetoIds(suiteEntries), [suiteEntries]);

  const runLocalAstSearch = (rawQuery: string) => {
    const trimmed = rawQuery.trim();
    if (!trimmed) {
      setSearchError("");
      setSearchHits([]);
      setSearchExecuted(true);
      setSearchStatus(200);
      return;
    }
    let langQual = "";
    let symQual = "";
    let regexPattern = "";
    const parts = trimmed.match(/(?:lang|symbol|regex):(?:"[^"]+"|\/\S+\/|\S+)|\S+/g) ?? [];
    const plainTerms: string[] = [];
    for (const part of parts) {
      if (part.startsWith("lang:")) langQual = part.slice(5).replace(/^"|"$/g, "").toLowerCase();
      else if (part.startsWith("symbol:")) symQual = part.slice(7).replace(/^"|"$/g, "").toLowerCase();
      else if (part.startsWith("regex:")) regexPattern = part.slice(6).replace(/^\/|\/$/g, "");
      else plainTerms.push(part.toLowerCase());
    }
    if (regexPattern) {
      const check = checkClientRegexSafety(regexPattern);
      if (!check.safe) {
        setSearchError(`HTTP 400 ReDoS Guard: ${check.reason}`);
        setSearchStatus(400);
        setSearchHits([]);
        setSearchExecuted(true);
        onAppendLog("audit", "err", `SEARCH_REDOS 400 blocked /${regexPattern}/ (${check.reason})`);
        return;
      }
    }
    const rx = regexPattern ? new RegExp(regexPattern, "i") : null;
    const hits: SearchHit[] = [];
    for (const doc of VIRTUAL_REPO_FILES) {
      if (langQual && doc.language !== langQual) continue;
      const lines = doc.content.split("\n");
      let currentSymbol = { name: "module", kind: "file" };
      for (let i = 0; i < lines.length; i += 1) {
        const line = lines[i];
        const sym = extractSymbolFromLine(doc.language, line);
        if (sym) currentSymbol = sym;
        const symMatch = !symQual || currentSymbol.name.toLowerCase().includes(symQual);
        const termHit = plainTerms.length === 0 || plainTerms.every((term) => line.toLowerCase().includes(term));
        const rxHit = !rx || rx.test(line);
        if (symMatch && termHit && rxHit && (plainTerms.length > 0 || rx || symQual)) {
          const matchToken = plainTerms[0] ?? symQual ?? (rx ? (line.match(rx)?.[0] ?? "") : "");
          hits.push({
            docPath: doc.path,
            language: doc.language,
            symbolName: currentSymbol.name,
            symbolKind: currentSymbol.kind,
            lineNumber: i + 1,
            snippet: line.trim(),
            matchToken,
            score: sym && symQual ? 98 : 82 + Math.max(0, 10 - i),
          });
        }
      }
    }
    setSearchError("");
    setSearchStatus(200);
    setSearchHits(hits.slice(0, 30));
    setSearchExecuted(true);
    onAppendLog("git", "ok", `AST_SEARCH "${trimmed}" -> ${hits.length} hit(s)`);
  };

  const handleSearchSubmit = async (overrideQuery?: string) => {
    const q = (overrideQuery ?? codeQuery).trim();
    if (overrideQuery !== undefined) setCodeQuery(overrideQuery);
    runLocalAstSearch(q);
    if (snapshot.mode === "live" && q) {
      try {
        await anvilApi.semanticCodeSearch({ query: q, repo_id: selectedRepoId || null, limit: 25 });
      } catch (err) {
        if (err instanceof ApiError && err.status === 400) {
          setSearchStatus(400);
          setSearchError(`HTTP 400 ReDoS Guard: ${err.detail}`);
          setSearchHits([]);
        }
      }
    }
  };

  const handleToggleStar = async (repo: RepositoryDto) => {
    try {
      const safeRepoId = assertUuid(repo.id, "repo_id");
      if (snapshot.mode === "live") {
        await anvilApi.toggleRepoStar({ repo_id: safeRepoId, actor_login: currentActor, source_surface: "explore" });
      }
      onPatchSnapshot((prev) => {
        const existing = prev.repoStars.find((s) => s.repo_id === safeRepoId && s.actor_login === currentActor);
        if (existing) {
          return {
            ...prev,
            repoStars: prev.repoStars.map((s) => (s.id === existing.id ? { ...s, is_active: !s.is_active } : s)),
          };
        }
        return {
          ...prev,
          repoStars: [
            {
              id: crypto.randomUUID(),
              org_id: repo.org_id,
              repo_id: safeRepoId,
              user_id: null,
              actor_login: currentActor,
              source_surface: "explore",
              list_bucket: "favorites",
              is_active: true,
              starred_at: new Date().toISOString(),
              created_at: new Date().toISOString(),
            },
            ...prev.repoStars,
          ],
        };
      });
      const wasStarred = repoStarStats.get(safeRepoId)?.starredByMe;
      onToast(wasStarred ? `Removed star from ${repo.slug}` : `Starred ${repo.slug}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Star toggle failed", "error");
    }
  };

  const handleConfirmFork = async () => {
    if (!forkModalRepo) return;
    try {
      const srcId = assertUuid(forkModalRepo.id, "source_repo_id");
      if (snapshot.mode === "live") {
        await anvilApi.createRepoFork({ source_repo_id: srcId });
      }
      const nextFork: RepoForkDto = {
        id: crypto.randomUUID(),
        org_id: forkModalRepo.org_id,
        source_repo_id: srcId,
        fork_repo_id: selectedRepoId || srcId,
        forked_by_id: null,
        fork_code: `FRK-${String(snapshot.repoForks.length + 1).padStart(4, "0")}`,
        default_branch: forkBranchInput.trim() || "main",
        sync_status: "in_sync",
        ahead_by: 0,
        behind_by: 0,
        last_synced_sha: "1a637eab423e703611a950db2fd1923a890dc25c",
        upstream_head_sha: "1a637eab423e703611a950db2fd1923a890dc25c",
        auto_sync_enabled: true,
        last_synced_at: new Date().toISOString(),
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      onPatchSnapshot((prev) => ({ ...prev, repoForks: [nextFork, ...prev.repoForks] }));
      onAppendLog("git", "ok", `FORK ${nextFork.fork_code} created from ${forkModalRepo.slug}`);
      onToast(`Forked ${forkModalRepo.slug} -> ${nextFork.fork_code}`);
      setForkModalRepo(null);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Fork failed", "error");
    }
  };

  const handleSaveCardGrade = async () => {
    if (!activeCard) return;
    setBusyCard(true);
    try {
      if (snapshot.mode === "live") {
        await anvilApi.gradeAgentCard(
          cardSourceFile === "SKILL.md"
            ? { skill_md: cardMarkdown }
            : cardSourceFile === "MODEL_CARD.md"
              ? { model_card_md: cardMarkdown }
              : { agents_md: cardMarkdown },
        );
      }
      onPatchSnapshot((prev) => ({
        ...prev,
        agentCards: prev.agentCards.map((c) =>
          c.id === activeCard.id
            ? {
                ...c,
                source_file: cardSourceFile,
                raw_markdown: cardMarkdown,
                ai_readiness_score: liveGrade.score,
                readiness_grade: liveGrade.grade,
                rubric_breakdown_json: liveGrade.breakdown,
                missing_sections_json: liveGrade.missing,
                capabilities_json: liveGrade.capabilities,
                tools_json: liveGrade.tools,
                frameworks_json: liveGrade.frameworks,
                safety_notes_json: liveGrade.safetyHits,
                eval_claims_json: liveGrade.evalClaims,
                is_verified: liveGrade.score >= 75,
                license_spdx: liveGrade.licenseSpdx,
              }
            : c,
        ),
      }));
      onAppendLog("mcp", "ok", `AGENT_CARD ${activeCard.card_code} graded ${liveGrade.grade} (${liveGrade.score})`);
      onToast(`Graded ${activeCard.card_code}: ${liveGrade.grade} (${liveGrade.score}/100)`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Card grading failed", "error");
    } finally {
      setBusyCard(false);
    }
  };

  const handleSubmitEval = async () => {
    const model = newModelName.trim();
    if (!model) return;
    try {
      const repoId = assertUuid(selectedRepoId || snapshot.repositories[0]?.id, "repo_id");
      if (snapshot.mode === "live") {
        await anvilApi.submitEvalEntry({
          repo_id: repoId,
          benchmark_suite: selectedSuite,
          model_name: model,
          agent_harness: newHarness.trim() || "anvil-eval-v3",
          overall_score: newOverall,
          pass_rate_pct: Math.max(0, newOverall - 3),
          tamper_block_rate_pct: 98.5,
          avg_cost_usd: newCost,
        });
      }
      const nextEntry: EvalLeaderboardEntryDto = {
        id: crypto.randomUUID(),
        org_id: snapshot.organizations[0]?.id ?? "",
        repo_id: repoId,
        agent_card_id: activeCard?.id ?? null,
        trail_eval_run_id: null,
        submitted_by_id: null,
        entry_code: `LBD-${String(snapshot.evalLeaderboard.length + 1).padStart(4, "0")}`,
        benchmark_suite: selectedSuite,
        model_name: model,
        agent_harness: newHarness.trim() || "anvil-eval-v3",
        version_tag: "v3.0.0",
        overall_score: newOverall,
        pass_rate_pct: Math.max(0, Number((newOverall - 3.2).toFixed(1))),
        tamper_block_rate_pct: 98.5,
        avg_latency_sec: 14.8,
        avg_cost_usd: newCost,
        tokens_per_task: 29400,
        tasks_total: 100,
        tasks_passed: Math.round(Math.max(0, newOverall - 3.2)),
        rank_position: 1,
        previous_rank: null,
        rank_delta: 0,
        verification_status: "pending",
        evidence_uri: `https://evals.anvil-labs.example/runs/${model}`,
        metadata_json: {},
        evaluated_at: new Date().toISOString(),
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      onPatchSnapshot((prev) => ({ ...prev, evalLeaderboard: [...prev.evalLeaderboard, nextEntry] }));
      onToast(`Submitted ${nextEntry.entry_code} to ${selectedSuite}`);
      setEvalModalOpen(false);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Eval submission failed", "error");
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", flex: 1, minHeight: 0, width: "100%" }}>
      <div className="ag-pane-head" style={{ flexWrap: "wrap", gap: 8 }}>
        <span className="ag-pane-title"><Compass size={13} aria-hidden="true" />{t(locale, "explore.title")}</span>
        <div className="ag-chip-row" role="tablist" aria-label="Explore AI Hub sections">
          {(
            [
              ["trending", t(locale, "explore.tabTrending"), <TrendingUp key="i" size={12} />],
              ["cards", t(locale, "explore.tabCards"), <Award key="i" size={12} />],
              ["leaderboard", t(locale, "explore.tabLeaderboard"), <Trophy key="i" size={12} />],
              ["search", t(locale, "explore.tabSearch"), <Search key="i" size={12} />],
            ] as const
          ).map(([id, label, icon]) => (
            <button key={id} type="button" role="tab" aria-selected={subTab === id} data-testid={`explore-subtab-${id}`} className={`ag-chip${subTab === id ? " active" : ""}`} onClick={() => setSubTab(id)}>
              <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>{icon}{label}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="ag-scroll-pad">
        <div className="ag-kpi-grid">
          <div className="ag-kpi-card"><div className="ag-kpi-label">Public AI Repos</div><div className="ag-kpi-val mono">{snapshot.repositories.length}</div></div>
          <div className="ag-kpi-card"><div className="ag-kpi-label">Active Stars / Forks</div><div className="ag-kpi-val mono">{snapshot.repoStars.filter((s) => s.is_active).length}<span style={{ fontSize: 12, color: "var(--ink-muted)" }}> / {snapshot.repoForks.length}</span></div></div>
          <div className="ag-kpi-card"><div className="ag-kpi-label">Top Readiness Grade</div><div className="ag-kpi-val mono" style={{ color: "var(--status-teal)" }}>{snapshot.agentCards.reduce((best, c) => (c.ai_readiness_score > best.ai_readiness_score ? c : best), snapshot.agentCards[0])?.readiness_grade ?? "C"}</div></div>
          <div className="ag-kpi-card"><div className="ag-kpi-label">Eval Submissions</div><div className="ag-kpi-val mono">{snapshot.evalLeaderboard.length}</div></div>
        </div>
        {isLoading && <div className="ag-skeleton" aria-label="Loading Explore Hub" />}
        {subTab === "trending" && (
          <div className="ag-card" data-testid="explore-panel-trending">
            <div className="ag-card-head">
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                <input className="ag-input" data-testid="explore-repo-filter" placeholder="Filter AI repos…" value={repoSearch} onChange={(e) => setRepoSearch(e.target.value)} style={{ width: 170 }} />
                <select className="ag-select" aria-label="Filter by language" value={langFilter} onChange={(e) => setLangFilter(e.target.value)}>
                  <option value="all">All languages</option><option value="python">Python</option><option value="typescript">TypeScript</option><option value="rust">Rust</option>
                </select>
                <select className="ag-select" aria-label="Sort repositories" value={sortBy} onChange={(e) => setSortBy(e.target.value as "velocity" | "stars" | "readiness")}>
                  <option value="velocity">Sort: Star Velocity</option><option value="stars">Sort: Total Stars</option><option value="readiness">Sort: AI Readiness</option>
                </select>
              </div>
              <span className={pillClass("cobalt")}>{rankedRepos.length} repositories</span>
            </div>
            <div className="ag-card-body" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))", gap: 10 }}>
              {rankedRepos.length === 0 ? (
                <div style={{ color: "var(--ink-muted)", padding: 14 }}>{t(locale, "common.empty")}</div>
              ) : (
                rankedRepos.map((repo) => {
                  const st = repoStarStats.get(repo.id) ?? { count: 0, velocity: 0, starredByMe: false };
                  const card = cardByRepo.get(repo.id);
                  return (
                    <div key={repo.id} className="ag-card" style={{ padding: 11, display: "flex", flexDirection: "column", gap: 7 }} data-testid={`repo-card-${repo.slug}`}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 6 }}>
                        <div>
                          <div className="mono" style={{ fontWeight: 700, fontSize: 12.5 }}>{(repo.org_slug ?? "anvil-labs")}/{repo.slug}</div>
                          <div style={{ fontSize: 11, color: "var(--ink-muted)" }}>{repo.name} · {repo.language}</div>
                        </div>
                        {card && <span className={pillClass(statusTone(card.readiness_grade))}>{card.readiness_grade} · {card.ai_readiness_score}</span>}
                      </div>
                      <div style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>{repo.description}</div>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                        <span className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)" }}>{t(locale, "explore.velocityLabel")}: {st.velocity}</span>
                        <div style={{ display: "flex", gap: 5 }}>
                          <button type="button" className={`ag-btn ag-btn-sm${st.starredByMe ? " ag-btn-teal" : ""}`} data-testid={`star-btn-${repo.slug}`} onClick={() => void handleToggleStar(repo)}>
                            <Star size={11} />{st.starredByMe ? t(locale, "explore.unstarRepo") : t(locale, "explore.starRepo")} ({st.count})
                          </button>
                          <button type="button" className="ag-btn ag-btn-sm" data-testid={`fork-btn-${repo.slug}`} onClick={() => { setForkBranchInput(repo.default_branch); setForkModalRepo(repo); }}>
                            <GitFork size={11} />{t(locale, "explore.forkRepo")}
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        )}
        {subTab === "cards" && (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: 12 }} data-testid="explore-panel-cards">
            <div className="ag-card">
              <div className="ag-card-head">
                <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                  <select className="ag-select mono" aria-label="Select Agent Card" value={activeCard?.id ?? ""} onChange={(e) => { const next = snapshot.agentCards.find((c) => c.id === e.target.value); setSelectedCardId(e.target.value); if (next) { setCardMarkdown(next.raw_markdown); setCardSourceFile(next.source_file); } }}>
                    {snapshot.agentCards.map((c) => <option key={c.id} value={c.id}>{c.card_code} · {c.model_or_agent_name} ({c.readiness_grade})</option>)}
                  </select>
                  <select className="ag-select mono" aria-label="Source file type" value={cardSourceFile} onChange={(e) => setCardSourceFile(e.target.value)}>
                    <option value="AGENTS.md">AGENTS.md</option><option value="SKILL.md">SKILL.md</option><option value="MODEL_CARD.md">MODEL_CARD.md</option>
                  </select>
                </div>
                <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="grade-card-btn" disabled={busyCard} onClick={() => void handleSaveCardGrade()}><Sparkles size={11} /> {t(locale, "explore.gradeCard")}</button>
              </div>
              <div className="ag-card-body"><textarea className="ag-textarea mono" aria-label="AGENTS.md markdown editor" data-testid="agent-card-editor" rows={16} style={{ width: "100%", fontSize: 11.25 }} value={cardMarkdown} onChange={(e) => setCardMarkdown(e.target.value)} /></div>
            </div>
            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700 }}>AI-Readiness Rubric Breakdown</span>
                <span className={pillClass(statusTone(liveGrade.grade))} data-testid="agent-card-grade-pill">Grade {liveGrade.grade} · {liveGrade.score}/100</span>
              </div>
              <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {RUBRIC_CAPS.map((axis) => {
                  const pts = liveGrade.breakdown[axis.key] ?? 0;
                  const pct = Math.min(100, Math.round((pts / axis.cap) * 100));
                  return (
                    <div key={axis.key}>
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11.5 }}><strong>{axis.label}</strong><span className="mono">{pts}/{axis.cap}</span></div>
                      <div className="ag-bar-bg"><div className="ag-bar-fill" style={{ width: `${pct}%`, background: pct >= 75 ? "var(--status-teal)" : pct >= 45 ? "var(--status-amber)" : "var(--status-crimson)" }} /></div>
                    </div>
                  );
                })}
                <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                  <span className={pillClass("neutral")}>SPDX: {liveGrade.licenseSpdx}</span>
                  {liveGrade.tools.map((tool) => <span key={tool} className={pillClass("cobalt")}>{tool}</span>)}
                  {liveGrade.missing.map((m) => <span key={m} className={pillClass("crimson")}>missing:{m}</span>)}
                </div>
              </div>
            </div>
          </div>
        )}
        {subTab === "leaderboard" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }} data-testid="explore-panel-leaderboard">
            <div className="ag-card">
              <div className="ag-card-head">
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {["anvil-swe-bench", "trail-integrity"].map((suite) => (
                    <button key={suite} type="button" data-testid={`suite-chip-${suite}`} className={`ag-chip mono${selectedSuite === suite ? " active" : ""}`} onClick={() => setSelectedSuite(suite)}>{suite}</button>
                  ))}
                </div>
                <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="open-eval-modal-btn" onClick={() => setEvalModalOpen(true)}><Trophy size={11} /> {t(locale, "explore.submitEval")}</button>
              </div>
              <div className="ag-table-wrap">
                <table className="ag-tbl" data-testid="eval-leaderboard-table">
                  <thead><tr><th>Rank</th><th>Model / Harness</th><th>Overall</th><th>Pass Rate</th><th>Tamper Block</th><th>Cost/Task</th><th>Pareto</th></tr></thead>
                  <tbody>
                    {suiteEntries.map((entry, idx) => (
                      <tr key={entry.id}>
                        <td className="mono">#{idx + 1} <span style={{ color: entry.rank_delta > 0 ? "var(--status-teal)" : entry.rank_delta < 0 ? "var(--status-crimson)" : "var(--ink-muted)", fontSize: 10 }}>{entry.rank_delta > 0 ? `▲${entry.rank_delta}` : entry.rank_delta < 0 ? `▼${Math.abs(entry.rank_delta)}` : "•"}</span></td>
                        <td><strong>{entry.model_name}</strong><div className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)" }}>{entry.agent_harness} · {entry.entry_code}</div></td>
                        <td className="mono" style={{ fontWeight: 700 }}>{entry.overall_score.toFixed(1)}</td>
                        <td className="mono">{entry.pass_rate_pct.toFixed(1)}%</td>
                        <td className="mono">{entry.tamper_block_rate_pct.toFixed(1)}%</td>
                        <td className="mono">${entry.avg_cost_usd.toFixed(2)}</td>
                        <td><span className={pillClass(paretoIds.has(entry.id) ? "teal" : "neutral")}>{paretoIds.has(entry.id) ? "OPTIMAL" : entry.verification_status}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
            <div className="ag-card">
              <div className="ag-card-head"><span style={{ fontWeight: 700 }}>Score vs. Cost Pareto Frontier ({selectedSuite})</span><span className={pillClass("teal")}>{paretoIds.size} Pareto-optimal</span></div>
              <div className="ag-card-body"><ParetoScatterSvg entries={suiteEntries} paretoIds={paretoIds} /></div>
            </div>
          </div>
        )}
        {subTab === "search" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }} data-testid="explore-panel-search">
            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 6 }}><FileCode2 size={13} /> Trigram & AST Semantic Code Search</span>
                <span className={pillClass(searchStatus === 400 ? "crimson" : "teal")} data-testid="search-status-badge">HTTP {searchStatus} · {searchStatus === 400 ? "ReDoS Blocked" : `${searchHits.length} hits`}</span>
              </div>
              <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <input className="ag-input mono" data-testid="ast-search-input" style={{ flex: 1, minWidth: 230 }} placeholder="lang:python symbol:validate_repo or regex:/pattern/" value={codeQuery} onChange={(e) => setCodeQuery(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") void handleSearchSubmit(); }} />
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="ast-search-btn" onClick={() => void handleSearchSubmit()}><Search size={11} /> {t(locale, "explore.searchBtn")}</button>
                </div>
                <div className="ag-chip-row">{REDOS_PRESETS.map((preset) => <button key={preset} type="button" className="ag-chip mono" onClick={() => void handleSearchSubmit(preset)}>{preset}</button>)}</div>
                {searchError && <div className="ag-alert-banner" data-testid="redos-error-banner"><span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}><ShieldAlert size={14} /> {searchError}</span></div>}
              </div>
            </div>
            <div className="ag-card">
              <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {!searchExecuted ? <div style={{ color: "var(--ink-muted)" }}>Run a semantic symbol or regex query above (nested quantifiers trigger ReDoS HTTP 400).</div> : searchHits.length === 0 ? <div style={{ color: "var(--ink-muted)" }}>{searchStatus === 400 ? "Query rejected by ReDoS safety gate." : t(locale, "common.empty")}</div> : searchHits.map((hit, idx) => (
                  <div key={`${hit.docPath}-${hit.lineNumber}-${idx}`} className="ag-code-box" style={{ fontSize: 11.25 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}><strong>{hit.docPath}:{hit.lineNumber}</strong><span className={pillClass("cobalt")}>{hit.symbolKind} {hit.symbolName} · {hit.score}</span></div>
                    <div>{renderHighlightedSnippet(hit.snippet, hit.matchToken)}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>
      {forkModalRepo && (
        <div className="ag-modal-backdrop" role="dialog" aria-modal="true" aria-label="Fork repository" onClick={() => setForkModalRepo(null)}>
          <div className="ag-palette" onClick={(e) => e.stopPropagation()}>
            <div className="ag-pane-head"><span className="ag-pane-title">Fork {forkModalRepo.slug}</span><button type="button" className="ag-btn ag-btn-sm" onClick={() => setForkModalRepo(null)}><X size={12} /></button></div>
            <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 10 }}>
              <label style={{ fontSize: 11.5, fontWeight: 600 }}>Default branch to track</label>
              <input className="ag-input mono" value={forkBranchInput} onChange={(e) => setForkBranchInput(e.target.value)} />
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                <button type="button" className="ag-btn ag-btn-sm" onClick={() => setForkModalRepo(null)}>{t(locale, "common.close")}</button>
                <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="confirm-fork-btn" onClick={() => void handleConfirmFork()}>Create Fork</button>
              </div>
            </div>
          </div>
        </div>
      )}
      {evalModalOpen && (
        <div className="ag-modal-backdrop" role="dialog" aria-modal="true" aria-label="Submit benchmark evaluation" onClick={() => setEvalModalOpen(false)}>
          <div className="ag-palette" onClick={(e) => e.stopPropagation()}>
            <div className="ag-pane-head"><span className="ag-pane-title">Submit Eval to {selectedSuite}</span><button type="button" className="ag-btn ag-btn-sm" onClick={() => setEvalModalOpen(false)}><X size={12} /></button></div>
            <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 8 }}>
              <input className="ag-input mono" placeholder="Model name" value={newModelName} onChange={(e) => setNewModelName(e.target.value)} />
              <input className="ag-input mono" placeholder="Agent harness" value={newHarness} onChange={(e) => setNewHarness(e.target.value)} />
              <div style={{ display: "flex", gap: 8 }}>
                <input className="ag-input mono" type="number" step="0.1" min={0} max={100} value={newOverall} onChange={(e) => setNewOverall(Number(e.target.value))} aria-label="Overall score" />
                <input className="ag-input mono" type="number" step="0.01" min={0} value={newCost} onChange={(e) => setNewCost(Number(e.target.value))} aria-label="Avg cost USD" />
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                <button type="button" className="ag-btn ag-btn-sm" onClick={() => setEvalModalOpen(false)}>{t(locale, "common.close")}</button>
                <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="submit-eval-confirm-btn" onClick={() => void handleSubmitEval()}>Submit Entry</button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
