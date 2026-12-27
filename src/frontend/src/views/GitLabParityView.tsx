import type { ReactNode } from "react";
import { useMemo, useState } from "react";
import {
  AlertTriangle, BookOpen, Code2, Copy, Download, GitBranch, Kanban,
  PackageCheck, Play, Plus, RotateCcw, Scissors, ShieldAlert, ShieldCheck,
  Sparkles, TrainFront, Workflow,
} from "lucide-react";
import type { SharedViewProps } from "../App";
import {
  anvilApi, assertUuid, type AgentFlowRunDto, type CodeSnippetDto,
  type IssueItemDto, type MergeTrainCarDto, type ProjectMilestoneDto, type WikiPageDto,
} from "../lib/api";
import {
  buildBurndownChartModel, buildLocalFlowDraft, buildLocalIssueDraft,
  buildLocalTrainCarDraft, buildLocalWikiDraft, computeBoardWipStatuses,
  computeBudgetPct, computeEpicRollup, computeTrainCascadePreview,
  detectIssueBlockerCycles, evaluateFlowBudgetStatus, FLOW_STAGES,
  lintGitLabCiYaml, REMOTE_SSRF_PRESETS, resolveWikiBySlugOrAlias,
  summarizeRegistryPosture,
} from "../lib/gitlabEngine";
import {
  buildTrailsCsv, clientCheckSsrfUrl, downloadTextArtifact, formatBytes,
  formatDuration, formatShortSha, scanContentForClientSecrets, type SsrfVerdict,
} from "../lib/gitProtocol";
import { pillClass, statusLabel, statusTone, t } from "../lib/i18n";

type GitLabTab = "boards" | "ci" | "trains" | "knowledge" | "duo";

function MilestoneBurndownSvg({ milestone }: { milestone: ProjectMilestoneDto }) {
  const model = buildBurndownChartModel(milestone);
  return (
    <svg width="100%" height={model.height} viewBox={`0 0 ${model.width} ${model.height}`} role="img" aria-label={`Burndown chart for ${milestone.milestone_code}`}>
      <line x1={model.pad} y1={model.pad} x2={model.pad} y2={model.height - model.pad} stroke="#c8d0df" strokeWidth="1.2" />
      <line x1={model.pad} y1={model.height - model.pad} x2={model.width - model.pad} y2={model.height - model.pad} stroke="#c8d0df" strokeWidth="1.2" />
      <text x="6" y={model.pad + 4} fontSize="9.5" fill="#6b7280" fontFamily="monospace">{model.maxWeight}</text>
      <text x="12" y={model.height - model.pad} fontSize="9.5" fill="#6b7280" fontFamily="monospace">0</text>
      {model.coords.length >= 2 && (
        <>
          <polyline fill="none" stroke="#94a3b8" strokeWidth="1.6" strokeDasharray="5 4" points={model.idealPoints} />
          <polyline fill="none" stroke="#1d4ed8" strokeWidth="2.2" points={model.actualPoints} />
          {model.coords.map((c) => (
            <circle key={c.date} cx={c.x} cy={c.y} r="3" fill="#1d4ed8" />
          ))}
        </>
      )}
      {model.coords.length > 0 && (
        <>
          <text x={model.pad} y={model.height - 8} fontSize="9.5" fill="#6b7280" fontFamily="monospace">{model.coords[0].date}</text>
          <text x={model.width - model.pad - 62} y={model.height - 8} fontSize="9.5" fill="#6b7280" fontFamily="monospace">{model.coords[model.coords.length - 1].date}</text>
        </>
      )}
    </svg>
  );
}

export default function GitLabParityView({
  snapshot, selectedRepoId, locale, onPatchSnapshot, onAppendLog, onToast,
}: SharedViewProps) {
  const [subTab, setSubTab] = useState<GitLabTab>("boards");
  const [selectedBoardId, setSelectedBoardId] = useState(() => snapshot.issueBoards[0]?.id ?? "");
  const [selectedMilestoneId, setSelectedMilestoneId] = useState(() => snapshot.milestones[0]?.id ?? "");
  const [issueSearch, setIssueSearch] = useState("");
  const [wipOverride, setWipOverride] = useState(false);
  const [newIssueTitle, setNewIssueTitle] = useState("");
  const [newIssueWeight, setNewIssueWeight] = useState(2);

  const [selectedCiId, setSelectedCiId] = useState(() => snapshot.gitlabCiConfigs[0]?.id ?? "");
  const [yamlDraft, setYamlDraft] = useState(() => snapshot.gitlabCiConfigs[0]?.raw_yaml ?? "");
  const [remoteIncludeInput, setRemoteIncludeInput] = useState(REMOTE_SSRF_PRESETS[0]);
  const [remoteIncludeVerdict, setRemoteIncludeVerdict] = useState<SsrfVerdict>(() => clientCheckSsrfUrl(REMOTE_SSRF_PRESETS[0]));

  const [trainBranch, setTrainBranch] = useState("main");
  const [newCarBranch, setNewCarBranch] = useState("feat/duo-patch-guard");
  const [previewEjectId, setPreviewEjectId] = useState(() => snapshot.mergeTrainCars[1]?.id ?? "");

  const [selectedWikiId, setSelectedWikiId] = useState(() => snapshot.wikiPages[0]?.id ?? "");
  const [wikiAliasQuery, setWikiAliasQuery] = useState("");
  const [wikiRedirectNotice, setWikiRedirectNotice] = useState("");
  const [newWikiTitle, setNewWikiTitle] = useState("");
  const [selectedSnippetId, setSelectedSnippetId] = useState(() => snapshot.codeSnippets[0]?.id ?? "");
  const [artifactKindFilter, setArtifactKindFilter] = useState("all");

  const [selectedFlowId, setSelectedFlowId] = useState(() => snapshot.agentFlowRuns[0]?.id ?? "");
  const [newFlowBudget, setNewFlowBudget] = useState(5);
  const [busyOp, setBusyOp] = useState("");

  const activeBoard = useMemo(
    () => snapshot.issueBoards.find((b) => b.id === selectedBoardId) ?? snapshot.issueBoards[0] ?? null,
    [snapshot.issueBoards, selectedBoardId],
  );
  const activeMilestone = useMemo(
    () => snapshot.milestones.find((m) => m.id === selectedMilestoneId) ?? snapshot.milestones[0] ?? null,
    [snapshot.milestones, selectedMilestoneId],
  );
  const compiledCi = useMemo(() => lintGitLabCiYaml(yamlDraft), [yamlDraft]);
  const blockerCycles = useMemo(() => detectIssueBlockerCycles(snapshot.issues), [snapshot.issues]);

  const boardIssues = useMemo(() => {
    const q = issueSearch.trim().toLowerCase();
    return snapshot.issues.filter((iss) => {
      if (activeBoard && activeBoard.labels_filter_json.length > 0 && !activeBoard.labels_filter_json.some((l) => iss.labels_json.includes(l))) return false;
      if (!q) return true;
      return iss.issue_code.toLowerCase().includes(q) || iss.title.toLowerCase().includes(q) || iss.labels_json.some((l) => l.toLowerCase().includes(q));
    });
  }, [snapshot.issues, activeBoard, issueSearch]);

  const wipStatuses = useMemo(() => computeBoardWipStatuses(activeBoard, boardIssues), [activeBoard, boardIssues]);
  const wipBreaches = useMemo(() => wipStatuses.filter((s) => s.exceeded), [wipStatuses]);
  const branchCars = useMemo(
    () => [...snapshot.mergeTrainCars].filter((c) => c.target_branch === trainBranch).sort((a, b) => a.position - b.position || a.car_code.localeCompare(b.car_code)),
    [snapshot.mergeTrainCars, trainBranch],
  );
  const cascadePreview = useMemo(() => computeTrainCascadePreview(branchCars, previewEjectId || branchCars[0]?.id || ""), [branchCars, previewEjectId]);
  const activeWiki = useMemo<WikiPageDto | null>(() => snapshot.wikiPages.find((w) => w.id === selectedWikiId) ?? snapshot.wikiPages[0] ?? null, [snapshot.wikiPages, selectedWikiId]);
  const activeSnippet = useMemo<CodeSnippetDto | null>(() => snapshot.codeSnippets.find((s) => s.id === selectedSnippetId) ?? snapshot.codeSnippets[0] ?? null, [snapshot.codeSnippets, selectedSnippetId]);
  const snippetSecrets = useMemo(() => (activeSnippet ? scanContentForClientSecrets(activeSnippet.content) : []), [activeSnippet]);
  const filteredArtifacts = useMemo(() => (artifactKindFilter === "all" ? snapshot.containerHelmArtifacts : snapshot.containerHelmArtifacts.filter((a) => a.artifact_kind === artifactKindFilter)), [snapshot.containerHelmArtifacts, artifactKindFilter]);
  const registryPosture = useMemo(() => summarizeRegistryPosture(filteredArtifacts), [filteredArtifacts]);
  const activeFlow = useMemo<AgentFlowRunDto | null>(() => snapshot.agentFlowRuns.find((f) => f.id === selectedFlowId) ?? snapshot.agentFlowRuns[0] ?? null, [snapshot.agentFlowRuns, selectedFlowId]);
  const activeFlowBudget = useMemo(() => (activeFlow ? evaluateFlowBudgetStatus(activeFlow) : null), [activeFlow]);
  const totalFlowSpent = useMemo(() => snapshot.agentFlowRuns.reduce((acc, f) => acc + f.spent_budget_usd, 0), [snapshot.agentFlowRuns]);
  const totalFlowCap = useMemo(() => snapshot.agentFlowRuns.reduce((acc, f) => acc + f.max_budget_usd, 0), [snapshot.agentFlowRuns]);

  const activeRepoId = () => selectedRepoId || snapshot.repositories[0]?.id || "";
  const activeOrgId = () => snapshot.organizations[0]?.id ?? "";

  const handleMoveIssue = async (issue: IssueItemDto, targetCol: string) => {
    if (!activeBoard) return;
    const status = wipStatuses.find((w) => w.col === targetCol);
    if (status?.limit && status.count >= status.limit && issue.board_column !== targetCol && !wipOverride) {
      onToast(t(locale, "gitlab.wipWarning", { col: targetCol, count: status.count + 1, limit: status.limit }), "error");
      return;
    }
    try {
      const safeId = assertUuid(issue.id, "issue_id");
      if (snapshot.mode === "live") {
        await anvilApi.moveIssueColumn(safeId, { target_column: targetCol, board_id: activeBoard.id, allow_wip_override: wipOverride });
      }
      const nextState = targetCol === "done" ? "closed" : targetCol === "blocked" ? "blocked" : targetCol === "in_review" ? "in_review" : targetCol === "in_progress" ? "in_progress" : "opened";
      onPatchSnapshot((prev) => ({
        ...prev,
        issues: prev.issues.map((i) => (i.id === safeId ? { ...i, board_column: targetCol, state: nextState } : i)),
      }));
      onAppendLog("audit", "ok", `ISSUE ${issue.issue_code} moved ${issue.board_column} -> ${targetCol}`);
      onToast(`${issue.issue_code} -> ${targetCol}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Issue move failed", "error");
    }
  };

  const handleCreateIssue = async () => {
    const title = newIssueTitle.trim();
    if (!title) return;
    setBusyOp("new-issue");
    try {
      const nextIid = Math.max(0, ...snapshot.issues.map((i) => i.issue_iid)) + 1;
      const created = snapshot.mode === "live"
        ? await anvilApi.createIssue({ repo_id: activeRepoId(), board_id: activeBoard?.id ?? null, milestone_id: activeMilestone?.id ?? null, title, weight: newIssueWeight, board_column: "backlog" })
        : buildLocalIssueDraft({ orgId: activeOrgId(), repoId: activeRepoId(), boardId: activeBoard?.id ?? null, epicId: snapshot.epics[0]?.id ?? null, milestoneId: activeMilestone?.id ?? null, nextIid, title, weight: newIssueWeight });
      onPatchSnapshot((prev) => ({ ...prev, issues: [created, ...prev.issues] }));
      setNewIssueTitle("");
      onToast(`Created ${created.issue_code}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Issue creation failed", "error");
    } finally {
      setBusyOp("");
    }
  };

  const handleTestRemoteInclude = async (candidateUrl?: string) => {
    const url = (candidateUrl ?? remoteIncludeInput).trim();
    setRemoteIncludeInput(url);
    const verdict = clientCheckSsrfUrl(url);
    setRemoteIncludeVerdict(verdict);
    if (snapshot.mode === "live") {
      try {
        await anvilApi.validateCiInclude(url);
      } catch (err) {
        onAppendLog("audit", "err", `SSRF INCLUDE BLOCKED ${url} (${err instanceof Error ? err.message : "400"})`);
        return;
      }
    }
    onAppendLog("ci", verdict.allowed ? "ok" : "err", `CI_INCLUDE ${verdict.statusCode} ${url} [${verdict.threatClass}]`);
  };

  const handleCompileCi = async () => {
    setBusyOp("compile-ci");
    try {
      if (snapshot.mode === "live") {
        await anvilApi.compileGitLabCi({ raw_yaml: yamlDraft, ref_name: "main" });
      }
      onAppendLog("ci", compiledCi.status === "valid" ? "ok" : "warn", `COMPILE .gitlab-ci.yml status=${compiledCi.status} jobs=${compiledCi.jobs.length} matrix=${compiledCi.matrixJobsTotal}`);
      onToast(`.gitlab-ci.yml compiled: ${compiledCi.status.toUpperCase()}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "CI compile rejected", "error");
    } finally {
      setBusyOp("");
    }
  };

  const handleEnqueueCar = async () => {
    const branch = newCarBranch.trim();
    if (!branch) return;
    setBusyOp("enqueue-car");
    try {
      const nextPos = Math.max(0, ...branchCars.map((c) => c.position)) + 1;
      const parentSha = branchCars[branchCars.length - 1]?.speculative_sha ?? "d2b4ea8a9dfe76c767bfd53b7e7d90b7cae7c5dc";
      const car = snapshot.mode === "live"
        ? await anvilApi.enqueueMergeTrainCar({ repo_id: activeRepoId(), source_branch: branch, target_branch: trainBranch })
        : buildLocalTrainCarDraft({ orgId: activeOrgId(), repoId: activeRepoId(), seq: snapshot.mergeTrainCars.length + 1, pos: nextPos, sourceBranch: branch, targetBranch: trainBranch, parentSha });
      onPatchSnapshot((prev) => ({ ...prev, mergeTrainCars: [...prev.mergeTrainCars, car] }));
      setNewCarBranch("");
      onToast(`Car ${car.car_code} boarded ${trainBranch} train`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Train admission rejected", "error");
    } finally {
      setBusyOp("");
    }
  };

  const handleEjectCar = async (car: MergeTrainCarDto) => {
    try {
      const safeId = assertUuid(car.id, "car_id");
      if (snapshot.mode === "live") await anvilApi.ejectMergeTrainCar(safeId, "Reviewer cascade ejection");
      const plan = computeTrainCascadePreview(branchCars, safeId);
      onPatchSnapshot((prev) => ({
        ...prev,
        mergeTrainCars: prev.mergeTrainCars.map((c) =>
          c.id === safeId
            ? { ...c, status: "ejected", eject_reason: "Operator ejected; downstream cars rebasing" }
            : plan.downstreamRebase.includes(c.car_code) ? { ...c, rebase_required: true, status: "rebasing" } : c,
        ),
      }));
      onAppendLog("git", "warn", `TRAIN EJECT ${car.car_code}; cascade=${plan.downstreamRebase.join(",") || "none"}`);
      onToast(`Ejected ${car.car_code}; ${plan.downstreamRebase.length} car(s) rebasing`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Eject failed", "error");
    }
  };

  const handleAdvanceTrain = async () => {
    try {
      const repoId = assertUuid(activeRepoId(), "repo_id");
      if (snapshot.mode === "live") await anvilApi.advanceMergeTrain(repoId, trainBranch);
      onPatchSnapshot((prev) => ({
        ...prev,
        mergeTrainCars: prev.mergeTrainCars.map((c) =>
          c.target_branch === trainBranch && c.status === "running"
            ? { ...c, status: "merged", rebase_required: false }
            : c.target_branch === trainBranch && c.status === "waiting" && !c.conflict_detected ? { ...c, status: "running" } : c,
        ),
      }));
      onAppendLog("git", "ok", `TRAIN ADVANCE branch=${trainBranch}`);
      onToast(`Advanced ${trainBranch} merge train`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Train advance failed", "error");
    }
  };

  const handleLookupWikiAlias = () => {
    const resolved = resolveWikiBySlugOrAlias(snapshot.wikiPages, wikiAliasQuery);
    if (!resolved.page) {
      setWikiRedirectNotice("");
      onToast(`No wiki page matching '${resolved.canonicalSlug}'`, "error");
      return;
    }
    setSelectedWikiId(resolved.page.id);
    if (resolved.redirectedFrom) {
      const msg = t(locale, "gitlab.canonicalRedirect", { alias: resolved.redirectedFrom, canonical: resolved.canonicalSlug });
      setWikiRedirectNotice(msg);
      onToast(msg);
    } else {
      setWikiRedirectNotice("");
    }
  };

  const handleCreateWikiPage = async () => {
    const title = newWikiTitle.trim();
    if (!title) return;
    try {
      const page = snapshot.mode === "live"
        ? await anvilApi.createWikiPage({ repo_id: activeRepoId(), title, content: `# ${title}\n\nCreated in AnvilGit v2.0 Wiki.` })
        : buildLocalWikiDraft(activeOrgId(), activeRepoId(), title);
      onPatchSnapshot((prev) => ({ ...prev, wikiPages: [...prev.wikiPages, page] }));
      setSelectedWikiId(page.id);
      setNewWikiTitle("");
      onToast(`Created wiki page /${page.canonical_slug}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Wiki create failed", "error");
    }
  };

  const handleAdvanceFlow = async (flow: AgentFlowRunDto) => {
    const idx = FLOW_STAGES.indexOf(flow.current_stage);
    if (idx < 0 || idx >= FLOW_STAGES.length - 1 || flow.status === "rolled_back") return;
    const nextStage = FLOW_STAGES[idx + 1];
    try {
      const safeId = assertUuid(flow.id, "flow_id");
      if (snapshot.mode === "live") await anvilApi.advanceAgentFlow(safeId, { target_stage: nextStage });
      onPatchSnapshot((prev) => ({
        ...prev,
        agentFlowRuns: prev.agentFlowRuns.map((f) =>
          f.id === safeId
            ? {
                ...f,
                current_stage: nextStage,
                status: nextStage === "completed" ? "completed" : "running",
                steps_executed: Math.min(f.max_steps, f.steps_executed + 1),
                spent_budget_usd: Number((f.spent_budget_usd + 0.18).toFixed(2)),
                stage_history_json: [...f.stage_history_json, { from_stage: f.current_stage, to_stage: nextStage, status: nextStage === "completed" ? "completed" : "running", timestamp: new Date().toISOString() }],
              }
            : f,
        ),
      }));
      onAppendLog("mcp", "ok", `DUO ${flow.flow_code} ${flow.current_stage} -> ${nextStage}`);
      onToast(`${flow.flow_code} -> ${nextStage}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Flow advance failed", "error");
    }
  };

  const handleRollbackFlow = async (flow: AgentFlowRunDto) => {
    try {
      const safeId = assertUuid(flow.id, "flow_id");
      if (snapshot.mode === "live") await anvilApi.rollbackAgentFlow(safeId, "Operator checkpoint rollback");
      onPatchSnapshot((prev) => ({
        ...prev,
        agentFlowRuns: prev.agentFlowRuns.map((f) =>
          f.id === safeId
            ? {
                ...f,
                status: "rolled_back",
                error_summary: `Rolled back to checkpoint ${formatShortSha(f.rollback_ref)}; worktree lease released`,
                stage_history_json: [...f.stage_history_json, { from_stage: f.current_stage, to_stage: f.current_stage, status: "rolled_back", timestamp: new Date().toISOString() }],
              }
            : f,
        ),
      }));
      onAppendLog("audit", "warn", `DUO ROLLBACK ${flow.flow_code} ref=${formatShortSha(flow.rollback_ref)}`);
      onToast(`${flow.flow_code} rolled back`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Rollback failed", "error");
    }
  };

  const handleStartFlow = async () => {
    try {
      const firstIssue = snapshot.issues.find((i) => i.state !== "closed") ?? snapshot.issues[0];
      const created = snapshot.mode === "live"
        ? await anvilApi.startAgentFlow({ repo_id: activeRepoId(), issue_id: firstIssue?.id ?? null, max_budget_usd: newFlowBudget })
        : buildLocalFlowDraft({ orgId: activeOrgId(), repoId: activeRepoId(), seq: snapshot.agentFlowRuns.length + 1, issueId: firstIssue?.id ?? null, issueCode: firstIssue?.issue_code ?? "TASK", maxBudgetUsd: newFlowBudget });
      onPatchSnapshot((prev) => ({ ...prev, agentFlowRuns: [created, ...prev.agentFlowRuns] }));
      setSelectedFlowId(created.id);
      onToast(`Queued ${created.flow_code}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Failed to start flow", "error");
    }
  };

  const exportRegistryCsv = () => {
    const csv = buildTrailsCsv(
      filteredArtifacts.map((a) => ({ artifact_code: a.artifact_code, kind: a.artifact_kind, repository_path: a.repository_path, tag: a.tag, signature_status: a.signature_status, critical: a.vuln_critical, high: a.vuln_high, immutable: a.is_immutable })),
      ["artifact_code", "kind", "repository_path", "tag", "signature_status", "critical", "high", "immutable"],
    );
    downloadTextArtifact("anvilgit-registry-artifacts.csv", csv);
    onToast("Exported registry CSV (OWASP formula-safe)");
  };

  const subTabs: Array<{ id: GitLabTab; label: string; icon: ReactNode }> = [
    { id: "boards", label: t(locale, "gitlab.tabBoards"), icon: <Kanban size={12} aria-hidden="true" /> },
    { id: "ci", label: t(locale, "gitlab.tabCi"), icon: <Workflow size={12} aria-hidden="true" /> },
    { id: "trains", label: t(locale, "gitlab.tabTrains"), icon: <TrainFront size={12} aria-hidden="true" /> },
    { id: "knowledge", label: t(locale, "gitlab.tabKnowledge"), icon: <BookOpen size={12} aria-hidden="true" /> },
    { id: "duo", label: t(locale, "gitlab.tabDuo"), icon: <Sparkles size={12} aria-hidden="true" /> },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", flex: 1, minHeight: 0, width: "100%" }}>
      <div className="ag-pane-head" style={{ flexWrap: "wrap", gap: 8 }}>
        <span className="ag-pane-title"><GitBranch size={13} aria-hidden="true" />{t(locale, "gitlab.title")}</span>
        <div className="ag-chip-row" role="tablist" aria-label="GitLab parity sections">
          {subTabs.map((tab) => (
            <button key={tab.id} type="button" role="tab" aria-selected={subTab === tab.id} data-testid={`gitlab-subtab-${tab.id}`} className={`ag-chip${subTab === tab.id ? " active" : ""}`} style={{ display: "inline-flex", alignItems: "center", gap: 5 }} onClick={() => setSubTab(tab.id)}>
              {tab.icon}{tab.label}
            </button>
          ))}
        </div>
      </div>

      <div className="ag-scroll-pad">
        <div className="ag-kpi-grid">
          <div className="ag-kpi-card">
            <div className="ag-kpi-label">Issues / WIP Alerts</div>
            <div className="ag-kpi-val mono">
              {snapshot.issues.filter((i) => i.state !== "closed").length}
              <span style={{ fontSize: 12, marginLeft: 6, color: wipBreaches.length > 0 ? "var(--status-crimson)" : "var(--status-teal)" }}>{wipBreaches.length} WIP</span>
            </div>
          </div>
          <div className="ag-kpi-card">
            <div className="ag-kpi-label">CI YAML Compiler</div>
            <div className="ag-kpi-val mono" style={{ color: compiledCi.status === "valid" ? "var(--status-teal)" : "var(--status-crimson)" }}>
              {compiledCi.jobs.length} jobs <span style={{ fontSize: 11, color: "var(--ink-muted)" }}>({compiledCi.matrixJobsTotal}x)</span>
            </div>
          </div>
          <div className="ag-kpi-card">
            <div className="ag-kpi-label">Merge Train Cars</div>
            <div className="ag-kpi-val mono">
              {branchCars.filter((c) => c.status !== "merged" && c.status !== "ejected").length}
              <span style={{ fontSize: 12, color: "var(--ink-muted)" }}> active</span>
            </div>
          </div>
          <div className="ag-kpi-card">
            <div className="ag-kpi-label">Duo Budget Utilized</div>
            <div className="ag-kpi-val mono" style={{ color: computeBudgetPct(totalFlowSpent, totalFlowCap) >= 80 ? "var(--status-amber)" : "var(--accent-cobalt)" }}>
              ${totalFlowSpent.toFixed(2)}<span style={{ fontSize: 12, color: "var(--ink-muted)" }}> / ${totalFlowCap.toFixed(0)}</span>
            </div>
          </div>
        </div>

        {subTab === "boards" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }} data-testid="gitlab-panel-boards">
            {wipBreaches.length > 0 && (
              <div className="ag-alert-banner" data-testid="wip-warning-banner">
                <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                  <AlertTriangle size={14} aria-hidden="true" />
                  {t(locale, "gitlab.wipWarning", { col: wipBreaches[0].col, count: wipBreaches[0].count, limit: wipBreaches[0].limit ?? 0 })}
                  {blockerCycles.length > 0 ? ` · ${blockerCycles.length} blocker cycle(s)` : ""}
                </span>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 11.5, fontWeight: 700, cursor: "pointer" }}>
                  <input type="checkbox" checked={wipOverride} onChange={(e) => setWipOverride(e.target.checked)} />
                  Override WIP
                </label>
              </div>
            )}

            <div className="ag-card">
              <div className="ag-card-head">
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <select className="ag-select" aria-label="Select issue board" value={activeBoard?.id ?? ""} onChange={(e) => setSelectedBoardId(e.target.value)}>
                    {snapshot.issueBoards.map((b) => <option key={b.id} value={b.id}>{b.board_code} · {b.name}</option>)}
                  </select>
                  <input className="ag-input" placeholder="Search issues or labels…" value={issueSearch} onChange={(e) => setIssueSearch(e.target.value)} style={{ width: 175 }} />
                </div>
                <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                  <input className="ag-input" placeholder="New issue title…" value={newIssueTitle} onChange={(e) => setNewIssueTitle(e.target.value)} style={{ width: 180 }} />
                  <input className="ag-input mono" type="number" min={1} max={13} value={newIssueWeight} onChange={(e) => setNewIssueWeight(Math.max(1, Number(e.target.value) || 1))} style={{ width: 48 }} aria-label="Issue weight" />
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" disabled={busyOp !== ""} onClick={() => void handleCreateIssue()}><Plus size={11} /> Add</button>
                </div>
              </div>
              <div style={{ display: "flex", gap: 10, padding: 12, overflowX: "auto" }}>
                {wipStatuses.map((ws) => {
                  const colIssues = boardIssues.filter((i) => i.board_column === ws.col);
                  return (
                    <div key={ws.col} style={{ minWidth: 215, flex: "1 0 215px", background: ws.exceeded ? "var(--status-crimson-soft)" : "var(--bg-canvas)", border: `1px solid ${ws.exceeded ? "var(--status-crimson-line)" : "var(--border-subtle)"}`, borderRadius: 7, padding: 8, display: "flex", flexDirection: "column", gap: 7 }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <strong className="mono" style={{ fontSize: 11, textTransform: "uppercase" }}>{ws.col.replace("_", " ")}</strong>
                        <span className={pillClass(ws.exceeded ? "crimson" : ws.atCapacity ? "amber" : "neutral")}>{ws.count}{ws.limit ? `/${ws.limit}` : ""}</span>
                      </div>
                      {colIssues.map((iss) => (
                        <div key={iss.id} className="ag-card" style={{ padding: 8, display: "flex", flexDirection: "column", gap: 5 }}>
                          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 4 }}>
                            <span className="mono" style={{ fontSize: 10.5, fontWeight: 700 }}>{iss.issue_code}</span>
                            <span className={pillClass(statusTone(iss.priority === "critical" ? "critical" : iss.priority === "high" ? "warn" : "neutral"))}>w{iss.weight} · {iss.priority}</span>
                          </div>
                          <div style={{ fontSize: 11.5, fontWeight: 600 }}>{iss.title}</div>
                          <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                            {iss.labels_json.map((lbl) => <span key={lbl} className={pillClass("cobalt")}>{lbl}</span>)}
                            {iss.blocked_by_codes_json.length > 0 && <span className={pillClass("crimson")}>blocked:{iss.blocked_by_codes_json.join(",")}</span>}
                          </div>
                          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 4 }}>
                            <span className="mono" style={{ fontSize: 10, color: "var(--ink-muted)" }}>AI {Math.round(iss.triage_confidence * 100)}%</span>
                            <select className="ag-select" aria-label={`Move ${iss.issue_code}`} style={{ padding: "1px 4px", fontSize: 10.5 }} value={iss.board_column} onChange={(e) => void handleMoveIssue(iss, e.target.value)}>
                              {(activeBoard?.columns_json ?? ["backlog", "done"]).map((opt) => <option key={opt} value={opt}>{opt}</option>)}
                            </select>
                          </div>
                        </div>
                      ))}
                    </div>
                  );
                })}
              </div>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 12 }}>
              <div className="ag-card">
                <div className="ag-card-head"><span style={{ fontWeight: 700 }}>Epics Weight Rollup</span><span className={pillClass("cobalt")}>{snapshot.epics.length} epics</span></div>
                <div className="ag-table-wrap">
                  <table className="ag-tbl">
                    <thead><tr><th>Epic</th><th>Weight</th><th>Progress</th><th>Status</th></tr></thead>
                    <tbody>
                      {snapshot.epics.map((ep) => {
                        const r = computeEpicRollup(ep, snapshot.epics, snapshot.issues);
                        return (
                          <tr key={ep.id}>
                            <td><div className="mono" style={{ fontSize: 10.5, fontWeight: 700 }}>{ep.epic_code}</div><div style={{ fontSize: 11.5 }}>{ep.title}</div></td>
                            <td className="mono">{r.doneWeight}/{r.totalWeight}</td>
                            <td style={{ minWidth: 96 }}><div className="mono" style={{ fontSize: 10.5 }}>{r.pct}%</div><div className="ag-bar-bg"><div className="ag-bar-fill" style={{ width: `${r.pct}%`, background: ep.color_hex }} /></div></td>
                            <td><span className={pillClass(statusTone(ep.status))}>{ep.status}</span></td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700 }}>Milestone Burndown</span>
                  <select className="ag-select" aria-label="Select milestone" value={activeMilestone?.id ?? ""} onChange={(e) => setSelectedMilestoneId(e.target.value)}>
                    {snapshot.milestones.map((ms) => <option key={ms.id} value={ms.id}>{ms.milestone_code} · {ms.state}</option>)}
                  </select>
                </div>
                <div className="ag-card-body">
                  {activeMilestone && (
                    <>
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11.5, marginBottom: 4 }}>
                        <strong>{activeMilestone.title}</strong>
                        <span className="mono">{activeMilestone.closed_issues}/{activeMilestone.total_issues} issues</span>
                      </div>
                      <MilestoneBurndownSvg milestone={activeMilestone} />
                      <div style={{ fontSize: 10.5, color: "var(--ink-muted)", display: "flex", gap: 12 }}>
                        <span>— dashed: ideal remaining</span>
                        <span style={{ color: "var(--accent-cobalt)" }}>— solid: actual remaining</span>
                      </div>
                    </>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}

        {subTab === "ci" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }} data-testid="gitlab-panel-ci">
            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700 }}>{t(locale, "gitlab.ssrfTester")}</span>
                <span className={pillClass(remoteIncludeVerdict.allowed ? "teal" : "crimson")} data-testid="ci-ssrf-badge">HTTP {remoteIncludeVerdict.statusCode} · {remoteIncludeVerdict.threatClass}</span>
              </div>
              <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <input className="ag-input mono" data-testid="ci-ssrf-input" style={{ flex: 1, minWidth: 220 }} value={remoteIncludeInput} onChange={(e) => setRemoteIncludeInput(e.target.value)} />
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="ci-ssrf-test-btn" onClick={() => void handleTestRemoteInclude()}><ShieldAlert size={11} /> Test include URL</button>
                </div>
                <div className="ag-chip-row">
                  {REMOTE_SSRF_PRESETS.map((preset) => (
                    <button key={preset} type="button" className="ag-chip mono" onClick={() => void handleTestRemoteInclude(preset)}>{preset.replace(/^https?:\/\//, "").slice(0, 28)}</button>
                  ))}
                </div>
              </div>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(310px, 1fr))", gap: 12 }}>
              <div className="ag-card">
                <div className="ag-card-head">
                  <select className="ag-select mono" aria-label="Select GitLab CI config" value={selectedCiId} onChange={(e) => { const found = snapshot.gitlabCiConfigs.find((c) => c.id === e.target.value); setSelectedCiId(e.target.value); if (found) setYamlDraft(found.raw_yaml); }}>
                    {snapshot.gitlabCiConfigs.map((cfg) => <option key={cfg.id} value={cfg.id}>{cfg.config_code} · {cfg.file_path} ({cfg.ref_name})</option>)}
                  </select>
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="ci-compile-btn" disabled={busyOp !== ""} onClick={() => void handleCompileCi()}><Play size={11} /> {t(locale, "gitlab.compileBtn")}</button>
                </div>
                <div className="ag-card-body">
                  <textarea className="ag-textarea mono" aria-label=".gitlab-ci.yml editor" data-testid="ci-yaml-editor" rows={15} style={{ width: "100%", fontSize: 11.5 }} value={yamlDraft} onChange={(e) => setYamlDraft(e.target.value)} />
                </div>
              </div>

              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700 }}>Compiled DAG & Lint Output</span>
                  <span className={pillClass(statusTone(compiledCi.status))} data-testid="ci-status-pill">{statusLabel(locale, "ci_validation_status", compiledCi.status)}</span>
                </div>
                <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {compiledCi.errors.map((err) => <div key={err} className="ag-alert-banner">{err}</div>)}
                  {compiledCi.warnings.map((w) => <div key={w} className="ag-pill ag-pill-amber" style={{ whiteSpace: "normal", padding: "5px 8px" }}>{w}</div>)}
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    {compiledCi.dagLevels.map((lvl, idx) => (
                      <div key={idx} style={{ background: "var(--bg-code-muted)", border: "1px solid var(--border-subtle)", borderRadius: 6, padding: 8, minWidth: 110 }}>
                        <div className="mono" style={{ fontSize: 10, color: "var(--ink-muted)", marginBottom: 4 }}>LAYER {idx + 1}</div>
                        {lvl.map((jobName) => {
                          const meta = compiledCi.jobs.find((j) => j.name === jobName);
                          return (
                            <div key={jobName} className="ag-card" style={{ padding: "4px 6px", marginBottom: 4 }}>
                              <div className="mono" style={{ fontSize: 11, fontWeight: 700 }}>{jobName}</div>
                              <div style={{ fontSize: 10, color: "var(--ink-muted)" }}>{meta?.stage}{meta && meta.matrixCount > 1 ? ` · ×${meta.matrixCount}` : ""}</div>
                            </div>
                          );
                        })}
                      </div>
                    ))}
                  </div>
                  <div className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                    Stages: {compiledCi.stages.join(" -> ") || "none"} · Critical path: {compiledCi.criticalPathDepth} · Includes: {compiledCi.includes.length}
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}

        {subTab === "trains" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }} data-testid="gitlab-panel-trains">
            <div className="ag-card">
              <div className="ag-card-head">
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <span style={{ fontWeight: 700 }}>Merge Train Queue</span>
                  <select className="ag-select mono" aria-label="Train target branch" value={trainBranch} onChange={(e) => setTrainBranch(e.target.value)}>
                    <option value="main">main</option>
                    <option value="release/2.0">release/2.0</option>
                  </select>
                </div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <input className="ag-input mono" placeholder="source branch…" value={newCarBranch} onChange={(e) => setNewCarBranch(e.target.value)} style={{ width: 170 }} />
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" disabled={busyOp !== ""} onClick={() => void handleEnqueueCar()}><Plus size={11} /> Board Train</button>
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-teal" data-testid="advance-train-btn" onClick={() => void handleAdvanceTrain()}><Play size={11} /> {t(locale, "gitlab.advanceTrain")}</button>
                </div>
              </div>
              <div className="ag-table-wrap">
                <table className="ag-tbl" data-testid="merge-train-table">
                  <thead><tr><th>Pos</th><th>Car / Branch</th><th>Train Ref</th><th>Speculative Chain</th><th>Status</th><th>Duration</th><th>Action</th></tr></thead>
                  <tbody>
                    {branchCars.map((car) => (
                      <tr key={car.id}>
                        <td className="mono">#{car.position}</td>
                        <td><div className="mono" style={{ fontWeight: 700 }}>{car.car_code}</div><div style={{ fontSize: 11, color: "var(--ink-secondary)" }}>{car.source_branch}</div></td>
                        <td className="mono" style={{ fontSize: 11 }}>{car.merged_ref}</td>
                        <td className="mono" style={{ fontSize: 11 }}>
                          {formatShortSha(car.target_sha)} → <strong>{formatShortSha(car.speculative_sha)}</strong>
                          {car.rebase_required && <span className={pillClass("amber")} style={{ marginLeft: 5 }}>REBASE</span>}
                          {car.conflict_detected && <span className={pillClass("crimson")} style={{ marginLeft: 5 }}>CONFLICT</span>}
                        </td>
                        <td><span className={pillClass(statusTone(car.status))}>{statusLabel(locale, "merge_train_status", car.status)}</span></td>
                        <td className="mono">{formatDuration(car.duration_seconds)}</td>
                        <td style={{ display: "flex", gap: 4 }}>
                          <button type="button" className="ag-btn ag-btn-sm" onClick={() => setPreviewEjectId(car.id)}>Preview</button>
                          {car.status !== "merged" && car.status !== "ejected" && (
                            <button type="button" className="ag-btn ag-btn-sm ag-btn-danger" data-testid={`eject-car-${car.car_code}`} onClick={() => void handleEjectCar(car)}><Scissors size={11} /> {t(locale, "gitlab.ejectCar")}</button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700 }}>{t(locale, "gitlab.cascadePreview")} ({cascadePreview.ejectCode})</span>
                <span className={pillClass("cobalt")}>{cascadePreview.fileOverlaps.length} file overlap(s)</span>
              </div>
              <div className="ag-card-body" style={{ display: "flex", gap: 16, flexWrap: "wrap", fontSize: 12 }}>
                <div><strong>Upstream Safe:</strong> <span className="mono">{cascadePreview.upstreamSafe.join(", ") || "none"}</span></div>
                <div><strong>Downstream Cascade Rebase:</strong> <span className="mono" style={{ color: "var(--status-amber)" }}>{cascadePreview.downstreamRebase.join(", ") || "none"}</span></div>
                {cascadePreview.fileOverlaps.map((ov) => <div key={ov.pair} className="ag-pill ag-pill-amber">{ov.pair}: {ov.files.join(", ")}</div>)}
              </div>
            </div>
          </div>
        )}

        {subTab === "knowledge" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }} data-testid="gitlab-panel-knowledge">
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 12 }}>
              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700 }}>Wiki Pages</span>
                  <div style={{ display: "flex", gap: 4 }}>
                    <input className="ag-input mono" data-testid="wiki-alias-input" placeholder="Try alias (arch-overview)" value={wikiAliasQuery} onChange={(e) => setWikiAliasQuery(e.target.value)} style={{ width: 165, fontSize: 11 }} />
                    <button type="button" className="ag-btn ag-btn-sm" data-testid="wiki-alias-btn" onClick={handleLookupWikiAlias}>Resolve</button>
                  </div>
                </div>
                <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {wikiRedirectNotice && <div className="ag-pill ag-pill-amber" data-testid="wiki-redirect-banner" style={{ whiteSpace: "normal", padding: "5px 8px" }}>{wikiRedirectNotice}</div>}
                  <div className="ag-chip-row">
                    {snapshot.wikiPages.map((wp) => (
                      <button key={wp.id} type="button" className={`ag-chip${activeWiki?.id === wp.id ? " active" : ""}`} onClick={() => { setSelectedWikiId(wp.id); setWikiRedirectNotice(""); }}>{wp.canonical_slug}</button>
                    ))}
                  </div>
                  {activeWiki && <div className="ag-code-box" style={{ fontSize: 11.5 }}><div style={{ marginBottom: 6, fontWeight: 700 }}>{activeWiki.title} · v{activeWiki.version_number} ({activeWiki.word_count} words)</div>{activeWiki.content}</div>}
                  <div style={{ display: "flex", gap: 6 }}>
                    <input className="ag-input" placeholder="New wiki page title…" value={newWikiTitle} onChange={(e) => setNewWikiTitle(e.target.value)} style={{ flex: 1 }} />
                    <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" onClick={() => void handleCreateWikiPage()}><Plus size={11} /> New Page</button>
                  </div>
                </div>
              </div>

              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700, display: "inline-flex", gap: 5, alignItems: "center" }}><Code2 size={13} /> Code Snippets</span>
                  <span className={pillClass(snippetSecrets.length > 0 || activeSnippet?.secret_flagged ? "crimson" : "teal")}>{snippetSecrets.length > 0 || activeSnippet?.secret_flagged ? `${snippetSecrets.length || 1} secret hit` : "clean"}</span>
                </div>
                <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <div className="ag-chip-row">
                    {snapshot.codeSnippets.map((sn) => <button key={sn.id} type="button" className={`ag-chip${activeSnippet?.id === sn.id ? " active" : ""}`} onClick={() => setSelectedSnippetId(sn.id)}>{sn.snippet_code}</button>)}
                  </div>
                  {activeSnippet && (
                    <>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <strong>{activeSnippet.title} ({activeSnippet.file_name})</strong>
                        <button type="button" className="ag-btn ag-btn-sm" onClick={() => { void navigator.clipboard?.writeText(activeSnippet.content); onToast("Snippet copied"); }}><Copy size={11} /> Copy</button>
                      </div>
                      <pre className="ag-code-box" style={{ margin: 0, fontSize: 11 }}>{activeSnippet.content}</pre>
                    </>
                  )}
                </div>
              </div>
            </div>

            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700, display: "inline-flex", gap: 6, alignItems: "center" }}>
                  <PackageCheck size={13} /> Container & Helm Registry
                  <span className={pillClass("teal")}>{registryPosture.verifiedCount}/{registryPosture.total} signed</span>
                </span>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <select className="ag-select" aria-label="Filter artifact kind" value={artifactKindFilter} onChange={(e) => setArtifactKindFilter(e.target.value)}>
                    <option value="all">All kinds</option>
                    <option value="oci_image">OCI Images</option>
                    <option value="helm_chart">Helm Charts</option>
                    <option value="sbom_bundle">SBOM Bundles</option>
                  </select>
                  <button type="button" className="ag-btn ag-btn-sm" onClick={exportRegistryCsv}><Download size={11} /> Export CSV</button>
                </div>
              </div>
              <div className="ag-table-wrap">
                <table className="ag-tbl" data-testid="oci-helm-table">
                  <thead><tr><th>Code</th><th>Path:Tag</th><th>Kind</th><th>Size</th><th>Vulns (C/H/M/L)</th><th>Attestation</th><th>Pulls</th></tr></thead>
                  <tbody>
                    {filteredArtifacts.map((art) => (
                      <tr key={art.id}>
                        <td className="mono" style={{ fontWeight: 700 }}>{art.artifact_code}</td>
                        <td className="mono" style={{ fontSize: 11 }}>{art.repository_path}:{art.tag} {art.is_immutable && <span className={pillClass("cobalt")}>LOCK</span>}</td>
                        <td><span className={pillClass("neutral")}>{art.artifact_kind}</span></td>
                        <td className="mono">{formatBytes(art.size_bytes)}</td>
                        <td className="mono">{art.vuln_critical}/{art.vuln_high}/{art.vuln_medium}/{art.vuln_low}</td>
                        <td><span className={pillClass(statusTone(art.signature_status))}><ShieldCheck size={10} /> {statusLabel(locale, "artifact_signature_status", art.signature_status)}</span></td>
                        <td className="mono">{art.pull_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {subTab === "duo" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }} data-testid="gitlab-panel-duo">
            <div className="ag-card">
              <div className="ag-card-head">
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                  {snapshot.agentFlowRuns.map((flw) => (
                    <button key={flw.id} type="button" className={`ag-chip${activeFlow?.id === flw.id ? " active" : ""}`} data-testid={`flow-chip-${flw.flow_code}`} onClick={() => setSelectedFlowId(flw.id)}>
                      {flw.flow_code} ({flw.current_stage})
                    </button>
                  ))}
                </div>
                <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  <input className="ag-input mono" type="number" min={1} max={50} value={newFlowBudget} onChange={(e) => setNewFlowBudget(Math.max(1, Number(e.target.value) || 5))} style={{ width: 54 }} aria-label="Max budget USD" />
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" onClick={() => void handleStartFlow()}><Play size={11} /> Start Duo Flow</button>
                </div>
              </div>

              {activeFlow && activeFlowBudget && (
                <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                    <div>
                      <strong className="mono">{activeFlow.flow_code}</strong> · <span className="mono">{activeFlow.branch_name}</span>
                      <span className={pillClass(statusTone(activeFlow.status))} style={{ marginLeft: 8 }}>{statusLabel(locale, "agent_flow_status", activeFlow.status)}</span>
                    </div>
                    <div style={{ display: "flex", gap: 6 }}>
                      <button type="button" className="ag-btn ag-btn-sm ag-btn-teal" data-testid="flow-advance-btn" disabled={activeFlow.current_stage === "completed" || activeFlow.status === "rolled_back"} onClick={() => void handleAdvanceFlow(activeFlow)}><Play size={11} /> {t(locale, "gitlab.advanceFlow")}</button>
                      <button type="button" className="ag-btn ag-btn-sm ag-btn-danger" data-testid="flow-rollback-btn" disabled={activeFlow.status === "rolled_back" || activeFlow.status === "completed"} onClick={() => void handleRollbackFlow(activeFlow)}><RotateCcw size={11} /> {t(locale, "gitlab.rollbackFlow")}</button>
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    {FLOW_STAGES.map((st, idx) => {
                      const activeIdx = FLOW_STAGES.indexOf(activeFlow.current_stage);
                      const tone = idx < activeIdx ? "teal" : idx === activeIdx ? (activeFlow.status === "rolled_back" ? "crimson" : "cobalt") : "neutral";
                      return <span key={st} className={pillClass(tone)} style={{ padding: "4px 9px" }}>{idx + 1}. {st}</span>;
                    })}
                  </div>
                  {activeFlow.error_summary && <div className="ag-alert-banner">{activeFlow.error_summary}</div>}
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 10 }}>
                    {[
                      { label: "Budget (USD)", pct: activeFlowBudget.budgetPct, fmt: `$${activeFlow.spent_budget_usd.toFixed(2)} / $${activeFlow.max_budget_usd.toFixed(2)}` },
                      { label: "Tokens", pct: activeFlowBudget.tokenPct, fmt: `${activeFlow.tokens_used.toLocaleString()} / ${activeFlow.max_tokens.toLocaleString()}` },
                      { label: "Steps", pct: activeFlowBudget.stepPct, fmt: `${activeFlow.steps_executed} / ${activeFlow.max_steps}` },
                    ].map((m) => (
                      <div key={m.label} className="ag-kpi-card">
                        <div className="ag-kpi-label">{m.label} ({m.pct}%)</div>
                        <div className="mono" style={{ fontSize: 12.5, fontWeight: 700, marginTop: 2 }}>{m.fmt}</div>
                        <div className="ag-bar-bg"><div className="ag-bar-fill" style={{ width: `${m.pct}%`, background: m.pct >= 100 ? "var(--status-crimson)" : m.pct >= 80 ? "var(--status-amber)" : "var(--accent-cobalt)" }} /></div>
                      </div>
                    ))}
                  </div>
                  <div className="ag-code-box" style={{ fontSize: 11 }}>{`rollback_ref: ${activeFlow.rollback_ref}\nplan: ${JSON.stringify(activeFlow.plan_json)}`}</div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
