import { useMemo, useState } from "react";
import { Box, Cpu, Package, PlayCircle, RotateCcw, Server } from "lucide-react";
import type { SharedViewProps } from "../App";
import { anvilApi, assertUuid } from "../lib/api";
import {
  computeSelectiveCiSelection,
  formatBytes,
  formatDuration,
  formatShortSha,
  toposortDagStages,
} from "../lib/gitProtocol";
import { pillClass, statusLabel, statusTone, t } from "../lib/i18n";

export default function CiRegistryView({
  snapshot,
  locale,
  onPatchSnapshot,
  onAppendLog,
  onToast,
}: SharedViewProps) {
  const [selectedRunId, setSelectedRunId] = useState<string>(() => snapshot.pipelines[0]?.id ?? "");
  const [selectedEcosystem, setSelectedEcosystem] = useState<string>("all");
  const [mobilePane, setMobilePane] = useState<"runs" | "detail">("detail");
  const [retryingId, setRetryingId] = useState<string>("");
  const [changedPathsInput, setChangedPathsInput] = useState<string>("src/backend/base/git_core/smart_http.py\nsrc/backend/tests/unit/test_ssrf.py");
  const [planTriggerMode, setPlanTriggerMode] = useState<"selective_stack" | "merge_queue">("selective_stack");
  const [runnerLabelFilter, setRunnerLabelFilter] = useState<string>("all");
  const [selectedPackageId, setSelectedPackageId] = useState<string>(() => snapshot.packages[0]?.id ?? "");

  const activeRun = useMemo(
    () => snapshot.pipelines.find((p) => p.id === selectedRunId) ?? snapshot.pipelines[0] ?? null,
    [snapshot.pipelines, selectedRunId],
  );
  const runStages = useMemo(
    () =>
      snapshot.stages
        .filter((st) => st.pipeline_run_id === activeRun?.id)
        .sort((a, b) => a.stage_order - b.stage_order),
    [snapshot.stages, activeRun],
  );
  const dagSchedule = useMemo(() => toposortDagStages(runStages), [runStages]);

  const stageIds = useMemo(() => new Set(runStages.map((s) => s.id)), [runStages]);
  const runJobs = useMemo(
    () => snapshot.jobs.filter((j) => stageIds.has(j.stage_id)),
    [snapshot.jobs, stageIds],
  );
  const runArtifacts = useMemo(
    () => snapshot.artifacts.filter((a) => !activeRun || a.pipeline_run_id === activeRun.id),
    [snapshot.artifacts, activeRun],
  );

  const filteredPackages = useMemo(
    () =>
      selectedEcosystem === "all"
        ? snapshot.packages
        : snapshot.packages.filter((p) => p.ecosystem === selectedEcosystem),
    [snapshot.packages, selectedEcosystem],
  );

  const selectivePlan = useMemo(
    () =>
      computeSelectiveCiSelection(
        changedPathsInput.split("\n"),
        planTriggerMode,
      ),
    [changedPathsInput, planTriggerMode],
  );

  const runnerLabels = useMemo(() => {
    const set = new Set<string>();
    for (const r of snapshot.runners) {
      for (const lbl of r.labels_json) set.add(lbl);
    }
    return ["all", ...set];
  }, [snapshot.runners]);

  const filteredRunners = useMemo(
    () =>
      runnerLabelFilter === "all"
        ? snapshot.runners
        : snapshot.runners.filter((r) => r.labels_json.includes(runnerLabelFilter)),
    [snapshot.runners, runnerLabelFilter],
  );

  const selectedPackage = useMemo(
    () => snapshot.packages.find((p) => p.id === selectedPackageId) ?? filteredPackages[0] ?? null,
    [snapshot.packages, selectedPackageId, filteredPackages],
  );

  const selectedPackageVersions = useMemo(
    () => snapshot.packageVersions.filter((v) => v.package_id === selectedPackage?.id),
    [snapshot.packageVersions, selectedPackage],
  );

  const packageManifestPreview = useMemo(() => {
    if (!selectedPackage) return "";
    const ver = selectedPackageVersions[0];
    if (selectedPackage.ecosystem === "pypi") {
      return JSON.stringify(
        {
          meta: { "api-version": "1.1" },
          name: selectedPackage.name,
          versions: [selectedPackage.latest_version],
          files: [{ filename: `${selectedPackage.name}-${selectedPackage.latest_version}.whl`, hashes: { sha256: ver?.digest_sha256 ?? "" } }],
        },
        null,
        2,
      );
    }
    if (selectedPackage.ecosystem === "npm") {
      return JSON.stringify(
        { name: selectedPackage.name, "dist-tags": { latest: selectedPackage.latest_version }, integrity: `sha256:${ver?.digest_sha256.slice(0, 16) ?? ""}` },
        null,
        2,
      );
    }
    return JSON.stringify(
      { schemaVersion: 2, mediaType: "application/vnd.oci.image.manifest.v1+json", repository: selectedPackage.name, tag: selectedPackage.latest_version, digest: `sha256:${ver?.digest_sha256.slice(0, 24) ?? ""}` },
      null,
      2,
    );
  }, [selectedPackage, selectedPackageVersions]);

  const handleRetryRun = async (runId: string, runCode: string) => {
    setRetryingId(runId);
    try {
      const safeId = assertUuid(runId, "run_id");
      if (snapshot.mode === "live") {
        await anvilApi.retryPipeline(safeId);
      }
      onPatchSnapshot((prev) => ({
        ...prev,
        pipelines: prev.pipelines.map((p) => (p.id === safeId ? { ...p, status: "running" } : p)),
      }));
      onAppendLog("ci", "info", `RETRY triggered for pipeline ${runCode}`);
      onToast(`Retry queued for ${runCode}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Pipeline retry failed", "error");
    } finally {
      setRetryingId("");
    }
  };

  const renderDagSvg = () => {
    const levels = dagSchedule.levels;
    if (levels.length === 0) {
      return <div style={{ color: "var(--ink-muted)" }}>{t(locale, "common.empty")}</div>;
    }
    const stageLookup = new Map(runStages.map((s) => [s.name, s]));
    const pos = new Map<string, { x: number; y: number }>();
    const colGap = 210;
    const rowGap = 68;
    levels.forEach((lvl, colIdx) => {
      lvl.forEach((name, rowIdx) => {
        pos.set(name, { x: 18 + colIdx * colGap, y: 20 + rowIdx * rowGap });
      });
    });
    const maxRows = Math.max(1, ...levels.map((l) => l.length));
    const width = Math.max(520, levels.length * colGap + 40);
    const height = Math.max(116, maxRows * rowGap + 28);

    const nodeStroke = (st: string) =>
      st === "passed" ? "#0F766E" : st === "failed" ? "#BE123C" : st === "running" ? "#1D4ED8" : "#B45309";
    const nodeFill = (st: string) =>
      st === "passed" ? "#F0FDFA" : st === "failed" ? "#FFF1F2" : st === "running" ? "#EFF6FF" : "#FFFBEB";

    return (
      <svg width="100%" height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Selective DAG CI stage graph">
        {runStages.flatMap((stage) =>
          (stage.depends_on_json ?? []).map((dep) => {
            const p1 = pos.get(dep);
            const p2 = pos.get(stage.name);
            if (!p1 || !p2) return null;
            return (
              <line
                key={`${dep}->${stage.name}`}
                x1={p1.x + 168}
                y1={p1.y + 26}
                x2={p2.x}
                y2={p2.y + 26}
                stroke={nodeStroke(stage.status)}
                strokeWidth="1.8"
              />
            );
          }),
        )}
        {runStages.map((stage) => {
          const p = pos.get(stage.name);
          if (!p) return null;
          const obj = stageLookup.get(stage.name) ?? stage;
          return (
            <g key={obj.id}>
              <rect
                x={p.x}
                y={p.y}
                width="168"
                height="52"
                rx="7"
                fill={nodeFill(obj.status)}
                stroke={nodeStroke(obj.status)}
                strokeWidth="1.5"
              />
              <text x={p.x + 12} y={p.y + 22} fontSize="12" fontWeight="700" fill={nodeStroke(obj.status)}>
                {obj.name}
              </text>
              <text x={p.x + 12} y={p.y + 40} fontFamily="monospace" fontSize="10.5" fill="#4B5563">
                {formatDuration(obj.duration_seconds)} · {obj.status.toUpperCase()}
              </text>
            </g>
          );
        })}
      </svg>
    );
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", flex: 1, minHeight: 0, width: "100%" }}>
      <div className="ag-mobile-toggle">
        <button type="button" className={`ag-btn ag-btn-sm ${mobilePane === "runs" ? "ag-btn-primary" : ""}`} onClick={() => setMobilePane("runs")}>
          Runs ({snapshot.pipelines.length})
        </button>
        <button type="button" className={`ag-btn ag-btn-sm ${mobilePane === "detail" ? "ag-btn-primary" : ""}`} onClick={() => setMobilePane("detail")}>
          DAG &amp; Registry
        </button>
      </div>

      <div className="ag-split-root">
        <section
          className={`ag-pane-left${mobilePane !== "runs" ? " ag-pane-hidden-mobile" : ""}`}
          style={{ width: "30%" }}
          aria-label="Pipeline run history"
        >
          <div className="ag-pane-head">
            <span className="ag-pane-title">
              <PlayCircle size={13} /> {t(locale, "ci.paneTitle")}
            </span>
            <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>{snapshot.pipelines.length}</span>
          </div>
          <div className="ag-scroll">
            {snapshot.pipelines.map((run) => {
              const selected = run.id === activeRun?.id;
              return (
                <div
                  key={run.id}
                  role="button"
                  tabIndex={0}
                  data-testid={`pipeline-row-${run.run_code}`}
                  className={`ag-list-row${selected ? " selected" : ""}`}
                  onClick={() => {
                    setSelectedRunId(run.id);
                    setMobilePane("detail");
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") setSelectedRunId(run.id);
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span className="mono" style={{ fontWeight: 700, fontSize: 11.5 }}>{run.run_code} · {run.branch_name}</span>
                    <span className={pillClass(statusTone(run.status))}>
                      {statusLabel(locale, "pipeline_status", run.status)}
                    </span>
                  </div>
                  <div className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)" }}>
                    {t(locale, "ci.policyLabel")}: {run.trigger_mode} · {formatShortSha(run.commit_sha)} · {formatDuration(run.duration_seconds)}
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        <section
          className={`ag-pane-right${mobilePane !== "detail" ? " ag-pane-hidden-mobile" : ""}`}
          aria-label="DAG graph and package registry"
        >
          <div className="ag-scroll-pad">
            <div>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6, flexWrap: "wrap", gap: 6 }}>
                <span className="ag-kpi-label">{t(locale, "ci.runnersTitle")} ({filteredRunners.length})</span>
                <div className="ag-chip-row">
                  {runnerLabels.slice(0, 6).map((lbl) => (
                    <button
                      key={lbl}
                      type="button"
                      className={`ag-chip${runnerLabelFilter === lbl ? " active" : ""}`}
                      onClick={() => setRunnerLabelFilter(lbl)}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 10 }}>
                {filteredRunners.map((runner) => {
                  const utilPct = Math.min(100, Math.max(12, runner.active_jobs * 38 + 18));
                  return (
                    <div key={runner.id} className="ag-card ag-card-body">
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <span style={{ fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 5 }}>
                          <Server size={13} style={{ color: "var(--accent-cobalt)" }} /> {runner.name}
                        </span>
                        <span className={pillClass(statusTone(runner.status))}>
                          {statusLabel(locale, "runner_status", runner.status)}
                        </span>
                      </div>
                      <div className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)", marginTop: 4 }}>
                        <Cpu size={10} style={{ display: "inline", marginRight: 3 }} />
                        {runner.cpu_cores} cores · {(runner.memory_mb / 1024).toFixed(0)} GB · {runner.active_jobs} active
                      </div>
                      <div className="ag-bar-bg">
                        <div className="ag-bar-fill" style={{ width: `${utilPct}%`, background: utilPct > 70 ? "var(--accent-cobalt)" : "var(--status-teal)" }} />
                      </div>
                      <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 7 }}>
                        {runner.labels_json.map((lbl) => (
                          <span key={lbl} className={pillClass("neutral")}>{lbl}</span>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            {activeRun && (
              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700 }}>
                    {t(locale, "ci.dagTitle")} — <span className="mono">{activeRun.run_code}</span>
                  </span>
                  <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                    <span className={pillClass(dagSchedule.hasCycle ? "crimson" : "teal")}>
                      {dagSchedule.hasCycle ? t(locale, "ci.cycleWarn") : t(locale, "ci.dagHealthy")}
                    </span>
                    <button
                      type="button"
                      className="ag-btn ag-btn-sm"
                      disabled={retryingId === activeRun.id}
                      onClick={() => void handleRetryRun(activeRun.id, activeRun.run_code)}
                    >
                      <RotateCcw size={11} /> {t(locale, "ci.retryRun")}
                    </button>
                  </div>
                </div>
                <div className="ag-card-body">
                  {renderDagSvg()}
                </div>
              </div>
            )}

            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700 }}>Selective CI Stage Planner (stack-fast vs merge-queue)</span>
                <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  <select
                    className="ag-select"
                    style={{ padding: "2px 6px", fontSize: 11 }}
                    aria-label="CI trigger policy"
                    value={planTriggerMode}
                    onChange={(e) => setPlanTriggerMode(e.target.value as "selective_stack" | "merge_queue")}
                  >
                    <option value="selective_stack">selective_stack</option>
                    <option value="merge_queue">merge_queue (full)</option>
                  </select>
                  <span className={pillClass(selectivePlan.savingsPct > 0 ? "teal" : "cobalt")} data-testid="ci-savings-badge">
                    {selectivePlan.savingsPct}% saved · ~{selectivePlan.estimatedSeconds}s
                  </span>
                </div>
              </div>
              <div className="ag-card-body" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 12 }}>
                <div>
                  <div className="ag-kpi-label" style={{ marginBottom: 4 }}>Changed Paths (one per line)</div>
                  <textarea
                    className="ag-textarea mono"
                    style={{ width: "100%", minHeight: 74, fontSize: 11 }}
                    aria-label="Changed file paths"
                    value={changedPathsInput}
                    onChange={(e) => setChangedPathsInput(e.target.value)}
                  />
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  <div className="ag-kpi-label">Selected Stages ({selectivePlan.selectedStages.length})</div>
                  <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                    {selectivePlan.selectedStages.map((s) => (
                      <span key={s} className={pillClass("teal")}>✓ {s}</span>
                    ))}
                  </div>
                  <div className="ag-kpi-label" style={{ marginTop: 4 }}>Skipped Stages ({selectivePlan.skippedStages.length})</div>
                  <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                    {selectivePlan.skippedStages.length === 0 ? (
                      <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>none (full suite)</span>
                    ) : (
                      selectivePlan.skippedStages.map((s) => (
                        <span key={s} className={pillClass("neutral")}>skip {s}</span>
                      ))
                    )}
                  </div>
                  <div style={{ fontSize: 11, color: "var(--ink-secondary)" }}>{selectivePlan.reason}</div>
                </div>
              </div>
            </div>

            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700 }}>{t(locale, "ci.jobsTitle")} ({runJobs.length})</span>
                <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                  total {formatDuration(dagSchedule.totalDuration)} · skipped {dagSchedule.skippedCount}
                </span>
              </div>
              <div className="ag-table-wrap">
                <table className="ag-tbl">
                  <thead>
                    <tr>
                      <th>Job</th>
                      <th>Command</th>
                      <th>Exit</th>
                      <th>Duration</th>
                      <th>Log Excerpt</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runJobs.map((job) => (
                      <tr key={job.id}>
                        <td className="mono" style={{ fontWeight: 700 }}>{job.name}</td>
                        <td className="mono" style={{ fontSize: 11 }}>{job.command}</td>
                        <td className="mono">{job.exit_code ?? "—"}</td>
                        <td className="mono">{formatDuration(job.duration_seconds)}</td>
                        <td className="mono" style={{ fontSize: 11, color: "var(--ink-secondary)" }}>{job.log_excerpt}</td>
                        <td>
                          <span className={pillClass(statusTone(job.status))}>
                            {statusLabel(locale, "pipeline_status", job.status)}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 12 }}>
              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 5 }}>
                    <Package size={13} /> {t(locale, "ci.registryTitle")}
                  </span>
                  <div className="ag-chip-row">
                    {["all", "pypi", "npm", "oci"].map((eco) => (
                      <button
                        key={eco}
                        type="button"
                        className={`ag-chip${selectedEcosystem === eco ? " active" : ""}`}
                        onClick={() => setSelectedEcosystem(eco)}
                      >
                        {eco === "all" ? t(locale, "common.all") : statusLabel(locale, "ecosystem", eco)}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="ag-table-wrap">
                  <table className="ag-tbl" data-testid="package-registry-table">
                    <thead>
                      <tr>
                        <th>Package</th>
                        <th>Ecosystem</th>
                        <th>Version</th>
                        <th>Downloads</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredPackages.length === 0 ? (
                        <tr><td colSpan={4} style={{ color: "var(--ink-muted)", textAlign: "center" }}>{t(locale, "common.empty")}</td></tr>
                      ) : (
                        filteredPackages.map((pkg) => (
                          <tr
                            key={pkg.id}
                            style={{ cursor: "pointer", background: selectedPackage?.id === pkg.id ? "var(--accent-cobalt-soft)" : undefined }}
                            onClick={() => setSelectedPackageId(pkg.id)}
                          >
                            <td className="mono" style={{ fontWeight: 700 }}>{pkg.name}</td>
                            <td><span className={pillClass(statusTone(pkg.ecosystem))}>{statusLabel(locale, "ecosystem", pkg.ecosystem)}</span></td>
                            <td className="mono">{pkg.latest_version}</td>
                            <td className="mono">{pkg.download_count.toLocaleString()}</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 5 }}>
                    <Box size={13} /> {t(locale, "ci.artifactsTitle")} ({runArtifacts.length})
                  </span>
                </div>
                <div className="ag-table-wrap">
                  <table className="ag-tbl">
                    <thead>
                      <tr>
                        <th>Artifact</th>
                        <th>Type</th>
                        <th>Size</th>
                        <th>SHA-256</th>
                      </tr>
                    </thead>
                    <tbody>
                      {runArtifacts.map((art) => (
                        <tr key={art.id}>
                          <td className="mono" style={{ fontWeight: 700, fontSize: 11 }}>{art.name}</td>
                          <td><span className={pillClass("neutral")}>{art.artifact_type}</span></td>
                          <td className="mono">{formatBytes(art.size_bytes)}</td>
                          <td className="mono" style={{ fontSize: 10.5 }}>{art.digest_sha256.slice(0, 12)}…</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {packageManifestPreview && (
                  <div style={{ padding: 10, borderTop: "1px solid var(--border-subtle)" }}>
                    <div className="ag-kpi-label" style={{ marginBottom: 4 }}>
                      Registry Descriptor ({selectedPackage?.ecosystem.toUpperCase()} · {selectedPackage?.name})
                    </div>
                    <pre className="ag-code-box" style={{ fontSize: 10.5, margin: 0, maxHeight: 130, overflowY: "auto" }}>
                      {packageManifestPreview}
                    </pre>
                  </div>
                )}
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
