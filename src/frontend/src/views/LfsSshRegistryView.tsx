import { useMemo, useState } from "react";
import {
  Check,
  Copy,
  HardDrive,
  KeyRound,
  Lock,
  Plus,
  ShieldCheck,
  Terminal,
  Trash2,
  Unlock,
  X,
} from "lucide-react";
import type { SharedViewProps } from "../App";
import {
  anvilApi,
  assertUuid,
  type LfsLockDto,
  type LfsObjectDto,
  type SshKeyRecordDto,
  type SshKeyType,
} from "../lib/api";
import { formatBytes, formatShortSha } from "../lib/gitProtocol";
import { pillClass, statusLabel, statusTone, t } from "../lib/i18n";

type LfsSubTab = "objects" | "locks" | "ssh" | "clone";
type CloneProtocol = "https" | "ssh" | "cli";

const LFS_SPEC_V1 = "https://git-lfs.github.com/spec/v1";
const OID_HEX_RE = /^[0-9a-f]{64}$/;
const SSH_TYPES: SshKeyType[] = [
  "ssh-ed25519",
  "ssh-rsa",
  "ecdsa-sha2-nistp256",
  "ecdsa-sha2-nistp384",
  "ecdsa-sha2-nistp521",
];

const DEFAULT_POINTER_TEXT = [
  `version ${LFS_SPEC_V1}`,
  "oid sha256:9ab1f82c4e2a0019b7a3d4e8c02190af884e1b2c7d9e4f0192837465abcd41e0",
  "size 128450560",
].join("\n");

interface ParsedPointerState {
  valid: boolean;
  version: string;
  oid: string;
  size: number;
  errors: string[];
}

function parseLfsPointerText(raw: string): ParsedPointerState {
  const errors: string[] = [];
  let version = "";
  let oid = "";
  let size = -1;
  for (const line of raw.replace(/\r\n/g, "\n").split("\n")) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const sp = trimmed.indexOf(" ");
    if (sp <= 0) {
      errors.push(`Malformed line: "${trimmed}"`);
      continue;
    }
    const key = trimmed.slice(0, sp);
    const val = trimmed.slice(sp + 1).trim();
    if (key === "version") version = val;
    else if (key === "oid") {
      if (!val.startsWith("sha256:")) errors.push("OID must use sha256: prefix");
      else {
        const hex = val.slice(7).toLowerCase();
        if (!OID_HEX_RE.test(hex)) errors.push("OID digest must be 64 lowercase hex characters");
        else oid = hex;
      }
    } else if (key === "size") {
      if (!/^\d+$/.test(val)) errors.push("Size must be a non-negative integer");
      else size = Number(val);
    }
  }
  if (version !== LFS_SPEC_V1) errors.push(`Expected version ${LFS_SPEC_V1}`);
  if (!oid) errors.push("Missing valid oid field");
  if (size < 0) errors.push("Missing valid size field");
  return { valid: errors.length === 0, version, oid, size: Math.max(0, size), errors };
}

function pseudoSha256Base64(input: string): string {
  let h1 = 0x811c9dc5;
  let h2 = 0x9e3779b1;
  for (let i = 0; i < input.length; i += 1) {
    const code = input.charCodeAt(i);
    h1 = Math.imul(h1 ^ code, 0x01000193) >>> 0;
    h2 = Math.imul(h2 ^ (code + i), 0x85ebca6b) >>> 0;
  }
  const hex = `${h1.toString(16).padStart(8, "0")}${h2.toString(16).padStart(8, "0")}`.repeat(4).slice(0, 43);
  return `SHA256:${hex}`;
}

function inspectOpenSshKey(raw: string): {
  valid: boolean;
  keyType: SshKeyType | "unknown";
  comment: string;
  fingerprint: string;
  hexFingerprint: string;
  reason: string;
} {
  const cleaned = raw.trim();
  if (!cleaned) return { valid: false, keyType: "unknown", comment: "", fingerprint: "", hexFingerprint: "", reason: "Paste an OpenSSH public key line" };
  const parts = cleaned.split(/\s+/);
  const candidateType = parts[0] as SshKeyType;
  if (!SSH_TYPES.includes(candidateType)) {
    return { valid: false, keyType: "unknown", comment: "", fingerprint: "", hexFingerprint: "", reason: `Unsupported key type "${parts[0]}"` };
  }
  const blob = parts[1] ?? "";
  if (blob.length < 24 || !/^[A-Za-z0-9+/=]+$/.test(blob)) {
    return { valid: false, keyType: candidateType, comment: "", fingerprint: "", hexFingerprint: "", reason: "Invalid base64 key payload" };
  }
  const comment = parts.slice(2).join(" ").replace(/[^A-Za-z0-9@._+-]/g, "-") || "anvil-key";
  let h = 0x243f6a88;
  for (let i = 0; i < blob.length; i += 1) h = Math.imul(h ^ blob.charCodeAt(i), 0x01000193) >>> 0;
  const hexFingerprint = `${h.toString(16).padStart(8, "0")}`.repeat(8).slice(0, 64);
  return {
    valid: true,
    keyType: candidateType,
    comment,
    fingerprint: pseudoSha256Base64(blob),
    hexFingerprint,
    reason: "Valid OpenSSH key format",
  };
}

function hasUnsafeLockPath(path: string): boolean {
  const p = path.trim();
  return !p || p.startsWith("/") || p.includes("..") || p.includes("\\");
}

export default function LfsSshRegistryView({
  snapshot,
  selectedRepoId,
  locale,
  onPatchSnapshot,
  onAppendLog,
  onToast,
}: SharedViewProps) {
  const [subTab, setSubTab] = useState<LfsSubTab>("objects");
  const [pointerText, setPointerText] = useState(DEFAULT_POINTER_TEXT);
  const [backendFilter, setBackendFilter] = useState("all");
  const [stateFilter, setStateFilter] = useState("all");
  const [objModalOpen, setObjModalOpen] = useState(false);
  const [newOid, setNewOid] = useState("a41b000000000000000000000000000000000000000000000000000000009999");
  const [newSizeBytes, setNewSizeBytes] = useState(16777216);
  const [newBackend, setNewBackend] = useState("s3_compatible");

  const [lockPathInput, setLockPathInput] = useState("models/reward-model-v3.safetensors");
  const [lockRefInput, setLockRefInput] = useState("refs/heads/main");
  const [lockReasonInput, setLockReasonInput] = useState("Running FP8 quantization");
  const [lockConflictBanner, setLockConflictBanner] = useState("");

  const [sshModalOpen, setSshModalOpen] = useState(false);
  const [newKeyTitle, setNewKeyTitle] = useState("Agent Sandbox Ed25519");
  const [newKeyPub, setNewKeyPub] = useState("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAnvilPreviewSandboxKey0000000000000099 agent@anvil-labs");
  const [newKeyIsAgent, setNewKeyIsAgent] = useState(true);
  const [selectedScopes, setSelectedScopes] = useState<string[]>(["git:read", "git:write", "lfs:transfer"]);
  const [revokeTarget, setRevokeTarget] = useState<SshKeyRecordDto | null>(null);
  const [revokeReason, setRevokeReason] = useState("key_rotated");

  const [cloneProto, setCloneProto] = useState<CloneProtocol>("https");
  const [copiedId, setCopiedId] = useState("");

  const activeRepo = useMemo(
    () => snapshot.repositories.find((r) => r.id === selectedRepoId) ?? snapshot.repositories[0] ?? null,
    [snapshot.repositories, selectedRepoId],
  );
  const activeOrg = useMemo(
    () => snapshot.organizations.find((o) => o.id === activeRepo?.org_id) ?? snapshot.organizations[0] ?? null,
    [snapshot.organizations, activeRepo],
  );

  const parsedPointer = useMemo(() => parseLfsPointerText(pointerText), [pointerText]);
  const previewKey = useMemo(() => inspectOpenSshKey(newKeyPub), [newKeyPub]);

  const filteredObjects = useMemo(
    () =>
      snapshot.lfsObjects.filter(
        (obj) =>
          (backendFilter === "all" || obj.storage_backend === backendFilter) &&
          (stateFilter === "all" || obj.state === stateFilter),
      ),
    [snapshot.lfsObjects, backendFilter, stateFilter],
  );

  const totalLfsBytes = useMemo(
    () => snapshot.lfsObjects.reduce((acc, o) => acc + o.size_bytes, 0),
    [snapshot.lfsObjects],
  );

  const cloneTargets = useMemo(() => {
    const orgSlug = activeOrg?.slug ?? "anvil-labs";
    const repoSlug = activeRepo?.slug ?? "anvil-core";
    const httpsUrl = `http://127.0.0.1:8930/git/${orgSlug}/${repoSlug}.git`;
    const sshUrl = `git@anvilgit:${orgSlug}/${repoSlug}.git`;
    const cliCmd = `anvilgit clone ${orgSlug}/${repoSlug}`;
    const batchUrl = `${httpsUrl}/info/lfs/objects/batch`;
    return {
      https: { label: t(locale, "lfs.cloneHttps"), url: httpsUrl, command: `git clone ${httpsUrl}` },
      ssh: { label: t(locale, "lfs.cloneSsh"), url: sshUrl, command: `git clone ${sshUrl}` },
      cli: { label: t(locale, "lfs.cloneCli"), url: `${orgSlug}/${repoSlug}`, command: cliCmd },
      batchUrl,
    };
  }, [activeOrg, activeRepo, locale]);

  const copyText = (id: string, value: string) => {
    void navigator.clipboard?.writeText(value);
    setCopiedId(id);
    onToast(t(locale, "common.copied"));
    window.setTimeout(() => setCopiedId((cur) => (cur === id ? "" : cur)), 1600);
  };

  const handleVerifyObject = async (obj: LfsObjectDto) => {
    try {
      const safeId = assertUuid(obj.id, "object_id");
      if (snapshot.mode === "live") await anvilApi.verifyLfsObject(safeId);
      onPatchSnapshot((prev) => ({
        ...prev,
        lfsObjects: prev.lfsObjects.map((o) =>
          o.id === safeId ? { ...o, verified: true, state: "verified", last_verified_at: new Date().toISOString() } : o,
        ),
      }));
      onAppendLog("git", "ok", `LFS_VERIFY sha256:${obj.oid.slice(0, 12)} verified`);
      onToast(`Verified LFS object ${obj.oid.slice(0, 12)}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Verify failed", "error");
    }
  };

  const handleRegisterObject = async () => {
    const hex = newOid.trim().toLowerCase().replace(/^sha256:/, "");
    if (!OID_HEX_RE.test(hex)) {
      onToast("OID must be exactly 64 lowercase hex characters", "error");
      return;
    }
    try {
      const repoId = assertUuid(activeRepo?.id, "repo_id");
      if (snapshot.mode === "live") {
        await anvilApi.registerLfsObject({ repo_id: repoId, oid: hex, size_bytes: newSizeBytes, storage_backend: newBackend });
      }
      const chunkCount = Math.max(1, Math.ceil(newSizeBytes / 4_194_304));
      const created: LfsObjectDto = {
        id: crypto.randomUUID(),
        org_id: activeOrg?.id ?? "",
        repo_id: repoId,
        uploaded_by_id: null,
        oid: hex,
        hash_algo: "sha256",
        size_bytes: newSizeBytes,
        storage_backend: newBackend,
        storage_uri: `s3://anvilgit-lfs/${activeOrg?.slug ?? "anvil-labs"}/${activeRepo?.slug ?? "anvil-core"}/${hex.slice(0, 2)}/${hex.slice(2, 4)}/${hex}`,
        content_type: "application/octet-stream",
        chunk_count: chunkCount,
        chunk_size_bytes: 4_194_304,
        verified: false,
        pointer_version: LFS_SPEC_V1,
        state: "pending",
        download_count: 0,
        last_verified_at: null,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      onPatchSnapshot((prev) => ({ ...prev, lfsObjects: [created, ...prev.lfsObjects] }));
      setPointerText(`version ${LFS_SPEC_V1}\noid sha256:${hex}\nsize ${newSizeBytes}`);
      setObjModalOpen(false);
      onToast(`Registered LFS object ${hex.slice(0, 12)}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Register failed", "error");
    }
  };

  const handleAcquireLock = async () => {
    const cleanPath = lockPathInput.trim();
    if (hasUnsafeLockPath(cleanPath)) {
      setLockConflictBanner("HTTP 400 Traversal Guard: lock path must be relative without '..' segments.");
      return;
    }
    const existing = snapshot.lfsLocks.find((l) => l.path === cleanPath && l.refspec === lockRefInput.trim() && l.state === "active");
    if (existing) {
      setLockConflictBanner(`HTTP 409 Conflict: ${cleanPath} already locked by ${existing.owner_name} (${existing.lock_code}).`);
      onAppendLog("git", "warn", `LFS_LOCK_409 ${cleanPath} held by ${existing.owner_name}`);
      return;
    }
    setLockConflictBanner("");
    try {
      const repoId = assertUuid(activeRepo?.id, "repo_id");
      if (snapshot.mode === "live") {
        await anvilApi.acquireLfsLock({ repo_id: repoId, path: cleanPath, refspec: lockRefInput.trim(), owner_name: "vanceshelby", reason: lockReasonInput.trim() });
      }
      const created: LfsLockDto = {
        id: crypto.randomUUID(),
        org_id: activeOrg?.id ?? "",
        repo_id: repoId,
        owner_id: null,
        unlocked_by_id: null,
        lock_code: `LCK-${String(snapshot.lfsLocks.length + 1).padStart(4, "0")}`,
        path: cleanPath,
        refspec: lockRefInput.trim() || "refs/heads/main",
        owner_name: "vanceshelby",
        state: "active",
        reason: lockReasonInput.trim(),
        locked_at: new Date().toISOString(),
        expires_at: null,
        unlocked_at: null,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      onPatchSnapshot((prev) => ({ ...prev, lfsLocks: [created, ...prev.lfsLocks] }));
      onAppendLog("git", "ok", `LFS_LOCK ${created.lock_code} acquired ${cleanPath}`);
      onToast(`Acquired ${created.lock_code}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Lock acquire failed", "error");
    }
  };

  const handleReleaseLock = async (lock: LfsLockDto, force: boolean) => {
    try {
      const lockId = assertUuid(lock.id, "lock_id");
      if (snapshot.mode === "live") {
        if (force) await anvilApi.forceUnlockLfsLock(lockId, { actor_name: "vanceshelby" });
        else await anvilApi.unlockLfsLock(lockId, { actor_name: lock.owner_name, force: false });
      }
      const nextState = force ? "force_unlocked" : "released";
      onPatchSnapshot((prev) => ({
        ...prev,
        lfsLocks: prev.lfsLocks.map((l) =>
          l.id === lockId ? { ...l, state: nextState, unlocked_at: new Date().toISOString() } : l,
        ),
      }));
      setLockConflictBanner("");
      onAppendLog("audit", force ? "warn" : "ok", `LFS_UNLOCK ${lock.lock_code} -> ${nextState}`);
      onToast(`${lock.lock_code} ${nextState}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Unlock failed", "error");
    }
  };

  const handleAddSshKey = async () => {
    if (!previewKey.valid || previewKey.keyType === "unknown") {
      onToast(previewKey.reason, "error");
      return;
    }
    try {
      if (snapshot.mode === "live") {
        await anvilApi.createSshKey({
          title: newKeyTitle.trim() || "Untitled Key",
          public_key: newKeyPub.trim(),
          scopes_json: selectedScopes,
          is_agent_key: newKeyIsAgent,
          is_signing_key: selectedScopes.includes("signing"),
        });
      }
      const keyCode = `SSH-${String(snapshot.sshKeys.length + 1).padStart(4, "0")}`;
      const record: SshKeyRecordDto = {
        id: crypto.randomUUID(),
        org_id: activeOrg?.id ?? "",
        user_id: null,
        key_code: keyCode,
        title: newKeyTitle.trim() || "Untitled Key",
        key_type: previewKey.keyType,
        public_key: newKeyPub.trim(),
        fingerprint_sha256: previewKey.hexFingerprint,
        fingerprint_display: previewKey.fingerprint,
        comment: previewKey.comment,
        bit_length: previewKey.keyType === "ssh-rsa" ? 4096 : 256,
        scopes_json: selectedScopes,
        authorized_command: `command="anvilgit-shell --key ${keyCode} ${newKeyIsAgent ? "--agent " : ""}--scopes ${selectedScopes.join(",")}",no-port-forwarding,no-X11-forwarding,no-pty`,
        is_agent_key: newKeyIsAgent,
        is_signing_key: selectedScopes.includes("signing"),
        state: "active",
        usage_count: 0,
        last_used_at: null,
        expires_at: null,
        revoked_at: null,
        revoke_reason: "",
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      onPatchSnapshot((prev) => ({ ...prev, sshKeys: [record, ...prev.sshKeys] }));
      setSshModalOpen(false);
      onAppendLog("audit", "ok", `SSH_ADD ${record.key_code} ${previewKey.fingerprint}`);
      onToast(`Added ${record.key_code}`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "SSH key registration failed", "error");
    }
  };

  const handleConfirmRevoke = async () => {
    if (!revokeTarget) return;
    try {
      const id = assertUuid(revokeTarget.id, "key_id");
      if (snapshot.mode === "live") await anvilApi.revokeSshKey(id, revokeReason.trim() || "revoked");
      onPatchSnapshot((prev) => ({
        ...prev,
        sshKeys: prev.sshKeys.map((k) =>
          k.id === id ? { ...k, state: "revoked", revoke_reason: revokeReason.trim() || "revoked", revoked_at: new Date().toISOString() } : k,
        ),
      }));
      onAppendLog("audit", "warn", `SSH_REVOKE ${revokeTarget.key_code}`);
      onToast(`Revoked ${revokeTarget.key_code}`);
      setRevokeTarget(null);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Revoke failed", "error");
    }
  };

  const toggleScope = (scope: string) => {
    setSelectedScopes((prev) => (prev.includes(scope) ? prev.filter((s) => s !== scope) : [...prev, scope]));
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", flex: 1, minHeight: 0, width: "100%" }}>
      <div className="ag-pane-head" style={{ flexWrap: "wrap", gap: 8 }}>
        <span className="ag-pane-title"><HardDrive size={13} aria-hidden="true" />{t(locale, "lfs.title")}</span>
        <div className="ag-chip-row" role="tablist" aria-label="LFS and SSH sections">
          {(
            [
              ["objects", t(locale, "lfs.tabLfs"), HardDrive],
              ["locks", t(locale, "lfs.tabLocks"), Lock],
              ["ssh", t(locale, "lfs.tabSsh"), KeyRound],
              ["clone", t(locale, "lfs.tabClone"), Terminal],
            ] as const
          ).map(([id, label, Icon]) => (
            <button key={id} type="button" role="tab" aria-selected={subTab === id} data-testid={`lfs-subtab-${id}`} className={`ag-chip${subTab === id ? " active" : ""}`} style={{ display: "inline-flex", alignItems: "center", gap: 4 }} onClick={() => setSubTab(id)}>
              <Icon size={11} aria-hidden="true" /> {label}
            </button>
          ))}
        </div>
      </div>

      <div className="ag-scroll-pad">
        <div className="ag-kpi-grid">
          <div className="ag-kpi-card">
            <div className="ag-kpi-label">LFS Tracked Storage</div>
            <div className="ag-kpi-val mono">{formatBytes(totalLfsBytes)}</div>
          </div>
          <div className="ag-kpi-card">
            <div className="ag-kpi-label">Active File Locks</div>
            <div className="ag-kpi-val mono" style={{ color: "var(--status-amber)" }}>
              {snapshot.lfsLocks.filter((l) => l.state === "active").length}
            </div>
          </div>
          <div className="ag-kpi-card">
            <div className="ag-kpi-label">Active SSH Keys</div>
            <div className="ag-kpi-val mono" style={{ color: "var(--status-teal)" }}>
              {snapshot.sshKeys.filter((k) => k.state === "active").length}
            </div>
          </div>
          <div className="ag-kpi-card">
            <div className="ag-kpi-label">Corrupt / Pending</div>
            <div className="ag-kpi-val mono" style={{ color: "var(--status-crimson)" }}>
              {snapshot.lfsObjects.filter((o) => o.state === "corrupt" || o.state === "pending").length}
            </div>
          </div>
        </div>

        {subTab === "objects" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }} data-testid="lfs-panel-objects">
            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700 }}>Git LFS v1 Pointer Inspector</span>
                <span className={pillClass(parsedPointer.valid ? "teal" : "crimson")} data-testid="lfs-pointer-badge">
                  {parsedPointer.valid ? "SPEC V1 VALID" : "INVALID POINTER"}
                </span>
              </div>
              <div className="ag-card-body" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 10 }}>
                <textarea className="ag-textarea mono" data-testid="lfs-pointer-input" rows={4} value={pointerText} onChange={(e) => setPointerText(e.target.value)} />
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {parsedPointer.valid ? (
                    <div className="ag-code-box" style={{ fontSize: 11.25 }}>
                      {`oid: ${formatShortSha(parsedPointer.oid)}…\nsize: ${formatBytes(parsedPointer.size)} (${parsedPointer.size.toLocaleString()} B)\nchunks (4 MiB): ${Math.max(1, Math.ceil(parsedPointer.size / 4_194_304))}`}
                    </div>
                  ) : (
                    <div className="ag-alert-banner">{parsedPointer.errors.join(" · ")}</div>
                  )}
                </div>
              </div>
            </div>

            <div className="ag-card">
              <div className="ag-card-head">
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <select className="ag-select" aria-label="Filter LFS backend" value={backendFilter} onChange={(e) => setBackendFilter(e.target.value)}>
                    <option value="all">All backends</option>
                    <option value="s3_compatible">S3 Compatible</option>
                    <option value="local_chunked">Local Chunked</option>
                  </select>
                  <select className="ag-select" aria-label="Filter LFS state" value={stateFilter} onChange={(e) => setStateFilter(e.target.value)}>
                    <option value="all">All states</option>
                    <option value="verified">Verified</option>
                    <option value="pending">Pending</option>
                    <option value="corrupt">Corrupt</option>
                  </select>
                </div>
                <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" onClick={() => setObjModalOpen(true)}>
                  <Plus size={11} /> {t(locale, "lfs.registerObj")}
                </button>
              </div>
              <div className="ag-table-wrap">
                <table className="ag-tbl" data-testid="lfs-objects-table">
                  <thead><tr><th>OID</th><th>Backend</th><th>Size / Chunks</th><th>State</th><th>Pulls</th><th>Action</th></tr></thead>
                  <tbody>
                    {filteredObjects.map((obj) => (
                      <tr key={obj.id}>
                        <td className="mono" style={{ fontWeight: 700 }}>{obj.oid.slice(0, 14)}…</td>
                        <td><span className={pillClass("neutral")}>{obj.storage_backend}</span></td>
                        <td className="mono">{formatBytes(obj.size_bytes)} · {obj.chunk_count}c</td>
                        <td><span className={pillClass(statusTone(obj.state))}>{statusLabel(locale, "lfs_object_state", obj.state)}</span></td>
                        <td className="mono">{obj.download_count}</td>
                        <td style={{ display: "flex", gap: 4 }}>
                          <button type="button" className="ag-btn ag-btn-sm" onClick={() => setPointerText(`version ${LFS_SPEC_V1}\noid sha256:${obj.oid}\nsize ${obj.size_bytes}`)}>Inspect</button>
                          {obj.state !== "verified" && (
                            <button type="button" className="ag-btn ag-btn-sm ag-btn-teal" data-testid={`verify-lfs-${obj.oid.slice(0, 6)}`} onClick={() => void handleVerifyObject(obj)}>
                              <ShieldCheck size={11} /> {t(locale, "lfs.verifySha")}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {subTab === "locks" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }} data-testid="lfs-panel-locks">
            {lockConflictBanner && <div className="ag-alert-banner" data-testid="lfs-lock-conflict-banner">{lockConflictBanner}</div>}
            <div className="ag-card">
              <div className="ag-card-head">
                <span style={{ fontWeight: 700 }}>Acquire LFS File Lock (FSM)</span>
                <span className={pillClass("cobalt")}>active → released / force_unlocked</span>
              </div>
              <div className="ag-card-body" style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                <input className="ag-input mono" data-testid="lfs-lock-path-input" style={{ flex: 2, minWidth: 200 }} value={lockPathInput} onChange={(e) => setLockPathInput(e.target.value)} />
                <input className="ag-input mono" style={{ flex: 1, minWidth: 130 }} value={lockRefInput} onChange={(e) => setLockRefInput(e.target.value)} />
                <input className="ag-input" style={{ flex: 1, minWidth: 130 }} value={lockReasonInput} onChange={(e) => setLockReasonInput(e.target.value)} />
                <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="lfs-acquire-lock-btn" onClick={() => void handleAcquireLock()}>
                  <Lock size={11} /> {t(locale, "lfs.acquireLock")}
                </button>
              </div>
            </div>
            <div className="ag-card">
              <div className="ag-table-wrap">
                <table className="ag-tbl" data-testid="lfs-locks-table">
                  <thead><tr><th>Code</th><th>Path</th><th>Ref</th><th>Owner</th><th>State</th><th>Action</th></tr></thead>
                  <tbody>
                    {snapshot.lfsLocks.map((lock) => (
                      <tr key={lock.id}>
                        <td className="mono" style={{ fontWeight: 700 }}>{lock.lock_code}</td>
                        <td className="mono" style={{ fontSize: 11 }}>{lock.path}</td>
                        <td className="mono" style={{ fontSize: 11 }}>{lock.refspec}</td>
                        <td>{lock.owner_name}</td>
                        <td><span className={pillClass(statusTone(lock.state))}>{statusLabel(locale, "lfs_lock_state", lock.state)}</span></td>
                        <td style={{ display: "flex", gap: 4 }}>
                          {lock.state === "active" && (
                            <>
                              <button type="button" className="ag-btn ag-btn-sm ag-btn-teal" data-testid={`release-lock-${lock.lock_code}`} onClick={() => void handleReleaseLock(lock, false)}>
                                <Unlock size={11} /> {t(locale, "lfs.releaseLock")}
                              </button>
                              <button type="button" className="ag-btn ag-btn-sm ag-btn-danger" data-testid={`force-lock-${lock.lock_code}`} onClick={() => void handleReleaseLock(lock, true)}>
                                {t(locale, "lfs.forceUnlock")}
                              </button>
                            </>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {subTab === "ssh" && (
          <div className="ag-card" data-testid="lfs-panel-ssh">
            <div className="ag-card-head">
              <span style={{ fontWeight: 700 }}>SSH Keys & Restricted authorized_keys</span>
              <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="open-ssh-modal-btn" onClick={() => setSshModalOpen(true)}>
                <Plus size={11} /> {t(locale, "lfs.addSshKey")}
              </button>
            </div>
            <div className="ag-table-wrap">
              <table className="ag-tbl" data-testid="ssh-keys-table">
                <thead><tr><th>Code</th><th>Title / Type</th><th>SHA-256 Fingerprint</th><th>Scopes</th><th>State</th><th>Action</th></tr></thead>
                <tbody>
                  {snapshot.sshKeys.map((key) => (
                    <tr key={key.id}>
                      <td className="mono" style={{ fontWeight: 700 }}>{key.key_code}</td>
                      <td>
                        <strong>{key.title}</strong>
                        <div className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)" }}>{key.key_type} {key.is_agent_key ? "· AGENT" : ""}</div>
                      </td>
                      <td className="mono" style={{ fontSize: 10.5 }}>{key.fingerprint_display ?? `SHA256:${key.fingerprint_sha256.slice(0, 24)}…`}</td>
                      <td><div style={{ display: "flex", gap: 3, flexWrap: "wrap" }}>{key.scopes_json.map((sc) => <span key={sc} className={pillClass("cobalt")}>{sc}</span>)}</div></td>
                      <td><span className={pillClass(statusTone(key.state))}>{statusLabel(locale, "ssh_key_state", key.state)}</span></td>
                      <td>
                        {key.state === "active" && (
                          <button type="button" className="ag-btn ag-btn-sm ag-btn-danger" data-testid={`revoke-ssh-${key.key_code}`} onClick={() => setRevokeTarget(key)}>
                            <Trash2 size={11} /> {t(locale, "lfs.revokeKey")}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {subTab === "clone" && (
          <div className="ag-card" data-testid="lfs-panel-clone">
            <div className="ag-card-head">
              <span style={{ fontWeight: 700 }}>Clone URL Protocol Switcher ({activeOrg?.slug}/{activeRepo?.slug})</span>
              <div className="ag-chip-row">
                {(["https", "ssh", "cli"] as const).map((proto) => (
                  <button key={proto} type="button" data-testid={`clone-proto-${proto}`} className={`ag-chip${cloneProto === proto ? " active" : ""}`} onClick={() => setCloneProto(proto)}>
                    {cloneTargets[proto].label}
                  </button>
                ))}
              </div>
            </div>
            <div className="ag-card-body" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                <div className="ag-code-box" data-testid="clone-switcher-output" style={{ flex: 1, minWidth: 240 }}>
                  {cloneTargets[cloneProto].command}
                </div>
                <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" onClick={() => copyText("clone", cloneTargets[cloneProto].command)}>
                  {copiedId === "clone" ? <Check size={11} /> : <Copy size={11} />}
                  {t(locale, copiedId === "clone" ? "common.copied" : "common.copy")}
                </button>
              </div>
              <div className="ag-code-box" style={{ fontSize: 11 }}>
                {`LFS Batch Endpoint: POST ${cloneTargets.batchUrl}\nDirect URL: ${cloneTargets[cloneProto].url}`}
              </div>
            </div>
          </div>
        )}
      </div>

      {objModalOpen && (
        <div className="ag-modal-backdrop" role="dialog" aria-modal="true" aria-label="Register LFS object" onClick={() => setObjModalOpen(false)}>
          <div className="ag-palette" onClick={(e) => e.stopPropagation()}>
            <div className="ag-pane-head">
              <span className="ag-pane-title">Register Git LFS Object</span>
              <button type="button" className="ag-btn ag-btn-sm" onClick={() => setObjModalOpen(false)}><X size={12} /></button>
            </div>
            <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 8 }}>
              <input className="ag-input mono" placeholder="64-hex SHA-256 OID" value={newOid} onChange={(e) => setNewOid(e.target.value)} />
              <div style={{ display: "flex", gap: 8 }}>
                <input className="ag-input mono" type="number" min={0} value={newSizeBytes} onChange={(e) => setNewSizeBytes(Number(e.target.value))} aria-label="Size in bytes" />
                <select className="ag-select" value={newBackend} onChange={(e) => setNewBackend(e.target.value)}>
                  <option value="s3_compatible">s3_compatible</option>
                  <option value="local_chunked">local_chunked</option>
                </select>
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                <button type="button" className="ag-btn ag-btn-sm" onClick={() => setObjModalOpen(false)}>{t(locale, "common.close")}</button>
                <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" onClick={() => void handleRegisterObject()}>Register</button>
              </div>
            </div>
          </div>
        </div>
      )}

      {sshModalOpen && (
        <div className="ag-modal-backdrop" role="dialog" aria-modal="true" aria-label="Add SSH key" onClick={() => setSshModalOpen(false)}>
          <div className="ag-palette" onClick={(e) => e.stopPropagation()}>
            <div className="ag-pane-head">
              <span className="ag-pane-title">Add OpenSSH Public Key</span>
              <button type="button" className="ag-btn ag-btn-sm" onClick={() => setSshModalOpen(false)}><X size={12} /></button>
            </div>
            <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 8 }}>
              <input className="ag-input" placeholder="Key title" value={newKeyTitle} onChange={(e) => setNewKeyTitle(e.target.value)} />
              <textarea className="ag-textarea mono" data-testid="ssh-pubkey-input" rows={3} value={newKeyPub} onChange={(e) => setNewKeyPub(e.target.value)} />
              <div className="ag-code-box" data-testid="ssh-fingerprint-preview" style={{ fontSize: 11 }}>
                {previewKey.valid ? `${previewKey.keyType} · ${previewKey.fingerprint} · comment=${previewKey.comment}` : previewKey.reason}
              </div>
              <div className="ag-chip-row">
                {["git:read", "git:write", "lfs:transfer", "signing"].map((sc) => (
                  <button key={sc} type="button" className={`ag-chip mono${selectedScopes.includes(sc) ? " active" : ""}`} onClick={() => toggleScope(sc)}>
                    {sc}
                  </button>
                ))}
              </div>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 11.5 }}>
                <input type="checkbox" checked={newKeyIsAgent} onChange={(e) => setNewKeyIsAgent(e.target.checked)} /> Restrict as autonomous agent key
              </label>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                <button type="button" className="ag-btn ag-btn-sm" onClick={() => setSshModalOpen(false)}>{t(locale, "common.close")}</button>
                <button type="button" className="ag-btn ag-btn-sm ag-btn-primary" data-testid="confirm-add-ssh-btn" disabled={!previewKey.valid} onClick={() => void handleAddSshKey()}>Add Key</button>
              </div>
            </div>
          </div>
        </div>
      )}

      {revokeTarget && (
        <div className="ag-modal-backdrop" role="dialog" aria-modal="true" aria-label="Revoke SSH key" onClick={() => setRevokeTarget(null)}>
          <div className="ag-palette" onClick={(e) => e.stopPropagation()}>
            <div className="ag-pane-head">
              <span className="ag-pane-title">Revoke {revokeTarget.key_code}</span>
              <button type="button" className="ag-btn ag-btn-sm" onClick={() => setRevokeTarget(null)}><X size={12} /></button>
            </div>
            <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 8 }}>
              <input className="ag-input" value={revokeReason} onChange={(e) => setRevokeReason(e.target.value)} placeholder="Revocation reason" />
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                <button type="button" className="ag-btn ag-btn-sm" onClick={() => setRevokeTarget(null)}>{t(locale, "common.close")}</button>
                <button type="button" className="ag-btn ag-btn-sm ag-btn-danger" data-testid="confirm-revoke-ssh-btn" onClick={() => void handleConfirmRevoke()}>Revoke Permanently</button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
