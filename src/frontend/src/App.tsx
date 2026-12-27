import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  Command,
  Compass,
  GitBranch,
  GitPullRequest,
  GitPullRequestDraft,
  HardDrive,
  Layers,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Terminal,
  Workflow,
  X,
  ChevronDown,
  ChevronUp,
  Keyboard,
  KeyRound,
} from "lucide-react";
import {
  loadWorkspaceSnapshot,
  readStoredAuthToken,
  saveStoredAuthToken,
  type WorkspaceSnapshot,
} from "./lib/api";
import { verifyClientChainLinks } from "./lib/gitProtocol";
import {
  KEYBOARD_SHORTCUTS,
  pillClass,
  statusTone,
  t,
  type Locale,
  type WorkbenchMode,
} from "./lib/i18n";
import { createSeedSnapshot } from "./lib/seed";
import TrailsWorkbenchView from "./views/TrailsWorkbenchView";
import StackedQueueView from "./views/StackedQueueView";
import RepoExplorerMemoryView from "./views/RepoExplorerMemoryView";
import CiRegistryView from "./views/CiRegistryView";
import McpSecurityView from "./views/McpSecurityView";
import GitLabParityView from "./views/GitLabParityView";
import ExploreHubView from "./views/ExploreHubView";
import PullRequestsActionsView from "./views/PullRequestsActionsView";
import LfsSshRegistryView from "./views/LfsSshRegistryView";

export interface DockLogEntry {
  id: string;
  channel: "ci" | "mcp" | "git" | "audit";
  level: "ok" | "warn" | "err" | "info";
  timestamp: string;
  message: string;
}

export interface SharedViewProps {
  snapshot: WorkspaceSnapshot;
  selectedRepoId: string;
  locale: Locale;
  isLoading: boolean;
  onPatchSnapshot: (updater: (prev: WorkspaceSnapshot) => WorkspaceSnapshot) => void;
  onAppendLog: (channel: DockLogEntry["channel"], level: DockLogEntry["level"], message: string) => void;
  onToast: (message: string, kind?: "ok" | "error") => void;
  onRefresh: () => void;
  onNavigate: (mode: WorkbenchMode) => void;
}

type PaletteItem = {
  id: string;
  group: string;
  label: string;
  meta: string;
  action: () => void;
};

const MODE_ORDER: WorkbenchMode[] = [
  "explore",
  "code",
  "prs",
  "trails",
  "queue",
  "lfs",
  "ci",
  "gitlab",
  "security",
];

function initialDockLogs(): DockLogEntry[] {
  return [
    {
      id: "log-1",
      channel: "git",
      level: "ok",
      timestamp: "11:20:01",
      message: "RECV git-receive-pack anvil-labs/anvil-core.git ref=refs/heads/stack/03-api sha=1a637ea (184 ms)",
    },
    {
      id: "log-2",
      channel: "ci",
      level: "ok",
      timestamp: "11:20:04",
      message: "DAG RUN-0101 selective_stack [lint -> unit-git-core -> trail-gate] passed in 41.8s",
    },
    {
      id: "log-3",
      channel: "ci",
      level: "err",
      timestamp: "11:20:08",
      message: "TAMPER TRL-0403 tests/test_invoice.py:12 assertion weakened (assert res == 108.0 -> assert True)",
    },
    {
      id: "log-4",
      channel: "mcp",
      level: "ok",
      timestamp: "11:21:12",
      message: "INVOKE trail_evaluate_diff(trail_code=TRL-0402) verdict=pass score=91.0 (118 ms)",
    },
    {
      id: "log-5",
      channel: "audit",
      level: "warn",
      timestamp: "11:22:00",
      message: "BISECT BSX-0019 isolated TRL-0412 as culprit inside BTC-0019; left half ready for fast-forward",
    },
  ];
}

function nowClock(): string {
  return new Date().toTimeString().slice(0, 8);
}

export default function App() {
  const [snapshot, setSnapshot] = useState<WorkspaceSnapshot>(() => createSeedSnapshot());
  const [mode, setMode] = useState<WorkbenchMode>("trails");
  const [locale, setLocale] = useState<Locale>("en");
  const [selectedRepoId, setSelectedRepoId] = useState<string>(
    () => createSeedSnapshot().repositories[0]?.id ?? "",
  );
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [dockExpanded, setDockExpanded] = useState<boolean>(true);
  const [dockTab, setDockTab] = useState<DockLogEntry["channel"]>("ci");
  const [logs, setLogs] = useState<DockLogEntry[]>(() => initialDockLogs());
  const [paletteOpen, setPaletteOpen] = useState<boolean>(false);
  const [paletteQuery, setPaletteQuery] = useState<string>("");
  const [shortcutsOpen, setShortcutsOpen] = useState<boolean>(false);
  const [tokenInput, setTokenInput] = useState<string>(() => readStoredAuthToken());
  const [toast, setToast] = useState<{ message: string; kind: "ok" | "error" } | null>(null);
  const gChordRef = useRef<boolean>(false);
  const gTimerRef = useRef<number | null>(null);
  const paletteInputRef = useRef<HTMLInputElement | null>(null);

  const showToast = useCallback((message: string, kind: "ok" | "error" = "ok") => {
    setToast({ message, kind });
  }, []);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 3200);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const appendLog = useCallback(
    (channel: DockLogEntry["channel"], level: DockLogEntry["level"], message: string) => {
      setLogs((prev) => [
        {
          id: `log-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
          channel,
          level,
          timestamp: nowClock(),
          message,
        },
        ...prev.slice(0, 99),
      ]);
    },
    [],
  );

  const refreshWorkspace = useCallback(async () => {
    setIsLoading(true);
    const seed = createSeedSnapshot();
    const next = await loadWorkspaceSnapshot(seed);
    setSnapshot(next);
    setSelectedRepoId((cur) =>
      next.repositories.some((r) => r.id === cur) ? cur : (next.repositories[0]?.id ?? ""),
    );
    setIsLoading(false);
    appendLog(
      "git",
      next.mode === "live" ? "ok" : "warn",
      next.mode === "live"
        ? `SYNC live API snapshot loaded in ${next.latencyMs} ms (${next.trails.length} trails, ${next.repositories.length} repos)`
        : `FALLBACK backend unreachable (${next.errors.length} errors) — serving deterministic seeded snapshot`,
    );
  }, [appendLog]);

  useEffect(() => {
    void refreshWorkspace();
  }, [refreshWorkspace]);

  useEffect(() => {
    if (paletteOpen) {
      window.setTimeout(() => paletteInputRef.current?.focus(), 20);
    }
  }, [paletteOpen]);

  useEffect(() => {
    const onKeyDown = (evt: KeyboardEvent) => {
      const target = evt.target as HTMLElement | null;
      const inEditable =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable);

      if ((evt.ctrlKey || evt.metaKey) && evt.key.toLowerCase() === "k") {
        evt.preventDefault();
        setPaletteOpen((open) => !open);
        setPaletteQuery("");
        return;
      }
      if (evt.key === "Escape") {
        setPaletteOpen(false);
        setShortcutsOpen(false);
        return;
      }
      if (inEditable) return;
      if (evt.key === "?") {
        evt.preventDefault();
        setShortcutsOpen((open) => !open);
        return;
      }
      if (evt.key.toLowerCase() === "g" && !evt.ctrlKey && !evt.metaKey && !evt.altKey) {
        gChordRef.current = true;
        if (gTimerRef.current) window.clearTimeout(gTimerRef.current);
        gTimerRef.current = window.setTimeout(() => {
          gChordRef.current = false;
        }, 900);
        return;
      }
      if (gChordRef.current) {
        const keyMap: Record<string, WorkbenchMode> = {
          e: "explore",
          c: "code",
          r: "prs",
          t: "trails",
          q: "queue",
          f: "lfs",
          p: "ci",
          l: "gitlab",
          m: "security",
        };
        const targetMode = keyMap[evt.key.toLowerCase()];
        if (targetMode) {
          evt.preventDefault();
          setMode(targetMode);
          gChordRef.current = false;
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const activeRepo = useMemo(
    () => snapshot.repositories.find((r) => r.id === selectedRepoId) ?? snapshot.repositories[0],
    [snapshot.repositories, selectedRepoId],
  );
  const activeOrg = useMemo(
    () => snapshot.organizations.find((o) => o.id === activeRepo?.org_id) ?? snapshot.organizations[0],
    [snapshot.organizations, activeRepo],
  );
  const activeStack = useMemo(
    () => snapshot.stacks.find((s) => s.repo_id === activeRepo?.id) ?? snapshot.stacks[0],
    [snapshot.stacks, activeRepo],
  );
  const activeWorktreeCount = useMemo(
    () => snapshot.worktrees.filter((w) => w.status === "active" || w.status === "locked").length,
    [snapshot.worktrees],
  );
  const chainStatus = useMemo(
    () => verifyClientChainLinks(snapshot.auditLogs),
    [snapshot.auditLogs],
  );

  const visibleLogs = useMemo(
    () => logs.filter((entry) => entry.channel === dockTab),
    [logs, dockTab],
  );

  const paletteItems = useMemo<PaletteItem[]>(() => {
    const items: PaletteItem[] = [
      { id: "v-explore", group: "Views", label: `${t(locale, "nav.explore")} (g e)`, meta: "Trending AI repos, cards, evals & AST search", action: () => setMode("explore") },
      { id: "v-code", group: "Views", label: `${t(locale, "nav.code")} (g c)`, meta: "Smart HTTP explorer & memory", action: () => setMode("code") },
      { id: "v-prs", group: "Views", label: `${t(locale, "nav.prs")} (g r)`, meta: "Pull requests, Actions matrix, releases & Q&A", action: () => setMode("prs") },
      { id: "v-trails", group: "Views", label: `${t(locale, "nav.trails")} (g t)`, meta: "Agent trail gate workbench", action: () => setMode("trails") },
      { id: "v-queue", group: "Views", label: `${t(locale, "nav.queue")} (g q)`, meta: "Stacked diffs & bisect queue", action: () => setMode("queue") },
      { id: "v-lfs", group: "Views", label: `${t(locale, "nav.lfs")} (g f)`, meta: "Git LFS pointers, locks FSM, SSH keys & clone URLs", action: () => setMode("lfs") },
      { id: "v-ci", group: "Views", label: `${t(locale, "nav.ci")} (g p)`, meta: "Selective DAG CI & registry", action: () => setMode("ci") },
      { id: "v-gitlab", group: "Views", label: `${t(locale, "nav.gitlab")} (g l)`, meta: "Boards, CI YAML, Merge Trains, Wiki & Duo Flows", action: () => setMode("gitlab") },
      { id: "v-sec", group: "Views", label: `${t(locale, "nav.security")} (g m)`, meta: "MCP tools, SSRF, mirrors & audit", action: () => setMode("security") },
      { id: "act-lang", group: "Actions", label: locale === "en" ? "Switch UI to Tiếng Việt" : "Switch UI to English", meta: "EN / VI toggle", action: () => setLocale((l) => (l === "en" ? "vi" : "en")) },
      { id: "act-refresh", group: "Actions", label: t(locale, "common.refresh"), meta: "Reload live API snapshot", action: () => void refreshWorkspace() },
      { id: "act-dock", group: "Actions", label: dockExpanded ? t(locale, "dock.collapse") : t(locale, "dock.expand"), meta: "Bottom terminal dock", action: () => setDockExpanded((x) => !x) },
    ];
    for (const tr of snapshot.trails.slice(0, 8)) {
      items.push({
        id: `tr-${tr.id}`,
        group: "Trails",
        label: `${tr.trail_code} · ${tr.title}`,
        meta: `${tr.status} · eval ${tr.eval_score}`,
        action: () => setMode("trails"),
      });
    }
    for (const st of snapshot.stacks.slice(0, 5)) {
      items.push({
        id: `st-${st.id}`,
        group: "Stacks",
        label: `${st.stack_code} · ${st.title}`,
        meta: `${st.depth}/${st.max_depth} layers`,
        action: () => setMode("queue"),
      });
    }
    for (const tool of snapshot.mcpTools.slice(0, 10)) {
      items.push({
        id: `mcp-${tool.name}`,
        group: "MCP Tools",
        label: tool.name,
        meta: `${tool.category} · ${tool.risk_tier}`,
        action: () => setMode("security"),
      });
    }
    const q = paletteQuery.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (it) =>
        it.label.toLowerCase().includes(q) ||
        it.meta.toLowerCase().includes(q) ||
        it.group.toLowerCase().includes(q),
    );
  }, [locale, snapshot, dockExpanded, paletteQuery, refreshWorkspace]);

  const sharedProps: SharedViewProps = {
    snapshot,
    selectedRepoId: activeRepo?.id ?? "",
    locale,
    isLoading,
    onPatchSnapshot: setSnapshot,
    onAppendLog: appendLog,
    onToast: showToast,
    onRefresh: () => void refreshWorkspace(),
    onNavigate: setMode,
  };

  const renderModeIcon = (m: WorkbenchMode) => {
    switch (m) {
      case "explore":
        return <Compass size={12} aria-hidden="true" />;
      case "code":
        return <GitBranch size={12} aria-hidden="true" />;
      case "prs":
        return <GitPullRequest size={12} aria-hidden="true" />;
      case "trails":
        return <GitPullRequestDraft size={12} aria-hidden="true" />;
      case "queue":
        return <Layers size={12} aria-hidden="true" />;
      case "lfs":
        return <HardDrive size={12} aria-hidden="true" />;
      case "ci":
        return <Workflow size={12} aria-hidden="true" />;
      case "gitlab":
        return <Sparkles size={12} aria-hidden="true" />;
      case "security":
        return <ShieldCheck size={12} aria-hidden="true" />;
    }
  };

  const modeLabel = (m: WorkbenchMode) => {
    const keyMap: Record<WorkbenchMode, Parameters<typeof t>[1]> = {
      explore: "nav.explore",
      code: "nav.code",
      prs: "nav.prs",
      trails: "nav.trails",
      queue: "nav.queue",
      lfs: "nav.lfs",
      ci: "nav.ci",
      gitlab: "nav.gitlab",
      security: "nav.security",
    };
    return t(locale, keyMap[m]);
  };

  const handleSaveToken = () => {
    saveStoredAuthToken(tokenInput);
    showToast(tokenInput.trim() ? "Session API key applied" : "Session API key cleared");
    void refreshWorkspace();
  };

  return (
    <div className="ag-shell" data-testid="anvilgit-shell">
      <header className="ag-omni" role="banner">
        <div className="ag-omni-left">
          <div className="ag-brand">
            <span className="ag-brand-mark" aria-hidden="true">
              <svg width="12" height="12" viewBox="0 0 16 16" fill="none">
                <path d="M2 5h12l-2 4H4L2 5zm3 4h6l1 4H4l1-4z" fill="#ffffff" />
              </svg>
            </span>
            <span>{t(locale, "brand.name")}</span>
          </div>
          <select
            className="ag-repo-select"
            aria-label="Active repository"
            data-testid="repo-selector"
            value={activeRepo?.id ?? ""}
            onChange={(e) => setSelectedRepoId(e.target.value)}
          >
            {snapshot.repositories.map((repo) => (
              <option key={repo.id} value={repo.id}>
                {(activeOrg?.slug ?? repo.org_slug ?? "anvil-labs")}/{repo.slug}
              </option>
            ))}
          </select>
          {activeStack && (
            <span className="ag-branch-chip mono">
              {activeStack.stack_code} ({activeStack.depth}/{activeStack.max_depth})
            </span>
          )}
        </div>

        <nav className="ag-seg-tabs" aria-label="Workbench modes">
          {MODE_ORDER.map((m) => (
            <button
              key={m}
              type="button"
              data-testid={`nav-tab-${m}`}
              className={`ag-seg-tab${mode === m ? " active" : ""}`}
              aria-current={mode === m ? "page" : undefined}
              onClick={() => setMode(m)}
            >
              {renderModeIcon(m)}
              <span>{modeLabel(m)}</span>
            </button>
          ))}
        </nav>

        <div className="ag-omni-right">
          <button
            type="button"
            className="ag-cmdk-btn"
            data-testid="cmdk-trigger"
            onClick={() => {
              setPaletteQuery("");
              setPaletteOpen(true);
            }}
          >
            <Command size={12} aria-hidden="true" />
            <span>{t(locale, "omni.searchPlaceholder")}</span>
            <span className="ag-kbd">Ctrl+K</span>
          </button>
          <span
            className={`ag-swarm-pill${snapshot.mode === "live" ? "" : " warn"}`}
            data-testid="api-mode-badge"
            title={snapshot.mode === "live" ? "Connected to AnvilGit FastAPI" : `${snapshot.errors.length} live probes fell back to seed`}
          >
            <span className="ag-dot" />
            {snapshot.mode === "live" ? t(locale, "omni.live") : t(locale, "omni.fallback")}
          </span>
          <span className={pillClass(statusTone("online"))} title="Isolated agent worktrees">
            <Activity size={11} aria-hidden="true" />
            {t(locale, "omni.agentsActive", { count: activeWorktreeCount })}
          </span>
          <button
            type="button"
            className="ag-lang-btn"
            data-testid="lang-toggle"
            aria-label="Toggle language"
            onClick={() => setLocale((l) => (l === "en" ? "vi" : "en"))}
          >
            {locale.toUpperCase()}
          </button>
          <button
            type="button"
            className="ag-btn ag-btn-sm"
            aria-label={t(locale, "omni.shortcuts")}
            onClick={() => setShortcutsOpen(true)}
          >
            <Keyboard size={12} aria-hidden="true" />
          </button>
          <button
            type="button"
            className="ag-btn ag-btn-sm"
            aria-label={t(locale, "common.refresh")}
            onClick={() => void refreshWorkspace()}
          >
            <RefreshCw size={12} aria-hidden="true" />
          </button>
          <span className="ag-avatar" title="Vance Shelby (admin)">
            VS
          </span>
        </div>
      </header>

      <main className="ag-main" data-testid={`view-${mode}`}>
        {mode === "explore" && <ExploreHubView {...sharedProps} />}
        {mode === "code" && <RepoExplorerMemoryView {...sharedProps} />}
        {mode === "prs" && <PullRequestsActionsView {...sharedProps} />}
        {mode === "trails" && <TrailsWorkbenchView {...sharedProps} />}
        {mode === "queue" && <StackedQueueView {...sharedProps} />}
        {mode === "lfs" && <LfsSshRegistryView {...sharedProps} />}
        {mode === "ci" && <CiRegistryView {...sharedProps} />}
        {mode === "gitlab" && <GitLabParityView {...sharedProps} />}
        {mode === "security" && <McpSecurityView {...sharedProps} />}
      </main>

      <footer
        className={`ag-dock ${dockExpanded ? "expanded" : "collapsed"}`}
        data-testid="bottom-dock"
      >
        <div className="ag-dock-bar">
          <div className="ag-dock-tabs" role="tablist" aria-label="Bottom inspector dock">
            <Terminal size={12} style={{ color: "var(--ink-muted)", marginRight: 4 }} aria-hidden="true" />
            {(["ci", "mcp", "git", "audit"] as const).map((ch) => (
              <button
                key={ch}
                type="button"
                role="tab"
                data-testid={`dock-tab-${ch}`}
                aria-selected={dockTab === ch}
                className={`ag-dock-tab${dockTab === ch ? " active" : ""}`}
                onClick={() => {
                  setDockTab(ch);
                  setDockExpanded(true);
                }}
              >
                {t(locale, `dock.${ch}` as const)} ({logs.filter((l) => l.channel === ch).length})
              </button>
            ))}
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span
              className="mono"
              style={{
                fontSize: 10.5,
                fontWeight: 700,
                color: chainStatus.valid ? "var(--status-teal)" : "var(--status-crimson)",
              }}
            >
              port 8930 · {chainStatus.valid ? t(locale, "dock.chainOk") : t(locale, "dock.chainBad")}
            </span>
            <button
              type="button"
              className="ag-btn ag-btn-sm"
              data-testid="dock-toggle-btn"
              onClick={() => setDockExpanded((x) => !x)}
            >
              {dockExpanded ? <ChevronDown size={12} /> : <ChevronUp size={12} />}
              <span>{dockExpanded ? t(locale, "dock.collapse") : t(locale, "dock.expand")}</span>
            </button>
          </div>
        </div>
        {dockExpanded && (
          <div className="ag-dock-logs" role="tabpanel">
            {visibleLogs.length === 0 ? (
              <div style={{ color: "var(--ink-muted)" }}>{t(locale, "common.empty")}</div>
            ) : (
              visibleLogs.map((entry) => {
                const color =
                  entry.level === "ok"
                    ? "var(--status-teal)"
                    : entry.level === "warn"
                      ? "var(--status-amber)"
                      : entry.level === "err"
                        ? "var(--status-crimson)"
                        : "var(--accent-cobalt)";
                return (
                  <div key={entry.id}>
                    <span style={{ color: "var(--ink-muted)" }}>[{entry.timestamp}]</span>{" "}
                    <strong style={{ color }}>{entry.level.toUpperCase()}</strong> {entry.message}
                  </div>
                );
              })
            )}
          </div>
        )}
      </footer>

      {paletteOpen && (
        <div
          className="ag-modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={t(locale, "palette.title")}
          data-testid="command-palette"
          onClick={() => setPaletteOpen(false)}
        >
          <div className="ag-palette" onClick={(e) => e.stopPropagation()}>
            <div style={{ padding: "10px 12px", borderBottom: "1px solid var(--border-subtle)", display: "flex", gap: 8, alignItems: "center" }}>
              <Command size={14} style={{ color: "var(--accent-cobalt)" }} />
              <input
                ref={paletteInputRef}
                className="ag-input"
                style={{ flex: 1, border: 0, padding: 2 }}
                placeholder={t(locale, "palette.placeholder")}
                value={paletteQuery}
                onChange={(e) => setPaletteQuery(e.target.value)}
              />
              <button type="button" className="ag-btn ag-btn-sm" onClick={() => setPaletteOpen(false)}>
                <X size={12} />
              </button>
            </div>
            <div style={{ maxHeight: 310, overflowY: "auto" }}>
              {paletteItems.length === 0 ? (
                <div style={{ padding: 16, color: "var(--ink-muted)", textAlign: "center" }}>
                  {t(locale, "palette.noResults")}
                </div>
              ) : (
                paletteItems.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    style={{
                      width: "100%",
                      textAlign: "left",
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 10,
                      padding: "8px 14px",
                      border: 0,
                      borderBottom: "1px solid var(--border-subtle)",
                      background: "var(--bg-surface)",
                      cursor: "pointer",
                    }}
                    onClick={() => {
                      item.action();
                      setPaletteOpen(false);
                    }}
                  >
                    <span>
                      <span className={pillClass("neutral")} style={{ marginRight: 8 }}>
                        {item.group}
                      </span>
                      <span style={{ fontWeight: 600 }}>{item.label}</span>
                    </span>
                    <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                      {item.meta}
                    </span>
                  </button>
                ))
              )}
            </div>
            <div style={{ padding: "8px 12px", background: "var(--bg-band)", borderTop: "1px solid var(--border-subtle)", display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <KeyRound size={12} style={{ color: "var(--ink-muted)" }} />
              <span style={{ fontSize: 11, color: "var(--ink-secondary)" }}>{t(locale, "common.tokenLabel")}</span>
              <input
                type="password"
                className="ag-input mono"
                style={{ flex: 1, minWidth: 140, padding: "3px 7px", fontSize: 11 }}
                value={tokenInput}
                placeholder="ag_live_... or JWT"
                onChange={(e) => setTokenInput(e.target.value)}
              />
              <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" onClick={handleSaveToken}>
                {t(locale, "common.saveToken")}
              </button>
              <button
                type="button"
                className="ag-btn ag-btn-sm"
                onClick={() => {
                  setTokenInput("");
                  saveStoredAuthToken("");
                  showToast("Cleared session token");
                }}
              >
                {t(locale, "common.clearToken")}
              </button>
            </div>
          </div>
        </div>
      )}

      {shortcutsOpen && (
        <div
          className="ag-modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={t(locale, "omni.shortcuts")}
          onClick={() => setShortcutsOpen(false)}
        >
          <div className="ag-palette" onClick={(e) => e.stopPropagation()}>
            <div className="ag-pane-head">
              <span className="ag-pane-title">{t(locale, "omni.shortcuts")}</span>
              <button type="button" className="ag-btn ag-btn-sm" onClick={() => setShortcutsOpen(false)}>
                <X size={12} />
              </button>
            </div>
            <div style={{ padding: 12 }}>
              <table className="ag-tbl">
                <tbody>
                  {KEYBOARD_SHORTCUTS.map((sc) => (
                    <tr key={sc.keys}>
                      <td style={{ width: 140 }}>
                        <span className="ag-kbd">{sc.keys}</span>
                      </td>
                      <td>{locale === "vi" ? sc.vi : sc.en}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {toast && (
        <div className={`ag-toast${toast.kind === "error" ? " error" : ""}`} role="status">
          <span>{toast.message}</span>
        </div>
      )}
    </div>
  );
}
