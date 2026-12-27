import { useMemo, useState } from "react";
import {
  CheckCircle2,
  ExternalLink,
  GitMerge,
  GitPullRequest,
  MessageSquare,
  Play,
  Plus,
  ShieldAlert,
  Tag,
  ThumbsUp,
  Workflow,
  X,
} from "lucide-react";
import type { SharedViewProps } from "../App";
import {
  ApiError,
  anvilApi,
  assertUuid,
  type DiscussionCategory,
  type PrMergeMethod,
  type PullRequestRecordDto,
  type ReleaseRecordDto,
} from "../lib/api";
import { clientCheckSsrfUrl, formatShortSha } from "../lib/gitProtocol";
import { pillClass, statusLabel, statusTone, t } from "../lib/i18n";

type PrSubTab = "prs" | "actions" | "releases" | "discussions";

const SEMVER_RE = /^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$/;

const ACTION_SSRF_PRESETS = [
  "http://169.254.169.254/latest/meta-data",
  "http://127.0.0.1:8080/webhook",
  "https://api.github.com/repos/anvil-labs/anvil-core",
];

interface MatrixPlanSummary {
  triggers: string[];
  jobs: Array<{ jobId: string; needs: string[]; matrixCount: number; runsOn: string }>;
  totalVariants: number;
  ssrfErrors: string[];
  cycleDetected: boolean;
}

function compileActionsYamlPreview(rawYaml: string): MatrixPlanSummary {
  const triggers: string[] = [];
  const jobs: MatrixPlanSummary["jobs"] = [];
  const ssrfErrors: string[] = [];
  const urls = rawYaml.match(/https?:\/\/[^\s'"<>]+/gi) ?? [];
  for (const url of urls) {
    const verdict = clientCheckSsrfUrl(url);
    if (!verdict.allowed) ssrfErrors.push(`SSRF 400 blocked ${url} (${verdict.threatClass})`);
  }
  const lines = rawYaml.replace(/\r\n/g, "\n").split("\n");
  let section = "";
  let currentJob: MatrixPlanSummary["jobs"][number] | null = null;
  let inMatrix = false;
  let matrixDim = 1;
  for (const raw of lines) {
    const trimmed = raw.trim();
    if (!trimmed || trimmed.startsWith("#")) continue;
    const indent = raw.length - raw.trimStart().length;
    if (indent === 0 && trimmed.endsWith(":")) {
      section = trimmed.slice(0, -1).trim();
      currentJob = null;
      inMatrix = false;
      continue;
    }
    if (section === "on" && indent === 2 && trimmed.includes(":")) {
      triggers.push(trimmed.slice(0, trimmed.indexOf(":")).trim());
      continue;
    }
    if (section === "jobs") {
      if (indent === 2 && trimmed.endsWith(":")) {
        if (currentJob) {
          currentJob.matrixCount = Math.min(128, matrixDim);
          jobs.push(currentJob);
        }
        currentJob = { jobId: trimmed.slice(0, -1).trim(), needs: [], matrixCount: 1, runsOn: "ubuntu-latest" };
        matrixDim = 1;
        inMatrix = false;
      } else if (currentJob) {
        if (trimmed.startsWith("runs-on:")) currentJob.runsOn = trimmed.slice(8).trim();
        else if (trimmed.startsWith("needs:")) {
          const inline = trimmed.slice(6).trim().replace(/^\[|\]$/g, "");
          if (inline) currentJob.needs = inline.split(",").map((s) => s.trim()).filter(Boolean);
        } else if (trimmed.startsWith("matrix:")) inMatrix = true;
        else if (inMatrix && trimmed.includes("[") && trimmed.includes("]")) {
          const arr = trimmed.slice(trimmed.indexOf("[") + 1, trimmed.lastIndexOf("]"));
          const n = arr.split(",").map((s) => s.trim()).filter(Boolean).length;
          if (n > 0) matrixDim *= n;
        } else if (trimmed.startsWith("steps:")) inMatrix = false;
      }
    }
  }
  if (currentJob) {
    currentJob.matrixCount = Math.min(128, matrixDim);
    jobs.push(currentJob);
  }
  const ids = new Set(jobs.map((j) => j.jobId));
  const visited = new Set<string>();
  let progress = true;
  while (progress) {
    progress = false;
    for (const j of jobs) {
      if (!visited.has(j.jobId) && j.needs.filter((d) => ids.has(d)).every((d) => visited.has(d))) {
        visited.add(j.jobId);
        progress = true;
      }
    }
  }
  return {
    triggers,
    jobs,
    totalVariants: jobs.reduce((acc, j) => acc + j.matrixCount, 0),
    ssrfErrors,
    cycleDetected: visited.size !== jobs.length,
  };
}

export default function PullRequestsActionsView({
  snapshot,
  selectedRepoId,
  locale,
  onPatchSnapshot,
  onAppendLog,
  onToast,
  onNavigate,
}: SharedViewProps) {
  const [subTab, setSubTab] = useState<PrSubTab>("prs");
  const [prStateFilter, setPrStateFilter] = useState("all");
  const [selectedPrId, setSelectedPrId] = useState(() => snapshot.pullRequests[0]?.id ?? "");
  const [reviewBody, setReviewBody] = useState("");
  const [mergeMethod, setMergeMethod] = useState<PrMergeMethod>("merge_train");
  const [prModalOpen, setPrModalOpen] = useState(false);
  const [newPrTitle, setNewPrTitle] = useState("");
  const [newPrSource, setNewPrSource] = useState("feat/agent-review-hook");

  const [selectedWfId, setSelectedWfId] = useState(() => snapshot.actionWorkflows[0]?.id ?? "");
  const [wfYamlDraft, setWfYamlDraft] = useState(() => snapshot.actionWorkflows[0]?.raw_yaml ?? "");
  const [dryRunEvent, setDryRunEvent] = useState("pull_request");
  const [failJobInput, setFailJobInput] = useState("");
  const [actionUrlProbe, setActionUrlProbe] = useState(ACTION_SSRF_PRESETS[0]);
  const [actionUrlStatus, setActionUrlStatus] = useState<{ code: number; msg: string }>(() => {
    const v = clientCheckSsrfUrl(ACTION_SSRF_PRESETS[0]);
    return { code: v.statusCode, msg: v.threatClass };
  });

  const [relModalOpen, setRelModalOpen] = useState(false);
  const [newRelTag, setNewRelTag] = useState("v3.0.0");
  const [newRelName, setNewRelName] = useState("AnvilGit v3.0.0 Public GA");
  const [newRelPre, setNewRelPre] = useState(false);

  const [discCatFilter, setDiscCatFilter] = useState("all");
  const [selectedDiscId, setSelectedDiscId] = useState(() => snapshot.discussions[0]?.id ?? "");
  const [replyDraft, setReplyDraft] = useState("");
  const [discModalOpen, setDiscModalOpen] = useState(false);
  const [newDiscTitle, setNewDiscTitle] = useState("");
  const [newDiscCat, setNewDiscCat] = useState<DiscussionCategory>("q_and_a");

  const filteredPrs = useMemo(
    () =>
      snapshot.pullRequests.filter(
        (pr) => prStateFilter === "all" || pr.state === prStateFilter,
      ),
    [snapshot.pullRequests, prStateFilter],
  );
  const activePr = useMemo<PullRequestRecordDto | null>(
    () => filteredPrs.find((p) => p.id === selectedPrId) ?? filteredPrs[0] ?? null,
    [filteredPrs, selectedPrId],
  );
  const linkedTrail = useMemo(
    () => snapshot.trails.find((tr) => tr.id === activePr?.linked_trail_id) ?? null,
    [snapshot.trails, activePr],
  );
  const linkedCar = useMemo(
    () => snapshot.mergeTrainCars.find((c) => c.id === activePr?.linked_merge_train_car_id) ?? null,
    [snapshot.mergeTrainCars, activePr],
  );
  const quorumStatus = useMemo(() => {
    if (!activePr) return { met: false, blockedByTamper: false, checksOk: false };
    const blockedByTamper = Boolean(linkedTrail && linkedTrail.tamper_count > 0) || activePr.change_requests_count > 0;
    const checksOk = activePr.status_checks_json.every((c) => c.conclusion === "success");
    const met = !activePr.is_draft && activePr.approval_count >= activePr.required_approvals && !blockedByTamper && checksOk;
    return { met, blockedByTamper, checksOk };
  }, [activePr, linkedTrail]);

  const compiledWf = useMemo(() => compileActionsYamlPreview(wfYamlDraft), [wfYamlDraft]);
  const filteredDiscs = useMemo(
    () => snapshot.discussions.filter((d) => discCatFilter === "all" || d.category === discCatFilter),
    [snapshot.discussions, discCatFilter],
  );
  const activeDisc = useMemo(
    () => filteredDiscs.find((d) => d.id === selectedDiscId) ?? filteredDiscs[0] ?? null,
    [filteredDiscs, selectedDiscId],
  );

  const handleReviewAction = async (verdict: "approved" | "changes_requested") => {
    if (!activePr) return;
    try {
      const prId = assertUuid(activePr.id, "pr_id");
      const comment = reviewBody.trim() || (verdict === "approved" ? "Approved after Trail Gate verification." : "Changes requested before merge.");
      if (snapshot.mode === "live") {
        await anvilApi.submitPrReview(prId, { reviewer_login: "vanceshelby", verdict, body: comment });
      }
      onPatchSnapshot((prev) => ({
        ...prev,
        pullRequests: prev.pullRequests.map((p) => {
          if (p.id !== prId) return p;
          const nextApprovers = verdict === "approved"
            ? [...new Set([...p.approvers_json, "vanceshelby"])]
            : p.approvers_json.filter((u) => u !== "vanceshelby");
          const nextChanges = verdict === "changes_requested" ? p.change_requests_count + 1 : Math.max(0, p.change_requests_count - 1);
          const nextDecision = nextChanges > 0 ? "changes_requested" : nextApprovers.length >= p.required_approvals ? "approved" : "pending";
          return {
            ...p,
            approvers_json: nextApprovers,
            approval_count: nextApprovers.length,
            change_requests_count: nextChanges,
            review_decision: nextDecision,
            state: nextDecision === "approved" ? "approved" : nextDecision === "changes_requested" ? "changes_requested" : p.state,
            reviews_json: [...p.reviews_json, { reviewer: "vanceshelby", state: verdict, body: comment, submitted_at: new Date().toISOString() }],
            comment_count: p.comment_count + 1,
          };
        }),
      }));
      setReviewBody("");
      onAppendLog("git", verdict === "approved" ? "ok" : "warn", `PR_REVIEW ${activePr.pr_code} verdict=${verdict}`);
      onToast(`${activePr.pr_code} review recorded: ${verdict}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Review failed", "error");
    }
  };

  const handleMergePr = async () => {
    if (!activePr || !quorumStatus.met) return;
    try {
      const prId = assertUuid(activePr.id, "pr_id");
      if (snapshot.mode === "live") {
        await anvilApi.mergePullRequest(prId, { merge_method: mergeMethod });
      }
      onPatchSnapshot((prev) => ({
        ...prev,
        pullRequests: prev.pullRequests.map((p) =>
          p.id === prId
            ? { ...p, state: "merged", merge_method: mergeMethod, merged_at: new Date().toISOString(), merge_commit_sha: "7f41e8200000000000000000000000000000abcd" }
            : p,
        ),
      }));
      onAppendLog("git", "ok", `PR_MERGE ${activePr.pr_code} via ${mergeMethod}`);
      onToast(`Merged ${activePr.pr_code} (${mergeMethod})`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Merge blocked", "error");
    }
  };

  const handleCreatePr = async () => {
    const title = newPrTitle.trim();
    if (!title) return;
    try {
      const repoId = assertUuid(selectedRepoId || snapshot.repositories[0]?.id, "repo_id");
      if (snapshot.mode === "live") {
        await anvilApi.createPullRequest({ repo_id: repoId, title, source_branch: newPrSource.trim(), target_branch: "main", merge_method: mergeMethod });
      }
      const nextNum = Math.max(0, ...snapshot.pullRequests.map((p) => p.pr_number)) + 1;
      const created: PullRequestRecordDto = {
        id: crypto.randomUUID(),
        org_id: snapshot.organizations[0]?.id ?? "",
        repo_id: repoId,
        source_repo_id: repoId,
        linked_trail_id: snapshot.trails[0]?.id ?? null,
        linked_merge_train_car_id: null,
        linked_stack_id: null,
        linked_issue_id: null,
        author_id: null,
        merged_by_id: null,
        pr_number: nextNum,
        pr_code: `PR-${String(nextNum).padStart(4, "0")}`,
        title,
        body: "Opened from AnvilGit v3.0 PRs & Actions workbench.",
        state: "open",
        merge_method: mergeMethod,
        source_branch: newPrSource.trim() || "feat/patch",
        target_branch: "main",
        head_sha: "9fea59abfb70bef9c426087dbe2cb2ff919ff8e2",
        base_sha: "d2b4ea8a9dfe76c767bfd53b7e7d90b7cae7c5dc",
        merge_commit_sha: "",
        is_draft: false,
        is_locked: false,
        is_cross_fork: false,
        review_decision: "pending",
        required_approvals: 1,
        approval_count: 0,
        change_requests_count: 0,
        comment_count: 0,
        additions: 48,
        deletions: 6,
        changed_files_count: 2,
        labels_json: ["v3.0"],
        requested_reviewers_json: ["elena.rostova"],
        approvers_json: [],
        reviews_json: [],
        status_checks_json: [{ name: "ruff-check", conclusion: "success" }, { name: "pytest-unit", conclusion: "success" }],
        auto_merge_enabled: false,
        auto_merge_method: mergeMethod,
        merged_at: null,
        closed_at: null,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      onPatchSnapshot((prev) => ({ ...prev, pullRequests: [created, ...prev.pullRequests] }));
      setSelectedPrId(created.id);
      setNewPrTitle("");
      setPrModalOpen(false);
      onToast(`Opened ${created.pr_code}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "PR creation failed", "error");
    }
  };

  const handleTestActionUrl = async (preset?: string) => {
    const candidate = (preset ?? actionUrlProbe).trim();
    setActionUrlProbe(candidate);
    const local = clientCheckSsrfUrl(candidate);
    setActionUrlStatus({ code: local.statusCode, msg: local.threatClass });
    if (snapshot.mode === "live") {
      try {
        await anvilApi.validateActionUrl(candidate);
      } catch (err) {
        if (err instanceof ApiError && err.status === 400) {
          setActionUrlStatus({ code: 400, msg: err.detail });
          onAppendLog("audit", "err", `ACTION_SSRF 400 blocked ${candidate}`);
        }
        return;
      }
    }
    onAppendLog("ci", local.allowed ? "ok" : "err", `ACTION_URL ${local.statusCode} ${candidate}`);
  };

  const handleDryRunAction = async () => {
    if (compiledWf.ssrfErrors.length > 0) {
      onToast(t(locale, "prs.ssrfBlocked"), "error");
      return;
    }
    try {
      const wfId = selectedWfId || snapshot.actionWorkflows[0]?.id || "";
      const fails = failJobInput.split(",").map((x) => x.trim()).filter(Boolean);
      if (snapshot.mode === "live") {
        await anvilApi.dryRunActionWorkflow({ raw_yaml: wfYamlDraft, event_name: dryRunEvent, fail_job_ids: fails });
      }
      const results = compiledWf.jobs.map((j) => ({
        job_id: j.jobId,
        conclusion: fails.includes(j.jobId) ? "failure" : "success",
      }));
      const failedAny = results.some((r) => r.conclusion === "failure");
      const nextRun = {
        id: crypto.randomUUID(),
        org_id: snapshot.organizations[0]?.id ?? "",
        repo_id: selectedRepoId || snapshot.repositories[0]?.id || "",
        workflow_id: wfId,
        triggered_by_id: null,
        linked_pr_id: activePr?.id ?? null,
        linked_pipeline_run_id: null,
        run_number: snapshot.actionRuns.length + 1,
        run_code: `GRN-${String(snapshot.actionRuns.length + 1).padStart(4, "0")}`,
        event_name: dryRunEvent,
        head_branch: "main",
        head_sha: "1a637eab423e703611a950db2fd1923a890dc25c",
        status: "completed" as const,
        conclusion: failedAny ? ("failure" as const) : ("success" as const),
        is_dry_run: true,
        inputs_json: {},
        matrix_plan_json: [],
        job_results_json: results,
        artifacts_json: [],
        logs_excerpt: `Dry-run ${compiledWf.totalVariants} matrix variant(s) conclusion=${failedAny ? "failure" : "success"}`,
        duration_seconds: 18.4,
        attempt_number: 1,
        started_at: new Date().toISOString(),
        completed_at: new Date().toISOString(),
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      onPatchSnapshot((prev) => ({ ...prev, actionRuns: [nextRun, ...prev.actionRuns] }));
      onAppendLog("ci", failedAny ? "warn" : "ok", `GHA_DRY_RUN ${nextRun.run_code} ${nextRun.conclusion}`);
      onToast(`Dry-run ${nextRun.run_code}: ${nextRun.conclusion.toUpperCase()}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Dry-run rejected (SSRF 400)", "error");
    }
  };

  const handleCreateRelease = async () => {
    const tag = newRelTag.trim();
    const match = SEMVER_RE.exec(tag);
    if (!match) {
      onToast("Release tag must follow SemVer (e.g. v3.0.0)", "error");
      return;
    }
    try {
      const repoId = assertUuid(selectedRepoId || snapshot.repositories[0]?.id, "repo_id");
      if (snapshot.mode === "live") {
        await anvilApi.createRelease({ repo_id: repoId, tag_name: tag, name: newRelName.trim() || tag, is_draft: true, is_prerelease: newRelPre });
      }
      const rel: ReleaseRecordDto = {
        id: crypto.randomUUID(),
        org_id: snapshot.organizations[0]?.id ?? "",
        repo_id: repoId,
        tag_id: null,
        author_id: null,
        release_code: `REL-${String(snapshot.releases.length + 1).padStart(4, "0")}`,
        tag_name: tag,
        target_commitish: "main",
        name: newRelName.trim() || `Release ${tag}`,
        body_markdown: `## Release ${tag}\n- Packaged via AnvilGit v3.0 UI`,
        semver_major: Number(match[1]),
        semver_minor: Number(match[2]),
        semver_patch: Number(match[3]),
        semver_prerelease: match[4] ?? "",
        status: newRelPre ? "prerelease" : "draft",
        is_draft: !newRelPre,
        is_prerelease: newRelPre,
        is_latest: false,
        assets_json: [],
        checksum_manifest_sha256: "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        sbom_uri: `oci://registry.anvilgit.internal/sbom/anvilgit:${tag}.spdx.json`,
        download_count: 0,
        published_at: null,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      onPatchSnapshot((prev) => ({ ...prev, releases: [rel, ...prev.releases] }));
      setRelModalOpen(false);
      onToast(`Created ${rel.release_code} (${tag})`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Release creation failed", "error");
    }
  };

  const handlePublishRelease = async (rel: ReleaseRecordDto) => {
    try {
      const id = assertUuid(rel.id, "release_id");
      if (snapshot.mode === "live") await anvilApi.publishRelease(id);
      onPatchSnapshot((prev) => ({
        ...prev,
        releases: prev.releases.map((r) =>
          r.id === id ? { ...r, status: "published", is_draft: false, is_latest: true, published_at: new Date().toISOString() } : { ...r, is_latest: false },
        ),
      }));
      onToast(`Published ${rel.tag_name}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Publish failed", "error");
    }
  };

  const handleReplyDiscussion = async (markAnswer: boolean) => {
    if (!activeDisc || !replyDraft.trim()) return;
    try {
      const id = assertUuid(activeDisc.id, "discussion_id");
      if (snapshot.mode === "live") {
        await anvilApi.addDiscussionReply(id, { author_label: "vanceshelby", body: replyDraft.trim(), mark_as_answer: markAnswer });
      }
      onPatchSnapshot((prev) => ({
        ...prev,
        discussions: prev.discussions.map((d) =>
          d.id !== id
            ? d
            : {
                ...d,
                is_answered: d.is_answered || markAnswer,
                state: markAnswer ? "answered" : d.state,
                answer_body: markAnswer ? replyDraft.trim() : d.answer_body,
                comment_count: d.comment_count + 1,
                replies_json: [
                  ...d.replies_json,
                  { reply_id: `rep-${Date.now()}`, author: "vanceshelby", body: replyDraft.trim(), is_answer: markAnswer, created_at: new Date().toISOString() },
                ],
              },
        ),
      }));
      setReplyDraft("");
      onToast(markAnswer ? "Marked reply as accepted answer" : "Reply posted");
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Reply failed", "error");
    }
  };

  const handleUpvoteDiscussion = async (discId: string) => {
    try {
      const safeId = assertUuid(discId, "discussion_id");
      if (snapshot.mode === "live") await anvilApi.upvoteDiscussion(safeId);
      onPatchSnapshot((prev) => ({
        ...prev,
        discussions: prev.discussions.map((d) => (d.id === safeId ? { ...d, upvote_count: d.upvote_count + 1 } : d)),
      }));
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Upvote failed", "error");
    }
  };

  const handleCreateDiscussion = async () => {
    const title = newDiscTitle.trim();
    if (!title) return;
    try {
      const repoId = assertUuid(selectedRepoId || snapshot.repositories[0]?.id, "repo_id");
      if (snapshot.mode === "live") {
        await anvilApi.createDiscussion({ repo_id: repoId, category: newDiscCat, title });
      }
      const nextNum = Math.max(0, ...snapshot.discussions.map((d) => d.discussion_number)) + 1;
      const created = {
        id: crypto.randomUUID(),
        org_id: snapshot.organizations[0]?.id ?? "",
        repo_id: repoId,
        author_id: null,
        answered_by_id: null,
        linked_pr_id: null,
        linked_issue_id: null,
        discussion_number: nextNum,
        discussion_code: `DSC-${String(nextNum).padStart(4, "0")}`,
        category: newDiscCat,
        title,
        body_markdown: `Community thread created in ${newDiscCat}.`,
        state: "open" as const,
        is_pinned: false,
        is_locked: false,
        is_answered: false,
        answer_body: "",
        upvote_count: 1,
        comment_count: 0,
        labels_json: [newDiscCat],
        replies_json: [],
        answered_at: null,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      onPatchSnapshot((prev) => ({ ...prev, discussions: [created, ...prev.discussions] }));
      setSelectedDiscId(created.id);
      setNewDiscTitle("");
      setDiscModalOpen(false);
      onToast(`Opened ${created.discussion_code}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Discussion create failed", "error");
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", flex: 1, minHeight: 0, width: "100%" }}>
      <div className="ag-pane-head" style={{ flexWrap: "wrap", gap: 8 }}>
        <span className="ag-pane-title"><GitPullRequest size={13} aria-hidden="true" />{t(locale, "prs.title")}</span>
        <div className="ag-chip-row" role="tablist" aria-label="Pull requests and community sections">
          {(
            [
              ["prs", t(locale, "prs.tabPrs"), <GitPullRequest key="i" size={12} />],
              ["actions", t(locale, "prs.tabActions"), <Workflow key="i" size={12} />],
              ["releases", t(locale, "prs.tabReleases"), <Tag key="i" size={12} />],
              ["discussions", t(locale, "prs.tabDiscussions"), <MessageSquare key="i" size={12} />],
            ] as const
          ).map(([id, label, icon]) => (
            <button key={id} type="button" role="tab" aria-selected={subTab === id} data-testid={`prs-subtab-${id}`} className={`ag-chip${subTab === id ? " active" : ""}`} onClick={() => setSubTab(id)}>
              <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>{icon}{label}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="ag-scroll-pad">
        <div className="ag-kpi-grid">
          <div className="ag-kpi-card"><div className="ag-kpi-label">Pull Requests</div><div className="ag-kpi-val mono">{snapshot.pullRequests.filter((p) => p.state !== "merged" && p.state !== "closed").length}<span style={{ fontSize: 12, color: "var(--ink-muted)" }}> open</span></div></div>
          <div className="ag-kpi-card"><div className="ag-kpi-label">Workflows / Matrix</div><div className="ag-kpi-val mono">{snapshot.actionWorkflows.length}<span style={{ fontSize: 12, color: "var(--accent-cobalt)" }}> ({compiledWf.totalVariants}x)</span></div></div>
          <div className="ag-kpi-card"><div className="ag-kpi-label">Published Releases</div><div className="ag-kpi-val mono">{snapshot.releases.filter((r) => r.status === "published").length}</div></div>
          <div className="ag-kpi-card"><div className="ag-kpi-label">Answered Threads</div><div className="ag-kpi-val mono" style={{ color: "var(--status-teal)" }}>{snapshot.discussions.filter((d) => d.is_answered).length}/{snapshot.discussions.length}</div></div>
        </div>
        {subTab === "prs" && (
          <div style={{ display: "grid", gridTemplateColumns: "minmax(270px, 360px) 1fr", gap: 12 }} data-testid="prs-panel-prs">
            <div className="ag-card">
              <div className="ag-card-head">
                <select className="ag-select" aria-label="Filter PR state" value={prStateFilter} onChange={(e) => setPrStateFilter(e.target.value)}>
                  <option value="all">All states</option><option value="approved">Approved</option><option value="changes_requested">Changes Req</option><option value="draft">Draft</option><option value="merged">Merged</option>
                </select>
                <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="open-pr-modal-btn" onClick={() => setPrModalOpen(true)}><Plus size={11} /> {t(locale, "prs.newPr")}</button>
              </div>
              <div>
                {filteredPrs.map((pr) => (
                  <div key={pr.id} role="button" tabIndex={0} data-testid={`pr-row-${pr.pr_code}`} className={`ag-list-row${activePr?.id === pr.id ? " selected" : ""}`} onClick={() => setSelectedPrId(pr.id)} onKeyDown={(e) => { if (e.key === "Enter") setSelectedPrId(pr.id); }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}><strong className="mono">{pr.pr_code}</strong><span className={pillClass(statusTone(pr.state))}>{statusLabel(locale, "pr_state", pr.state)}</span></div>
                    <div style={{ fontSize: 11.5, fontWeight: 600 }}>{pr.title}</div>
                    <div className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)" }}>{pr.source_branch} → {pr.target_branch} · +{pr.additions}/-{pr.deletions}</div>
                  </div>
                ))}
              </div>
            </div>
            <div className="ag-card">
              {activePr ? (
                <>
                  <div className="ag-card-head">
                    <div><strong className="mono">{activePr.pr_code}</strong> · {activePr.title}</div>
                    <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                      <button type="button" className="ag-btn ag-btn-sm" onClick={() => onNavigate("trails")}><ExternalLink size={11} /> {t(locale, "prs.openTrail")} {linkedTrail ? `(${linkedTrail.trail_code})` : ""}</button>
                      <button type="button" className="ag-btn ag-btn-sm" onClick={() => onNavigate("gitlab")}><ExternalLink size={11} /> {t(locale, "prs.openQueue")} {linkedCar ? `(${linkedCar.car_code})` : ""}</button>
                    </div>
                  </div>
                  <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    {quorumStatus.blockedByTamper && <div className="ag-alert-banner" data-testid="pr-quorum-blocked-banner"><span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}><ShieldAlert size={14} /> Review quorum blocked: {linkedTrail?.tamper_count ?? 0} Trail tamper finding(s) or active change request.</span></div>}
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                      <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                        <span className={pillClass(quorumStatus.met ? "teal" : "amber")} data-testid="pr-quorum-badge">Approvals {activePr.approval_count}/{activePr.required_approvals} · {quorumStatus.met ? "READY" : "GATED"}</span>
                        {activePr.status_checks_json.map((chk) => <span key={chk.name} className={pillClass(statusTone(chk.conclusion))}>{chk.name}: {chk.conclusion}</span>)}
                      </div>
                      <span className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)" }}>head {formatShortSha(activePr.head_sha)}</span>
                    </div>
                    <div className="ag-code-box" style={{ fontSize: 11.25 }}>{activePr.body}</div>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                      <input className="ag-input" style={{ flex: 1, minWidth: 160 }} placeholder="Add review note…" value={reviewBody} onChange={(e) => setReviewBody(e.target.value)} />
                      <button type="button" className="ag-btn ag-btn-sm ag-btn-teal" data-testid="pr-approve-btn" onClick={() => void handleReviewAction("approved")}><CheckCircle2 size={11} /> {t(locale, "prs.approve")}</button>
                      <button type="button" className="ag-btn ag-btn-sm ag-btn-danger" data-testid="pr-req-changes-btn" onClick={() => void handleReviewAction("changes_requested")}>{t(locale, "prs.requestChanges")}</button>
                    </div>
                    <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                      <select className="ag-select mono" aria-label="Merge method" value={mergeMethod} onChange={(e) => setMergeMethod(e.target.value as PrMergeMethod)}>
                        <option value="merge_train">merge_train</option><option value="squash">squash</option><option value="merge_commit">merge_commit</option><option value="rebase">rebase</option>
                      </select>
                      <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="pr-merge-btn" disabled={!quorumStatus.met || activePr.state === "merged"} onClick={() => void handleMergePr()}><GitMerge size={11} /> {activePr.state === "merged" ? "Merged" : t(locale, "prs.mergeBtn")}</button>
                    </div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
                      {activePr.reviews_json.map((r, idx) => <div key={idx} style={{ padding: "6px 9px", background: "var(--bg-code-muted)", borderRadius: 5, fontSize: 11.25 }}><strong>{r.reviewer}</strong> <span className={pillClass(statusTone(r.state))}>{r.state}</span> · {r.body}</div>)}
                    </div>
                  </div>
                </>
              ) : <div className="ag-card-body">{t(locale, "common.empty")}</div>}
            </div>
          </div>
        )}
        {subTab === "actions" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }} data-testid="prs-panel-actions">
            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700 }}>Actions Remote URL SSRF Guard</span>
                <span className={pillClass(actionUrlStatus.code === 400 ? "crimson" : "teal")} data-testid="action-ssrf-badge">HTTP {actionUrlStatus.code} · {actionUrlStatus.msg}</span>
              </div>
              <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <input className="ag-input mono" data-testid="action-ssrf-input" style={{ flex: 1, minWidth: 220 }} value={actionUrlProbe} onChange={(e) => setActionUrlProbe(e.target.value)} />
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="action-ssrf-btn" onClick={() => void handleTestActionUrl()}><ShieldAlert size={11} /> Check URL</button>
                </div>
                <div className="ag-chip-row">{ACTION_SSRF_PRESETS.map((u) => <button key={u} type="button" className="ag-chip mono" onClick={() => void handleTestActionUrl(u)}>{u.replace(/^https?:\/\//, "").slice(0, 28)}</button>)}</div>
              </div>
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(310px, 1fr))", gap: 12 }}>
              <div className="ag-card">
                <div className="ag-card-head">
                  <select className="ag-select mono" aria-label="Select workflow" value={selectedWfId} onChange={(e) => { const wf = snapshot.actionWorkflows.find((w) => w.id === e.target.value); setSelectedWfId(e.target.value); if (wf) setWfYamlDraft(wf.raw_yaml); }}>
                    {snapshot.actionWorkflows.map((wf) => <option key={wf.id} value={wf.id}>{wf.workflow_code} · {wf.file_path}</option>)}
                  </select>
                  <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="gha-dry-run-btn" onClick={() => void handleDryRunAction()}><Play size={11} /> {t(locale, "prs.dryRun")}</button>
                </div>
                <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 7 }}>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    <select className="ag-select mono" aria-label="Trigger event" value={dryRunEvent} onChange={(e) => setDryRunEvent(e.target.value)}><option value="push">push</option><option value="pull_request">pull_request</option><option value="workflow_dispatch">workflow_dispatch</option></select>
                    <input className="ag-input mono" placeholder="Inject fail job_id…" value={failJobInput} onChange={(e) => setFailJobInput(e.target.value)} style={{ flex: 1 }} />
                  </div>
                  <textarea className="ag-textarea mono" data-testid="gha-yaml-editor" rows={13} style={{ width: "100%", fontSize: 11.25 }} value={wfYamlDraft} onChange={(e) => setWfYamlDraft(e.target.value)} />
                </div>
              </div>
              <div className="ag-card">
                <div className="ag-card-head"><span style={{ fontWeight: 700 }}>Compiled Matrix & Run History</span><span className={pillClass(compiledWf.ssrfErrors.length > 0 || compiledWf.cycleDetected ? "crimson" : "teal")}>{compiledWf.totalVariants} variants</span></div>
                <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {compiledWf.ssrfErrors.map((err) => <div key={err} className="ag-alert-banner">{err}</div>)}
                  <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>{compiledWf.jobs.map((j) => <span key={j.jobId} className={pillClass("cobalt")}>{j.jobId} ×{j.matrixCount} ({j.runsOn})</span>)}</div>
                  <div className="ag-table-wrap">
                    <table className="ag-tbl" data-testid="gha-runs-table">
                      <thead><tr><th>Run</th><th>Event</th><th>Conclusion</th><th>Logs</th></tr></thead>
                      <tbody>
                        {snapshot.actionRuns.map((run) => (
                          <tr key={run.id}><td className="mono">{run.run_code}</td><td className="mono">{run.event_name}</td><td><span className={pillClass(statusTone(run.conclusion))}>{statusLabel(locale, "gha_run_conclusion", run.conclusion)}</span></td><td style={{ fontSize: 11 }}>{run.logs_excerpt}</td></tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}
        {subTab === "releases" && (
          <div className="ag-card" data-testid="prs-panel-releases">
            <div className="ag-card-head"><span style={{ fontWeight: 700 }}>SemVer Releases & Checksum Manifests</span><button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="open-release-modal-btn" onClick={() => setRelModalOpen(true)}><Plus size={11} /> {t(locale, "prs.newRelease")}</button></div>
            <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {snapshot.releases.map((rel) => (
                <div key={rel.id} className="ag-card" style={{ padding: 11, display: "flex", flexDirection: "column", gap: 6 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
                    <div><strong className="mono">{rel.tag_name}</strong> · {rel.name} {rel.is_latest && <span className={pillClass("teal")}>LATEST</span>}<span className={pillClass(statusTone(rel.status))} style={{ marginLeft: 5 }}>{statusLabel(locale, "release_status", rel.status)}</span></div>
                    <div style={{ display: "flex", gap: 6, alignItems: "center" }}><span className="mono" style={{ fontSize: 11 }}>{rel.download_count} pulls</span>{rel.is_draft && <button type="button" className="ag-btn ag-btn-sm ag-btn-teal" onClick={() => void handlePublishRelease(rel)}>{t(locale, "prs.publishRelease")}</button>}</div>
                  </div>
                  <div className="ag-code-box" style={{ fontSize: 11 }}>{rel.body_markdown}</div>
                  <div className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)" }}>SHA256SUMS: {rel.checksum_manifest_sha256.slice(0, 24)}… · SBOM: {rel.sbom_uri}</div>
                </div>
              ))}
            </div>
          </div>
        )}
        {subTab === "discussions" && (
          <div style={{ display: "grid", gridTemplateColumns: "minmax(260px, 340px) 1fr", gap: 12 }} data-testid="prs-panel-discussions">
            <div className="ag-card">
              <div className="ag-card-head">
                <select className="ag-select" aria-label="Filter discussion category" value={discCatFilter} onChange={(e) => setDiscCatFilter(e.target.value)}>
                  <option value="all">All categories</option><option value="q_and_a">Q&A</option><option value="rfc">RFC</option><option value="agent_evals">Agent Evals</option><option value="announcements">Announcements</option>
                </select>
                <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" onClick={() => setDiscModalOpen(true)}><Plus size={11} /> {t(locale, "prs.newDiscussion")}</button>
              </div>
              <div>
                {filteredDiscs.map((d) => (
                  <div key={d.id} role="button" tabIndex={0} className={`ag-list-row${activeDisc?.id === d.id ? " selected" : ""}`} onClick={() => setSelectedDiscId(d.id)} onKeyDown={(e) => { if (e.key === "Enter") setSelectedDiscId(d.id); }}>
                    <div style={{ display: "flex", justifyContent: "space-between" }}><strong className="mono">{d.discussion_code}</strong><span className={pillClass(statusTone(d.state))}>{statusLabel(locale, "discussion_state", d.state)}</span></div>
                    <div style={{ fontSize: 11.5, fontWeight: 600 }}>{d.title}</div>
                    <div className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)" }}>{d.category} · ▲{d.upvote_count} · {d.comment_count} replies</div>
                  </div>
                ))}
              </div>
            </div>
            <div className="ag-card">
              {activeDisc && (
                <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 9 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}><strong>{activeDisc.title}</strong><button type="button" className="ag-btn ag-btn-sm" onClick={() => void handleUpvoteDiscussion(activeDisc.id)}><ThumbsUp size={11} /> {activeDisc.upvote_count}</button></div>
                  <div className="ag-code-box">{activeDisc.body_markdown}</div>
                  {activeDisc.replies_json.map((rep) => (
                    <div key={rep.reply_id} style={{ padding: 8, background: rep.is_answer ? "var(--status-teal-soft)" : "var(--bg-code-muted)", borderRadius: 6, border: rep.is_answer ? "1px solid var(--status-teal-line)" : "1px solid var(--border-subtle)" }}>
                      <div style={{ fontSize: 10.5, fontWeight: 700, marginBottom: 3 }}>{rep.author} {rep.is_answer && <span className={pillClass("teal")}>ACCEPTED ANSWER</span>}</div>
                      <div style={{ fontSize: 11.5 }}>{rep.body}</div>
                    </div>
                  ))}
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    <input className="ag-input" style={{ flex: 1, minWidth: 160 }} placeholder="Write a reply…" value={replyDraft} onChange={(e) => setReplyDraft(e.target.value)} />
                    <button type="button" className="ag-btn ag-btn-sm" onClick={() => void handleReplyDiscussion(false)}>Reply</button>
                    <button type="button" className="ag-btn ag-btn-sm ag-btn-teal" onClick={() => void handleReplyDiscussion(true)}>{t(locale, "prs.markAnswer")}</button>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
      {prModalOpen && (
        <div className="ag-modal-backdrop" role="dialog" aria-modal="true" aria-label="New pull request" onClick={() => setPrModalOpen(false)}>
          <div className="ag-palette" onClick={(e) => e.stopPropagation()}>
            <div className="ag-pane-head"><span className="ag-pane-title">Create Pull Request</span><button type="button" className="ag-btn ag-btn-sm" onClick={() => setPrModalOpen(false)}><X size={12} /></button></div>
            <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 8 }}>
              <input className="ag-input" placeholder="Pull request title" value={newPrTitle} onChange={(e) => setNewPrTitle(e.target.value)} />
              <input className="ag-input mono" placeholder="Source branch" value={newPrSource} onChange={(e) => setNewPrSource(e.target.value)} />
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}><button type="button" className="ag-btn ag-btn-sm" onClick={() => setPrModalOpen(false)}>{t(locale, "common.close")}</button><button type="button" className="ag-btn ag-btn-sm ag-btn-primary" onClick={() => void handleCreatePr()}>Open PR</button></div>
            </div>
          </div>
        </div>
      )}
      {relModalOpen && (
        <div className="ag-modal-backdrop" role="dialog" aria-modal="true" aria-label="Draft release" onClick={() => setRelModalOpen(false)}>
          <div className="ag-palette" onClick={(e) => e.stopPropagation()}>
            <div className="ag-pane-head"><span className="ag-pane-title">Draft SemVer Release</span><button type="button" className="ag-btn ag-btn-sm" onClick={() => setRelModalOpen(false)}><X size={12} /></button></div>
            <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 8 }}>
              <input className="ag-input mono" placeholder="v3.0.0" value={newRelTag} onChange={(e) => setNewRelTag(e.target.value)} />
              <input className="ag-input" placeholder="Release title" value={newRelName} onChange={(e) => setNewRelName(e.target.value)} />
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 11.5 }}><input type="checkbox" checked={newRelPre} onChange={(e) => setNewRelPre(e.target.checked)} /> Mark as prerelease</label>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}><button type="button" className="ag-btn ag-btn-sm" onClick={() => setRelModalOpen(false)}>{t(locale, "common.close")}</button><button type="button" className="ag-btn ag-btn-sm ag-btn-primary" onClick={() => void handleCreateRelease()}>Create</button></div>
            </div>
          </div>
        </div>
      )}
      {discModalOpen && (
        <div className="ag-modal-backdrop" role="dialog" aria-modal="true" aria-label="New discussion" onClick={() => setDiscModalOpen(false)}>
          <div className="ag-palette" onClick={(e) => e.stopPropagation()}>
            <div className="ag-pane-head"><span className="ag-pane-title">Start Discussion</span><button type="button" className="ag-btn ag-btn-sm" onClick={() => setDiscModalOpen(false)}><X size={12} /></button></div>
            <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 8 }}>
              <input className="ag-input" placeholder="Discussion title" value={newDiscTitle} onChange={(e) => setNewDiscTitle(e.target.value)} />
              <select className="ag-select" value={newDiscCat} onChange={(e) => setNewDiscCat(e.target.value as DiscussionCategory)}><option value="q_and_a">Q&A</option><option value="rfc">RFC</option><option value="agent_evals">Agent Evals</option><option value="ideas">Ideas</option></select>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}><button type="button" className="ag-btn ag-btn-sm" onClick={() => setDiscModalOpen(false)}>{t(locale, "common.close")}</button><button type="button" className="ag-btn ag-btn-sm ag-btn-primary" onClick={() => void handleCreateDiscussion()}>Post</button></div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
