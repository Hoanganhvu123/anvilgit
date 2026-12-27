import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import App from "../App";
import {
  GITHUB_AI_STATUS_ENUMS,
  anvilApi,
  assertUuid,
} from "../lib/api";
import { GITHUB_AI_SEED_IDS, SEED_IDS } from "../lib/seed";

describe("AnvilGit v3.0.0 GitHub-for-AI Frontend Suite", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    globalThis.fetch = vi.fn().mockRejectedValue(new Error("offline test mode")) as unknown as typeof fetch;
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it("renders all 9 top omni-ribbon tabs in exact order with zero aside/CDN", async () => {
    const { container } = render(<App />);
    await waitFor(() => expect(screen.getByTestId("api-mode-badge")).toHaveTextContent(/Local Snapshot/i));
    const expectedTabs = [
      ["nav-tab-explore", "Explore & AI Hub"],
      ["nav-tab-code", "Code & Memory"],
      ["nav-tab-prs", "PRs & Actions"],
      ["nav-tab-trails", "Trails"],
      ["nav-tab-queue", "Queue & Stacks"],
      ["nav-tab-lfs", "LFS & SSH"],
      ["nav-tab-ci", "CI & Registry"],
      ["nav-tab-gitlab", "GitLab & Duo"],
      ["nav-tab-security", "MCP & Security"],
    ];
    for (const [id, label] of expectedTabs) {
      expect(screen.getByTestId(id)).toHaveTextContent(label);
    }
    expect(container.querySelectorAll("aside").length).toBe(0);
    expect(container.innerHTML).not.toMatch(/fonts\.googleapis\.com|cdn\.jsdelivr\.net|unpkg\.com|cdnjs\.cloudflare\.com/i);
  });

  it("supports g e, g r, and g f keyboard navigation chords", async () => {
    render(<App />);
    fireEvent.keyDown(window, { key: "g" });
    fireEvent.keyDown(window, { key: "e" });
    expect(screen.getByTestId("view-explore")).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "g" });
    fireEvent.keyDown(window, { key: "r" });
    expect(screen.getByTestId("view-prs")).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "g" });
    fireEvent.keyDown(window, { key: "f" });
    expect(screen.getByTestId("view-lfs")).toBeInTheDocument();
  });

  it("switches EN/VI labels cleanly across the 3 new v3 views", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("lang-toggle"));
    expect(screen.getByTestId("nav-tab-explore")).toHaveTextContent("Khám phá & AI Hub");
    expect(screen.getByTestId("nav-tab-prs")).toHaveTextContent("PR & Actions");
    expect(screen.getByTestId("nav-tab-lfs")).toHaveTextContent("LFS & SSH");
    fireEvent.click(screen.getByTestId("nav-tab-explore"));
    expect(screen.getByTestId("explore-subtab-cards")).toHaveTextContent("Chấm điểm Agent Card");
  });

  it("stars, forks, and handles empty filter state in ExploreHubView", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-explore"));
    expect(screen.getByTestId("repo-card-anvil-core")).toBeInTheDocument();

    const starBtn = screen.getByTestId("star-btn-anvil-core");
    expect(starBtn).toHaveTextContent("(5)");
    fireEvent.click(starBtn);
    expect(starBtn).toHaveTextContent("(4)");
    fireEvent.click(starBtn);
    expect(starBtn).toHaveTextContent("(5)");

    fireEvent.click(screen.getByTestId("fork-btn-anvil-core"));
    fireEvent.click(screen.getByTestId("confirm-fork-btn"));
    expect(screen.getByText(/Forked anvil-core/i)).toBeInTheDocument();

    fireEvent.change(screen.getByTestId("explore-repo-filter"), { target: { value: "no-such-repo-xyz" } });
    expect(screen.getByText(/No matching records/i)).toBeInTheDocument();
  });

  it("grades AGENTS.md live and persists updated score in Agent Card Grader", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-explore"));
    fireEvent.click(screen.getByTestId("explore-subtab-cards"));
    expect(screen.getByTestId("agent-card-grade-pill")).toHaveTextContent(/Grade A|Grade B/i);
    fireEvent.change(screen.getByTestId("agent-card-editor"), { target: { value: "# Tiny repo\nhello" } });
    expect(screen.getByTestId("agent-card-grade-pill")).toHaveTextContent(/Grade F|Grade D/i);
    fireEvent.click(screen.getByTestId("grade-card-btn"));
    await waitFor(() => expect(screen.getByText(/Graded CRD-0001/i)).toBeInTheDocument());
  });

  it("switches benchmark suites and submits new entry on Eval Leaderboard", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-explore"));
    fireEvent.click(screen.getByTestId("explore-subtab-leaderboard"));
    expect(screen.getByTestId("eval-leaderboard-table")).toHaveTextContent("claude-sonnet-4-6");
    fireEvent.click(screen.getByTestId("suite-chip-trail-integrity"));
    expect(screen.getByTestId("eval-leaderboard-table")).toHaveTextContent("deepseek-coder-v2");
    fireEvent.click(screen.getByTestId("open-eval-modal-btn"));
    fireEvent.click(screen.getByTestId("submit-eval-confirm-btn"));
    expect(screen.getByTestId("eval-leaderboard-table")).toHaveTextContent("llama-3.3-70b-instruct");
  });

  it("highlights AST code search matches and rejects ReDoS patterns with HTTP 400", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-explore"));
    fireEvent.click(screen.getByTestId("explore-subtab-search"));
    fireEvent.change(screen.getByTestId("ast-search-input"), { target: { value: "lang:python resolve_bare_repo" } });
    fireEvent.click(screen.getByTestId("ast-search-btn"));
    expect(screen.getByTestId("search-status-badge")).toHaveTextContent("HTTP 200");
    expect(screen.getByText(/smart_http\.py:7/i)).toBeInTheDocument();

    fireEvent.change(screen.getByTestId("ast-search-input"), { target: { value: "regex:/(a+)+$/" } });
    fireEvent.click(screen.getByTestId("ast-search-btn"));
    expect(screen.getByTestId("search-status-badge")).toHaveTextContent("HTTP 400");
    expect(screen.getByTestId("redos-error-banner")).toHaveTextContent(/Nested quantifier/i);
  });

  it("blocks merge on tampered PR-0003 and allows merge on approved PR-0002", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-prs"));
    fireEvent.click(screen.getByTestId("pr-row-PR-0003"));
    expect(screen.getByTestId("pr-quorum-blocked-banner")).toBeInTheDocument();
    expect(screen.getByTestId("pr-merge-btn")).toBeDisabled();

    fireEvent.click(screen.getByTestId("pr-row-PR-0002"));
    expect(screen.getByTestId("pr-quorum-badge")).toHaveTextContent("READY");
    expect(screen.getByTestId("pr-merge-btn")).not.toBeDisabled();
    fireEvent.click(screen.getByTestId("pr-merge-btn"));
    expect(screen.getByTestId("pr-merge-btn")).toHaveTextContent("Merged");
  });

  it("validates GitHub Actions SSRF URLs and runs matrix dry-run launcher", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-prs"));
    fireEvent.click(screen.getByTestId("prs-subtab-actions"));
    expect(screen.getByTestId("action-ssrf-badge")).toHaveTextContent("HTTP 400");
    fireEvent.change(screen.getByTestId("action-ssrf-input"), { target: { value: "https://api.github.com/repos/anvil-labs/anvil-core" } });
    fireEvent.click(screen.getByTestId("action-ssrf-btn"));
    expect(screen.getByTestId("action-ssrf-badge")).toHaveTextContent("HTTP 200");

    fireEvent.click(screen.getByTestId("gha-dry-run-btn"));
    expect(screen.getByTestId("gha-runs-table")).toHaveTextContent("GRN-0005");
  });

  it("renders SemVer releases and Q&A discussions with accepted answer markers", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-prs"));
    fireEvent.click(screen.getByTestId("prs-subtab-releases"));
    expect(screen.getByTestId("prs-panel-releases")).toHaveTextContent("v2.0.0");
    expect(screen.getByTestId("prs-panel-releases")).toHaveTextContent("LATEST");

    fireEvent.click(screen.getByTestId("prs-subtab-discussions"));
    expect(screen.getByTestId("prs-panel-discussions")).toHaveTextContent("ACCEPTED ANSWER");
  });

  it("inspects LFS pointers and verifies pending LFS object SHA-256", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-lfs"));
    expect(screen.getByTestId("lfs-pointer-badge")).toHaveTextContent("SPEC V1 VALID");
    fireEvent.change(screen.getByTestId("lfs-pointer-input"), { target: { value: "bad pointer" } });
    expect(screen.getByTestId("lfs-pointer-badge")).toHaveTextContent("INVALID POINTER");

    fireEvent.click(screen.getByTestId("verify-lfs-3fe809"));
    await waitFor(() => expect(screen.getByText(/Verified LFS object 3fe809/i)).toBeInTheDocument());
  });

  it("enforces LFS file lock acquire, 409 conflict, release, and force-unlock FSM", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-lfs"));
    fireEvent.click(screen.getByTestId("lfs-subtab-locks"));
    fireEvent.change(screen.getByTestId("lfs-lock-path-input"), { target: { value: "models/anvil-code-7b.safetensors" } });
    fireEvent.click(screen.getByTestId("lfs-acquire-lock-btn"));
    expect(screen.getByTestId("lfs-lock-conflict-banner")).toHaveTextContent("HTTP 409 Conflict");

    fireEvent.click(screen.getByTestId("force-lock-LCK-0001"));
    expect(screen.getByTestId("lfs-locks-table")).toHaveTextContent("FORCE UNLOCKED");

    fireEvent.change(screen.getByTestId("lfs-lock-path-input"), { target: { value: "../etc/passwd" } });
    fireEvent.click(screen.getByTestId("lfs-acquire-lock-btn"));
    expect(screen.getByTestId("lfs-lock-conflict-banner")).toHaveTextContent("HTTP 400 Traversal Guard");
  });

  it("previews SSH ed25519 fingerprint, adds and revokes key, and switches clone URL protocols", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-lfs"));
    fireEvent.click(screen.getByTestId("lfs-subtab-ssh"));
    fireEvent.click(screen.getByTestId("open-ssh-modal-btn"));
    expect(screen.getByTestId("ssh-fingerprint-preview")).toHaveTextContent(/ssh-ed25519 · SHA256:/);
    fireEvent.click(screen.getByTestId("confirm-add-ssh-btn"));
    expect(screen.getByTestId("ssh-keys-table")).toHaveTextContent("SSH-0004");

    fireEvent.click(screen.getByTestId("revoke-ssh-SSH-0004"));
    fireEvent.click(screen.getByTestId("confirm-revoke-ssh-btn"));
    expect(screen.getByTestId("ssh-keys-table")).toHaveTextContent("REVOKED");

    fireEvent.click(screen.getByTestId("lfs-subtab-clone"));
    expect(screen.getByTestId("clone-switcher-output")).toHaveTextContent("http://127.0.0.1:8930/git/anvil-labs/anvil-core.git");
    fireEvent.click(screen.getByTestId("clone-proto-ssh"));
    expect(screen.getByTestId("clone-switcher-output")).toHaveTextContent("git clone git@anvilgit:anvil-labs/anvil-core.git");
    fireEvent.click(screen.getByTestId("clone-proto-cli"));
    expect(screen.getByTestId("clone-switcher-output")).toHaveTextContent("anvilgit clone anvil-labs/anvil-core");
  });

  it("enforces exact v3 DTO enums, UUID guards, and zero trailing-slash collection calls", async () => {
    expect(Object.keys(GITHUB_AI_STATUS_ENUMS).length).toBe(16);
    expect(() => assertUuid("PR-0001", "pr_id")).toThrow(/Invalid UUID/);
    expect(() => anvilApi.submitPrReview("PR-0001", { reviewer_login: "v", verdict: "approved" })).toThrow(/Invalid UUID/);
    expect(() => anvilApi.unlockLfsLock("LCK-0001")).toThrow(/Invalid UUID/);
    expect(() => anvilApi.revokeSshKey("SSH-0001")).toThrow(/Invalid UUID/);
    expect(() => anvilApi.verifyLfsObject("bad-id")).toThrow(/Invalid UUID/);

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(
      async () => new Response(JSON.stringify({ ok: true }), { status: 200, headers: { "Content-Type": "application/json" } }),
    );
    await anvilApi.submitPrReview(GITHUB_AI_SEED_IDS.pr2, { reviewer_login: "vanceshelby", verdict: "approved", body: "ok" });
    await anvilApi.toggleRepoStar({ repo_id: SEED_IDS.repoCore, actor_login: "vanceshelby" });
    await anvilApi.unlockLfsLock(GITHUB_AI_SEED_IDS.lck1, { actor_name: "elena.rostova", force: false });
    await anvilApi.validateActionUrl("https://api.github.com");
    await anvilApi.semanticCodeSearch({ query: "lang:python smart_http" });
    await anvilApi.gradeAgentCardPreview({ agents_md: "# Test" });

    const urls = fetchSpy.mock.calls.map((c) => String(c[0]));
    expect(urls).toEqual([
      `/api/v1/pull-requests/${GITHUB_AI_SEED_IDS.pr2}/reviews`,
      "/api/v1/repo-stars/toggle",
      `/api/v1/lfs-locks/${GITHUB_AI_SEED_IDS.lck1}/unlock`,
      "/api/v1/github-actions/validate-url",
      "/api/v2/github-ai/search/code",
      "/api/v2/github-ai/agent-cards/grade-preview",
    ]);
    expect(urls.every((u) => !u.endsWith("/"))).toBe(true);
  });
});
