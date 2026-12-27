"""Isolated parallel AI agent worktree lifecycle manager with lease tracking and shell=False Git calls."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from anvilgit_base.git_core.object_store import validate_ref_name

_WORKTREE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_AGENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,95}$")
DEFAULT_LEASE_SECONDS = 3600
MAX_ACTIVE_WORKTREES_PER_REPO = 64


class WorktreeError(Exception):
    """Base error raised for worktree lifecycle failures."""


class WorktreeConflictError(WorktreeError):
    """Raised when a branch or path is already checked out by another active worktree."""


class WorktreeNotFoundError(WorktreeError):
    """Raised when a requested worktree ID does not exist."""


class WorktreeLockError(WorktreeError):
    """Raised when modifying or removing a locked worktree without unlock/force."""


@dataclass
class WorktreeLease:
    worktree_id: str
    repo_path: str
    worktree_path: str
    branch_name: str
    base_ref: str
    agent_id: str
    session_id: str | None
    created_at: float
    lease_expires_at: float
    status: str = "active"
    locked: bool = False
    lock_reason: str = ""
    head_oid: str | None = None
    dirty_files: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def is_expired(self, now: float | None = None) -> bool:
        ts = time.time() if now is None else now
        return ts > self.lease_expires_at and not self.locked

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class WorktreeStatusReport:
    worktree_id: str
    branch_name: str
    head_oid: str | None
    exists_on_disk: bool
    is_locked: bool
    lock_reason: str
    is_expired: bool
    clean: bool
    modified_files: tuple[str, ...]
    untracked_files: tuple[str, ...]
    staged_files: tuple[str, ...]
    ahead_count: int = 0
    behind_count: int = 0


@dataclass(frozen=True)
class PruneResult:
    pruned_git_entries: str
    reaped_worktree_ids: tuple[str, ...]
    skipped_locked_ids: tuple[str, ...]
    errors: tuple[str, ...]


def validate_worktree_id(worktree_id: str) -> str:
    clean = (worktree_id or "").strip()
    if not clean or ".." in clean or not _WORKTREE_ID_RE.fullmatch(clean):
        raise WorktreeError(f"Invalid worktree identifier: {worktree_id!r}")
    return clean


def validate_agent_id(agent_id: str) -> str:
    clean = (agent_id or "").strip()
    if not clean or not _AGENT_ID_RE.fullmatch(clean):
        raise WorktreeError(f"Invalid agent identifier: {agent_id!r}")
    return clean


def normalize_branch_name(branch_name: str) -> str:
    clean = (branch_name or "").strip()
    if clean.startswith("refs/heads/"):
        clean = clean[len("refs/heads/") :]
    validate_ref_name(f"refs/heads/{clean}")
    return clean


def parse_porcelain_worktree_list(output: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] = {}
    for line in output.splitlines():
        if not line.strip():
            if current:
                entries.append(current)
                current = {}
            continue
        if line.startswith("worktree "):
            current["path"] = line[9:].strip()
        elif line.startswith("HEAD "):
            current["head"] = line[5:].strip()
        elif line.startswith("branch "):
            branch_ref = line[7:].strip()
            current["branch"] = branch_ref[len("refs/heads/") :] if branch_ref.startswith("refs/heads/") else branch_ref
        elif line == "bare":
            current["bare"] = True
        elif line == "detached":
            current["detached"] = True
        elif line == "locked" or line.startswith("locked "):
            current["locked"] = True
            current["lock_reason"] = line[7:].strip() if len(line) > 7 else ""
        elif line == "prunable" or line.startswith("prunable "):
            current["prunable"] = True
            current["prune_reason"] = line[9:].strip() if len(line) > 9 else ""
    if current:
        entries.append(current)
    return entries


def parse_git_status_porcelain(output: str) -> tuple[list[str], list[str], list[str]]:
    staged: list[str] = []
    modified: list[str] = []
    untracked: list[str] = []
    for raw_line in output.splitlines():
        if len(raw_line) < 4:
            continue
        index_code = raw_line[0]
        wt_code = raw_line[1]
        file_path = raw_line[3:].strip()
        if " -> " in file_path:
            file_path = file_path.split(" -> ", 1)[1]
        if index_code == "?" and wt_code == "?":
            untracked.append(file_path)
            continue
        if index_code != " ":
            staged.append(file_path)
        if wt_code != " ":
            modified.append(file_path)
    return staged, modified, untracked


class WorktreeManager:
    """Manages isolated Git worktrees for concurrent AI coding agents."""

    def __init__(
        self,
        worktree_base_dir: Path,
        *,
        git_binary: str = "git",
        max_active_per_repo: int = MAX_ACTIVE_WORKTREES_PER_REPO,
        default_lease_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> None:
        self.base_dir = worktree_base_dir.resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.git_binary = git_binary
        self.max_active_per_repo = max_active_per_repo
        self.default_lease_seconds = default_lease_seconds
        self._registry_file = self.base_dir / ".anvilgit_worktrees.json"
        self._lock = threading.Lock()
        self._leases: dict[str, WorktreeLease] = {}
        self._load_registry()

    def _load_registry(self) -> None:
        if not self._registry_file.is_file():
            return
        try:
            raw = json.loads(self._registry_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(raw, dict):
            return
        for wt_id, payload in raw.items():
            if not isinstance(payload, dict):
                continue
            try:
                self._leases[wt_id] = WorktreeLease(**payload)
            except TypeError:
                continue

    def _save_registry(self) -> None:
        payload = {wt_id: lease.to_dict() for wt_id, lease in sorted(self._leases.items())}
        tmp_path = self._registry_file.with_name(f".{self._registry_file.name}.{os.getpid()}.tmp")
        tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp_path, self._registry_file)

    def _run_git(self, repo_path: Path, args: list[str], *, check: bool = True, timeout: int = 30) -> subprocess.CompletedProcess[str]:
        cmd = [self.git_binary, "-C", str(repo_path), *args]
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise WorktreeError(f"Git worktree command timed out: {' '.join(args)}") from exc
        except OSError as exc:
            raise WorktreeError(f"Failed executing git binary {self.git_binary!r}: {exc}") from exc
        if check and proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip()
            raise WorktreeError(f"git {' '.join(args)} failed ({proc.returncode}): {err}")
        return proc

    def _resolve_target_path(self, worktree_id: str) -> Path:
        safe_id = validate_worktree_id(worktree_id)
        candidate = (self.base_dir / safe_id).resolve()
        if not candidate.is_relative_to(self.base_dir):
            raise WorktreeError(f"Worktree path escapes base directory: {worktree_id!r}")
        return candidate

    def _get_repo_key(self, repo_path: Path) -> str:
        return str(repo_path.resolve())

    def check_branch_conflict(self, repo_path: Path, branch_name: str, *, exclude_worktree_id: str | None = None) -> WorktreeLease | None:
        clean_branch = normalize_branch_name(branch_name)
        repo_key = self._get_repo_key(repo_path)
        for lease in self._leases.values():
            if lease.repo_path == repo_key and lease.branch_name == clean_branch and lease.status in ("active", "locked"):
                if exclude_worktree_id and lease.worktree_id == exclude_worktree_id:
                    continue
                return lease
        proc = self._run_git(repo_path, ["worktree", "list", "--porcelain"], check=False)
        if proc.returncode == 0:
            for item in parse_porcelain_worktree_list(proc.stdout):
                if item.get("branch") == clean_branch:
                    item_path = str(Path(item["path"]).resolve())
                    if exclude_worktree_id and exclude_worktree_id in self._leases:
                        if self._leases[exclude_worktree_id].worktree_path == item_path:
                            continue
                    now = time.time()
                    return WorktreeLease(
                        worktree_id="external",
                        repo_path=repo_key,
                        worktree_path=item_path,
                        branch_name=clean_branch,
                        base_ref=clean_branch,
                        agent_id="external-git",
                        session_id=None,
                        created_at=now,
                        lease_expires_at=now,
                        status="locked" if item.get("locked") else "active",
                        locked=bool(item.get("locked")),
                        head_oid=item.get("head"),
                    )
        return None

    def _branch_exists(self, repo_path: Path, branch_name: str) -> bool:
        proc = self._run_git(repo_path, ["show-ref", "--verify", "--quiet", f"refs/heads/{branch_name}"], check=False)
        return proc.returncode == 0

    def _read_head_oid(self, worktree_path: Path) -> str | None:
        proc = self._run_git(worktree_path, ["rev-parse", "HEAD"], check=False)
        if proc.returncode == 0:
            return proc.stdout.strip()
        return None

    def create(
        self,
        repo_path: Path,
        branch_name: str,
        *,
        agent_id: str,
        base_ref: str = "HEAD",
        session_id: str | None = None,
        worktree_id: str | None = None,
        lease_seconds: int | None = None,
        create_branch: bool = True,
        metadata: dict[str, Any] | None = None,
    ) -> WorktreeLease:
        repo_resolved = repo_path.resolve()
        if not repo_resolved.is_dir():
            raise WorktreeError(f"Repository path does not exist: {repo_resolved}")
        clean_branch = normalize_branch_name(branch_name)
        clean_agent = validate_agent_id(agent_id)
        wt_id = validate_worktree_id(worktree_id or f"wt-{uuid.uuid4().hex[:12]}")
        target_path = self._resolve_target_path(wt_id)
        ttl = max(60, int(lease_seconds or self.default_lease_seconds))
        with self._lock:
            if wt_id in self._leases and self._leases[wt_id].status != "removed":
                raise WorktreeConflictError(f"Worktree ID already registered: {wt_id}")
            if target_path.exists():
                raise WorktreeConflictError(f"Worktree directory already exists: {target_path}")
            repo_key = self._get_repo_key(repo_resolved)
            active_count = sum(1 for item in self._leases.values() if item.repo_path == repo_key and item.status in ("active", "locked"))
            if active_count >= self.max_active_per_repo:
                raise WorktreeError(f"Maximum active worktrees ({self.max_active_per_repo}) reached for repository")
            conflict = self.check_branch_conflict(repo_resolved, clean_branch)
            if conflict is not None:
                raise WorktreeConflictError(
                    f"Branch '{clean_branch}' is already checked out by worktree '{conflict.worktree_id}' ({conflict.agent_id})"
                )
            if self._branch_exists(repo_resolved, clean_branch):
                git_args = ["worktree", "add", str(target_path), clean_branch]
            elif create_branch:
                git_args = ["worktree", "add", "-b", clean_branch, str(target_path), base_ref]
            else:
                raise WorktreeError(f"Branch '{clean_branch}' does not exist and create_branch=False")
            self._run_git(repo_resolved, git_args, check=True)
            now = time.time()
            lease = WorktreeLease(
                worktree_id=wt_id,
                repo_path=repo_key,
                worktree_path=str(target_path),
                branch_name=clean_branch,
                base_ref=base_ref,
                agent_id=clean_agent,
                session_id=session_id,
                created_at=now,
                lease_expires_at=now + ttl,
                status="active",
                locked=False,
                head_oid=self._read_head_oid(target_path),
                metadata=dict(metadata or {}),
            )
            self._leases[wt_id] = lease
            self._save_registry()
            return lease

    def get(self, worktree_id: str) -> WorktreeLease:
        wt_id = validate_worktree_id(worktree_id)
        lease = self._leases.get(wt_id)
        if lease is None or lease.status == "removed":
            raise WorktreeNotFoundError(f"Worktree not found: {wt_id}")
        return lease

    def list_worktrees(
        self,
        *,
        repo_path: Path | None = None,
        agent_id: str | None = None,
        include_removed: bool = False,
    ) -> list[WorktreeLease]:
        repo_key = self._get_repo_key(repo_path) if repo_path else None
        results: list[WorktreeLease] = []
        for lease in sorted(self._leases.values(), key=lambda item: item.created_at):
            if not include_removed and lease.status == "removed":
                continue
            if repo_key and lease.repo_path != repo_key:
                continue
            if agent_id and lease.agent_id != agent_id:
                continue
            results.append(lease)
        return results

    def list_git_worktrees(self, repo_path: Path) -> list[dict[str, Any]]:
        proc = self._run_git(repo_path.resolve(), ["worktree", "list", "--porcelain"], check=True)
        return parse_porcelain_worktree_list(proc.stdout)

    def lock(self, worktree_id: str, *, reason: str = "agent execution in progress") -> WorktreeLease:
        clean_reason = (reason or "locked").replace("\n", " ").strip()[:180]
        with self._lock:
            lease = self.get(worktree_id)
            if not lease.locked:
                self._run_git(Path(lease.repo_path), ["worktree", "lock", "--reason", clean_reason, lease.worktree_path], check=True)
            lease.locked = True
            lease.lock_reason = clean_reason
            lease.status = "locked"
            self._save_registry()
            return lease

    def unlock(self, worktree_id: str) -> WorktreeLease:
        with self._lock:
            lease = self.get(worktree_id)
            if lease.locked:
                self._run_git(Path(lease.repo_path), ["worktree", "unlock", lease.worktree_path], check=False)
            lease.locked = False
            lease.lock_reason = ""
            lease.status = "active"
            self._save_registry()
            return lease

    def renew_lease(self, worktree_id: str, *, extend_seconds: int = DEFAULT_LEASE_SECONDS) -> WorktreeLease:
        extension = max(60, int(extend_seconds))
        with self._lock:
            lease = self.get(worktree_id)
            base_ts = max(time.time(), lease.lease_expires_at)
            lease.lease_expires_at = base_ts + extension
            self._save_registry()
            return lease

    def status(self, worktree_id: str) -> WorktreeStatusReport:
        lease = self.get(worktree_id)
        wt_path = Path(lease.worktree_path)
        exists = wt_path.is_dir()
        if not exists:
            return WorktreeStatusReport(
                worktree_id=lease.worktree_id,
                branch_name=lease.branch_name,
                head_oid=lease.head_oid,
                exists_on_disk=False,
                is_locked=lease.locked,
                lock_reason=lease.lock_reason,
                is_expired=lease.is_expired(),
                clean=True,
                modified_files=(),
                untracked_files=(),
                staged_files=(),
            )
        status_proc = self._run_git(wt_path, ["status", "--porcelain=v1"], check=False)
        staged, modified, untracked = parse_git_status_porcelain(status_proc.stdout if status_proc.returncode == 0 else "")
        head_oid = self._read_head_oid(wt_path)
        ahead, behind = 0, 0
        rev_proc = self._run_git(wt_path, ["rev-list", "--left-right", "--count", f"{lease.base_ref}...HEAD"], check=False)
        if rev_proc.returncode == 0:
            parts = rev_proc.stdout.strip().split()
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                behind, ahead = int(parts[0]), int(parts[1])
        lease.head_oid = head_oid
        lease.dirty_files = sorted(set(staged + modified + untracked))
        return WorktreeStatusReport(
            worktree_id=lease.worktree_id,
            branch_name=lease.branch_name,
            head_oid=head_oid,
            exists_on_disk=True,
            is_locked=lease.locked,
            lock_reason=lease.lock_reason,
            is_expired=lease.is_expired(),
            clean=not (staged or modified or untracked),
            modified_files=tuple(modified),
            untracked_files=tuple(untracked),
            staged_files=tuple(staged),
            ahead_count=ahead,
            behind_count=behind,
        )

    def remove(self, worktree_id: str, *, force: bool = False) -> WorktreeLease:
        with self._lock:
            lease = self.get(worktree_id)
            if lease.locked and not force:
                raise WorktreeLockError(f"Worktree '{lease.worktree_id}' is locked: {lease.lock_reason}")
            if lease.locked and force:
                self._run_git(Path(lease.repo_path), ["worktree", "unlock", lease.worktree_path], check=False)
                lease.locked = False
                lease.lock_reason = ""
            wt_path = Path(lease.worktree_path)
            args = ["worktree", "remove"]
            if force:
                args.append("--force")
            args.append(str(wt_path))
            proc = self._run_git(Path(lease.repo_path), args, check=False)
            if proc.returncode != 0:
                if wt_path.exists() and force:
                    shutil.rmtree(wt_path, ignore_errors=False)
                    self._run_git(Path(lease.repo_path), ["worktree", "prune"], check=False)
                elif wt_path.exists():
                    raise WorktreeError(f"Failed removing worktree '{lease.worktree_id}': {proc.stderr.strip()}")
            lease.status = "removed"
            self._save_registry()
            return lease

    def prune(self, repo_path: Path, *, now: float | None = None, force_dirty: bool = False) -> PruneResult:
        repo_resolved = repo_path.resolve()
        repo_key = self._get_repo_key(repo_resolved)
        current_ts = time.time() if now is None else now
        reaped: list[str] = []
        skipped_locked: list[str] = []
        errors: list[str] = []
        candidates = [
            lease
            for lease in list(self._leases.values())
            if lease.repo_path == repo_key and lease.status in ("active", "locked")
        ]
        for lease in candidates:
            if lease.locked:
                skipped_locked.append(lease.worktree_id)
                continue
            if not lease.is_expired(current_ts):
                continue
            try:
                self.remove(lease.worktree_id, force=force_dirty)
                reaped.append(lease.worktree_id)
            except WorktreeError as exc:
                errors.append(f"{lease.worktree_id}: {exc}")
        git_prune = self._run_git(repo_resolved, ["worktree", "prune", "--verbose"], check=False)
        prune_out = (git_prune.stdout + git_prune.stderr).strip()
        return PruneResult(
            pruned_git_entries=prune_out,
            reaped_worktree_ids=tuple(reaped),
            skipped_locked_ids=tuple(skipped_locked),
            errors=tuple(errors),
        )

    def reconcile_registry(self, repo_path: Path) -> dict[str, Any]:
        """Reconcile JSON lease records against live disk state and git worktree list."""
        repo_resolved = repo_path.resolve()
        repo_key = self._get_repo_key(repo_resolved)
        git_entries = self.list_git_worktrees(repo_resolved)
        known_git_paths = {str(Path(item["path"]).resolve()) for item in git_entries if item.get("path")}
        missing_on_disk: list[str] = []
        missing_in_git: list[str] = []
        untracked_git_paths: list[str] = []
        tracked_paths: set[str] = set()
        with self._lock:
            for lease in self._leases.values():
                if lease.repo_path != repo_key or lease.status == "removed":
                    continue
                resolved_wt = str(Path(lease.worktree_path).resolve())
                tracked_paths.add(resolved_wt)
                if not Path(lease.worktree_path).is_dir():
                    missing_on_disk.append(lease.worktree_id)
                if resolved_wt not in known_git_paths:
                    missing_in_git.append(lease.worktree_id)
            for item in git_entries:
                path_raw = item.get("path")
                if not path_raw or item.get("bare"):
                    continue
                resolved_item = str(Path(path_raw).resolve())
                if resolved_item != repo_key and resolved_item not in tracked_paths:
                    untracked_git_paths.append(resolved_item)
        return {
            "repo_path": repo_key,
            "git_worktree_count": len(git_entries),
            "tracked_count": len(tracked_paths),
            "missing_on_disk": sorted(missing_on_disk),
            "missing_in_git": sorted(missing_in_git),
            "untracked_git_paths": sorted(untracked_git_paths),
            "healthy": not (missing_on_disk or missing_in_git),
        }

    def snapshot_summary(self, *, repo_path: Path | None = None, now: float | None = None) -> dict[str, Any]:
        """Compute aggregate utilization and lease health metrics across worktrees."""
        ts = time.time() if now is None else now
        leases = self.list_worktrees(repo_path=repo_path, include_removed=False)
        by_agent: dict[str, int] = {}
        active = 0
        locked = 0
        expired = 0
        dirty = 0
        for lease in leases:
            by_agent[lease.agent_id] = by_agent.get(lease.agent_id, 0) + 1
            if lease.locked:
                locked += 1
            else:
                active += 1
            if lease.is_expired(ts):
                expired += 1
            if lease.dirty_files:
                dirty += 1
        return {
            "total_live": len(leases),
            "active_unlocked": active,
            "locked": locked,
            "expired": expired,
            "dirty": dirty,
            "by_agent": dict(sorted(by_agent.items())),
            "max_per_repo": self.max_active_per_repo,
        }

    def check_merge_base(self, worktree_id: str, target_ref: str = "main") -> dict[str, Any]:
        """Inspect divergence and fast-forward eligibility against a target ref."""
        lease = self.get(worktree_id)
        wt_path = Path(lease.worktree_path)
        if not wt_path.is_dir():
            raise WorktreeError(f"Worktree directory missing for {worktree_id}")
        mb_proc = self._run_git(wt_path, ["merge-base", target_ref, "HEAD"], check=False)
        if mb_proc.returncode != 0:
            return {"worktree_id": worktree_id, "target_ref": target_ref, "merge_base": None, "can_fast_forward": False, "error": mb_proc.stderr.strip()}
        merge_base = mb_proc.stdout.strip()
        target_proc = self._run_git(wt_path, ["rev-parse", target_ref], check=False)
        target_oid = target_proc.stdout.strip() if target_proc.returncode == 0 else ""
        counts_proc = self._run_git(wt_path, ["rev-list", "--left-right", "--count", f"{target_ref}...HEAD"], check=False)
        behind, ahead = 0, 0
        if counts_proc.returncode == 0:
            toks = counts_proc.stdout.strip().split()
            if len(toks) == 2 and toks[0].isdigit() and toks[1].isdigit():
                behind, ahead = int(toks[0]), int(toks[1])
        return {
            "worktree_id": worktree_id,
            "target_ref": target_ref,
            "target_oid": target_oid,
            "merge_base": merge_base,
            "ahead": ahead,
            "behind": behind,
            "can_fast_forward": bool(target_oid and merge_base == target_oid),
        }
