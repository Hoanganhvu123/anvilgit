import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle, CheckCircle2, Download, MessageSquare, PanelRightClose, PanelRightOpen, Play, RotateCcw, ShieldAlert, SkipForward,
} from "lucide-react";
import type { SharedViewProps } from "../App";
import { anvilApi, assertUuid, type AgentTrailDto, type TamperFindingDto, type TrailStatus } from "../lib/api";
import {
  buildTrailsCsv, computeDiffSummaryStats, downloadTextArtifact, evaluateClientEditRadius,
  formatShortSha, parseUnifiedDiff, relativeTimeLabel, scanDiffForTampers,
} from "../lib/gitProtocol";
import { pillClass, statusLabel, statusTone, t } from "../lib/i18n";

type FilterChip = "all" | "tamper" | "radius" | "ready";
type SortMode = "risk" | "score" | "recent";

function computeRiskWeight(tr: AgentTrailDto): number {
  const tierBonus = tr.radius_tier === "critical" ? 50 : tr.radius_tier === "high" ? 30 : tr.radius_tier === "medium" ? 15 : 0;
  return tr.tamper_count * 40 + (tr.gate_decision === "fail" ? 60 : 0) + tierBonus + (100 - tr.eval_score);
}

export default function TrailsWorkbenchView({
  snapshot, selectedRepoId, locale, isLoading, onPatchSnapshot, onAppendLog, onToast,
}: SharedViewProps) {
  const [filterChip, setFilterChip] = useState<FilterChip>("all");
  const [sortMode, setSortMode] = useState<SortMode>("risk");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [repoScopedOnly, setRepoScopedOnly] = useState<boolean>(false);
  const [selectedTrailId, setSelectedTrailId] = useState<string>(() => snapshot.trails[0]?.id ?? "");
  const [drawerOpen, setDrawerOpen] = useState<boolean>(true);
  const [mobilePane, setMobilePane] = useState<"list" | "inspector">("list");
  const [leftPct, setLeftPct] = useState<number>(33);
  const [dragging, setDragging] = useState<boolean>(false);
  const [waiverModalOpen, setWaiverModalOpen] = useState<boolean>(false);
  const [waiverType, setWaiverType] = useState<string>("edit_radius");
  const [waiverJustification, setWaiverJustification] = useState<string>("");
  const [commentBody, setCommentBody] = useState<string>("");
  const [busyAction, setBusyAction] = useState<string>("");
  const [tamperJumpIdx, setTamperJumpIdx] = useState<number>(0);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const diffRefs = useRef<Record<string, HTMLTableRowElement | null>>({});

  const filteredTrails = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = snapshot.trails.filter((tr) => {
      if (repoScopedOnly && selectedRepoId && tr.repo_id !== selectedRepoId) return false;
      if (filterChip === "tamper" && tr.tamper_count <= 0) return false;
      if (filterChip === "radius" && tr.radius_tier !== "high" && tr.radius_tier !== "critical") return false;
      if (filterChip === "ready" && (tr.tamper_count > 0 || tr.gate_decision === "fail")) return false;
      if (!q) return true;
      return (
        tr.trail_code.toLowerCase().includes(q) ||
        tr.title.toLowerCase().includes(q) ||
        tr.change_id.toLowerCase().includes(q) ||
        tr.source_branch.toLowerCase().includes(q) ||
        tr.head_sha.toLowerCase().includes(q)
      );
    });
    const sorted = [...list];
    if (sortMode === "risk") sorted.sort((a, b) => computeRiskWeight(b) - computeRiskWeight(a));
    else if (sortMode === "score") sorted.sort((a, b) => b.eval_score - a.eval_score);
    else sorted.sort((a, b) => (b.updated_at ?? "").localeCompare(a.updated_at ?? ""));
    return sorted;
  }, [snapshot.trails, repoScopedOnly, selectedRepoId, filterChip, searchQuery, sortMode]);

  const activeTrail = useMemo(
    () => filteredTrails.find((tr) => tr.id === selectedTrailId) ?? filteredTrails[0] ?? null,
    [filteredTrails, selectedTrailId],
  );

  useEffect(() => {
    if (activeTrail && activeTrail.id !== selectedTrailId) setSelectedTrailId(activeTrail.id);
  }, [activeTrail, selectedTrailId]);

  useEffect(() => {
    if (snapshot.mode !== "live" || !activeTrail || activeTrail.diff_text !== undefined) return;
    let cancelled = false;
    const trailId = activeTrail.id;
    void anvilApi
      .getTrail(trailId)
      .then((detail) => {
        if (cancelled) return;
        onPatchSnapshot((prev) => ({
          ...prev,
          trails: prev.trails.map((tr) =>
            tr.id === trailId ? { ...tr, diff_text: detail.diff_text ?? "" } : tr,
          ),
        }));
      })
      .catch((err) => {
        if (!cancelled) {
          onAppendLog("ci", "warn", `DIFF fetch failed for ${activeTrail.trail_code}: ${err instanceof Error ? err.message : String(err)}`);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [snapshot.mode, activeTrail?.id, activeTrail?.diff_text, activeTrail?.trail_code, onPatchSnapshot, onAppendLog]);

  const latestEval = useMemo(() => snapshot.evalRuns.find((ev) => ev.trail_id === activeTrail?.id) ?? null, [snapshot.evalRuns, activeTrail]);
  const trailFindings = useMemo(() => snapshot.tamperFindings.filter((f) => f.trail_id === activeTrail?.id), [snapshot.tamperFindings, activeTrail]);
  const trailRadius = useMemo(() => snapshot.editRadii.find((r) => r.trail_id === activeTrail?.id) ?? null, [snapshot.editRadii, activeTrail]);
  const trailWaivers = useMemo(() => snapshot.waivers.filter((w) => w.trail_id === activeTrail?.id), [snapshot.waivers, activeTrail]);
  const trailComments = useMemo(() => snapshot.comments.filter((c) => c.trail_id === activeTrail?.id), [snapshot.comments, activeTrail]);
  const parsedDiff = useMemo(() => parseUnifiedDiff(activeTrail?.diff_text ?? ""), [activeTrail]);
  const clientTamperHits = useMemo(() => scanDiffForTampers(activeTrail?.diff_text ?? ""), [activeTrail]);
  const diffSummary = useMemo(() => computeDiffSummaryStats(activeTrail?.diff_text ?? ""), [activeTrail]);

  const computedRadius = useMemo(() => {
    if (trailRadius) {
      return {
        inScope: trailRadius.in_scope_files_json,
        collateral: trailRadius.collateral_files_json,
        ratio: trailRadius.collateral_ratio,
        tier: trailRadius.risk_tier,
      };
    }
    return evaluateClientEditRadius(parsedDiff.map((s) => s.filePath), activeTrail?.declared_globs_json ?? []);
  }, [trailRadius, parsedDiff, activeTrail]);

  const tamperRowKeys = useMemo(() => {
    const keys: string[] = [];
    parsedDiff.forEach((sec) => {
      sec.hunks.forEach((ln, idx) => {
        if (ln.isTamper) keys.push(`${sec.filePath}:${idx}`);
      });
    });
    return keys;
  }, [parsedDiff]);

  const jumpTamper = useCallback(
    (delta: number) => {
      if (tamperRowKeys.length === 0) return;
      const nextIdx = (tamperJumpIdx + delta + tamperRowKeys.length) % tamperRowKeys.length;
      setTamperJumpIdx(nextIdx);
      diffRefs.current[tamperRowKeys[nextIdx]]?.scrollIntoView({ behavior: "smooth", block: "center" });
    },
    [tamperRowKeys, tamperJumpIdx],
  );

  useEffect(() => {
    const onKey = (evt: KeyboardEvent) => {
      const tag = (evt.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (evt.key === "Escape") { setWaiverModalOpen(false); return; }
      if (evt.key === "]") jumpTamper(1);
      if (evt.key === "[") jumpTamper(-1);
      if (evt.key === "j" || evt.key === "k") {
        const idx = filteredTrails.findIndex((tr) => tr.id === activeTrail?.id);
        if (idx >= 0) {
          const next = evt.key === "j" ? Math.min(filteredTrails.length - 1, idx + 1) : Math.max(0, idx - 1);
          setSelectedTrailId(filteredTrails[next].id);
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [filteredTrails, activeTrail, jumpTamper]);

  useEffect(() => {
    if (!dragging) return;
    const onMove = (evt: MouseEvent) => {
      const rect = rootRef.current?.getBoundingClientRect();
      if (!rect) return;
      setLeftPct(Math.max(24, Math.min(48, ((evt.clientX - rect.left) / rect.width) * 100)));
    };
    const onUp = () => setDragging(false);
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => { window.removeEventListener("mousemove", onMove); window.removeEventListener("mouseup", onUp); };
  }, [dragging]);

  const handleEvaluateTrail = async () => {
    if (!activeTrail) return;
    setBusyAction("eval");
    try {
      const safeId = assertUuid(activeTrail.id, "trail_id");
      if (snapshot.mode === "live") await anvilApi.evaluateTrail(safeId, { diff_text: activeTrail.diff_text ?? "" });
      const nextTamper = clientTamperHits.length;
      const nextDecision = nextTamper > 0 ? "fail" : activeTrail.eval_score >= 80 ? "pass" : "warn";
      onPatchSnapshot((prev) => ({
        ...prev,
        trails: prev.trails.map((tr) =>
          tr.id === safeId ? { ...tr, tamper_count: nextTamper, gate_decision: nextDecision } : tr,
        ),
      }));
      onAppendLog("ci", nextTamper > 0 ? "err" : "ok", `EVAL ${activeTrail.trail_code} (${safeId.slice(0, 8)}) tamper=${nextTamper} verdict=${nextDecision}`);
      onToast(`${activeTrail.trail_code} re-evaluated (${nextDecision.toUpperCase()})`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Gate evaluation failed", "error");
    } finally { setBusyAction(""); }
  };

  const handleTransition = async (targetStatus: TrailStatus) => {
    if (!activeTrail) return;
    setBusyAction(targetStatus);
    try {
      const safeId = assertUuid(activeTrail.id, "trail_id");
      if (snapshot.mode === "live") {
        await anvilApi.transitionTrail(safeId, { target_status: targetStatus, reason: `Reviewer transitioned to ${targetStatus}` });
      }
      onPatchSnapshot((prev) => ({ ...prev, trails: prev.trails.map((tr) => (tr.id === safeId ? { ...tr, status: targetStatus } : tr)) }));
      onAppendLog("audit", targetStatus === "blocked" ? "warn" : "ok", `TRAIL ${activeTrail.trail_code} -> ${targetStatus}`);
      onToast(`${activeTrail.trail_code} moved to ${targetStatus.toUpperCase()}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Transition rejected", "error");
    } finally { setBusyAction(""); }
  };

  const handleEnqueueMerge = async () => {
    if (!activeTrail) return;
    setBusyAction("enqueue");
    try {
      const safeTrailId = assertUuid(activeTrail.id, "trail_id");
      const safeRepoId = assertUuid(activeTrail.repo_id, "repo_id");
      if (snapshot.mode === "live") {
        await anvilApi.enqueueMergeItem({ repo_id: safeRepoId, trail_id: safeTrailId, target_branch: activeTrail.target_branch, priority: 100 });
      }
      onPatchSnapshot((prev) => ({
        ...prev,
        trails: prev.trails.map((tr) => (tr.id === safeTrailId ? { ...tr, status: "queued" } : tr)),
        mergeQueue: [
          ...prev.mergeQueue,
          {
            id: crypto.randomUUID(), repo_id: safeRepoId, trail_id: safeTrailId, stack_id: null, batch_id: null,
            target_branch: activeTrail.target_branch, priority: 100, position: prev.mergeQueue.length + 1,
            status: "waiting", is_culprit: false, enqueued_at: new Date().toISOString(),
          },
        ],
      }));
      onAppendLog("git", "ok", `ENQUEUE ${activeTrail.trail_code} -> merge queue (${activeTrail.target_branch})`);
      onToast(`${activeTrail.trail_code} enqueued for speculative merge`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Enqueue failed", "error");
    } finally { setBusyAction(""); }
  };

  const handleResolveFinding = async (finding: TamperFindingDto) => {
    try {
      const safeId = assertUuid(finding.id, "finding_id");
      if (snapshot.mode === "live") await anvilApi.resolveTamperFinding(safeId, { resolution_note: "Resolved in workbench" });
      onPatchSnapshot((prev) => ({
        ...prev,
        tamperFindings: prev.tamperFindings.map((f) => (f.id === safeId ? { ...f, status: "resolved" } : f)),
        trails: prev.trails.map((tr) => (tr.id === finding.trail_id ? { ...tr, tamper_count: Math.max(0, tr.tamper_count - 1) } : tr)),
      }));
      onAppendLog("audit", "ok", `FINDING ${finding.rule_id} marked resolved`);
      onToast(`Finding ${finding.rule_id} resolved`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Failed to resolve finding", "error");
    }
  };

  const handleSubmitWaiver = async () => {
    if (!activeTrail || waiverJustification.trim().length < 12) {
      onToast("Justification must be at least 12 characters", "error");
      return;
    }
    try {
      const safeTrailId = assertUuid(activeTrail.id, "trail_id");
      if (snapshot.mode === "live") {
        await anvilApi.createWaiver({ trail_id: safeTrailId, waiver_type: waiverType, justification: waiverJustification.trim() });
      }
      onPatchSnapshot((prev) => ({
        ...prev,
        waivers: [
          {
            id: crypto.randomUUID(), trail_id: safeTrailId, requested_by: prev.organizations[0]?.id ?? safeTrailId,
            approved_by: null, waiver_type: waiverType, justification: waiverJustification.trim(),
            status: "pending", expires_at: null, created_at: new Date().toISOString(), decided_at: null,
          },
          ...prev.waivers,
        ],
      }));
      setWaiverModalOpen(false);
      setWaiverJustification("");
      onAppendLog("audit", "warn", `WAIVER requested on ${activeTrail.trail_code} (${waiverType})`);
      onToast(`Waiver request created for ${activeTrail.trail_code}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Waiver submission failed", "error");
    }
  };

  const handleApproveWaiver = async (waiverId: string) => {
    try {
      const safeId = assertUuid(waiverId, "waiver_id");
      if (snapshot.mode === "live") {
        await anvilApi.approveWaiver(safeId, {
          rationale: "Approved via Trail Gate Drawer",
          sync_trail_gate: true,
        });
      }
      onPatchSnapshot((prev) => ({
        ...prev,
        waivers: prev.waivers.map((w) => (w.id === safeId ? { ...w, status: "approved", decided_at: new Date().toISOString() } : w)),
        trails: prev.trails.map((tr) => (tr.id === activeTrail?.id ? { ...tr, gate_decision: "waived" } : tr)),
      }));
      onToast("Waiver approved");
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Approval failed", "error");
    }
  };

  const handleAddComment = () => {
    if (!activeTrail || !commentBody.trim()) return;
    onPatchSnapshot((prev) => ({
      ...prev,
      comments: [
        ...prev.comments,
        {
          id: crypto.randomUUID(), trail_id: activeTrail.id, author_id: null, author_label: "vanceshelby",
          file_path: parsedDiff[0]?.filePath ?? "patch.diff", lineno: 1, body: commentBody.trim(),
          is_resolved: false, created_at: new Date().toISOString(),
        },
      ],
    }));
    setCommentBody("");
    onToast("Inline review note appended");
  };

  const handleExportCsv = () => {
    const csv = buildTrailsCsv(
      filteredTrails as unknown as Array<Record<string, unknown>>,
      ["trail_code", "title", "status", "gate_decision", "eval_score", "slop_score", "tamper_count", "radius_tier", "change_id"],
    );
    downloadTextArtifact("anvilgit-trails.csv", csv);
    onToast("Exported OWASP-safe trails CSV");
  };

  const openTamperCount = trailFindings.filter((f) => f.status === "open").length;
  const hasApprovedWaiver = trailWaivers.some((w) => w.status === "approved");
  const canEnqueue = Boolean(activeTrail) && activeTrail?.status !== "merged" && activeTrail?.status !== "queued"
    && (openTamperCount === 0 || hasApprovedWaiver) && (activeTrail?.gate_decision !== "fail" || hasApprovedWaiver);

  const chipCounts = {
    all: snapshot.trails.length,
    tamper: snapshot.trails.filter((tr) => tr.tamper_count > 0).length,
    radius: snapshot.trails.filter((tr) => tr.radius_tier === "high" || tr.radius_tier === "critical").length,
    ready: snapshot.trails.filter((tr) => tr.tamper_count === 0 && tr.gate_decision !== "fail").length,
  };

  const rubricAxes = [
    { label: "AST Quality", val: Math.round(latestEval?.ast_quality_score ?? activeTrail?.eval_score ?? 0), color: "var(--status-teal)" },
    { label: "Test Integrity", val: Math.round(latestEval?.test_integrity_score ?? (openTamperCount ? 32 : 96)), color: openTamperCount ? "var(--status-crimson)" : "var(--status-teal)" },
    { label: "Scope Discipline", val: Math.round(latestEval?.scope_discipline_score ?? (computedRadius.collateral.length ? 61 : 93)), color: computedRadius.collateral.length ? "var(--status-amber)" : "var(--status-teal)" },
    { label: "Security / SSRF", val: Math.round(latestEval?.security_score ?? 98), color: "var(--accent-cobalt)" },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", flex: 1, minHeight: 0, width: "100%" }}>
      <div className="ag-mobile-toggle">
        <button type="button" className={`ag-btn ag-btn-sm ${mobilePane === "list" ? "ag-btn-primary" : ""}`} onClick={() => setMobilePane("list")}>
          {t(locale, "common.list")} ({filteredTrails.length})
        </button>
        <button type="button" className={`ag-btn ag-btn-sm ${mobilePane === "inspector" ? "ag-btn-primary" : ""}`} onClick={() => setMobilePane("inspector")}>
          {t(locale, "common.inspector")}
        </button>
      </div>

      <div className="ag-split-root" ref={rootRef}>
        <section className={`ag-pane-left${mobilePane !== "list" ? " ag-pane-hidden-mobile" : ""}`} style={{ width: `${leftPct}%` }} aria-label="Agent trail queue">
          <div className="ag-pane-head">
            <span className="ag-pane-title">{t(locale, "trails.paneTitle")} <span className="mono" style={{ color: "var(--ink-muted)" }}>({filteredTrails.length})</span></span>
            <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
              <select className="ag-select" style={{ padding: "2px 6px", fontSize: 11 }} aria-label="Sort trails" value={sortMode} onChange={(e) => setSortMode(e.target.value as SortMode)}>
                <option value="risk">{t(locale, "trails.sortRisk")}</option>
                <option value="score">{t(locale, "trails.sortScore")}</option>
                <option value="recent">{t(locale, "trails.sortRecent")}</option>
              </select>
              <button type="button" className="ag-btn ag-btn-sm" onClick={handleExportCsv} title={t(locale, "common.exportCsv")}><Download size={11} /></button>
            </div>
          </div>

          <div style={{ padding: "8px 10px", borderBottom: "1px solid var(--border-subtle)", display: "flex", flexDirection: "column", gap: 6 }}>
            <input type="search" className="ag-input" data-testid="trail-search-input" placeholder={t(locale, "common.filterPlaceholder")} value={searchQuery} onChange={(e) => setSearchQuery(e.target.value)} />
            <div className="ag-chip-row">
              {(["all", "tamper", "radius", "ready"] as const).map((chip) => {
                const labelKey = chip === "all" ? "trails.chipAll" : chip === "tamper" ? "trails.chipTamper" : chip === "radius" ? "trails.chipRadius" : "trails.chipReady";
                return (
                  <button key={chip} type="button" data-testid={`trail-chip-${chip}`} className={`ag-chip${filterChip === chip ? " active" : ""}`} onClick={() => setFilterChip(chip)}>
                    {t(locale, labelKey)} ({chipCounts[chip]})
                  </button>
                );
              })}
              <button type="button" className={`ag-chip${repoScopedOnly ? " active" : ""}`} onClick={() => setRepoScopedOnly((x) => !x)}>Repo only</button>
            </div>
          </div>

          <div className="ag-scroll">
            {isLoading && snapshot.trails.length === 0 ? (
              <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 10 }}>
                <div className="ag-skeleton" /><div className="ag-skeleton" /><div className="ag-skeleton" />
              </div>
            ) : filteredTrails.length === 0 ? (
              <div style={{ padding: 20, color: "var(--ink-muted)", textAlign: "center" }}>{t(locale, "common.empty")}</div>
            ) : (
              filteredTrails.map((tr) => {
                const selected = tr.id === activeTrail?.id;
                const badgeTone = tr.tamper_count > 0 ? "crimson" : statusTone(tr.gate_decision);
                return (
                  <div
                    key={tr.id}
                    role="button"
                    tabIndex={0}
                    data-testid={`trail-row-${tr.trail_code}`}
                    className={`ag-list-row${selected ? " selected" : ""}`}
                    onClick={() => { setSelectedTrailId(tr.id); setMobilePane("inspector"); }}
                    onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelectedTrailId(tr.id); } }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                      <span className="mono" style={{ fontSize: 11, fontWeight: 700, color: "var(--ink-secondary)" }}>{tr.trail_code} · {tr.change_id}</span>
                      <span className={pillClass(badgeTone)}>
                        {tr.tamper_count > 0 ? `TAMPER ×${tr.tamper_count}` : `${statusLabel(locale, "gate_decision", tr.gate_decision)} · ${Math.round(tr.eval_score)}`}
                      </span>
                    </div>
                    <div style={{ fontWeight: 600, color: "var(--ink-primary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{tr.title}</div>
                    <div className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)", display: "flex", gap: 8, flexWrap: "wrap" }}>
                      <span>{tr.source_branch}</span><span>eval {tr.eval_score.toFixed(1)}</span><span>slop {tr.slop_score.toFixed(1)}</span><span>{relativeTimeLabel(tr.updated_at)}</span>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </section>

        <div className={`ag-resizer${dragging ? " dragging" : ""}`} role="separator" aria-orientation="vertical" aria-label="Resize trail split pane" onMouseDown={() => setDragging(true)} />

        <section className={`ag-pane-right${mobilePane !== "inspector" ? " ag-pane-hidden-mobile" : ""}`} aria-label="Trail evidence workbench">
          {!activeTrail ? (
            <div style={{ padding: 28, color: "var(--ink-muted)" }}>{t(locale, "common.empty")}</div>
          ) : (
            <div className="ag-scroll-pad">
              <div className="ag-card" style={{ padding: "12px 14px", display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
                <div style={{ minWidth: 0 }}>
                  <h1 style={{ fontSize: 15, fontWeight: 800, margin: "0 0 4px 0", letterSpacing: "-0.015em" }}>{activeTrail.trail_code} · {activeTrail.title}</h1>
                  <div className="mono" style={{ fontSize: 11, color: "var(--ink-muted)", display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                    <span>commit {formatShortSha(activeTrail.head_sha, 8)}</span>
                    <span>change {activeTrail.change_id}</span>
                    <span>{activeTrail.source_branch} → {activeTrail.target_branch}</span>
                    <span>+{diffSummary.additions} −{diffSummary.deletions} ({diffSummary.filesChanged}f)</span>
                    <span className={pillClass(statusTone(activeTrail.status))}>{statusLabel(locale, "trail_status", activeTrail.status)}</span>
                  </div>
                </div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <button type="button" className="ag-btn ag-btn-sm" onClick={() => void handleEvaluateTrail()} disabled={busyAction !== ""}><Play size={11} /> {t(locale, "trails.runGate")}</button>
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-danger" onClick={() => void handleTransition("blocked")} disabled={busyAction !== ""}><RotateCcw size={11} /> {t(locale, "trails.returnAgent")}</button>
                  <button type="button" className="ag-btn ag-btn-sm" data-testid="grant-waiver-btn" onClick={() => setWaiverModalOpen(true)}>{t(locale, "trails.grantWaiver")}</button>
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="enqueue-merge-btn" disabled={!canEnqueue || busyAction !== ""} onClick={() => void handleEnqueueMerge()}>
                    <CheckCircle2 size={11} /> {t(locale, "trails.enqueueMerge")}
                  </button>
                  <button type="button" className="ag-btn ag-btn-sm" onClick={() => setDrawerOpen((o) => !o)} aria-label={t(locale, "trails.openDrawer")}>
                    {drawerOpen ? <PanelRightClose size={12} /> : <PanelRightOpen size={12} />}
                  </button>
                </div>
              </div>

              {openTamperCount > 0 && (
                <div className="ag-alert-banner" data-testid="tamper-alert-banner">
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <ShieldAlert size={15} />
                    <span>{t(locale, "trails.tamperBanner", { count: openTamperCount })}</span>
                  </div>
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-danger" onClick={() => jumpTamper(1)}><SkipForward size={11} /> {t(locale, "trails.jumpTamper")}</button>
                </div>
              )}

              <div className="ag-kpi-grid">
                <div className="ag-kpi-card">
                  <div className="ag-kpi-label">{t(locale, "trails.kpiEval")}</div>
                  <div className="ag-kpi-val mono">{activeTrail.eval_score.toFixed(1)}<span style={{ fontSize: 12, color: "var(--ink-muted)", fontWeight: 500 }}>/100</span></div>
                  <div className="ag-bar-bg"><div className="ag-bar-fill" style={{ width: `${Math.min(100, activeTrail.eval_score)}%`, background: activeTrail.eval_score >= 80 ? "var(--status-teal)" : activeTrail.eval_score >= 65 ? "var(--status-amber)" : "var(--status-crimson)" }} /></div>
                </div>
                <div className="ag-kpi-card">
                  <div className="ag-kpi-label">{t(locale, "trails.kpiIntegrity")}</div>
                  <div className="ag-kpi-val mono" style={{ color: openTamperCount > 0 ? "var(--status-crimson)" : "var(--status-teal)" }}>{openTamperCount} flags</div>
                  <div style={{ fontSize: 11, color: "var(--ink-secondary)", marginTop: 4 }}>{clientTamperHits.length} client AST/regex hits</div>
                </div>
                <div className="ag-kpi-card">
                  <div className="ag-kpi-label">{t(locale, "trails.kpiRadius")}</div>
                  <div className="ag-kpi-val mono" style={{ color: statusTone(computedRadius.tier) === "crimson" ? "var(--status-crimson)" : computedRadius.collateral.length ? "var(--status-amber)" : "var(--status-teal)" }}>
                    {statusLabel(locale, "radius_tier", computedRadius.tier)}
                  </div>
                  <div style={{ fontSize: 11, color: "var(--ink-secondary)", marginTop: 4 }}>{computedRadius.collateral.length} outside / {computedRadius.inScope.length} in scope</div>
                </div>
                <div className="ag-kpi-card">
                  <div className="ag-kpi-label">{t(locale, "trails.kpiSlop")}</div>
                  <div className="ag-kpi-val mono" style={{ color: activeTrail.slop_score >= 40 ? "var(--status-amber)" : "var(--status-teal)" }}>{activeTrail.slop_score.toFixed(1)}</div>
                  <div className="ag-bar-bg"><div className="ag-bar-fill" style={{ width: `${Math.min(100, activeTrail.slop_score)}%`, background: activeTrail.slop_score >= 40 ? "var(--status-amber)" : "var(--status-teal)" }} /></div>
                </div>
              </div>

              {parsedDiff.length === 0 ? (
                <div className="ag-card ag-card-body" style={{ color: "var(--ink-muted)" }}>{t(locale, "trails.noDiff")}</div>
              ) : (
                parsedDiff.map((section) => (
                  <div key={section.filePath} className="ag-card">
                    <div className="ag-card-head">
                      <span className="mono" style={{ fontWeight: 700, fontSize: 12 }}>{section.filePath}</span>
                      <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                        <span className="mono" style={{ fontSize: 11, color: "var(--status-teal)" }}>+{section.additions}</span>
                        <span className="mono" style={{ fontSize: 11, color: "var(--status-crimson)" }}>−{section.deletions}</span>
                        <span className={pillClass(section.tamperCount > 0 ? "crimson" : "teal")}>{section.tamperCount > 0 ? `${section.tamperCount} TAMPER` : "CLEAN"}</span>
                      </div>
                    </div>
                    <div className="ag-table-wrap">
                      <table className="ag-diff-table">
                        <tbody>
                          {section.hunks.map((ln, idx) => {
                            const rowKey = `${section.filePath}:${idx}`;
                            const cls = ln.kind === "add" ? "ag-diff-add" : ln.kind === "del" ? "ag-diff-del" : ln.kind === "hunk" ? "ag-diff-hunk" : "";
                            return (
                              <tr key={rowKey} ref={(el) => { if (ln.isTamper) diffRefs.current[rowKey] = el; }} className={ln.isTamper ? "ag-diff-tamper" : ""}>
                                <td className="ag-diff-ln">{ln.oldLine ?? ""}</td>
                                <td className="ag-diff-ln">{ln.newLine ?? ""}</td>
                                <td className={cls}>
                                  {ln.text}
                                  {ln.isTamper && ln.tamperRule && <span className={pillClass("crimson")} style={{ marginLeft: 8 }}>{ln.tamperRule}</span>}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ))
              )}

              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 6 }}>
                    <MessageSquare size={13} /> {t(locale, "trails.commentsTitle")} ({trailComments.length})
                  </span>
                </div>
                <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {trailComments.map((c) => (
                    <div key={c.id} style={{ padding: "8px 10px", background: "var(--bg-code-muted)", borderRadius: 6, border: "1px solid var(--border-subtle)" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, marginBottom: 3 }}>
                        <strong>{c.author_label}</strong>
                        <span className="mono" style={{ color: "var(--ink-muted)" }}>{c.file_path}:{c.lineno}</span>
                      </div>
                      <div>{c.body}</div>
                    </div>
                  ))}
                  <div style={{ display: "flex", gap: 6 }}>
                    <input className="ag-input" style={{ flex: 1 }} placeholder="Add inline review feedback…" value={commentBody} onChange={(e) => setCommentBody(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") handleAddComment(); }} />
                    <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" onClick={handleAddComment}>Post</button>
                  </div>
                </div>
              </div>
            </div>
          )}
        </section>

        {drawerOpen && activeTrail && (
          <section className="ag-drawer" aria-label={t(locale, "trails.drawerTitle")} data-testid="trail-gate-drawer">
            <div className="ag-pane-head">
              <span className="ag-pane-title">{t(locale, "trails.drawerTitle")}</span>
              <span className={pillClass(openTamperCount > 0 ? "crimson" : statusTone(activeTrail.gate_decision))}>
                {openTamperCount > 0 ? "BLOCKED" : statusLabel(locale, "gate_decision", activeTrail.gate_decision)}
              </span>
            </div>
            <div className="ag-scroll-pad">
              <div>
                <div className="ag-kpi-label" style={{ marginBottom: 6 }}>{t(locale, "trails.rubricTitle")}</div>
                <svg width="100%" height="96" viewBox="0 0 320 96" role="img" aria-label="Eval rubric bars">
                  {rubricAxes.map((axis, idx) => {
                    const y = 14 + idx * 23;
                    return (
                      <g key={axis.label}>
                        <text x="0" y={y} fontSize="11" fill="#4B5563">{axis.label}</text>
                        <rect x="104" y={y - 9} width="170" height="10" rx="5" fill="#E2E6EE" />
                        <rect x="104" y={y - 9} width={Math.max(4, (axis.val / 100) * 170)} height="10" rx="5" fill={axis.color} />
                        <text x="284" y={y} fontSize="11" fontFamily="monospace" fill="#111827">{axis.val}</text>
                      </g>
                    );
                  })}
                </svg>
              </div>
              <div>
                <div className="ag-kpi-label" style={{ marginBottom: 6 }}>Tamper Findings ({trailFindings.length})</div>
                {trailFindings.length === 0 ? (
                  <div style={{ fontSize: 11.5, color: "var(--status-teal)", fontWeight: 600 }}>Zero assertion tampers detected.</div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    {trailFindings.map((f) => (
                      <div key={f.id} style={{ padding: 8, border: "1px solid var(--border-subtle)", borderRadius: 6, background: "var(--bg-canvas)" }}>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                          <span className="mono" style={{ fontSize: 11, fontWeight: 700 }}>{f.rule_id}</span>
                          <span className={pillClass(statusTone(f.status === "resolved" ? "resolved" : f.severity))}>
                            {f.status === "resolved" ? "RESOLVED" : statusLabel(locale, "finding_severity", f.severity)}
                          </span>
                        </div>
                        <div className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)", marginTop: 3 }}>{f.file_path}:{f.lineno}</div>
                        <div className="ag-code-box" style={{ marginTop: 4, padding: "4px 6px", fontSize: 10.5 }}>{f.snippet}</div>
                        {f.status === "open" && (
                          <button type="button" className="ag-btn ag-btn-sm ag-btn-teal" style={{ marginTop: 6 }} onClick={() => void handleResolveFinding(f)}>
                            {t(locale, "trails.resolveFinding")}
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
              <div>
                <div className="ag-kpi-label" style={{ marginBottom: 6 }}>{t(locale, "trails.collateralTitle")}</div>
                <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  {computedRadius.inScope.map((fp) => (
                    <div key={`in-${fp}`} className="mono" style={{ fontSize: 11, padding: "4px 7px", background: "var(--status-teal-soft)", borderRadius: 4, color: "var(--status-teal)" }}>✓ {fp}</div>
                  ))}
                  {computedRadius.collateral.map((fp) => (
                    <div key={`col-${fp}`} className="mono" style={{ fontSize: 11, padding: "4px 7px", background: "var(--status-amber-soft)", border: "1px solid var(--status-amber-line)", borderRadius: 4, color: "var(--status-amber)" }}>
                      <AlertTriangle size={10} style={{ display: "inline", marginRight: 4 }} />{fp} (outside)
                    </div>
                  ))}
                </div>
              </div>
              <div>
                <div className="ag-kpi-label" style={{ marginBottom: 6 }}>Waivers ({trailWaivers.length})</div>
                {trailWaivers.map((w) => (
                  <div key={w.id} style={{ padding: 8, border: "1px solid var(--border-subtle)", borderRadius: 6, marginBottom: 6 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <span className="mono" style={{ fontSize: 11, fontWeight: 700 }}>{w.waiver_type}</span>
                      <span className={pillClass(statusTone(w.status))}>{statusLabel(locale, "waiver_status", w.status)}</span>
                    </div>
                    <div style={{ fontSize: 11.5, color: "var(--ink-secondary)", marginTop: 4 }}>{w.justification}</div>
                    {w.status === "pending" && (
                      <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" style={{ marginTop: 6 }} onClick={() => void handleApproveWaiver(w.id)}>
                        {t(locale, "trails.approveWaiver")}
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>
          </section>
        )}
      </div>

      {waiverModalOpen && activeTrail && (
        <div className="ag-modal-backdrop" role="dialog" aria-modal="true" aria-label={t(locale, "trails.waiverTitle")} onClick={() => setWaiverModalOpen(false)}>
          <div className="ag-palette" style={{ width: 460 }} onClick={(e) => e.stopPropagation()}>
            <div className="ag-pane-head">
              <span className="ag-pane-title">{t(locale, "trails.waiverTitle")} · {activeTrail.trail_code}</span>
              <button type="button" className="ag-btn ag-btn-sm" onClick={() => setWaiverModalOpen(false)}>{t(locale, "common.close")}</button>
            </div>
            <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 10 }}>
              <label style={{ fontSize: 11.5, fontWeight: 600 }}>
                Waiver Type
                <select className="ag-select" style={{ width: "100%", marginTop: 4 }} value={waiverType} onChange={(e) => setWaiverType(e.target.value)}>
                  <option value="edit_radius">edit_radius</option>
                  <option value="eval_score">eval_score</option>
                  <option value="assertion_tamper">assertion_tamper</option>
                </select>
              </label>
              <label style={{ fontSize: 11.5, fontWeight: 600 }}>
                {t(locale, "trails.waiverJustification")}
                <textarea className="ag-textarea" style={{ width: "100%", marginTop: 4, minHeight: 82 }} data-testid="waiver-justification-input" value={waiverJustification} onChange={(e) => setWaiverJustification(e.target.value)} placeholder="Explain why this change safely deviates from the automated gate…" />
              </label>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                <button type="button" className="ag-btn ag-btn-sm" onClick={() => setWaiverModalOpen(false)}>{t(locale, "common.close")}</button>
                <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="waiver-submit-btn" onClick={() => void handleSubmitWaiver()}>{t(locale, "trails.waiverSubmit")}</button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
