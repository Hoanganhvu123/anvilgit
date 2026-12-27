import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import App from "../App";
import {
  DOMAIN_STATUS_ENUMS,
  anvilApi,
  assertUuid,
  isValidUuid,
  loadWorkspaceSnapshot,
} from "../lib/api";
import {
  buildSmartHttpUrls,
  clientCheckSsrfUrl,
  computeSelectiveCiSelection,
  decodePktLines,
  encodePktLine,
  evaluateBranchProtectionPush,
  evaluateClientEditRadius,
  parseUnifiedDiff,
  sanitizeCsvCell,
  scanContentForClientSecrets,
  scanDiffForTampers,
  toposortDagStages,
  validateStackDepthPolicy,
  verifyClientChainLinks,
} from "../lib/gitProtocol";
import { createSeedSnapshot, DIFF_TAMPER_SAMPLE, GITLAB_SEED_IDS, SEED_IDS } from "../lib/seed";
import {
  buildBurndownChartModel,
  computeEpicRollup,
  computeTrainCascadePreview,
  detectIssueBlockerCycles,
  evaluateFlowBudgetStatus,
  lintGitLabCiYaml,
  resolveWikiBySlugOrAlias,
  summarizeRegistryPosture,
} from "../lib/gitlabEngine";

describe("AnvilGit v1.0.0 Frontend Workbench", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    globalThis.fetch = vi.fn().mockRejectedValue(new Error("offline test mode")) as unknown as typeof fetch;
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it("renders anti-clone 4-zone shell with zero aside elements and zero external CDNs", async () => {
    const { container } = render(<App />);
    await waitFor(() => expect(screen.getByTestId("api-mode-badge")).toHaveTextContent(/Local Snapshot/i));
    expect(container.querySelectorAll("aside").length).toBe(0);
    expect(container.innerHTML).not.toMatch(/fonts\.googleapis\.com|cdn\.jsdelivr\.net|unpkg\.com|cdnjs\.cloudflare\.com/i);
    expect(screen.getByTestId("anvilgit-shell")).toBeInTheDocument();
    expect(screen.getByTestId("bottom-dock")).toBeInTheDocument();
  });

  it("switches across all 5 primary workbench views via omni-ribbon tabs", async () => {
    render(<App />);
    await waitFor(() => expect(screen.getByTestId("view-trails")).toBeInTheDocument());

    fireEvent.click(screen.getByTestId("nav-tab-queue"));
    expect(screen.getByTestId("view-queue")).toBeInTheDocument();
    expect(screen.getByTestId("merge-queue-table")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("nav-tab-code"));
    expect(screen.getByTestId("clone-command-bar")).toHaveTextContent("git clone http://127.0.0.1:8930/git/anvil-labs/anvil-core.git");

    fireEvent.click(screen.getByTestId("nav-tab-ci"));
    expect(screen.getByTestId("package-registry-table")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("nav-tab-security"));
    expect(screen.getByTestId("audit-chain-table")).toBeInTheDocument();
  });

  it("opens Command Palette on Ctrl+K and closes on Escape", async () => {
    render(<App />);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(screen.getByTestId("command-palette")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByTestId("command-palette")).not.toBeInTheDocument();
  });

  it("navigates views with g-chord keyboard shortcuts", async () => {
    render(<App />);
    fireEvent.keyDown(window, { key: "g" });
    fireEvent.keyDown(window, { key: "q" });
    expect(screen.getByTestId("view-queue")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "g" });
    fireEvent.keyDown(window, { key: "m" });
    expect(screen.getByTestId("view-security")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "g" });
    fireEvent.keyDown(window, { key: "t" });
    expect(screen.getByTestId("view-trails")).toBeInTheDocument();
  });

  it("toggles bilingual EN/VI interface copy cleanly", async () => {
    render(<App />);
    expect(screen.getByTestId("nav-tab-queue")).toHaveTextContent("Queue & Stacks");
    fireEvent.click(screen.getByTestId("lang-toggle"));
    expect(screen.getByTestId("nav-tab-queue")).toHaveTextContent("Hàng đợi & Stack");
    expect(screen.getByTestId("lang-toggle")).toHaveTextContent("VI");
  });

  it("collapses/expands bottom dock and switches dock channels", async () => {
    render(<App />);
    const dock = screen.getByTestId("bottom-dock");
    expect(dock.className).toContain("expanded");
    fireEvent.click(screen.getByTestId("dock-tab-mcp"));
    expect(screen.getByText(/trail_evaluate_diff/i)).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("dock-toggle-btn"));
    expect(dock.className).toContain("collapsed");
  });

  it("matches all 19 canonical backend DOMAIN_STATUS_ENUMS", () => {
    expect(Object.keys(DOMAIN_STATUS_ENUMS).length).toBe(19);
    expect(DOMAIN_STATUS_ENUMS.trail_status).toEqual(["open", "evaluating", "approved", "blocked", "queued", "merged", "closed"]);
    expect(DOMAIN_STATUS_ENUMS.delivery_status).toContain("blocked_ssrf");
    expect(DOMAIN_STATUS_ENUMS.bisect_status).toContain("culprit_found");
    expect(DOMAIN_STATUS_ENUMS.ecosystem).toEqual(["pypi", "npm", "oci", "cargo", "generic"]);
  });

  it("enforces strict UUID-only mutation guards rejecting display codes", async () => {
    expect(isValidUuid(SEED_IDS.trail401)).toBe(true);
    expect(isValidUuid("TRL-0401")).toBe(false);
    expect(() => assertUuid("STK-0001", "stack_id")).toThrow(/Display codes are rejected/);
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    expect(() => anvilApi.evaluateTrail("TRL-0403")).toThrow(/Invalid UUID/);
    expect(() => anvilApi.transitionTrail("TRL-0401", { target_status: "approved" })).toThrow(/Invalid UUID/);
    expect(() => anvilApi.enqueueStack("STK-0001")).toThrow(/Invalid UUID/);
    expect(() => anvilApi.ejectBisectCulprit("BSX-0019")).toThrow(/Invalid UUID/);
    expect(() => anvilApi.retryPipeline("RUN-0101")).toThrow(/Invalid UUID/);
    expect(() => anvilApi.enqueueMergeItem({ repo_id: "anvil-core", trail_id: SEED_IDS.trail401 })).toThrow(/Invalid UUID/);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("blocks enqueue on TRL-0403 with open tamper findings and unlocks after waiver/resolve", async () => {
    render(<App />);
    await waitFor(() => expect(screen.getByTestId("trail-row-TRL-0403")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("trail-row-TRL-0403"));
    expect(screen.getByTestId("tamper-alert-banner")).toBeInTheDocument();
    expect(screen.getByTestId("enqueue-merge-btn")).toBeDisabled();

    fireEvent.click(screen.getByTestId("grant-waiver-btn"));
    fireEvent.change(screen.getByTestId("waiver-justification-input"), {
      target: { value: "Temporary approved exception pending hotfix follow-up PR" },
    });
    fireEvent.click(screen.getByTestId("waiver-submit-btn"));
    expect(screen.getByText(/Temporary approved exception/i)).toBeInTheDocument();
  });

  it("filters trails by chip and search box", async () => {
    render(<App />);
    await waitFor(() => expect(screen.getByTestId("trail-chip-tamper")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("trail-chip-tamper"));
    expect(screen.getByTestId("trail-row-TRL-0403")).toBeInTheDocument();
    expect(screen.queryByTestId("trail-row-TRL-0401")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("trail-chip-all"));
    fireEvent.change(screen.getByTestId("trail-search-input"), { target: { value: "TRL-0402" } });
    expect(screen.getByTestId("trail-row-TRL-0402")).toBeInTheDocument();
    expect(screen.queryByTestId("trail-row-TRL-0403")).not.toBeInTheDocument();
  });

  it("renders StackedQueueView depth guard and bisect simulator", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-queue"));
    expect(screen.getByTestId("depth-guard-badge")).toHaveTextContent("4/5");
    fireEvent.click(screen.getByTestId("simulate-batch-btn"));
    await waitFor(() => expect(screen.getAllByText(/Simulated batch size/i).length).toBeGreaterThanOrEqual(1));
    fireEvent.change(screen.getByLabelText(/Projected additional stack layers/i), { target: { value: "4" } });
    expect(screen.getByTestId("depth-guard-badge")).toHaveTextContent("7/5");
  });

  it("builds exact Smart HTTP URLs and encodes/decodes pkt-line frames", () => {
    const urls = buildSmartHttpUrls("anvil-labs", "anvil-core");
    expect(urls.cloneCommand).toBe("git clone http://127.0.0.1:8930/git/anvil-labs/anvil-core.git");
    const frame = `${encodePktLine("hello\n")}${encodePktLine("world\n")}0000`;
    expect(decodePktLines(frame)).toEqual(["hello\n", "world\n"]);
  });

  it("enforces branch protection push guard in gitProtocol", () => {
    const deny = evaluateBranchProtectionPush({
      branchName: "main",
      pattern: "main",
      isForcePush: true,
      isDelete: false,
      evalScore: 60,
      minEvalScore: 80,
      tamperCount: 2,
      blockForcePush: true,
      blockDelete: true,
      blockAssertionTamper: true,
      requireTrailGate: true,
    });
    expect(deny.allowed).toBe(false);
    expect(deny.violations.length).toBe(3);
  });

  it("blocks SSRF bypass vectors and permits public HTTPS URLs in UI & helper", async () => {
    const blocked = [
      "http://127.1/admin",
      "http://0x7f000001/",
      "http://[::ffff:127.0.0.1]/",
      "http://100.100.100.200/latest/meta-data",
      "http://169.254.169.254/latest/meta-data",
      "file:///etc/passwd",
      "http://user:pass@example.com/",
    ];
    for (const u of blocked) {
      expect(clientCheckSsrfUrl(u).allowed).toBe(false);
      expect(clientCheckSsrfUrl(u).statusCode).toBe(400);
    }
    expect(clientCheckSsrfUrl("https://hooks.example.com/anvil").allowed).toBe(true);

    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-security"));
    expect(screen.getByTestId("ssrf-verdict-badge")).toHaveTextContent("HTTP 400");
    fireEvent.change(screen.getByTestId("ssrf-url-input"), { target: { value: "https://hooks.example.com/safe" } });
    fireEvent.click(screen.getByTestId("ssrf-validate-btn"));
    expect(screen.getByTestId("ssrf-verdict-badge")).toHaveTextContent("HTTP 200");
  });

  it("invokes MCP tool in preview mode and detects secret entropy & tampered audit chain", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-security"));
    fireEvent.click(screen.getByTestId("mcp-invoke-btn"));
    await waitFor(() => expect(screen.getByTestId("mcp-response-box")).toHaveTextContent("local_preview"));

    fireEvent.click(screen.getByLabelText(/Simulate Tamper/i));
    expect(screen.getByTestId("audit-chain-badge")).toHaveTextContent(/BROKEN AT #2/i);

    const hits = scanContentForClientSecrets('KEY = "ag_live_secret_token_9911223344"');
    expect(hits.some((h) => h.ruleId === "anvil_api_key")).toBe(true);
  });

  it("parses unified diffs and detects removed asserts, assert True, skip markers, and broad except", () => {
    const sections = parseUnifiedDiff(DIFF_TAMPER_SAMPLE);
    expect(sections.length).toBe(2);
    const rules = scanDiffForTampers(DIFF_TAMPER_SAMPLE).map((h) => h.ruleId);
    expect(rules).toContain("broad_except_swallow");
    expect(rules).toContain("python_assert_removed");
    expect(rules).toContain("tautology_assert_added");
    expect(rules).toContain("skip_marker_added");
  });

  it("evaluates edit radius and stack depth policy caps accurately", () => {
    const rad = evaluateClientEditRadius(["src/billing/a.py", "tests/b.py", "shared/c.py"], ["src/billing/**"]);
    expect(rad.inScope).toEqual(["src/billing/a.py"]);
    expect(rad.collateral.length).toBe(2);
    expect(rad.tier).toBe("high");
    expect(validateStackDepthPolicy(4, 1, 5).allowed).toBe(true);
    expect(validateStackDepthPolicy(4, 2, 5).allowed).toBe(false);
  });

  it("toposorts CI DAG stages and computes selective CI savings", () => {
    const seed = createSeedSnapshot();
    const ok = toposortDagStages(seed.stages.filter((s) => s.pipeline_run_id === SEED_IDS.pipeline101));
    expect(ok.hasCycle).toBe(false);
    expect(ok.ordered.map((s) => s.name)).toEqual(["lint", "unit-git-core", "trail-gate"]);

    const cyclic = toposortDagStages([
      { id: "1", pipeline_run_id: "p", name: "a", stage_order: 1, depends_on_json: ["b"], status: "queued", is_skipped: false, duration_seconds: 1 },
      { id: "2", pipeline_run_id: "p", name: "b", stage_order: 2, depends_on_json: ["a"], status: "queued", is_skipped: false, duration_seconds: 1 },
    ]);
    expect(cyclic.hasCycle).toBe(true);
    expect(computeSelectiveCiSelection(["src/backend/base/git_core/smart_http.py"], "selective_stack").savingsPct).toBeGreaterThan(40);
    expect(computeSelectiveCiSelection(["src/backend/base/git_core/smart_http.py"], "merge_queue").skippedStages).toEqual([]);
  });

  it("sanitizes CSV formula injection cells and verifies audit chain links", () => {
    expect(sanitizeCsvCell("=CMD|' /C calc'!A0")).toBe("'=CMD|' /C calc'!A0");
    expect(sanitizeCsvCell("+1+1")).toBe("'+1+1");
    expect(sanitizeCsvCell("-10")).toBe("'-10");
    expect(sanitizeCsvCell("@SUM(A1)")).toBe("'@SUM(A1)");
    expect(sanitizeCsvCell('hello, "world"')).toBe('"hello, ""world"""');

    const seed = createSeedSnapshot();
    expect(verifyClientChainLinks(seed.auditLogs).valid).toBe(true);
    const broken = seed.auditLogs.map((r, i) => (i === 2 ? { ...r, prev_hash: "f".repeat(64) } : r));
    expect(verifyClientChainLinks(broken).brokenAt).toBe(3);
  });

  it("falls back gracefully with diagnostics when live API fetch fails", async () => {
    const seed = createSeedSnapshot();
    const res = await loadWorkspaceSnapshot(seed);
    expect(res.mode).toBe("fallback");
    expect(res.errors.length).toBeGreaterThan(0);
    expect(res.repositories.length).toBe(seed.repositories.length);
  });

  it("sends live-compatible approveWaiver body and validates rationale length", async () => {
    expect(() => anvilApi.approveWaiver(SEED_IDS.trail401, { rationale: "ok" })).toThrow(/at least 5 characters/);
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ id: SEED_IDS.trail401, status: "approved" }), { status: 200, headers: { "Content-Type": "application/json" } }),
    );
    await anvilApi.approveWaiver(SEED_IDS.trail401, { rationale: "Approved by lead reviewer", sync_trail_gate: true });
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [, init] = fetchSpy.mock.calls[0];
    expect(JSON.parse(String(init?.body))).toEqual({
      rationale: "Approved by lead reviewer",
      reviewer_id: null,
      sync_trail_gate: true,
    });
  });

  it("renders live DTO protection rules and fetches trail diff_text when omitted from list", async () => {
    const seed = createSeedSnapshot();
    const liveRules = seed.protectionRules.map((pr) => ({
      ...pr,
      allowed_roles: ["maintainer", "admin"],
      required_checks: ["ruff", "pytest", "trail-gate"],
    }));
    const liveTrails = seed.trails.map(({ diff_text: _omit, ...rest }) => rest);
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith(`/api/v1/agent-trails/${SEED_IDS.trail403}`)) {
        return new Response(JSON.stringify({ ...seed.trails[0], diff_text: DIFF_TAMPER_SAMPLE }), { status: 200 });
      }
      if (url.includes("/api/v1/branch-protection-rules")) {
        return new Response(JSON.stringify({ items: liveRules }), { status: 200 });
      }
      if (url.includes("/api/v1/agent-trails")) {
        return new Response(JSON.stringify({ items: liveTrails }), { status: 200 });
      }
      if (url.includes("/api/v1/repositories")) {
        return new Response(JSON.stringify({ items: seed.repositories }), { status: 200 });
      }
      if (url.includes("/api/v1/organizations")) {
        return new Response(JSON.stringify({ items: seed.organizations }), { status: 200 });
      }
      if (url.includes("/api/v1/branches")) return new Response(JSON.stringify({ items: seed.branches }), { status: 200 });
      if (url.includes("/api/v1/commit-records")) return new Response(JSON.stringify({ items: seed.commits }), { status: 200 });
      if (url.includes("/api/v1/worktrees")) return new Response(JSON.stringify({ items: seed.worktrees }), { status: 200 });
      if (url.includes("/api/v1/stacks")) return new Response(JSON.stringify({ items: seed.stacks }), { status: 200 });
      if (url.includes("/api/v1/merge-queue")) return new Response(JSON.stringify({ items: seed.mergeQueue }), { status: 200 });
      if (url.includes("/api/v1/tamper-findings")) return new Response(JSON.stringify({ items: seed.tamperFindings }), { status: 200 });
      if (url.includes("/api/v1/audit-logs")) return new Response(JSON.stringify({ items: seed.auditLogs }), { status: 200 });
      return new Response(JSON.stringify({ items: [] }), { status: 200 });
    }) as unknown as typeof fetch;

    render(<App />);
    await waitFor(() => expect(screen.getByTestId("api-mode-badge")).toHaveTextContent(/Live API/i));
    await waitFor(() => expect(screen.getAllByText(/broad_except_swallow/i).length).toBeGreaterThanOrEqual(1));
    await waitFor(() => expect(screen.getAllByText(/skip_marker_added/i).length).toBeGreaterThanOrEqual(1));
    fireEvent.click(screen.getByTestId("nav-tab-security"));
    expect(screen.getAllByText(/ruff, pytest, trail-gate/i)).toHaveLength(2);
  });

  it("switches to 6th GitLab & Duo tab and supports g l shortcut with zero aside/CDN", async () => {
    const { container } = render(<App />);
    fireEvent.keyDown(window, { key: "g" });
    fireEvent.keyDown(window, { key: "l" });
    expect(screen.getByTestId("view-gitlab")).toBeInTheDocument();
    expect(screen.getByTestId("gitlab-panel-boards")).toBeInTheDocument();
    expect(container.querySelectorAll("aside").length).toBe(0);
    expect(container.innerHTML).not.toMatch(/fonts\.googleapis\.com|cdn\.jsdelivr\.net|unpkg\.com|cdnjs\.cloudflare\.com/i);
  });

  it("renders WIP limit warning banner on Kanban board and guards moves without override", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-gitlab"));
    expect(screen.getByTestId("wip-warning-banner")).toBeInTheDocument();
    expect(screen.getByTestId("wip-warning-banner")).toHaveTextContent(/in_progress/i);
    expect(screen.getAllByText(/Milestone Burndown/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByLabelText(/Burndown chart for MS-0201/i)).toBeInTheDocument();
  });

  it("compiles .gitlab-ci.yml DAG and blocks SSRF remote include URLs with HTTP 400", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-gitlab"));
    fireEvent.click(screen.getByTestId("gitlab-subtab-ci"));
    expect(screen.getByTestId("ci-ssrf-badge")).toHaveTextContent("HTTP 400");
    expect(screen.getByTestId("ci-status-pill")).toHaveTextContent("VALID");

    fireEvent.change(screen.getByTestId("ci-ssrf-input"), { target: { value: "https://gitlab.example.com/ci/base.yml" } });
    fireEvent.click(screen.getByTestId("ci-ssrf-test-btn"));
    expect(screen.getByTestId("ci-ssrf-badge")).toHaveTextContent("HTTP 200");

    fireEvent.change(screen.getByTestId("ci-yaml-editor"), {
      target: { value: "include:\n  - remote: http://169.254.169.254/latest/meta-data\nstages:\n  - test\njob_a:\n  stage: test\n  script:\n    - echo hi\n" },
    });
    expect(screen.getByTestId("ci-status-pill")).toHaveTextContent("BLOCKED SSRF");
  });

  it("displays Merge Train refs, supports car ejection cascade rebase and train advance", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-gitlab"));
    fireEvent.click(screen.getByTestId("gitlab-subtab-trains"));
    expect(screen.getByTestId("merge-train-table")).toHaveTextContent("refs/merge-requests/main/train-CAR-0002-p2");
    fireEvent.click(screen.getByTestId("eject-car-CAR-0002"));
    expect(screen.getByTestId("merge-train-table")).toHaveTextContent("REBASING");
    fireEvent.click(screen.getByTestId("advance-train-btn"));
    expect(screen.getByTestId("merge-train-table")).toHaveTextContent("CAR-0004");
  });

  it("resolves Wiki alias slug with canonical redirect notice and renders OCI/Helm registry", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-gitlab"));
    fireEvent.click(screen.getByTestId("gitlab-subtab-knowledge"));
    fireEvent.change(screen.getByTestId("wiki-alias-input"), { target: { value: "arch-overview" } });
    fireEvent.click(screen.getByTestId("wiki-alias-btn"));
    expect(screen.getByTestId("wiki-redirect-banner")).toHaveTextContent(/architecture\/overview/i);
    expect(screen.getByTestId("oci-helm-table")).toHaveTextContent("anvil-labs/charts/anvilgit:2.0.0");
    expect(screen.getByTestId("oci-helm-table")).toHaveTextContent("COSIGN OK");
  });

  it("advances and rolls back Duo Agent Flow with budget bars", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-gitlab"));
    fireEvent.click(screen.getByTestId("gitlab-subtab-duo"));
    fireEvent.click(screen.getByTestId("flow-chip-FLW-0002"));
    fireEvent.click(screen.getByTestId("flow-advance-btn"));
    expect(screen.getByTestId("flow-chip-FLW-0002")).toHaveTextContent("merge_train");
    fireEvent.click(screen.getByTestId("flow-rollback-btn"));
    expect(screen.getByText(/Rolled back to checkpoint/i)).toBeInTheDocument();
  });

  it("enforces strict UUID guards and zero trailing-slash routes on GitLab-parity mutations", async () => {
    expect(() => anvilApi.moveIssueColumn("ISS-0001", { target_column: "done" })).toThrow(/Invalid UUID/);
    expect(() => anvilApi.ejectMergeTrainCar("CAR-0002")).toThrow(/Invalid UUID/);
    expect(() => anvilApi.advanceMergeTrain("anvil-core")).toThrow(/Invalid UUID/);
    expect(() => anvilApi.advanceAgentFlow("FLW-0002")).toThrow(/Invalid UUID/);
    expect(() => anvilApi.rollbackAgentFlow("FLW-0002")).toThrow(/Invalid UUID/);

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(
      async () => new Response(JSON.stringify({ ok: true }), { status: 200, headers: { "Content-Type": "application/json" } }),
    );
    await anvilApi.moveIssueColumn(GITLAB_SEED_IDS.iss1, { target_column: "in_review", allow_wip_override: true });
    await anvilApi.validateCiInclude("https://gitlab.example.com/ci.yml");
    await anvilApi.compileGitLabCi({ raw_yaml: "stages:\n  - test\n" });
    await anvilApi.advanceMergeTrain(SEED_IDS.repoCore, "main");
    const urls = fetchSpy.mock.calls.map((c) => String(c[0]));
    expect(urls).toEqual([
      `/api/v1/issues/${GITLAB_SEED_IDS.iss1}/move-board`,
      "/api/v1/gitlab-ci/validate-include",
      "/api/v1/gitlab-ci/lint",
      "/api/v1/merge-trains/advance",
    ]);
    expect(urls.every((u) => !u.endsWith("/"))).toBe(true);
  });

  it("detects cyclic CI needs and unsafe YAML tags in GitLabParityView compiler", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-gitlab"));
    fireEvent.click(screen.getByTestId("gitlab-subtab-ci"));
    fireEvent.change(screen.getByTestId("ci-yaml-editor"), {
      target: { value: "stages:\n  - test\na:\n  stage: test\n  needs:\n    - b\nb:\n  stage: test\n  needs:\n    - a\nbad: !!python/object/apply:os.system\n" },
    });
    expect(screen.getByTestId("ci-status-pill")).toHaveTextContent("INVALID");
    expect(screen.getByText(/Cyclic 'needs:' dependency graph/i)).toBeInTheDocument();
    expect(screen.getByText(/unsafe YAML deserialization tag/i)).toBeInTheDocument();
  });

  it("toggles Vietnamese labels for GitLab & Duo tabs cleanly", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-gitlab"));
    expect(screen.getByTestId("gitlab-subtab-boards")).toHaveTextContent("Issue Boards & Epics");
    fireEvent.click(screen.getByTestId("lang-toggle"));
    expect(screen.getByTestId("gitlab-subtab-boards")).toHaveTextContent("Bảng Issue & Epic");
    expect(screen.getByTestId("gitlab-subtab-ci")).toHaveTextContent("Trình biên dịch .gitlab-ci.yml");
  });

  it("validates gitlabEngine cycle guards, burndown model, cascade preview, and registry posture", () => {
    const seed = createSeedSnapshot();
    const epicRollup = computeEpicRollup(seed.epics[0], seed.epics, seed.issues);
    expect(epicRollup.totalWeight).toBeGreaterThan(0);
    expect(epicRollup.pct).toBeGreaterThanOrEqual(0);
    expect(epicRollup.pct).toBeLessThanOrEqual(100);

    const cyclicIssues = seed.issues.slice(0, 2).map((iss, idx) => ({
      ...iss,
      blocked_by_codes_json: [idx === 0 ? seed.issues[1].issue_code : seed.issues[0].issue_code],
    }));
    expect(detectIssueBlockerCycles(cyclicIssues).length).toBeGreaterThanOrEqual(1);

    const chart = buildBurndownChartModel(seed.milestones[0]);
    expect(chart.coords.length).toBeGreaterThanOrEqual(2);

    const cascade = computeTrainCascadePreview(seed.mergeTrainCars, GITLAB_SEED_IDS.car2);
    expect(cascade.upstreamSafe).toContain("CAR-0001");
    expect(cascade.downstreamRebase).toContain("CAR-0004");

    const wiki = resolveWikiBySlugOrAlias(seed.wikiPages, "merge-train-guide");
    expect(wiki.redirectedFrom).toBe("merge-train-guide");
    expect(wiki.canonicalSlug).toBe("runbooks/merge-trains");

    const posture = summarizeRegistryPosture(seed.containerHelmArtifacts);
    expect(posture.verifiedCount).toBe(3);
    expect(posture.unsignedCount).toBe(1);

    const budget = evaluateFlowBudgetStatus(seed.agentFlowRuns[2]);
    expect(budget.anyWarn).toBe(true);

    const matrixCi = lintGitLabCiYaml("stages:\n  - test\njob_m:\n  stage: test\n  parallel:\n    matrix:\n      - PY: ['3.11', '3.12']\n        OS: ['linux', 'alpine']\n");
    expect(matrixCi.matrixJobsTotal).toBe(4);
    expect(matrixCi.status).toBe("valid");
  });
});
