export type Locale = "en" | "vi";
export type WorkbenchMode =
  | "explore"
  | "code"
  | "prs"
  | "trails"
  | "queue"
  | "lfs"
  | "ci"
  | "gitlab"
  | "security";
export type StatusTone = "teal" | "amber" | "crimson" | "cobalt" | "neutral";

const EN_DICT = {
  "brand.name": "AnvilGit",
  "brand.tagline": "Open-Source GitHub for AI Agents",
  "nav.explore": "Explore & AI Hub",
  "nav.trails": "Trails",
  "nav.queue": "Queue & Stacks",
  "nav.code": "Code & Memory",
  "nav.prs": "PRs & Actions",
  "nav.lfs": "LFS & SSH",
  "nav.ci": "CI & Registry",
  "nav.security": "MCP & Security",
  "nav.gitlab": "GitLab & Duo",
  "omni.searchPlaceholder": "Search trails, SHAs…",
  "omni.live": "Live API",
  "omni.fallback": "Local Snapshot",
  "omni.agentsActive": "{count} agents active",
  "omni.shortcuts": "Shortcuts",
  "dock.ci": "CI Stream",
  "dock.mcp": "MCP Trace",
  "dock.git": "Git Smart HTTP",
  "dock.audit": "Audit Chain",
  "dock.expand": "Expand Dock",
  "dock.collapse": "Collapse Dock",
  "dock.chainOk": "chain verified",
  "dock.chainBad": "chain broken",
  "common.all": "All",
  "common.loading": "Loading workspace…",
  "common.retry": "Retry",
  "common.close": "Close",
  "common.copy": "Copy",
  "common.copied": "Copied",
  "common.exportCsv": "Export CSV",
  "common.list": "List",
  "common.inspector": "Inspector",
  "common.empty": "No matching records",
  "common.refresh": "Refresh",
  "common.filterPlaceholder": "Filter by code, branch, path, SHA…",
  "common.tokenLabel": "Optional Bearer Token / API Key (session only)",
  "common.saveToken": "Apply Key",
  "common.clearToken": "Clear",
  "palette.title": "AnvilGit Command Palette",
  "palette.placeholder": "Jump to trail, stack, commit, MCP tool, or view…",
  "palette.noResults": "No matching commands or records",
  "trails.paneTitle": "Agent Trails",
  "trails.sortRisk": "Risk",
  "trails.sortScore": "Score",
  "trails.sortRecent": "Recent",
  "trails.chipAll": "All",
  "trails.chipTamper": "Tamper",
  "trails.chipRadius": "High Radius",
  "trails.chipReady": "Ready",
  "trails.kpiEval": "Eval Rubric Score",
  "trails.kpiIntegrity": "Assertion Integrity",
  "trails.kpiRadius": "Edit Radius",
  "trails.kpiSlop": "AST Slop Score",
  "trails.returnAgent": "Return to Agent",
  "trails.grantWaiver": "Grant Waiver…",
  "trails.enqueueMerge": "Enqueue Merge",
  "trails.runGate": "Re-evaluate Gate",
  "trails.openDrawer": "Gate Drawer",
  "trails.drawerTitle": "Trail Gate Checks",
  "trails.tamperBanner": "Assertion Tampering Gate BLOCKED: {count} findings require remediation or approved waiver.",
  "trails.waiverTitle": "Request Review Waiver",
  "trails.waiverJustification": "Justification (min 12 chars)",
  "trails.waiverSubmit": "Submit Waiver",
  "trails.approveWaiver": "Approve",
  "trails.resolveFinding": "Resolve",
  "trails.commentsTitle": "Inline Review Notes",
  "trails.collateralTitle": "Collateral Edit Radius",
  "trails.rubricTitle": "Agent Eval Axes",
  "trails.jumpTamper": "Next Tamper",
  "trails.noDiff": "No diff payload attached to this trail.",
  "queue.paneTitle": "Stacked Diffs (jj change_id)",
  "queue.depthCap": "Depth Cap <= 5",
  "queue.simulate": "Simulate Batch",
  "queue.rebase": "Cascade Rebase",
  "queue.enqueueStack": "Enqueue Stack",
  "queue.bisectTitle": "Speculative Batch Binary Bisection Tree",
  "queue.laneTitle": "Active Merge Queue Lane",
  "queue.conflictsTitle": "Merge Conflict Preview",
  "queue.eject": "Eject",
  "queue.ejectCulprit": "Eject Culprit",
  "queue.kpiThroughput": "Queue Throughput",
  "queue.kpiLandTime": "Avg Land Time",
  "queue.kpiSavings": "Bisect Savings",
  "queue.kpiAutoHeal": "Conflict Auto-Heal",
  "queue.changeIdsTitle": "Change-Id Lineage",
  "code.treeTitle": "Repository Tree",
  "code.memTitle": "Agent Memory Graph",
  "code.worktreesTitle": "Isolated Agent Worktrees",
  "code.commitsTitle": "Commit Log & Change-Ids",
  "code.tagsTitle": "Release Tags",
  "code.smartHttpBadge": "Smart HTTP Bare Repo",
  "code.promptDigest": "Prompt Digest",
  "code.traceTitle": "Provenance Edges",
  "code.pktPreview": "pkt-line v2 Frame",
  "ci.paneTitle": "Pipeline Runs (DAG)",
  "ci.dagTitle": "DAG Stage Graph",
  "ci.runnersTitle": "Ephemeral Runner Fleet",
  "ci.jobsTitle": "Stage Jobs & Excerpts",
  "ci.registryTitle": "Integrated Package Registry",
  "ci.artifactsTitle": "Signed Build Artifacts",
  "ci.retryRun": "Retry Run",
  "ci.policyLabel": "Selective Policy",
  "ci.cycleWarn": "DAG cycle detected",
  "ci.dagHealthy": "Acyclic DAG verified",
  "sec.paneTitle": "Native MCP Tool Registry",
  "sec.inspectorTitle": "MCP Invocation Inspector",
  "sec.responseTitle": "Live Response",
  "sec.invokeBtn": "Invoke Tool",
  "sec.ssrfTitle": "SSRF-Hardened URL Guard Test",
  "sec.validateUrl": "Validate URL",
  "sec.mirrorsTitle": "Bidirectional Mirrors & Branch Protection",
  "sec.syncNow": "Sync Now",
  "sec.secretsTitle": "Secret Scan Findings",
  "sec.webhooksTitle": "HMAC Webhooks & Deliveries",
  "sec.auditTitle": "Immutable SHA-256 Audit Chain",
  "sec.verifyChain": "Verify Chain",
  "sec.exportAudit": "Export Audit CSV",
  "gitlab.title": "GitLab & Duo Suite",
  "gitlab.tabBoards": "Issue Boards & Epics",
  "gitlab.tabCi": ".gitlab-ci.yml Compiler",
  "gitlab.tabTrains": "Merge Trains",
  "gitlab.tabKnowledge": "Wiki, Snippets & Registry",
  "gitlab.tabDuo": "Duo Agent Flows",
  "gitlab.wipWarning": "WIP cap exceeded on {col}: {count}/{limit}. Enable override to move.",
  "gitlab.ssrfTester": "SSRF Remote include: Guard Tester",
  "gitlab.compileBtn": "Lint & Compile DAG",
  "gitlab.cascadePreview": "Cascade Rebase Preview",
  "gitlab.ejectCar": "Eject & Cascade",
  "gitlab.advanceTrain": "Advance Train",
  "gitlab.canonicalRedirect": "Redirected alias '{alias}' -> canonical slug '{canonical}'.",
  "gitlab.advanceFlow": "Advance Stage",
  "gitlab.rollbackFlow": "Rollback Checkpoint",
  "gitlab.budgetCap": "Circuit-Breaker Budget Caps",
  "explore.title": "Explore & AI Hub",
  "explore.tabTrending": "Explore & Trending",
  "explore.tabCards": "Agent Card Grader",
  "explore.tabLeaderboard": "Eval Leaderboard",
  "explore.tabSearch": "Semantic AST Search",
  "explore.starRepo": "Star",
  "explore.unstarRepo": "Starred",
  "explore.forkRepo": "Fork",
  "explore.velocityLabel": "Star Velocity",
  "explore.gradeCard": "Grade Card",
  "explore.submitEval": "Submit Run",
  "explore.searchBtn": "Search AST",
  "explore.redosBlocked": "ReDoS 400 blocked unsafe regex pattern",
  "prs.title": "Pull Requests, Actions & Community",
  "prs.tabPrs": "Pull Requests",
  "prs.tabActions": "Actions Workflows",
  "prs.tabReleases": "Releases",
  "prs.tabDiscussions": "Discussions",
  "prs.newPr": "New PR",
  "prs.approve": "Approve",
  "prs.requestChanges": "Request Changes",
  "prs.mergeBtn": "Merge PR",
  "prs.openTrail": "Open Trail",
  "prs.openQueue": "Open Merge Train",
  "prs.dryRun": "Run Dry-Run",
  "prs.ssrfBlocked": "SSRF 400 blocked remote action/webhook URL",
  "prs.newRelease": "Draft Release",
  "prs.publishRelease": "Publish",
  "prs.newDiscussion": "New Discussion",
  "prs.markAnswer": "Mark Answer",
  "lfs.title": "Git LFS, File Locks & SSH Access",
  "lfs.tabLfs": "LFS Objects & Pointers",
  "lfs.tabLocks": "File Locks FSM",
  "lfs.tabSsh": "SSH Keys",
  "lfs.tabClone": "Clone Switcher",
  "lfs.registerObj": "Register Object",
  "lfs.verifySha": "Verify SHA-256",
  "lfs.acquireLock": "Acquire Lock",
  "lfs.releaseLock": "Release",
  "lfs.forceUnlock": "Force Unlock",
  "lfs.addSshKey": "Add SSH Key",
  "lfs.revokeKey": "Revoke",
  "lfs.cloneHttps": "HTTPS Smart HTTP",
  "lfs.cloneSsh": "SSH (git@anvilgit)",
  "lfs.cloneCli": "AnvilGit CLI",
} as const;

export type TranslationKey = keyof typeof EN_DICT;

const VI_DICT: Record<TranslationKey, string> = {
  "brand.name": "AnvilGit",
  "brand.tagline": "GitHub mã nguồn mở cho AI Agent",
  "nav.explore": "Khám phá & AI Hub",
  "nav.trails": "Trails",
  "nav.queue": "Hàng đợi & Stack",
  "nav.code": "Mã nguồn & Bộ nhớ",
  "nav.prs": "PR & Actions",
  "nav.lfs": "LFS & SSH",
  "nav.ci": "CI & Registry",
  "nav.security": "MCP & Bảo mật",
  "nav.gitlab": "GitLab & Duo",
  "omni.searchPlaceholder": "Tìm trail, SHA…",
  "omni.live": "API Trực tiếp",
  "omni.fallback": "Dữ liệu cục bộ",
  "omni.agentsActive": "{count} agent hoạt động",
  "omni.shortcuts": "Phím tắt",
  "dock.ci": "Luồng CI",
  "dock.mcp": "Truy vết MCP",
  "dock.git": "Git Smart HTTP",
  "dock.audit": "Chuỗi Audit",
  "dock.expand": "Mở Dock",
  "dock.collapse": "Thu gọn Dock",
  "dock.chainOk": "chuỗi hợp lệ",
  "dock.chainBad": "chuỗi bị lỗi",
  "common.all": "Tất cả",
  "common.loading": "Đang tải không gian làm việc…",
  "common.retry": "Thử lại",
  "common.close": "Đóng",
  "common.copy": "Sao chép",
  "common.copied": "Đã chép",
  "common.exportCsv": "Xuất CSV",
  "common.list": "Danh sách",
  "common.inspector": "Chi tiết",
  "common.empty": "Không có bản ghi phù hợp",
  "common.refresh": "Làm mới",
  "common.filterPlaceholder": "Lọc theo mã, nhánh, đường dẫn, SHA…",
  "common.tokenLabel": "Bearer Token / API Key tùy chọn (chỉ lưu trong session)",
  "common.saveToken": "Áp dụng",
  "common.clearToken": "Xóa",
  "palette.title": "Bảng lệnh AnvilGit",
  "palette.placeholder": "Đi tới trail, stack, commit, MCP tool hoặc màn hình…",
  "palette.noResults": "Không tìm thấy lệnh hoặc bản ghi",
  "trails.paneTitle": "Agent Trails",
  "trails.sortRisk": "Rủi ro",
  "trails.sortScore": "Điểm",
  "trails.sortRecent": "Mới nhất",
  "trails.chipAll": "Tất cả",
  "trails.chipTamper": "Sửa assert",
  "trails.chipRadius": "Bán kính lớn",
  "trails.chipReady": "Sẵn sàng",
  "trails.kpiEval": "Điểm Eval Rubric",
  "trails.kpiIntegrity": "Toàn vẹn Assertion",
  "trails.kpiRadius": "Bán kính Chỉnh sửa",
  "trails.kpiSlop": "Điểm AST Slop",
  "trails.returnAgent": "Trả về Agent",
  "trails.grantWaiver": "Cấp Miễn trừ…",
  "trails.enqueueMerge": "Đưa vào Merge Queue",
  "trails.runGate": "Chấm lại Gate",
  "trails.openDrawer": "Mở Gate Drawer",
  "trails.drawerTitle": "Kiểm tra Trail Gate",
  "trails.tamperBanner": "Cổng chống sửa Assertion ĐÃ CHẶN: {count} phát hiện cần xử lý hoặc cấp waiver.",
  "trails.waiverTitle": "Yêu cầu Miễn trừ",
  "trails.waiverJustification": "Lý do (tối thiểu 12 ký tự)",
  "trails.waiverSubmit": "Gửi Miễn trừ",
  "trails.approveWaiver": "Phê duyệt",
  "trails.resolveFinding": "Xử lý xong",
  "trails.commentsTitle": "Ghi chú Review",
  "trails.collateralTitle": "Bán kính Ảnh hưởng",
  "trails.rubricTitle": "Các trục Eval",
  "trails.jumpTamper": "Nhảy tới Tamper",
  "trails.noDiff": "Trail này chưa có nội dung diff.",
  "queue.paneTitle": "Diff Xếp chồng (jj change_id)",
  "queue.depthCap": "Giới hạn <= 5 tầng",
  "queue.simulate": "Mô phỏng Batch",
  "queue.rebase": "Rebase Dây chuyền",
  "queue.enqueueStack": "Đưa Stack vào Queue",
  "queue.bisectTitle": "Cây Chia đôi Nhị phân Speculative Batch",
  "queue.laneTitle": "Làn Merge Queue Đang hoạt động",
  "queue.conflictsTitle": "Xem trước Xung đột Merge",
  "queue.eject": "Loại bỏ",
  "queue.ejectCulprit": "Loại Culprit",
  "queue.kpiThroughput": "Thông lượng Queue",
  "queue.kpiLandTime": "Thời gian Merge TB",
  "queue.kpiSavings": "Tiết kiệm Bisect",
  "queue.kpiAutoHeal": "Tự sửa Xung đột",
  "queue.changeIdsTitle": "Dòng đời Change-Id",
  "code.treeTitle": "Cây thư mục Repo",
  "code.memTitle": "Đồ thị Bộ nhớ Agent",
  "code.worktreesTitle": "Worktree Agent Cô lập",
  "code.commitsTitle": "Lịch sử Commit & Change-Id",
  "code.tagsTitle": "Release Tags",
  "code.smartHttpBadge": "Bare Repo Smart HTTP",
  "code.promptDigest": "Tóm tắt Prompt",
  "code.traceTitle": "Cạnh Truy vết",
  "code.pktPreview": "Khung pkt-line v2",
  "ci.paneTitle": "Lượt chạy Pipeline (DAG)",
  "ci.dagTitle": "Đồ thị Tầng DAG",
  "ci.runnersTitle": "Cụm Runner Tạm thời",
  "ci.jobsTitle": "Jobs & Trích đoạn Log",
  "ci.registryTitle": "Package Registry Tích hợp",
  "ci.artifactsTitle": "Artifact Đã ký",
  "ci.retryRun": "Chạy lại",
  "ci.policyLabel": "Chính sách Chọn lọc",
  "ci.cycleWarn": "Phát hiện chu trình DAG",
  "ci.dagHealthy": "DAG không chu trình hợp lệ",
  "sec.paneTitle": "Danh mục MCP Tool Bản địa",
  "sec.inspectorTitle": "Trình gọi MCP Tool",
  "sec.responseTitle": "Phản hồi Trực tiếp",
  "sec.invokeBtn": "Gọi Tool",
  "sec.ssrfTitle": "Kiểm thử Chặn SSRF URL",
  "sec.validateUrl": "Kiểm tra URL",
  "sec.mirrorsTitle": "Mirror 2 chiều & Bảo vệ Nhánh",
  "sec.syncNow": "Đồng bộ ngay",
  "sec.secretsTitle": "Phát hiện Rò rỉ Secret",
  "sec.webhooksTitle": "Webhook HMAC & Chuyển phát",
  "sec.auditTitle": "Chuỗi Audit SHA-256 Bất biến",
  "sec.verifyChain": "Xác minh Chuỗi",
  "sec.exportAudit": "Xuất Audit CSV",
  "gitlab.title": "Bộ công cụ GitLab & Duo",
  "gitlab.tabBoards": "Bảng Issue & Epic",
  "gitlab.tabCi": "Trình biên dịch .gitlab-ci.yml",
  "gitlab.tabTrains": "Merge Trains",
  "gitlab.tabKnowledge": "Wiki, Snippet & Registry",
  "gitlab.tabDuo": "Duo Agent Flows",
  "gitlab.wipWarning": "Vượt giới hạn WIP cột {col}: {count}/{limit}. Bật ghi đè để chuyển.",
  "gitlab.ssrfTester": "Kiểm thử chặn SSRF cho include: từ xa",
  "gitlab.compileBtn": "Kiểm tra & Biên dịch DAG",
  "gitlab.cascadePreview": "Xem trước Rebase Dây chuyền",
  "gitlab.ejectCar": "Loại & Rebase",
  "gitlab.advanceTrain": "Tiến hành Train",
  "gitlab.canonicalRedirect": "Đã chuyển hướng bí danh '{alias}' -> slug chính '{canonical}'.",
  "gitlab.advanceFlow": "Bước tiếp theo",
  "gitlab.rollbackFlow": "Quay lui Checkpoint",
  "gitlab.budgetCap": "Ngưỡng Ngắt mạch Ngân sách",
  "explore.title": "Khám phá & AI Hub",
  "explore.tabTrending": "Thịnh hành AI",
  "explore.tabCards": "Chấm điểm Agent Card",
  "explore.tabLeaderboard": "Bảng xếp hạng Eval",
  "explore.tabSearch": "Tìm mã AST Ngữ nghĩa",
  "explore.starRepo": "Gắn sao",
  "explore.unstarRepo": "Đã sao",
  "explore.forkRepo": "Fork",
  "explore.velocityLabel": "Tốc độ Sao",
  "explore.gradeCard": "Chấm điểm Card",
  "explore.submitEval": "Gửi kết quả",
  "explore.searchBtn": "Tìm AST",
  "explore.redosBlocked": "ReDoS 400 chặn biểu thức regex nguy hiểm",
  "prs.title": "Pull Requests, Actions & Cộng đồng",
  "prs.tabPrs": "Pull Requests",
  "prs.tabActions": "Workflows Actions",
  "prs.tabReleases": "Bản phát hành",
  "prs.tabDiscussions": "Thảo luận",
  "prs.newPr": "Tạo PR",
  "prs.approve": "Phê duyệt",
  "prs.requestChanges": "Yêu cầu sửa",
  "prs.mergeBtn": "Merge PR",
  "prs.openTrail": "Mở Trail",
  "prs.openQueue": "Mở Merge Train",
  "prs.dryRun": "Chạy Dry-Run",
  "prs.ssrfBlocked": "SSRF 400 chặn URL remote action/webhook",
  "prs.newRelease": "Soạn Release",
  "prs.publishRelease": "Phát hành",
  "prs.newDiscussion": "Thảo luận mới",
  "prs.markAnswer": "Đánh dấu Đáp án",
  "lfs.title": "Git LFS, Khóa File & SSH",
  "lfs.tabLfs": "LFS Objects & Pointers",
  "lfs.tabLocks": "FSM Khóa File",
  "lfs.tabSsh": "Khóa SSH",
  "lfs.tabClone": "Chuyển URL Clone",
  "lfs.registerObj": "Đăng ký Object",
  "lfs.verifySha": "Xác minh SHA-256",
  "lfs.acquireLock": "Khóa File",
  "lfs.releaseLock": "Mở khóa",
  "lfs.forceUnlock": "Cưỡng chế mở",
  "lfs.addSshKey": "Thêm khóa SSH",
  "lfs.revokeKey": "Thu hồi",
  "lfs.cloneHttps": "HTTPS Smart HTTP",
  "lfs.cloneSsh": "SSH (git@anvilgit)",
  "lfs.cloneCli": "AnvilGit CLI",
};

const ENUM_LABELS: Record<Locale, Record<string, Record<string, string>>> = {
  en: {
    trail_status: {
      open: "OPEN",
      evaluating: "EVALUATING",
      approved: "APPROVED",
      blocked: "BLOCKED",
      queued: "QUEUED",
      merged: "MERGED",
      closed: "CLOSED",
    },
    gate_decision: {
      pending: "PENDING",
      pass: "PASS",
      warn: "WARN",
      fail: "FAIL",
      waived: "WAIVED",
    },
    radius_tier: {
      low: "LOW RADIUS",
      medium: "MED RADIUS",
      high: "HIGH RADIUS",
      critical: "CRIT RADIUS",
    },
    waiver_status: {
      pending: "PENDING",
      approved: "APPROVED",
      rejected: "REJECTED",
      expired: "EXPIRED",
    },
    stack_status: {
      draft: "DRAFT",
      active: "ACTIVE",
      ci_running: "CI RUNNING",
      queued: "QUEUED",
      merged: "MERGED",
      abandoned: "ABANDONED",
    },
    batch_status: {
      queued: "QUEUED",
      running: "RUNNING",
      bisecting: "BISECTING",
      merged: "MERGED",
      failed: "FAILED",
      partial: "PARTIAL",
    },
    queue_item_status: {
      waiting: "WAITING",
      batched: "BATCHED",
      bisecting: "BISECTING",
      merged: "MERGED",
      ejected: "EJECTED",
      cancelled: "CANCELLED",
    },
    bisect_status: {
      running: "RUNNING",
      culprit_found: "CULPRIT FOUND",
      inconclusive: "INCONCLUSIVE",
      aborted: "ABORTED",
    },
    conflict_status: {
      unresolved: "UNRESOLVED",
      auto_resolved: "AUTO-HEALED",
      manual_resolved: "RESOLVED",
      waived: "WAIVED",
    },
    pipeline_status: {
      queued: "QUEUED",
      running: "RUNNING",
      passed: "PASSED",
      failed: "FAILED",
      cancelled: "CANCELLED",
      skipped: "SKIPPED",
    },
    runner_status: {
      online: "ONLINE",
      busy: "BUSY",
      draining: "DRAINING",
      offline: "OFFLINE",
    },
    mirror_direction: {
      pull: "PULL",
      push: "PUSH",
      bidirectional: "BIDIRECTIONAL",
    },
    mirror_status: {
      synced: "SYNCED",
      syncing: "SYNCING",
      lagging: "LAGGING",
      error: "ERROR",
      paused: "PAUSED",
    },
    finding_severity: {
      low: "LOW",
      medium: "MEDIUM",
      high: "HIGH",
      critical: "CRITICAL",
    },
    finding_status: {
      open: "OPEN",
      acknowledged: "ACK",
      resolved: "RESOLVED",
      false_positive: "FALSE POS",
    },
    delivery_status: {
      delivered: "DELIVERED",
      retrying: "RETRYING",
      failed: "FAILED",
      blocked_ssrf: "BLOCKED SSRF",
    },
    worktree_status: {
      active: "ACTIVE",
      locked: "LOCKED",
      stale: "STALE",
      removed: "REMOVED",
    },
    ecosystem: {
      pypi: "PyPI",
      npm: "npm",
      oci: "OCI",
      cargo: "Cargo",
      generic: "Generic",
    },
    issue_state: {
      opened: "OPENED",
      in_progress: "IN PROGRESS",
      in_review: "IN REVIEW",
      blocked: "BLOCKED",
      closed: "CLOSED",
    },
    merge_train_status: {
      waiting: "WAITING",
      rebasing: "REBASING",
      running: "RUNNING",
      merged: "MERGED",
      ejected: "EJECTED",
      cancelled: "CANCELLED",
    },
    ci_validation_status: {
      valid: "VALID",
      warning: "WARNING",
      invalid: "INVALID",
      blocked_ssrf: "BLOCKED SSRF",
    },
    artifact_signature_status: {
      unsigned: "UNSIGNED",
      cosign_verified: "COSIGN OK",
      cosign_failed: "COSIGN FAIL",
      kms_signed: "KMS SIGNED",
    },
    agent_flow_status: {
      queued: "QUEUED",
      running: "RUNNING",
      paused: "PAUSED",
      completed: "COMPLETED",
      failed: "FAILED",
      rolled_back: "ROLLED BACK",
      cancelled: "CANCELLED",
    },
    pr_state: {
      draft: "DRAFT",
      open: "OPEN",
      in_review: "IN REVIEW",
      approved: "APPROVED",
      changes_requested: "CHANGES REQ",
      queued: "QUEUED",
      merged: "MERGED",
      closed: "CLOSED",
    },
    release_status: {
      draft: "DRAFT",
      prerelease: "PRERELEASE",
      published: "PUBLISHED",
      yanked: "YANKED",
      archived: "ARCHIVED",
    },
    discussion_state: {
      open: "OPEN",
      answered: "ANSWERED",
      locked: "LOCKED",
      closed: "CLOSED",
    },
    lfs_object_state: {
      pending: "PENDING",
      uploading: "UPLOADING",
      verified: "VERIFIED",
      corrupt: "CORRUPT",
      deleted: "DELETED",
    },
    lfs_lock_state: {
      active: "ACTIVE",
      released: "RELEASED",
      force_unlocked: "FORCE UNLOCKED",
      expired: "EXPIRED",
    },
    ssh_key_state: {
      active: "ACTIVE",
      revoked: "REVOKED",
      expired: "EXPIRED",
      pending_verify: "PENDING VERIFY",
    },
    gha_run_conclusion: {
      pending: "PENDING",
      success: "SUCCESS",
      failure: "FAILURE",
      cancelled: "CANCELLED",
      skipped: "SKIPPED",
      timed_out: "TIMED OUT",
    },
  },
  vi: {
    trail_status: {
      open: "MỞ",
      evaluating: "ĐANG CHẤM",
      approved: "ĐÃ DUYỆT",
      blocked: "BỊ CHẶN",
      queued: "TRONG QUEUE",
      merged: "ĐÃ MERGE",
      closed: "ĐÃ ĐÓNG",
    },
    gate_decision: {
      pending: "CHỜ",
      pass: "ĐẠT",
      warn: "CẢNH BÁO",
      fail: "LỖI",
      waived: "MIỄN TRỪ",
    },
    radius_tier: {
      low: "BÁN KÍNH THẤP",
      medium: "BÁN KÍNH VỪA",
      high: "BÁN KÍNH CAO",
      critical: "BÁN KÍNH NGUY HIỂM",
    },
    waiver_status: {
      pending: "CHỜ DUYỆT",
      approved: "ĐÃ DUYỆT",
      rejected: "TỪ CHỐI",
      expired: "HẾT HẠN",
    },
    stack_status: {
      draft: "NHÁP",
      active: "HOẠT ĐỘNG",
      ci_running: "CHẠY CI",
      queued: "ĐÃ XẾP HÀNG",
      merged: "ĐÃ MERGE",
      abandoned: "ĐÃ HỦY",
    },
    batch_status: {
      queued: "ĐANG CHỜ",
      running: "ĐANG CHẠY",
      bisecting: "ĐANG BISECT",
      merged: "ĐÃ MERGE",
      failed: "THẤT BẠI",
      partial: "MỘT PHẦN",
    },
    queue_item_status: {
      waiting: "CHỜ",
      batched: "TRONG BATCH",
      bisecting: "BISECT",
      merged: "ĐÃ MERGE",
      ejected: "BỊ LOẠI",
      cancelled: "ĐÃ HỦY",
    },
    bisect_status: {
      running: "ĐANG CHẠY",
      culprit_found: "TÌM RA CULPRIT",
      inconclusive: "CHƯA KẾT LUẬN",
      aborted: "ĐÃ HỦY",
    },
    conflict_status: {
      unresolved: "CHƯA XỬ LÝ",
      auto_resolved: "TỰ SỬA",
      manual_resolved: "ĐÃ SỬA",
      waived: "MIỄN TRỪ",
    },
    pipeline_status: {
      queued: "CHỜ",
      running: "ĐANG CHẠY",
      passed: "ĐẠT",
      failed: "LỖI",
      cancelled: "ĐÃ HỦY",
      skipped: "BỎ QUA",
    },
    runner_status: {
      online: "TRỰC TUYẾN",
      busy: "BẬN",
      draining: "RÚT TẢI",
      offline: "NGOẠI TUYẾN",
    },
    mirror_direction: {
      pull: "KÉO",
      push: "ĐẨY",
      bidirectional: "HAI CHIỀU",
    },
    mirror_status: {
      synced: "ĐÃ ĐỒNG BỘ",
      syncing: "ĐANG ĐỒNG BỘ",
      lagging: "CHẬM TRỄ",
      error: "LỖI",
      paused: "TẠM DỪNG",
    },
    finding_severity: {
      low: "THẤP",
      medium: "TRUNG BÌNH",
      high: "CAO",
      critical: "NGHIÊM TRỌNG",
    },
    finding_status: {
      open: "MỞ",
      acknowledged: "ĐÃ NHẬN",
      resolved: "ĐÃ XỬ LÝ",
      false_positive: "BÁO GIẢ",
    },
    delivery_status: {
      delivered: "THÀNH CÔNG",
      retrying: "THỬ LẠI",
      failed: "THẤT BẠI",
      blocked_ssrf: "CHẶN SSRF",
    },
    worktree_status: {
      active: "HOẠT ĐỘNG",
      locked: "ĐÃ KHÓA",
      stale: "CŨ",
      removed: "ĐÃ XÓA",
    },
    ecosystem: {
      pypi: "PyPI",
      npm: "npm",
      oci: "OCI",
      cargo: "Cargo",
      generic: "Generic",
    },
    issue_state: {
      opened: "MỞ",
      in_progress: "ĐANG LÀM",
      in_review: "ĐANG DUYỆT",
      blocked: "BỊ CHẶN",
      closed: "ĐÃ ĐÓNG",
    },
    merge_train_status: {
      waiting: "CHỜ",
      rebasing: "REBASE",
      running: "ĐANG CHẠY",
      merged: "ĐÃ MERGE",
      ejected: "ĐÃ LOẠI",
      cancelled: "ĐÃ HỦY",
    },
    ci_validation_status: {
      valid: "HỢP LỆ",
      warning: "CẢNH BÁO",
      invalid: "KHÔNG HỢP LỆ",
      blocked_ssrf: "CHẶN SSRF",
    },
    artifact_signature_status: {
      unsigned: "CHƯA KÝ",
      cosign_verified: "COSIGN ĐẠT",
      cosign_failed: "COSIGN LỖI",
      kms_signed: "KMS ĐÃ KÝ",
    },
    agent_flow_status: {
      queued: "CHỜ",
      running: "ĐANG CHẠY",
      paused: "TẠM DỪNG",
      completed: "HOÀN TẤT",
      failed: "LỖI",
      rolled_back: "ĐÃ QUAY LUI",
      cancelled: "ĐÃ HỦY",
    },
    pr_state: {
      draft: "NHÁP",
      open: "MỞ",
      in_review: "ĐANG DUYỆT",
      approved: "ĐÃ DUYỆT",
      changes_requested: "CẦN SỬA",
      queued: "TRONG QUEUE",
      merged: "ĐÃ MERGE",
      closed: "ĐÃ ĐÓNG",
    },
    release_status: {
      draft: "NHÁP",
      prerelease: "THỬ NGHIỆM",
      published: "ĐÃ PHÁT HÀNH",
      yanked: "ĐÃ RÚT",
      archived: "LƯU TRỮ",
    },
    discussion_state: {
      open: "MỞ",
      answered: "ĐÃ TRẢ LỜI",
      locked: "ĐÃ KHÓA",
      closed: "ĐÃ ĐÓNG",
    },
    lfs_object_state: {
      pending: "CHỜ",
      uploading: "ĐANG TẢI",
      verified: "ĐÃ XÁC MINH",
      corrupt: "HỎNG",
      deleted: "ĐÃ XÓA",
    },
    lfs_lock_state: {
      active: "ĐANG KHÓA",
      released: "ĐÃ MỞ",
      force_unlocked: "CƯỠNG CHẾ MỞ",
      expired: "HẾT HẠN",
    },
    ssh_key_state: {
      active: "HOẠT ĐỘNG",
      revoked: "ĐÃ THU HỒI",
      expired: "HẾT HẠN",
      pending_verify: "CHỜ XÁC MINH",
    },
    gha_run_conclusion: {
      pending: "CHỜ",
      success: "THÀNH CÔNG",
      failure: "THẤT BẠI",
      cancelled: "ĐÃ HỦY",
      skipped: "BỎ QUA",
      timed_out: "QUÁ GIỜ",
    },
  },
};

export function t(
  locale: Locale,
  key: TranslationKey,
  params?: Record<string, string | number>,
): string {
  const dict = locale === "vi" ? VI_DICT : EN_DICT;
  let template: string = dict[key] ?? EN_DICT[key] ?? key;
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      template = template.replaceAll(`{${k}}`, String(v));
    }
  }
  return template;
}

export function statusLabel(locale: Locale, domain: string, value: string): string {
  return ENUM_LABELS[locale]?.[domain]?.[value] ?? ENUM_LABELS.en[domain]?.[value] ?? value.toUpperCase();
}

export function statusTone(value: string): StatusTone {
  switch (value) {
    case "pass":
    case "passed":
    case "approved":
    case "merged":
    case "synced":
    case "online":
    case "delivered":
    case "low":
    case "auto_resolved":
    case "manual_resolved":
    case "resolved":
    case "active":
    case "false_positive":
    case "valid":
    case "completed":
    case "closed":
    case "cosign_verified":
    case "kms_signed":
    case "success":
    case "verified":
    case "published":
    case "answered":
    case "in_sync":
    case "released":
    case "A+":
    case "A":
      return "teal";
    case "warn":
    case "warning":
    case "bisecting":
    case "medium":
    case "lagging":
    case "draining":
    case "pending":
    case "retrying":
    case "partial":
    case "locked":
    case "waived":
    case "unsigned":
    case "paused":
    case "rebasing":
    case "planned":
    case "in_review":
    case "draft":
    case "prerelease":
    case "behind":
    case "ahead":
    case "pending_verify":
    case "expired":
    case "force_unlocked":
    case "flagged":
    case "B":
    case "C":
      return "amber";
    case "fail":
    case "failed":
    case "blocked":
    case "blocked_ssrf":
    case "critical":
    case "high":
    case "ejected":
    case "culprit_found":
    case "unresolved":
    case "error":
    case "offline":
    case "rejected":
    case "invalid":
    case "cosign_failed":
    case "rolled_back":
    case "changes_requested":
    case "failure":
    case "timed_out":
    case "corrupt":
    case "revoked":
    case "yanked":
    case "diverged":
    case "conflict":
    case "disqualified":
    case "D":
    case "F":
      return "crimson";
    case "queued":
    case "running":
    case "evaluating":
    case "batched":
    case "waiting":
    case "syncing":
    case "busy":
    case "ci_running":
    case "acknowledged":
    case "bidirectional":
    case "pypi":
    case "opened":
    case "open":
    case "in_progress":
    case "uploading":
      return "cobalt";
    default:
      return "neutral";
  }
}

export function pillClass(tone: StatusTone): string {
  return `ag-pill ag-pill-${tone}`;
}

export const KEYBOARD_SHORTCUTS: Array<{ keys: string; en: string; vi: string }> = [
  { keys: "Ctrl/Cmd + K", en: "Open command palette", vi: "Mở bảng lệnh nhanh" },
  { keys: "g e", en: "Jump to Explore & AI Hub", vi: "Đi tới Khám phá & AI Hub" },
  { keys: "g c", en: "Jump to Code & Memory", vi: "Đi tới Mã nguồn & Bộ nhớ" },
  { keys: "g r", en: "Jump to PRs & Actions", vi: "Đi tới PRs & Actions" },
  { keys: "g t", en: "Jump to Trails Workbench", vi: "Đi tới Trails Workbench" },
  { keys: "g q", en: "Jump to Queue & Stacks", vi: "Đi tới Hàng đợi & Stack" },
  { keys: "g f", en: "Jump to LFS & SSH", vi: "Đi tới LFS & SSH" },
  { keys: "g p", en: "Jump to CI & Registry", vi: "Đi tới CI & Registry" },
  { keys: "g l", en: "Jump to GitLab & Duo Suite", vi: "Đi tới Bộ công cụ GitLab & Duo" },
  { keys: "g m", en: "Jump to MCP & Security", vi: "Đi tới MCP & Bảo mật" },
  { keys: "j / k", en: "Navigate active list rows", vi: "Di chuyển lên / xuống danh sách" },
  { keys: "] / [", en: "Jump between tamper hunks", vi: "Chuyển giữa các hunk tamper" },
  { keys: "Esc", en: "Close drawer / palette", vi: "Đóng drawer / bảng lệnh" },
  { keys: "?", en: "Toggle shortcut help", vi: "Hiện / ẩn trợ giúp phím tắt" },
];
