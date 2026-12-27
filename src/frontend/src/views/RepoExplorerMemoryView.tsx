import { useMemo, useState } from "react";
import { Check, Copy, FileCode2, FolderGit2, GitCommit, Lock, Tag, Unlock } from "lucide-react";
import type { SharedViewProps } from "../App";
import {
  buildMemoryMermaid,
  buildSmartHttpUrls,
  decodePktLines,
  encodePktLine,
  evaluateBranchProtectionPush,
  formatShortSha,
  relativeTimeLabel,
} from "../lib/gitProtocol";
import { pillClass, statusLabel, statusTone, t } from "../lib/i18n";
import { VIRTUAL_REPO_FILES } from "../lib/seed";

export default function RepoExplorerMemoryView({
  snapshot,
  selectedRepoId,
  locale,
  onAppendLog,
  onToast,
}: SharedViewProps) {
  const [selectedFilePath, setSelectedFilePath] = useState<string>(VIRTUAL_REPO_FILES[0].path);
  const [selectedCommitSha, setSelectedCommitSha] = useState<string>(
    () => snapshot.commits[0]?.sha ?? VIRTUAL_REPO_FILES[0].lastSha,
  );
  const [selectedBranchName, setSelectedBranchName] = useState<string>("main");
  const [copiedKey, setCopiedKey] = useState<string>("");
  const [mobileZone, setMobileZone] = useState<"tree" | "code" | "memory">("code");
  const [fileFilter, setFileFilter] = useState<string>("");
  const [simBranch, setSimBranch] = useState<string>("main");
  const [simForcePush, setSimForcePush] = useState<boolean>(false);
  const [simDeleteRef, setSimDeleteRef] = useState<boolean>(false);
  const [simEvalScore, setSimEvalScore] = useState<number>(84);
  const [simTamperCount, setSimTamperCount] = useState<number>(0);
  const [pktCustomPayload, setPktCustomPayload] = useState<string>("command=ls-refs\n");
  const [showMermaid, setShowMermaid] = useState<boolean>(false);
  const [signedCommitsOnly, setSignedCommitsOnly] = useState<boolean>(false);

  const activeRepo = useMemo(
    () => snapshot.repositories.find((r) => r.id === selectedRepoId) ?? snapshot.repositories[0] ?? null,
    [snapshot.repositories, selectedRepoId],
  );
  const activeOrg = useMemo(
    () => snapshot.organizations.find((o) => o.id === activeRepo?.org_id) ?? snapshot.organizations[0] ?? null,
    [snapshot.organizations, activeRepo],
  );

  const smartUrls = useMemo(
    () => buildSmartHttpUrls(activeOrg?.slug ?? "anvil-labs", activeRepo?.slug ?? "anvil-core"),
    [activeOrg, activeRepo],
  );

  const repoBranches = useMemo(
    () => snapshot.branches.filter((b) => !activeRepo || b.repo_id === activeRepo.id),
    [snapshot.branches, activeRepo],
  );
  const repoCommits = useMemo(
    () =>
      snapshot.commits.filter(
        (c) =>
          (!activeRepo || c.repo_id === activeRepo.id) &&
          (!signedCommitsOnly || c.is_signed),
      ),
    [snapshot.commits, activeRepo, signedCommitsOnly],
  );
  const repoTags = useMemo(
    () => snapshot.tags.filter((tg) => !activeRepo || tg.repo_id === activeRepo.id),
    [snapshot.tags, activeRepo],
  );
  const repoWorktrees = useMemo(
    () => snapshot.worktrees.filter((w) => !activeRepo || w.repo_id === activeRepo.id),
    [snapshot.worktrees, activeRepo],
  );

  const filteredFiles = useMemo(() => {
    const q = fileFilter.trim().toLowerCase();
    return q ? VIRTUAL_REPO_FILES.filter((f) => f.path.toLowerCase().includes(q)) : VIRTUAL_REPO_FILES;
  }, [fileFilter]);

  const activeFile = useMemo(
    () => VIRTUAL_REPO_FILES.find((f) => f.path === selectedFilePath) ?? VIRTUAL_REPO_FILES[0],
    [selectedFilePath],
  );
  const activeCommit = useMemo(
    () => repoCommits.find((c) => c.sha === selectedCommitSha) ?? repoCommits[0] ?? snapshot.commits[0] ?? null,
    [repoCommits, selectedCommitSha, snapshot.commits],
  );
  const linkedEdges = useMemo(() => {
    if (!activeCommit) return snapshot.memoryEdges;
    const direct = snapshot.memoryEdges.filter(
      (e) => e.source_id === activeCommit.sha || e.target_id === activeCommit.sha,
    );
    return direct.length > 0 ? direct : snapshot.memoryEdges;
  }, [snapshot.memoryEdges, activeCommit]);

  const linkedSession = useMemo(() => {
    const edgeSess = linkedEdges[0]?.session_id;
    return snapshot.sessions.find((s) => s.id === edgeSess) ?? snapshot.sessions[0] ?? null;
  }, [snapshot.sessions, linkedEdges]);

  const pktSample = useMemo(
    () =>
      [
        encodePktLine(`# service=git-upload-pack\n`),
        "0000",
        encodePktLine(`${activeCommit?.sha ?? "0".repeat(40)} refs/heads/${selectedBranchName}\0agent=anvilgit/1.0\n`),
        encodePktLine(pktCustomPayload),
        "0000",
      ].join(""),
    [activeCommit, selectedBranchName, pktCustomPayload],
  );

  const decodedPktLines = useMemo(() => decodePktLines(pktSample), [pktSample]);

  const mermaidGraphText = useMemo(
    () => buildMemoryMermaid(linkedEdges),
    [linkedEdges],
  );

  const pushGuardResult = useMemo(() => {
    const rule = snapshot.protectionRules.find((r) => !activeRepo || r.repo_id === activeRepo.id) ?? snapshot.protectionRules[0];
    return evaluateBranchProtectionPush({
      branchName: simBranch,
      pattern: rule?.pattern ?? "main",
      isForcePush: simForcePush,
      isDelete: simDeleteRef,
      evalScore: simEvalScore,
      minEvalScore: rule?.min_eval_score ?? 80,
      tamperCount: simTamperCount,
      blockForcePush: rule?.block_force_push ?? true,
      blockDelete: rule?.block_delete ?? true,
      blockAssertionTamper: rule?.block_assertion_tamper ?? true,
      requireTrailGate: rule?.require_trail_gate ?? true,
    });
  }, [snapshot.protectionRules, activeRepo, simBranch, simForcePush, simDeleteRef, simEvalScore, simTamperCount]);

  const handleCopyText = async (key: string, value: string) => {
    try {
      await navigator.clipboard?.writeText(value);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey(""), 1600);
      onAppendLog("git", "info", `COPY ${value}`);
      onToast(t(locale, "common.copied"));
    } catch {
      onToast("Clipboard unavailable in this browser context", "error");
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", flex: 1, minHeight: 0, width: "100%" }}>
      <div
        style={{
          background: "var(--bg-surface)",
          borderBottom: "1px solid var(--border-subtle)",
          padding: "7px 14px",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
          flexWrap: "wrap",
        }}
      >
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 8,
            background: "var(--bg-code-muted)",
            border: "1px solid var(--border-strong)",
            borderRadius: 6,
            padding: "4px 9px",
            maxWidth: "100%",
          }}
        >
          <FolderGit2 size={13} style={{ color: "var(--accent-cobalt)", flexShrink: 0 }} />
          <code className="mono" data-testid="clone-command-bar" style={{ fontSize: 11.5, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {smartUrls.cloneCommand}
          </code>
          <button
            type="button"
            className="ag-btn ag-btn-sm"
            onClick={() => void handleCopyText("clone", smartUrls.cloneCommand)}
          >
            {copiedKey === "clone" ? <Check size={11} /> : <Copy size={11} />}
            {copiedKey === "clone" ? t(locale, "common.copied") : t(locale, "common.copy")}
          </button>
        </div>
        <div style={{ display: "flex", gap: 10, fontSize: 11.5, color: "var(--ink-secondary)", alignItems: "center", flexWrap: "wrap" }}>
          <span className={pillClass("teal")}>{t(locale, "code.smartHttpBadge")}</span>
          <span>Branches: <strong className="mono">{repoBranches.length}</strong></span>
          <span>Worktrees: <strong className="mono">{repoWorktrees.length}</strong></span>
          <span>Size: <strong className="mono">{activeRepo ? `${activeRepo.size_kb} KB` : "—"}</strong></span>
        </div>
      </div>

      <div className="ag-mobile-toggle">
        {(["tree", "code", "memory"] as const).map((z) => (
          <button
            key={z}
            type="button"
            className={`ag-btn ag-btn-sm ${mobileZone === z ? "ag-btn-primary" : ""}`}
            onClick={() => setMobileZone(z)}
          >
            {z === "tree" ? "Tree" : z === "code" ? "Source" : "Memory"}
          </button>
        ))}
      </div>

      <div className="ag-split-root">
        <section
          className={`ag-pane-left${mobileZone !== "tree" ? " ag-pane-hidden-mobile" : ""}`}
          style={{ width: "24%", minWidth: 230 }}
          aria-label="Repository file tree"
        >
          <div className="ag-pane-head">
            <span className="ag-pane-title">{t(locale, "code.treeTitle")}</span>
            <select
              className="ag-select mono"
              style={{ padding: "1px 5px", fontSize: 11 }}
              aria-label="Active branch"
              value={selectedBranchName}
              onChange={(e) => setSelectedBranchName(e.target.value)}
            >
              {(repoBranches.length ? repoBranches : [{ id: "def", name: "main" }]).map((b) => (
                <option key={b.id} value={b.name}>{b.name}</option>
              ))}
            </select>
          </div>
          <div style={{ padding: 8, borderBottom: "1px solid var(--border-subtle)" }}>
            <input
              type="search"
              className="ag-input"
              style={{ width: "100%", padding: "4px 7px" }}
              placeholder="Filter paths…"
              value={fileFilter}
              onChange={(e) => setFileFilter(e.target.value)}
            />
          </div>
          <div className="ag-scroll" style={{ padding: 8 }}>
            {filteredFiles.map((f) => {
              const active = f.path === activeFile.path;
              return (
                <button
                  key={f.path}
                  type="button"
                  data-testid={`repo-file-${f.path}`}
                  style={{
                    width: "100%",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 6,
                    padding: "5px 7px",
                    borderRadius: 4,
                    border: 0,
                    cursor: "pointer",
                    background: active ? "var(--accent-cobalt-soft)" : "transparent",
                    color: active ? "var(--accent-cobalt)" : "var(--ink-secondary)",
                    fontWeight: active ? 700 : 500,
                    textAlign: "left",
                  }}
                  onClick={() => {
                    setSelectedFilePath(f.path);
                    setMobileZone("code");
                  }}
                >
                  <span className="mono" style={{ fontSize: 11, display: "inline-flex", alignItems: "center", gap: 5, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    <FileCode2 size={12} style={{ flexShrink: 0 }} />
                    {f.path}
                  </span>
                  <span className="mono" style={{ fontSize: 10, color: "var(--ink-muted)" }}>{f.lines}L</span>
                </button>
              );
            })}

            <div className="ag-kpi-label" style={{ margin: "14px 4px 6px" }}>{t(locale, "code.tagsTitle")}</div>
            {repoTags.map((tg) => (
              <div key={tg.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "4px 6px", fontSize: 11 }}>
                <span className="mono" style={{ display: "inline-flex", alignItems: "center", gap: 4, fontWeight: 600 }}>
                  <Tag size={11} style={{ color: "var(--status-teal)" }} /> {tg.name}
                </span>
                <span className="mono" style={{ color: "var(--ink-muted)" }}>{formatShortSha(tg.target_sha)}</span>
              </div>
            ))}
          </div>
        </section>

        <section
          className={`ag-pane-right${mobileZone !== "code" ? " ag-pane-hidden-mobile" : ""}`}
          style={{ flex: 1, borderRight: "1px solid var(--border-subtle)", background: "var(--bg-surface)" }}
          aria-label="Source file viewer"
        >
          <div className="ag-pane-head">
            <span className="mono" style={{ fontWeight: 700, fontSize: 12 }}>{activeFile.path}</span>
            <span className={pillClass("teal")}>
              {formatShortSha(activeFile.lastSha)} · {activeFile.changeId}
            </span>
          </div>
          <div className="ag-scroll">
            <table className="ag-diff-table">
              <tbody>
                {activeFile.content.split("\n").map((line, i) => (
                  <tr key={`${activeFile.path}-${i + 1}`}>
                    <td className="ag-diff-ln">{i + 1}</td>
                    <td style={{ padding: "0 12px", whiteSpace: "pre" }}>{line || " "}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            <div style={{ padding: 12, borderTop: "1px solid var(--border-subtle)", background: "var(--bg-canvas)" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                <span className="ag-pane-title">
                  <GitCommit size={13} /> {t(locale, "code.commitsTitle")}
                </span>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <label style={{ fontSize: 11, display: "inline-flex", alignItems: "center", gap: 4, color: "var(--ink-secondary)" }}>
                    <input
                      type="checkbox"
                      checked={signedCommitsOnly}
                      onChange={(e) => setSignedCommitsOnly(e.target.checked)}
                    />
                    Signed only
                  </label>
                  <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                    {repoCommits.length} commits
                  </span>
                </div>
              </div>
              <div className="ag-table-wrap">
                <table className="ag-tbl" data-testid="commit-log-table">
                  <thead>
                    <tr>
                      <th>SHA</th>
                      <th>Change-Id</th>
                      <th>Subject</th>
                      <th>Author</th>
                      <th>Stats</th>
                    </tr>
                  </thead>
                  <tbody>
                    {repoCommits.map((c) => (
                      <tr
                        key={c.id}
                        style={{ cursor: "pointer", background: activeCommit?.sha === c.sha ? "var(--accent-cobalt-soft)" : undefined }}
                        onClick={() => setSelectedCommitSha(c.sha)}
                      >
                        <td className="mono" style={{ fontWeight: 700 }}>{formatShortSha(c.sha)}</td>
                        <td className="mono">{c.change_id}</td>
                        <td>{c.subject}</td>
                        <td style={{ fontSize: 11 }}>
                          {c.author_name}
                          {c.is_signed && <span className={pillClass("teal")} style={{ marginLeft: 5 }}>SIG</span>}
                        </td>
                        <td className="mono" style={{ fontSize: 11 }}>
                          <span style={{ color: "var(--status-teal)" }}>+{c.additions}</span>{" "}
                          <span style={{ color: "var(--status-crimson)" }}>−{c.deletions}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </section>

        <section
          className={`ag-pane-right${mobileZone !== "memory" ? " ag-pane-hidden-mobile" : ""}`}
          style={{ width: "30%", flex: "0 0 30%", minWidth: 260, background: "var(--bg-canvas)" }}
          aria-label="Commit-bound agent memory graph"
        >
          <div className="ag-pane-head">
            <span className="ag-pane-title">{t(locale, "code.memTitle")}</span>
            <span className={pillClass("cobalt")}>SHA-bound</span>
          </div>
          <div className="ag-scroll-pad">
            <div className="ag-card ag-card-body">
              <div className="ag-kpi-label" style={{ marginBottom: 4 }}>Linked Commit ↔ Session</div>
              <div className="mono" style={{ fontSize: 11.5 }}>
                <div>commit: <strong>{formatShortSha(activeCommit?.sha, 10)}</strong></div>
                <div>change: <strong>{activeCommit?.change_id ?? "—"}</strong></div>
                <div>session: <strong>{linkedSession?.agent_name ?? "—"}</strong></div>
                <div>model: <strong>{linkedSession?.model_name ?? "—"}</strong></div>
                <div style={{ color: "var(--status-teal)" }}>
                  tokens: {linkedSession ? linkedSession.token_count.toLocaleString() : "0"} · ${linkedSession?.cost_usd.toFixed(2) ?? "0.00"}
                </div>
              </div>
            </div>

            {linkedSession && (
              <div className="ag-card ag-card-body">
                <div className="ag-kpi-label" style={{ marginBottom: 4 }}>{t(locale, "code.promptDigest")}</div>
                <div style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                  &ldquo;{linkedSession.prompt_summary}&rdquo;
                </div>
              </div>
            )}

            <div className="ag-card ag-card-body">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                <span className="ag-kpi-label">{t(locale, "code.traceTitle")} ({linkedEdges.length})</span>
                <button type="button" className="ag-btn ag-btn-sm" onClick={() => setShowMermaid((x) => !x)}>
                  {showMermaid ? "Edge List" : "Mermaid"}
                </button>
              </div>
              {showMermaid ? (
                <pre className="ag-code-box" style={{ fontSize: 10.5, margin: 0 }}>{mermaidGraphText}</pre>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {linkedEdges.map((edge) => (
                    <div
                      key={edge.id}
                      className="mono"
                      style={{
                        fontSize: 10.5,
                        padding: "6px 8px",
                        background: "var(--bg-code-muted)",
                        borderLeft: "2px solid var(--accent-cobalt)",
                        borderRadius: 4,
                      }}
                    >
                      <div>
                        <strong>{edge.source_type}:{formatShortSha(edge.source_id, 10)}</strong>
                      </div>
                      <div style={{ color: "var(--accent-cobalt)" }}>── {edge.relation} ({edge.weight.toFixed(2)}) ──&gt;</div>
                      <div>{edge.target_type}:{edge.target_id}</div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="ag-card ag-card-body">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                <span className="ag-kpi-label">Pre-Receive Push Guard</span>
                <span className={pillClass(pushGuardResult.allowed ? "teal" : "crimson")} data-testid="push-guard-verdict">
                  {pushGuardResult.allowed ? "ALLOW" : "REJECT"}
                </span>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6, marginBottom: 6 }}>
                <input
                  className="ag-input mono"
                  style={{ padding: "3px 6px", fontSize: 11 }}
                  aria-label="Target push branch"
                  value={simBranch}
                  onChange={(e) => setSimBranch(e.target.value)}
                />
                <input
                  type="number"
                  min={0}
                  max={100}
                  className="ag-input mono"
                  style={{ padding: "3px 6px", fontSize: 11 }}
                  aria-label="Simulated eval score"
                  value={simEvalScore}
                  onChange={(e) => setSimEvalScore(Number(e.target.value) || 0)}
                />
              </div>
              <div style={{ display: "flex", gap: 10, fontSize: 11, flexWrap: "wrap", marginBottom: 6 }}>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                  <input type="checkbox" checked={simForcePush} onChange={(e) => setSimForcePush(e.target.checked)} />
                  force-push
                </label>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                  <input type="checkbox" checked={simDeleteRef} onChange={(e) => setSimDeleteRef(e.target.checked)} />
                  delete ref
                </label>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                  tamper
                  <input
                    type="number"
                    min={0}
                    max={10}
                    className="ag-input mono"
                    style={{ width: 42, padding: "1px 4px", fontSize: 10.5 }}
                    value={simTamperCount}
                    onChange={(e) => setSimTamperCount(Math.max(0, Number(e.target.value) || 0))}
                  />
                </label>
              </div>
              {pushGuardResult.violations.length > 0 ? (
                <div style={{ fontSize: 11, color: "var(--status-crimson)" }}>
                  {pushGuardResult.violations.map((v) => (
                    <div key={v}>• {v}</div>
                  ))}
                </div>
              ) : (
                <div style={{ fontSize: 11, color: "var(--status-teal)" }}>
                  Push meets branch protection policy.
                </div>
              )}
            </div>

            <div className="ag-card ag-card-body">
              <div className="ag-kpi-label" style={{ marginBottom: 6 }}>{t(locale, "code.worktreesTitle")} ({repoWorktrees.length})</div>
              {repoWorktrees.map((wt) => (
                <div key={wt.id} style={{ padding: "6px 8px", border: "1px solid var(--border-subtle)", borderRadius: 6, marginBottom: 6, background: "var(--bg-surface)" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span className="mono" style={{ fontWeight: 700, fontSize: 11, display: "inline-flex", alignItems: "center", gap: 4 }}>
                      {wt.is_locked ? <Lock size={11} style={{ color: "var(--status-amber)" }} /> : <Unlock size={11} style={{ color: "var(--status-teal)" }} />}
                      {wt.worktree_key}
                    </span>
                    <span className={pillClass(statusTone(wt.status))}>
                      {statusLabel(locale, "worktree_status", wt.status)}
                    </span>
                  </div>
                  <div className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)", marginTop: 2 }}>
                    {wt.branch_name} · {wt.agent_id} · lease {relativeTimeLabel(wt.lease_expires_at)}
                  </div>
                </div>
              ))}
            </div>

            <div className="ag-card ag-card-body">
              <div className="ag-kpi-label" style={{ marginBottom: 4 }}>{t(locale, "code.pktPreview")}</div>
              <input
                className="ag-input mono"
                style={{ width: "100%", padding: "3px 6px", fontSize: 10.5, marginBottom: 6 }}
                aria-label="Custom pkt-line payload"
                value={pktCustomPayload}
                onChange={(e) => setPktCustomPayload(e.target.value)}
              />
              <div className="ag-code-box" style={{ fontSize: 10.5, marginBottom: 6 }}>{pktSample}</div>
              <div className="mono" style={{ fontSize: 10, color: "var(--ink-muted)", marginBottom: 6 }}>
                Decoded {decodedPktLines.length} frame(s): {decodedPktLines.map((l) => l.trim().slice(0, 26)).join(" | ")}
              </div>
              <div className="mono" style={{ fontSize: 10, color: "var(--ink-secondary)" }}>
                refs endpoint: {smartUrls.refsUrl}
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
