import { useMemo, useState } from "react";
import { GitMerge, Play, RefreshCw, Scissors, ShieldCheck, XCircle } from "lucide-react";
import type { SharedViewProps } from "../App";
import { anvilApi, assertUuid } from "../lib/api";
import {
  buildBisectTreeFromSteps,
  formatShortSha,
  validateStackDepthPolicy,
  type BisectTreeNode,
} from "../lib/gitProtocol";
import { pillClass, statusLabel, statusTone, t } from "../lib/i18n";

export default function StackedQueueView({
  snapshot,
  locale,
  onPatchSnapshot,
  onAppendLog,
  onToast,
}: SharedViewProps) {
  const [selectedStackId, setSelectedStackId] = useState<string>(() => snapshot.stacks[0]?.id ?? "");
  const [selectedLayerId, setSelectedLayerId] = useState<string>(() => snapshot.stackLayers[0]?.id ?? "");
  const [selectedConflictId, setSelectedConflictId] = useState<string>(() => snapshot.conflicts[0]?.id ?? "");
  const [batchSizeSim, setBatchSizeSim] = useState<number>(4);
  const [simResult, setSimResult] = useState<string>("");
  const [paneMobile, setPaneMobile] = useState<"stacks" | "queue">("stacks");
  const [runningOp, setRunningOp] = useState<string>("");
  const [addingLayerCount, setAddingLayerCount] = useState<number>(1);
  const [queueSearch, setQueueSearch] = useState<string>("");
  const [queueStatusFilter, setQueueStatusFilter] = useState<string>("all");

  const activeStack = useMemo(
    () => snapshot.stacks.find((s) => s.id === selectedStackId) ?? snapshot.stacks[0] ?? null,
    [snapshot.stacks, selectedStackId],
  );
  const trailById = useMemo(
    () => new Map(snapshot.trails.map((tr) => [tr.id, tr])),
    [snapshot.trails],
  );
  const itemLabelMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const item of snapshot.mergeQueue) {
      const tr = trailById.get(item.trail_id);
      map.set(item.id, tr ? tr.trail_code : item.id.slice(0, 8));
    }
    return map;
  }, [snapshot.mergeQueue, trailById]);

  const activeBatch = snapshot.mergeBatches[0] ?? null;
  const activeBisect = useMemo(
    () => snapshot.bisectRuns.find((b) => b.batch_id === activeBatch?.id) ?? snapshot.bisectRuns[0] ?? null,
    [snapshot.bisectRuns, activeBatch],
  );

  const bisectTree = useMemo<BisectTreeNode | null>(() => {
    if (!activeBatch || !activeBisect) return null;
    return buildBisectTreeFromSteps(
      activeBatch.batch_code,
      activeBisect.steps_json,
      itemLabelMap,
      activeBisect.culprit_item_id,
    );
  }, [activeBatch, activeBisect, itemLabelMap]);

  const activeConflict = useMemo(
    () => snapshot.conflicts.find((c) => c.id === selectedConflictId) ?? snapshot.conflicts[0] ?? null,
    [snapshot.conflicts, selectedConflictId],
  );

  const sortedQueue = useMemo(() => {
    const q = queueSearch.trim().toLowerCase();
    return [...snapshot.mergeQueue]
      .filter((item) => {
        if (queueStatusFilter !== "all" && item.status !== queueStatusFilter) return false;
        if (!q) return true;
        const code = trailById.get(item.trail_id)?.trail_code ?? "";
        return code.toLowerCase().includes(q) || item.target_branch.toLowerCase().includes(q) || item.id.toLowerCase().includes(q);
      })
      .sort((a, b) => a.position - b.position);
  }, [snapshot.mergeQueue, queueSearch, queueStatusFilter, trailById]);

  const depthGuardCheck = useMemo(() => {
    const currentLayers = snapshot.stackLayers.filter((l) => l.stack_id === activeStack?.id).length;
    return validateStackDepthPolicy(currentLayers, addingLayerCount, activeStack?.max_depth ?? 5);
  }, [snapshot.stackLayers, activeStack, addingLayerCount]);

  const divergentChangeIds = useMemo(
    () => snapshot.changeIds.filter((c) => c.is_divergent),
    [snapshot.changeIds],
  );

  const activeLayer = useMemo(
    () => snapshot.stackLayers.find((l) => l.id === selectedLayerId) ?? null,
    [snapshot.stackLayers, selectedLayerId],
  );

  const handleSimulateBatch = async () => {
    setRunningOp("simulate");
    try {
      const queuedCount = snapshot.mergeQueue.filter((q) => q.status !== "ejected" && q.status !== "cancelled").length;
      const effBatch = Math.max(1, Math.min(batchSizeSim, Math.max(1, queuedCount)));
      const ciSavingsPct = Math.round((1 - Math.ceil(Math.log2(effBatch + 1)) / Math.max(1, effBatch)) * 100);
      if (snapshot.mode === "live") {
        await anvilApi.simulateBatch({ batch_size: effBatch, repo_id: activeStack?.repo_id });
      }
      const msg = `Simulated batch size ${effBatch}: ${Math.max(1, Math.ceil(Math.log2(effBatch + 1)))} bisect steps worst-case, ~${Math.max(25, ciSavingsPct)}% CI minutes saved.`;
      setSimResult(msg);
      onAppendLog("ci", "ok", `SIMULATE ${msg}`);
      onToast("Speculative batch simulation complete");
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Simulation failed", "error");
    } finally {
      setRunningOp("");
    }
  };

  const handleStackRebase = async (stackId: string, stackCode: string) => {
    setRunningOp("rebase");
    try {
      const safeId = assertUuid(stackId, "stack_id");
      if (snapshot.mode === "live") {
        await anvilApi.rebaseStack(safeId);
      }
      onAppendLog("git", "ok", `REBASE cascade simulated for ${stackCode} preserving Change-Id trailers`);
      onToast(`Cascade rebase ready for ${stackCode}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Rebase failed", "error");
    } finally {
      setRunningOp("");
    }
  };

  const handleStackEnqueue = async (stackId: string, stackCode: string) => {
    setRunningOp("enqueueStack");
    try {
      const safeId = assertUuid(stackId, "stack_id");
      if (snapshot.mode === "live") {
        await anvilApi.enqueueStack(safeId);
      }
      onPatchSnapshot((prev) => ({
        ...prev,
        stacks: prev.stacks.map((s) => (s.id === safeId ? { ...s, status: "queued" } : s)),
      }));
      onAppendLog("git", "ok", `STACK ${stackCode} enqueued to speculative merge lane`);
      onToast(`${stackCode} enqueued`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Stack enqueue rejected", "error");
    } finally {
      setRunningOp("");
    }
  };

  const handleEjectItem = async (itemId: string) => {
    try {
      const safeId = assertUuid(itemId, "item_id");
      if (snapshot.mode === "live") {
        await anvilApi.ejectQueueItem(safeId, "Reviewer ejected from speculative batch");
      }
      onPatchSnapshot((prev) => ({
        ...prev,
        mergeQueue: prev.mergeQueue.map((item) =>
          item.id === safeId ? { ...item, status: "ejected", is_culprit: true } : item,
        ),
      }));
      onAppendLog("audit", "warn", `EJECT queue item ${itemLabelMap.get(safeId) ?? safeId.slice(0, 8)}`);
      onToast("Queue item ejected");
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Eject failed", "error");
    }
  };

  const handleEjectCulprit = async () => {
    if (!activeBisect) return;
    try {
      const safeId = assertUuid(activeBisect.id, "bisect_id");
      if (snapshot.mode === "live") {
        await anvilApi.ejectBisectCulprit(safeId);
      }
      if (activeBisect.culprit_item_id) {
        onPatchSnapshot((prev) => ({
          ...prev,
          mergeQueue: prev.mergeQueue.map((q) =>
            q.id === activeBisect.culprit_item_id ? { ...q, status: "ejected", is_culprit: true } : q,
          ),
        }));
      }
      onAppendLog("audit", "err", `CULPRIT ejected via ${activeBisect.bisect_code}`);
      onToast(`Culprit isolated & ejected (${activeBisect.bisect_code})`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Culprit ejection failed", "error");
    }
  };

  const handleResolveConflict = (conflictId: string, choice: "ours" | "theirs") => {
    const safeId = assertUuid(conflictId, "conflict_id");
    onPatchSnapshot((prev) => ({
      ...prev,
      conflicts: prev.conflicts.map((c) =>
        c.id === safeId
          ? {
              ...c,
              status: "manual_resolved",
              resolved_content: choice === "ours" ? c.ours_content : c.theirs_content,
            }
          : c,
      ),
    }));
    onToast(`Conflict resolved taking "${choice}"`);
  };

  const renderBisectSvg = (tree: BisectTreeNode) => {
    const toneStroke = (st: BisectTreeNode["status"]) =>
      st === "pass" ? "#0F766E" : st === "bisect" ? "#B45309" : "#BE123C";
    const toneFill = (st: BisectTreeNode["status"]) =>
      st === "pass" ? "#F0FDFA" : st === "bisect" ? "#FFFBEB" : "#FFF1F2";
    return (
      <svg width="100%" height="184" viewBox="0 0 740 184" role="img" aria-label="Binary bisection DAG">
        <defs>
          <marker id="ag-bisect-arr" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
            <path d="M0,0 L6,3 L0,6 Z" fill="#94A3B8" />
          </marker>
        </defs>
        <line x1="210" y1="92" x2="310" y2="48" stroke="#94A3B8" strokeWidth="1.6" markerEnd="url(#ag-bisect-arr)" />
        <line x1="210" y1="92" x2="310" y2="136" stroke="#94A3B8" strokeWidth="1.6" markerEnd="url(#ag-bisect-arr)" />
        <rect x="12" y="56" width="198" height="72" rx="8" fill={toneFill(tree.status)} stroke={toneStroke(tree.status)} strokeWidth="1.5" />
        <text x="24" y="79" fontFamily="monospace" fontSize="12" fontWeight="700" fill="#111827">{tree.label}</text>
        <text x="24" y="98" fontSize="11" fill="#4B5563">{tree.items.join(" + ") || "empty"}</text>
        <text x="24" y="116" fontFamily="monospace" fontSize="10" fill={toneStroke(tree.status)}>{tree.note}</text>
        {tree.left && (
          <>
            <rect x="316" y="16" width="408" height="64" rx="8" fill={toneFill(tree.left.status)} stroke={toneStroke(tree.left.status)} strokeWidth="1.5" />
            <text x="330" y="38" fontFamily="monospace" fontSize="12" fontWeight="700" fill={toneStroke(tree.left.status)}>{tree.left.label}</text>
            <text x="330" y="55" fontSize="11" fill="#111827">{tree.left.items.join(" + ")}</text>
            <text x="330" y="71" fontFamily="monospace" fontSize="10" fill="#4B5563">{tree.left.note}</text>
          </>
        )}
        {tree.right && (
          <>
            <rect x="316" y="104" width="408" height="64" rx="8" fill={toneFill(tree.right.status)} stroke={toneStroke(tree.right.status)} strokeWidth="1.5" />
            <text x="330" y="126" fontFamily="monospace" fontSize="12" fontWeight="700" fill={toneStroke(tree.right.status)}>{tree.right.label}</text>
            <text x="330" y="143" fontSize="11" fill="#111827">{tree.right.items.join(" + ")}</text>
            <text x="330" y="159" fontFamily="monospace" fontSize="10" fill={toneStroke(tree.right.status)}>{tree.right.note}</text>
          </>
        )}
      </svg>
    );
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", flex: 1, minHeight: 0, width: "100%" }}>
      <div className="ag-mobile-toggle">
        <button type="button" className={`ag-btn ag-btn-sm ${paneMobile === "stacks" ? "ag-btn-primary" : ""}`} onClick={() => setPaneMobile("stacks")}>
          Stacks ({snapshot.stacks.length})
        </button>
        <button type="button" className={`ag-btn ag-btn-sm ${paneMobile === "queue" ? "ag-btn-primary" : ""}`} onClick={() => setPaneMobile("queue")}>
          Queue ({sortedQueue.length})
        </button>
      </div>

      <div className="ag-split-root">
        <section
          className={`ag-pane-left${paneMobile !== "stacks" ? " ag-pane-hidden-mobile" : ""}`}
          style={{ width: "35%" }}
          aria-label="Stacked diffs tree"
        >
          <div className="ag-pane-head">
            <span className="ag-pane-title">{t(locale, "queue.paneTitle")}</span>
            <span className={pillClass("cobalt")}>{t(locale, "queue.depthCap")}</span>
          </div>

          <div style={{ padding: "8px 12px", borderBottom: "1px solid var(--border-subtle)", display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
            <label style={{ fontSize: 11, color: "var(--ink-secondary)", display: "inline-flex", alignItems: "center", gap: 4 }}>
              Batch size
              <input
                type="number"
                min={2}
                max={16}
                className="ag-input mono"
                style={{ width: 54, padding: "2px 6px" }}
                value={batchSizeSim}
                onChange={(e) => setBatchSizeSim(Math.max(2, Math.min(16, Number(e.target.value) || 2)))}
              />
            </label>
            <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="simulate-batch-btn" disabled={runningOp !== ""} onClick={() => void handleSimulateBatch()}>
              <Play size={11} /> {t(locale, "queue.simulate")}
            </button>
          </div>
          {simResult && (
            <div style={{ padding: "6px 12px", background: "var(--accent-cobalt-soft)", borderBottom: "1px solid var(--accent-cobalt-line)", fontSize: 11, color: "var(--accent-cobalt)" }}>
              {simResult}
            </div>
          )}
          <div style={{ padding: "7px 12px", borderBottom: "1px solid var(--border-subtle)", background: "var(--bg-code-muted)", display: "flex", flexDirection: "column", gap: 4 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
              <span style={{ fontSize: 11, fontWeight: 700 }}>Depth Guard Check</span>
              <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ fontSize: 10.5, color: "var(--ink-muted)" }}>+layers</span>
                <input
                  type="number"
                  min={1}
                  max={6}
                  className="ag-input mono"
                  style={{ width: 46, padding: "1px 5px", fontSize: 11 }}
                  aria-label="Projected additional stack layers"
                  value={addingLayerCount}
                  onChange={(e) => setAddingLayerCount(Math.max(1, Math.min(6, Number(e.target.value) || 1)))}
                />
                <span className={pillClass(depthGuardCheck.allowed ? "teal" : "crimson")} data-testid="depth-guard-badge">
                  {depthGuardCheck.projectedDepth}/{depthGuardCheck.maxDepth}
                </span>
              </div>
            </div>
            <div style={{ fontSize: 10.5, color: depthGuardCheck.allowed ? "var(--status-teal)" : "var(--status-crimson)" }}>
              {depthGuardCheck.reason}
            </div>
          </div>

          <div className="ag-scroll">
            {snapshot.stacks.map((stack) => {
              const layers = snapshot.stackLayers
                .filter((l) => l.stack_id === stack.id)
                .sort((a, b) => a.layer_order - b.layer_order);
              return (
                <div key={stack.id} style={{ padding: "10px 12px", borderBottom: "1px solid var(--border-subtle)" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6, gap: 6 }}>
                    <button
                      type="button"
                      style={{ border: 0, background: "transparent", padding: 0, fontWeight: 700, cursor: "pointer", textAlign: "left" }}
                      onClick={() => setSelectedStackId(stack.id)}
                    >
                      <span className="mono">{stack.stack_code}</span> · {stack.base_branch}
                    </button>
                    <span className={pillClass(statusTone(stack.status))}>
                      {layers.length}/{stack.max_depth} · {statusLabel(locale, "stack_status", stack.status)}
                    </span>
                  </div>
                  <div style={{ fontSize: 11.5, color: "var(--ink-secondary)", marginBottom: 8 }}>{stack.title}</div>
                  {layers.map((layer) => (
                    <div
                      key={layer.id}
                      role="button"
                      tabIndex={0}
                      className={`ag-layer-card${selectedLayerId === layer.id ? " selected" : ""}`}
                      onClick={() => {
                        setSelectedStackId(stack.id);
                        setSelectedLayerId(layer.id);
                        setPaneMobile("queue");
                      }}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") setSelectedLayerId(layer.id);
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                        <span className="mono" style={{ fontSize: 11 }}>
                          <strong>L{layer.layer_order}</strong> {layer.change_id}
                        </span>
                        <span className={pillClass(statusTone(layer.gate_status))}>
                          {statusLabel(locale, "pipeline_status", layer.ci_status)}
                        </span>
                      </div>
                      <div style={{ fontSize: 11.5, marginTop: 2 }}>{layer.title}</div>
                      <div className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)" }}>
                        {layer.branch_name} @ {formatShortSha(layer.commit_sha)}
                      </div>
                    </div>
                  ))}
                  <div style={{ display: "flex", gap: 6, marginTop: 8 }}>
                    <button type="button" className="ag-btn ag-btn-sm" disabled={runningOp !== ""} onClick={() => void handleStackRebase(stack.id, stack.stack_code)}>
                      <RefreshCw size={11} /> {t(locale, "queue.rebase")}
                    </button>
                    <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" disabled={runningOp !== ""} onClick={() => void handleStackEnqueue(stack.id, stack.stack_code)}>
                      <GitMerge size={11} /> {t(locale, "queue.enqueueStack")}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        <section
          className={`ag-pane-right${paneMobile !== "queue" ? " ag-pane-hidden-mobile" : ""}`}
          aria-label="Speculative merge queue detail"
        >
          <div className="ag-scroll-pad">
            <div className="ag-kpi-grid">
              <div className="ag-kpi-card">
                <div className="ag-kpi-label">{t(locale, "queue.kpiThroughput")}</div>
                <div className="ag-kpi-val mono">42<span style={{ fontSize: 12, color: "var(--ink-muted)" }}>/hr</span></div>
              </div>
              <div className="ag-kpi-card">
                <div className="ag-kpi-label">{t(locale, "queue.kpiLandTime")}</div>
                <div className="ag-kpi-val mono">4.8<span style={{ fontSize: 12, color: "var(--ink-muted)" }}>m</span></div>
              </div>
              <div className="ag-kpi-card">
                <div className="ag-kpi-label">{t(locale, "queue.kpiSavings")}</div>
                <div className="ag-kpi-val mono" style={{ color: "var(--status-teal)" }}>63%</div>
              </div>
              <div className="ag-kpi-card">
                <div className="ag-kpi-label">{t(locale, "queue.kpiAutoHeal")}</div>
                <div className="ag-kpi-val mono" style={{ color: "var(--accent-cobalt)" }}>
                  {snapshot.conflicts.filter((c) => c.status !== "unresolved").length}/{snapshot.conflicts.length}
                </div>
              </div>
            </div>

            {activeBatch && activeBisect && bisectTree && (
              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700 }}>
                    {t(locale, "queue.bisectTitle")} · <span className="mono">{activeBatch.batch_code}</span>
                  </span>
                  <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                    <span className={pillClass(statusTone(activeBisect.status))}>
                      {statusLabel(locale, "bisect_status", activeBisect.status)}
                    </span>
                    <button type="button" className="ag-btn ag-btn-sm ag-btn-danger" data-testid="eject-culprit-btn" onClick={() => void handleEjectCulprit()}>
                      <Scissors size={11} /> {t(locale, "queue.ejectCulprit")}
                    </button>
                  </div>
                </div>
                <div className="ag-card-body">
                  {renderBisectSvg(bisectTree)}
                  <div style={{ fontSize: 11.5, color: "var(--ink-secondary)", marginTop: 6 }}>
                    {activeBisect.summary}
                  </div>
                </div>
              </div>
            )}

            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700 }}>{t(locale, "queue.laneTitle")}</span>
                <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                  <input
                    type="search"
                    className="ag-input"
                    style={{ width: 145, padding: "2px 6px", fontSize: 11 }}
                    placeholder="Filter trail/branch…"
                    value={queueSearch}
                    onChange={(e) => setQueueSearch(e.target.value)}
                  />
                  <select
                    className="ag-select"
                    style={{ padding: "2px 6px", fontSize: 11 }}
                    aria-label="Filter queue status"
                    value={queueStatusFilter}
                    onChange={(e) => setQueueStatusFilter(e.target.value)}
                  >
                    <option value="all">All statuses</option>
                    <option value="waiting">waiting</option>
                    <option value="batched">batched</option>
                    <option value="bisecting">bisecting</option>
                    <option value="merged">merged</option>
                    <option value="ejected">ejected</option>
                  </select>
                  <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                    {sortedQueue.length} items · base {activeBatch ? formatShortSha(activeBatch.base_sha) : "main"}
                  </span>
                </div>
              </div>
              <div className="ag-table-wrap">
                <table className="ag-tbl" data-testid="merge-queue-table">
                  <thead>
                    <tr>
                      <th>Pos</th>
                      <th>Trail</th>
                      <th>Target</th>
                      <th>Priority</th>
                      <th>Status</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sortedQueue.map((item) => {
                      const tr = trailById.get(item.trail_id);
                      return (
                        <tr key={item.id}>
                          <td className="mono">#{item.position}</td>
                          <td className="mono" style={{ fontWeight: 700 }}>
                            {tr?.trail_code ?? item.trail_id.slice(0, 8)}
                            {item.is_culprit && (
                              <span className={pillClass("crimson")} style={{ marginLeft: 6 }}>CULPRIT</span>
                            )}
                          </td>
                          <td className="mono">{item.target_branch}</td>
                          <td className="mono">{item.priority}</td>
                          <td>
                            <span className={pillClass(statusTone(item.status))}>
                              {statusLabel(locale, "queue_item_status", item.status)}
                            </span>
                          </td>
                          <td>
                            {item.status !== "ejected" && item.status !== "merged" && (
                              <button type="button" className="ag-btn ag-btn-sm ag-btn-danger" onClick={() => void handleEjectItem(item.id)}>
                                <XCircle size={11} /> {t(locale, "queue.eject")}
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 12 }}>
              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700 }}>{t(locale, "queue.conflictsTitle")}</span>
                  {activeConflict && (
                    <span className={pillClass(statusTone(activeConflict.status))}>
                      {statusLabel(locale, "conflict_status", activeConflict.status)}
                    </span>
                  )}
                </div>
                <div className="ag-card-body">
                  {!activeConflict ? (
                    <div style={{ color: "var(--ink-muted)" }}>{t(locale, "common.empty")}</div>
                  ) : (
                    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <select className="ag-select mono" value={activeConflict.id} onChange={(e) => setSelectedConflictId(e.target.value)}>
                          {snapshot.conflicts.map((c) => (
                            <option key={c.id} value={c.id}>{c.file_path}</option>
                          ))}
                        </select>
                        <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>{activeConflict.strategy}</span>
                      </div>
                      <div className="ag-code-box" style={{ fontSize: 11 }}>
                        {`BASE:   ${activeConflict.base_content}\nOURS:   ${activeConflict.ours_content}\nTHEIRS: ${activeConflict.theirs_content}${activeConflict.resolved_content ? `\nRESOLVED: ${activeConflict.resolved_content}` : ""}`}
                      </div>
                      {activeConflict.status === "unresolved" && (
                        <div style={{ display: "flex", gap: 6 }}>
                          <button type="button" className="ag-btn ag-btn-sm ag-btn-teal" onClick={() => handleResolveConflict(activeConflict.id, "ours")}>
                            <ShieldCheck size={11} /> Take Ours
                          </button>
                          <button type="button" className="ag-btn ag-btn-sm" onClick={() => handleResolveConflict(activeConflict.id, "theirs")}>
                            Take Theirs
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>

              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700 }}>{t(locale, "queue.changeIdsTitle")}</span>
                  <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                    <span className={pillClass(divergentChangeIds.length > 0 ? "amber" : "teal")}>
                      {divergentChangeIds.length > 0 ? `${divergentChangeIds.length} divergent` : "linear"}
                    </span>
                    {activeLayer && <span className="mono" style={{ fontSize: 11 }}>{activeLayer.change_id}</span>}
                  </div>
                </div>
                <div className="ag-table-wrap">
                  <table className="ag-tbl">
                    <thead>
                      <tr>
                        <th>Change ID</th>
                        <th>Current SHA</th>
                        <th>Rewrites</th>
                        <th>Parent</th>
                      </tr>
                    </thead>
                    <tbody>
                      {snapshot.changeIds.map((cid) => (
                        <tr key={cid.id}>
                          <td className="mono" style={{ fontWeight: 700 }}>{cid.change_id}</td>
                          <td className="mono">{formatShortSha(cid.current_sha)}</td>
                          <td className="mono">{cid.rewrite_count}</td>
                          <td className="mono">{cid.parent_change_id ?? "root"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
