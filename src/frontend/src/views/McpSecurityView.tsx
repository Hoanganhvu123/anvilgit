import { useMemo, useState } from "react";
import { Download, Lock, RefreshCw, ShieldAlert, ShieldCheck, Wrench, Zap } from "lucide-react";
import type { SharedViewProps } from "../App";
import { anvilApi, assertUuid } from "../lib/api";
import {
  buildTrailsCsv,
  clientCheckSsrfUrl,
  downloadTextArtifact,
  formatShortSha,
  relativeTimeLabel,
  scanContentForClientSecrets,
  verifyClientChainLinks,
  type SsrfVerdict,
} from "../lib/gitProtocol";
import { pillClass, statusLabel, statusTone, t } from "../lib/i18n";

const SSRF_QUICK_VECTORS = [
  "http://127.1/admin",
  "http://0x7f000001/",
  "http://[::ffff:127.0.0.1]/",
  "http://100.100.100.200/latest/meta-data",
  "file:///etc/passwd",
  "https://hooks.example.com/anvil",
];

export default function McpSecurityView({
  snapshot,
  locale,
  onPatchSnapshot,
  onAppendLog,
  onToast,
}: SharedViewProps) {
  const [selectedToolName, setSelectedToolName] = useState<string>(
    () => snapshot.mcpTools[0]?.name ?? "evaluate_trail_gate",
  );
  const [toolFilter, setToolFilter] = useState<string>("");
  const [toolArgsJson, setToolArgsJson] = useState<string>('{\n  "dry_run": true\n}');
  const [invokeResponse, setInvokeResponse] = useState<string>('{\n  "status": "ready",\n  "note": "Select a tool and invoke"\n}');
  const [ssrfUrlInput, setSsrfUrlInput] = useState<string>("http://100.100.100.200/latest/meta-data");
  const [ssrfVerdict, setSsrfVerdict] = useState<SsrfVerdict>(() =>
    clientCheckSsrfUrl("http://100.100.100.200/latest/meta-data"),
  );
  const [chainVerified, setChainVerified] = useState<{ valid: boolean; detail: string }>(() => {
    const res = verifyClientChainLinks(snapshot.auditLogs);
    return {
      valid: res.valid,
      detail: res.valid ? `VERIFIED (${res.count} entries)` : `BROKEN AT #${res.brokenAt}`,
    };
  });
  const [mobilePane, setMobilePane] = useState<"tools" | "inspector">("inspector");
  const [busy, setBusy] = useState<string>("");
  const [toolCategoryFilter, setToolCategoryFilter] = useState<string>("all");
  const [secretProbeText, setSecretProbeText] = useState<string>('TOKEN = "ag_live_example_demo_token_991234"');
  const [simulateTamperChain, setSimulateTamperChain] = useState<boolean>(false);

  const toolCategories = useMemo(
    () => ["all", ...new Set(snapshot.mcpTools.map((tl) => tl.category))],
    [snapshot.mcpTools],
  );

  const secretProbeHits = useMemo(
    () => scanContentForClientSecrets(secretProbeText),
    [secretProbeText],
  );

  const displayedAuditLogs = useMemo(() => {
    if (!simulateTamperChain || snapshot.auditLogs.length < 2) return snapshot.auditLogs;
    return snapshot.auditLogs.map((row, idx) =>
      idx === 1 ? { ...row, prev_hash: "deadbeef".repeat(8) } : row,
    );
  }, [snapshot.auditLogs, simulateTamperChain]);

  const liveChainCheck = useMemo(
    () => verifyClientChainLinks(displayedAuditLogs),
    [displayedAuditLogs],
  );

  const filteredTools = useMemo(() => {
    const q = toolFilter.trim().toLowerCase();
    return snapshot.mcpTools.filter((tl) => {
      if (toolCategoryFilter !== "all" && tl.category !== toolCategoryFilter) return false;
      if (!q) return true;
      return (
        tl.name.toLowerCase().includes(q) ||
        tl.category.toLowerCase().includes(q) ||
        tl.description.toLowerCase().includes(q)
      );
    });
  }, [snapshot.mcpTools, toolFilter, toolCategoryFilter]);

  const activeTool = useMemo(
    () => snapshot.mcpTools.find((tl) => tl.name === selectedToolName) ?? snapshot.mcpTools[0] ?? null,
    [snapshot.mcpTools, selectedToolName],
  );

  const handleInvokeTool = async () => {
    if (!activeTool) return;
    let parsedArgs: Record<string, unknown>;
    try {
      const val = JSON.parse(toolArgsJson);
      if (!val || typeof val !== "object" || Array.isArray(val)) {
        throw new Error("Arguments must be a JSON object");
      }
      parsedArgs = val as Record<string, unknown>;
    } catch (err) {
      setInvokeResponse(JSON.stringify({ ok: false, error: err instanceof Error ? err.message : "Invalid JSON" }, null, 2));
      onToast("Invalid JSON arguments", "error");
      return;
    }
    setBusy("invoke");
    try {
      let out: Record<string, unknown>;
      if (snapshot.mode === "live") {
        out = await anvilApi.invokeMcpTool({
          tool_name: activeTool.name,
          arguments: parsedArgs,
          org_id: snapshot.organizations[0]?.id ?? null,
          dry_run: true,
        });
      } else {
        out = {
          ok: true,
          mode: "local_preview",
          tool_name: activeTool.name,
          category: activeTool.category,
          risk_tier: activeTool.risk_tier,
          arguments_echo: parsedArgs,
        };
      }
      setInvokeResponse(JSON.stringify(out, null, 2));
      onAppendLog("mcp", "ok", `MCP ${activeTool.name} invoked (${activeTool.category})`);
      onToast(`Invoked ${activeTool.name}`);
    } catch (err) {
      setInvokeResponse(JSON.stringify({ ok: false, error: err instanceof Error ? err.message : String(err) }, null, 2));
      onAppendLog("mcp", "err", `MCP ${activeTool.name} failed`);
      onToast(err instanceof Error ? err.message : "MCP invocation failed", "error");
    } finally {
      setBusy("");
    }
  };

  const handleValidateSsrf = async (targetUrl?: string) => {
    const urlToCheck = (targetUrl ?? ssrfUrlInput).trim();
    if (targetUrl !== undefined) setSsrfUrlInput(targetUrl);
    const localCheck = clientCheckSsrfUrl(urlToCheck);
    setSsrfVerdict(localCheck);
    if (!localCheck.allowed) {
      onAppendLog("audit", "err", `SSRF 400 BLOCKED ${urlToCheck} (${localCheck.threatClass})`);
      return;
    }
    if (snapshot.mode === "live") {
      try {
        await anvilApi.validateSsrfUrl(urlToCheck, true);
        onAppendLog("audit", "ok", `SSRF 200 ALLOWED ${urlToCheck}`);
      } catch (err) {
        setSsrfVerdict({
          allowed: false,
          statusCode: 400,
          threatClass: "server_blocked",
          reason: err instanceof Error ? err.message : "Blocked by server SSRF guard",
          normalizedUrl: urlToCheck,
        });
        onAppendLog("audit", "err", `SSRF SERVER 400 ${urlToCheck}`);
      }
    } else {
      onAppendLog("audit", "ok", `SSRF 200 ALLOWED ${urlToCheck}`);
    }
  };

  const handleSyncMirror = async (mirrorId: string, remoteUrl: string) => {
    try {
      const safeId = assertUuid(mirrorId, "mirror_id");
      if (snapshot.mode === "live") {
        await anvilApi.syncMirror(safeId);
      }
      onPatchSnapshot((prev) => ({
        ...prev,
        mirrors: prev.mirrors.map((m) =>
          m.id === safeId ? { ...m, status: "synced", last_synced_at: new Date().toISOString() } : m,
        ),
      }));
      onAppendLog("git", "ok", `MIRROR sync triggered for ${remoteUrl}`);
      onToast("Mirror sync complete");
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Mirror sync rejected", "error");
    }
  };

  const handleVerifyAuditChain = async () => {
    const local = verifyClientChainLinks(snapshot.auditLogs);
    if (snapshot.mode === "live" && snapshot.organizations[0]) {
      try {
        const res = await anvilApi.verifyAuditChain(snapshot.organizations[0].id);
        const ok = Boolean(res.valid);
        setChainVerified({ valid: ok, detail: ok ? `SERVER VERIFIED (${snapshot.auditLogs.length})` : "SERVER DETECTED TAMPER" });
        onAppendLog("audit", ok ? "ok" : "err", `AUDIT verify-chain -> ${ok ? "VALID" : "INVALID"}`);
        onToast(ok ? "SHA-256 audit chain verified" : "Audit chain integrity violation!", ok ? "ok" : "error");
        return;
      } catch (err) {
        onToast(err instanceof Error ? err.message : "Server chain verify failed", "error");
      }
    }
    setChainVerified({
      valid: local.valid,
      detail: local.valid ? `VERIFIED (${local.count} entries)` : `BROKEN AT #${local.brokenAt}`,
    });
    onToast(local.valid ? "Client chain links valid" : "Chain link mismatch!", local.valid ? "ok" : "error");
  };

  const handleExportAuditCsv = () => {
    const csv = buildTrailsCsv(
      displayedAuditLogs as unknown as Array<Record<string, unknown>>,
      ["sequence", "action", "actor_label", "resource_type", "resource_id", "prev_hash", "entry_hash", "created_at"],
    );
    downloadTextArtifact("anvilgit-audit-chain.csv", csv);
    onToast("Exported OWASP-safe audit CSV");
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", flex: 1, minHeight: 0, width: "100%" }}>
      <div className="ag-mobile-toggle">
        <button type="button" className={`ag-btn ag-btn-sm ${mobilePane === "tools" ? "ag-btn-primary" : ""}`} onClick={() => setMobilePane("tools")}>
          MCP Tools ({filteredTools.length})
        </button>
        <button type="button" className={`ag-btn ag-btn-sm ${mobilePane === "inspector" ? "ag-btn-primary" : ""}`} onClick={() => setMobilePane("inspector")}>
          Security &amp; Audit
        </button>
      </div>

      <div className="ag-split-root">
        <section
          className={`ag-pane-left${mobilePane !== "tools" ? " ag-pane-hidden-mobile" : ""}`}
          style={{ width: "31%" }}
          aria-label="MCP tool catalog"
        >
          <div className="ag-pane-head">
            <span className="ag-pane-title">
              <Wrench size={13} /> {t(locale, "sec.paneTitle")}
            </span>
            <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>{snapshot.mcpTools.length} tools</span>
          </div>
          <div style={{ padding: 8, borderBottom: "1px solid var(--border-subtle)", display: "flex", flexDirection: "column", gap: 6 }}>
            <input
              type="search"
              className="ag-input"
              style={{ width: "100%" }}
              placeholder="Search MCP tools…"
              value={toolFilter}
              onChange={(e) => setToolFilter(e.target.value)}
            />
            <div className="ag-chip-row">
              {toolCategories.map((cat) => (
                <button
                  key={cat}
                  type="button"
                  className={`ag-chip${toolCategoryFilter === cat ? " active" : ""}`}
                  onClick={() => setToolCategoryFilter(cat)}
                >
                  {cat}
                </button>
              ))}
            </div>
          </div>
          <div className="ag-scroll">
            {filteredTools.map((tool) => {
              const selected = tool.name === activeTool?.name;
              return (
                <div
                  key={tool.name}
                  role="button"
                  tabIndex={0}
                  className={`ag-list-row${selected ? " selected" : ""}`}
                  onClick={() => {
                    setSelectedToolName(tool.name);
                    setMobilePane("inspector");
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") setSelectedToolName(tool.name);
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                    <span className="mono" style={{ fontWeight: 700, fontSize: 11.5 }}>{tool.name}</span>
                    <span className={pillClass(tool.risk_tier === "high" ? "crimson" : tool.risk_tier === "medium" ? "amber" : "teal")}>
                      {tool.risk_tier}
                    </span>
                  </div>
                  <div style={{ fontSize: 11, color: "var(--ink-secondary)" }}>{tool.description}</div>
                  <div className="mono" style={{ fontSize: 10, color: "var(--ink-muted)" }}>
                    {tool.category} · {tool.read_only ? "read-only" : "mutating"}
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        <section
          className={`ag-pane-right${mobilePane !== "inspector" ? " ag-pane-hidden-mobile" : ""}`}
          aria-label="MCP playground, mirrors, and security"
        >
          <div className="ag-scroll-pad">
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 12 }}>
              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700 }}>
                    {t(locale, "sec.inspectorTitle")}{activeTool ? `: ${activeTool.name}` : ""}
                  </span>
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="mcp-invoke-btn" disabled={busy === "invoke"} onClick={() => void handleInvokeTool()}>
                    <Zap size={11} /> {t(locale, "sec.invokeBtn")}
                  </button>
                </div>
                <div className="ag-card-body">
                  <textarea
                    className="ag-textarea mono"
                    style={{ width: "100%", minHeight: 92, fontSize: 11.5 }}
                    aria-label="MCP tool JSON arguments"
                    value={toolArgsJson}
                    onChange={(e) => setToolArgsJson(e.target.value)}
                  />
                </div>
              </div>

              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700 }}>{t(locale, "sec.responseTitle")}</span>
                  <span className={pillClass("cobalt")}>JSON-RPC 2.0</span>
                </div>
                <div className="ag-card-body">
                  <pre className="ag-code-box" data-testid="mcp-response-box" style={{ margin: 0, maxHeight: 112, overflowY: "auto" }}>
                    {invokeResponse}
                  </pre>
                </div>
              </div>
            </div>

            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 5 }}>
                  <ShieldAlert size={13} style={{ color: "var(--status-crimson)" }} /> {t(locale, "sec.ssrfTitle")}
                </span>
                <span className={pillClass(ssrfVerdict.allowed ? "teal" : "crimson")} data-testid="ssrf-verdict-badge">
                  HTTP {ssrfVerdict.statusCode} · {ssrfVerdict.threatClass}
                </span>
              </div>
              <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <input
                    type="text"
                    className="ag-input mono"
                    data-testid="ssrf-url-input"
                    style={{ flex: 1, minWidth: 220 }}
                    aria-label="Outbound URL to validate"
                    value={ssrfUrlInput}
                    onChange={(e) => setSsrfUrlInput(e.target.value)}
                  />
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="ssrf-validate-btn" onClick={() => void handleValidateSsrf()}>
                    {t(locale, "sec.validateUrl")}
                  </button>
                </div>
                <div style={{ fontSize: 11.5, color: ssrfVerdict.allowed ? "var(--status-teal)" : "var(--status-crimson)", fontWeight: 600 }}>
                  {ssrfVerdict.reason}
                </div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {SSRF_QUICK_VECTORS.map((vec) => {
                    const check = clientCheckSsrfUrl(vec);
                    return (
                      <button
                        key={vec}
                        type="button"
                        className={pillClass(check.allowed ? "teal" : "crimson")}
                        style={{ cursor: "pointer" }}
                        onClick={() => void handleValidateSsrf(vec)}
                      >
                        {vec} → {check.statusCode}
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>

            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 5 }}>
                  <Lock size={13} /> {t(locale, "sec.mirrorsTitle")}
                </span>
              </div>
              <div className="ag-table-wrap">
                <table className="ag-tbl">
                  <thead>
                    <tr>
                      <th>Target</th>
                      <th>Mode / Policy</th>
                      <th>Last Sync / SHA</th>
                      <th>Status</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {snapshot.mirrors.map((m) => (
                      <tr key={m.id}>
                        <td className="mono" style={{ fontSize: 11 }}>{m.remote_url}</td>
                        <td>
                          <span className={pillClass(statusTone(m.direction))}>
                            {statusLabel(locale, "mirror_direction", m.direction)}
                          </span>
                        </td>
                        <td className="mono" style={{ fontSize: 11 }}>{formatShortSha(m.last_synced_sha)} · {relativeTimeLabel(m.last_synced_at)}</td>
                        <td><span className={pillClass(statusTone(m.status))}>{statusLabel(locale, "mirror_status", m.status)}</span></td>
                        <td>
                          <button type="button" className="ag-btn ag-btn-sm" onClick={() => void handleSyncMirror(m.id, m.remote_url)}>
                            <RefreshCw size={11} /> {t(locale, "sec.syncNow")}
                          </button>
                        </td>
                      </tr>
                    ))}
                    {snapshot.protectionRules.map((pr) => (
                      <tr key={pr.id}>
                        <td className="mono" style={{ fontSize: 11 }}>refs/heads/{pr.pattern}</td>
                        <td style={{ fontSize: 11 }}>
                          {pr.block_force_push ? "No force-push · " : ""}Eval &gt;= {pr.min_eval_score}{pr.block_assertion_tamper ? " · 0 tamper" : ""}
                        </td>
                        <td className="mono" style={{ fontSize: 11 }}>{(pr.required_checks ?? []).join(", ")}</td>
                        <td><span className={pillClass(pr.is_enabled ? "cobalt" : "neutral")}>{pr.is_enabled ? "LOCKED" : "OFF"}</span></td>
                        <td style={{ fontSize: 11, color: "var(--ink-muted)" }}>enforced</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 12 }}>
              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700 }}>{t(locale, "sec.secretsTitle")} ({snapshot.secrets.length})</span>
                  <span className={pillClass(secretProbeHits.length > 0 ? "crimson" : "teal")}>
                    {secretProbeHits.length} probe hits
                  </span>
                </div>
                <div className="ag-card-body" style={{ borderBottom: "1px solid var(--border-subtle)", display: "flex", flexDirection: "column", gap: 6 }}>
                  <input
                    type="text"
                    className="ag-input mono"
                    style={{ width: "100%", fontSize: 11 }}
                    aria-label="Secret entropy probe input"
                    value={secretProbeText}
                    onChange={(e) => setSecretProbeText(e.target.value)}
                  />
                  {secretProbeHits.map((h) => (
                    <div key={`${h.ruleId}-${h.line}`} className="mono" style={{ fontSize: 10.5, color: "var(--status-crimson)" }}>
                      [{h.severity.toUpperCase()}] {h.ruleId} (line {h.line}, H={h.entropyBits} bits) · {h.preview}
                    </div>
                  ))}
                </div>
                <div className="ag-table-wrap">
                  <table className="ag-tbl">
                    <thead>
                      <tr><th>Rule</th><th>File</th><th>Entropy</th><th>Status</th></tr>
                    </thead>
                    <tbody>
                      {snapshot.secrets.map((sec) => (
                        <tr key={sec.id}>
                          <td className="mono" style={{ fontSize: 11, fontWeight: 700 }}>{sec.rule_id}</td>
                          <td className="mono" style={{ fontSize: 10.5 }}>{sec.file_path}:{sec.lineno}</td>
                          <td className="mono">{sec.entropy_bits.toFixed(2)}</td>
                          <td><span className={pillClass(statusTone(sec.status))}>{statusLabel(locale, "finding_status", sec.status)}</span></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="ag-card">
                <div className="ag-card-head">
                  <span style={{ fontWeight: 700 }}>{t(locale, "sec.webhooksTitle")} ({snapshot.webhooks.length})</span>
                </div>
                <div className="ag-table-wrap">
                  <table className="ag-tbl">
                    <thead>
                      <tr><th>Endpoint</th><th>Event</th><th>HTTP</th><th>Status</th></tr>
                    </thead>
                    <tbody>
                      {snapshot.deliveries.map((d) => {
                        const ep = snapshot.webhooks.find((w) => w.id === d.endpoint_id);
                        return (
                          <tr key={d.id}>
                            <td style={{ fontWeight: 600, fontSize: 11.5 }}>{ep?.name ?? d.endpoint_id.slice(0, 8)}</td>
                            <td className="mono" style={{ fontSize: 11 }}>{d.event_type}</td>
                            <td className="mono">{d.response_status ?? "—"}</td>
                            <td><span className={pillClass(statusTone(d.status))}>{statusLabel(locale, "delivery_status", d.status)}</span></td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 5 }}>
                  <ShieldCheck size={13} style={{ color: liveChainCheck.valid && chainVerified.valid ? "var(--status-teal)" : "var(--status-crimson)" }} />
                  {t(locale, "sec.auditTitle")}
                </span>
                <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                  <label style={{ fontSize: 11, display: "inline-flex", alignItems: "center", gap: 4 }}>
                    <input type="checkbox" checked={simulateTamperChain} onChange={(e) => setSimulateTamperChain(e.target.checked)} />
                    Simulate Tamper
                  </label>
                  <span className={pillClass(liveChainCheck.valid && chainVerified.valid ? "teal" : "crimson")} data-testid="audit-chain-badge">
                    {!liveChainCheck.valid ? `BROKEN AT #${liveChainCheck.brokenAt}` : chainVerified.detail}
                  </span>
                  <button type="button" className="ag-btn ag-btn-sm" onClick={() => void handleVerifyAuditChain()}>
                    {t(locale, "sec.verifyChain")}
                  </button>
                  <button type="button" className="ag-btn ag-btn-sm" onClick={handleExportAuditCsv}>
                    <Download size={11} /> {t(locale, "sec.exportAudit")}
                  </button>
                </div>
              </div>
              <div className="ag-table-wrap">
                <table className="ag-tbl" data-testid="audit-chain-table">
                  <thead>
                    <tr>
                      <th>Seq</th>
                      <th>Action</th>
                      <th>Actor</th>
                      <th>Resource</th>
                      <th>Prev → Entry Hash</th>
                    </tr>
                  </thead>
                  <tbody>
                    {displayedAuditLogs.map((row) => (
                      <tr key={row.id}>
                        <td className="mono">#{row.sequence}</td>
                        <td className="mono" style={{ fontWeight: 700 }}>{row.action}</td>
                        <td className="mono">{row.actor_label}</td>
                        <td className="mono" style={{ fontSize: 10.5 }}>{row.resource_type}:{row.resource_id.slice(0, 8)}</td>
                        <td className="mono" style={{ fontSize: 10.5 }}>
                          {row.prev_hash.slice(0, 6)}… → {row.entry_hash.slice(0, 8)}…
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
