"""Typed synchronous SDK resource for Git LFS objects, pointers, chunking, file locks, and SSH keys."""

from __future__ import annotations

import base64
import hashlib
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ..pagination import Page
from .base import (
    BaseSyncResource,
    coerce_bool,
    coerce_int,
    coerce_str_list,
    compact_dict,
    encode_path_segment,
)

_LFS_LOCKS_PREFIX = "/api/v1/lfs-locks"
_SSH_KEYS_PREFIX = "/api/v1/ssh-keys"
_OID_RE = re.compile(r"^[0-9a-f]{64}$")
_POINTER_VERSION = "https://git-lfs.github.com/spec/v1"


@dataclass(slots=True)
class LfsObjectModel:
    """Typed Git LFS object metadata returned by /api/v1/lfs-objects."""

    id: str
    repo_id: str = ""
    oid: str = ""
    size_bytes: int = 0
    size_mb: float = 0.0
    storage_backend: str = "local_chunked"
    content_type: str = "application/octet-stream"
    chunk_count: int = 1
    verified: bool = False
    state: str = "pending"
    pointer_text: str = ""
    download_count: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def short_oid(self) -> str:
        return self.oid[:12]

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> LfsObjectModel:
        return cls(
            id=str(data.get("id", "")),
            repo_id=str(data.get("repo_id", "")),
            oid=str(data.get("oid", "")),
            size_bytes=coerce_int(data.get("size_bytes"), 0),
            size_mb=float(data.get("size_mb") or 0.0),
            storage_backend=str(data.get("storage_backend", "local_chunked")),
            content_type=str(data.get("content_type", "application/octet-stream")),
            chunk_count=coerce_int(data.get("chunk_count"), 1),
            verified=coerce_bool(data.get("verified"), False),
            state=str(data.get("state", "pending")),
            pointer_text=str(data.get("pointer_text", "")),
            download_count=coerce_int(data.get("download_count"), 0),
            raw=dict(data),
        )


@dataclass(slots=True)
class LfsLockModel:
    """Typed Git LFS file lock record returned by /api/v1/lfs-locks."""

    id: str
    repo_id: str = ""
    lock_code: str = ""
    path: str = ""
    refspec: str = "refs/heads/main"
    owner_name: str = ""
    state: str = "active"
    is_expired: bool = False
    reason: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_active(self) -> bool:
        return self.state == "active" and not self.is_expired

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> LfsLockModel:
        return cls(
            id=str(data.get("id", "")),
            repo_id=str(data.get("repo_id", "")),
            lock_code=str(data.get("lock_code", "")),
            path=str(data.get("path", "")),
            refspec=str(data.get("refspec", "refs/heads/main")),
            owner_name=str(data.get("owner_name", "")),
            state=str(data.get("state", "active")),
            is_expired=coerce_bool(data.get("is_expired"), False),
            reason=str(data.get("reason", "")),
            raw=dict(data),
        )


@dataclass(slots=True)
class SshKeyModel:
    """Typed OpenSSH public key metadata returned by /api/v1/ssh-keys."""

    id: str
    org_id: str = ""
    key_code: str = ""
    title: str = ""
    key_type: str = "ssh-ed25519"
    fingerprint_sha256: str = ""
    fingerprint_display: str = ""
    bit_length: int = 256
    scopes: list[str] = field(default_factory=list)
    is_agent_key: bool = False
    is_signing_key: bool = False
    state: str = "active"
    is_usable: bool = True
    usage_count: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> SshKeyModel:
        return cls(
            id=str(data.get("id", "")),
            org_id=str(data.get("org_id", "")),
            key_code=str(data.get("key_code", "")),
            title=str(data.get("title", "")),
            key_type=str(data.get("key_type", "ssh-ed25519")),
            fingerprint_sha256=str(data.get("fingerprint_sha256", "")),
            fingerprint_display=str(data.get("fingerprint_display", "")),
            bit_length=coerce_int(data.get("bit_length"), 256),
            scopes=coerce_str_list(data.get("scopes_json")),
            is_agent_key=coerce_bool(data.get("is_agent_key"), False),
            is_signing_key=coerce_bool(data.get("is_signing_key"), False),
            state=str(data.get("state", "active")),
            is_usable=coerce_bool(data.get("is_usable"), True),
            usage_count=coerce_int(data.get("usage_count"), 0),
            raw=dict(data),
        )


def format_lfs_pointer_text(oid: str, size_bytes: int) -> str:
    """Format a canonical Git LFS v1 pointer string locally."""
    clean = oid.strip().lower().removeprefix("sha256:")
    if not _OID_RE.fullmatch(clean):
        raise ValueError(f"Invalid SHA-256 LFS OID: {oid!r}")
    if size_bytes < 0:
        raise ValueError("size_bytes must be non-negative")
    return f"version {_POINTER_VERSION}\noid sha256:{clean}\nsize {size_bytes}\n"


def parse_local_lfs_pointer(pointer_text: str) -> dict[str, Any]:
    """Parse a Git LFS v1 pointer text blob without making a network round-trip."""
    kv: dict[str, str] = {}
    for line in (pointer_text or "").splitlines():
        if not line.strip():
            continue
        parts = line.split(" ", 1)
        if len(parts) != 2:
            raise ValueError(f"Malformed LFS pointer line: {line!r}")
        kv[parts[0].strip()] = parts[1].strip()
    if kv.get("version") != _POINTER_VERSION:
        raise ValueError(f"Unsupported pointer version: {kv.get('version')!r}")
    oid_val = kv.get("oid", "").removeprefix("sha256:")
    if not _OID_RE.fullmatch(oid_val):
        raise ValueError(f"Invalid pointer OID: {kv.get('oid')!r}")
    size_str = kv.get("size", "")
    if not size_str.isdigit():
        raise ValueError(f"Invalid pointer size: {size_str!r}")
    return {"version": _POINTER_VERSION, "oid": oid_val, "size_bytes": int(size_str)}


def preview_ssh_fingerprint(public_key_line: str) -> str:
    """Compute OpenSSH SHA256:<base64> fingerprint preview client-side."""
    parts = (public_key_line or "").strip().split()
    if len(parts) < 2:
        raise ValueError("Expected '<key-type> <base64-blob> [comment]'")
    raw_blob = base64.b64decode(parts[1].encode("ascii"), validate=True)
    digest = hashlib.sha256(raw_blob).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def estimate_lfs_chunk_plan(size_bytes: int, *, chunk_size: int = 4_194_304) -> dict[str, Any]:
    """Estimate upload chunk count and final tail part size for resumable LFS transfers."""
    if size_bytes < 0 or chunk_size < 1024:
        raise ValueError("size_bytes must be >= 0 and chunk_size >= 1024")
    if size_bytes == 0:
        return {"total_bytes": 0, "chunk_size": chunk_size, "chunk_count": 0, "last_chunk_bytes": 0}
    full_chunks, remainder = divmod(size_bytes, chunk_size)
    total_chunks = full_chunks + (1 if remainder else 0)
    return {
        "total_bytes": size_bytes,
        "chunk_size": chunk_size,
        "chunk_count": total_chunks,
        "last_chunk_bytes": remainder if remainder else chunk_size,
    }


def detect_local_lock_conflicts(
    changed_paths: Sequence[str],
    locks: Sequence[LfsLockModel],
    *,
    actor_name: str,
) -> list[dict[str, str]]:
    """Identify local path collisions against active LFS locks owned by other users."""
    norm_paths = {p.replace("\\", "/").lstrip("./") for p in changed_paths if p.strip()}
    conflicts: list[dict[str, str]] = []
    for lock in locks:
        if not lock.is_active:
            continue
        if lock.path in norm_paths and lock.owner_name != actor_name:
            conflicts.append({"path": lock.path, "owner": lock.owner_name, "lock_code": lock.lock_code})
    return conflicts


def summarize_lfs_ssh_posture(
    objects: Sequence[LfsObjectModel],
    locks: Sequence[LfsLockModel],
    keys: Sequence[SshKeyModel],
) -> dict[str, Any]:
    """Aggregate combined storage integrity, lock contention, and SSH key posture."""
    total_bytes = sum(o.size_bytes for o in objects)
    verified = sum(1 for o in objects if o.verified)
    corrupt = sum(1 for o in objects if o.state == "corrupt")
    active_locks = sum(1 for lk in locks if lk.is_active)
    key_types = Counter(k.key_type for k in keys if k.state == "active")
    return {
        "objects_total": len(objects),
        "objects_verified": verified,
        "objects_corrupt": corrupt,
        "total_mb": round(total_bytes / 1048576.0, 2),
        "active_locks": active_locks,
        "active_ssh_keys": sum(1 for k in keys if k.state == "active"),
        "revoked_ssh_keys": sum(1 for k in keys if k.state == "revoked"),
        "ssh_key_types": dict(key_types),
    }


def build_dual_clone_snippet(org_slug: str, repo_slug: str, *, host: str = "anvilgit.local") -> dict[str, str]:
    """Construct matching HTTPS and SSH Git clone strings for UI or CLI helpers."""
    org = org_slug.strip().strip("/")
    repo = repo_slug.strip().strip("/").removesuffix(".git")
    if not org or not repo:
        raise ValueError("org_slug and repo_slug must be non-empty")
    return {
        "https": f"https://{host}/git/{org}/{repo}.git",
        "ssh": f"git@anvilgit:{org}/{repo}.git",
    }


class LfsAndSshResource(BaseSyncResource[LfsObjectModel]):
    """Synchronous client covering /api/v1/lfs-objects, /api/v1/lfs-locks, and /api/v1/ssh-keys."""

    resource_path = "/api/v1/lfs-objects"
    resource_name = "lfs_object"

    def parse_item(self, payload: Mapping[str, Any]) -> LfsObjectModel:
        return LfsObjectModel.from_payload(payload)

    def list_objects(
        self,
        *,
        repo_id: str | None = None,
        state: str | None = None,
        verified: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Page[LfsObjectModel]:
        return self.list_page(
            params=compact_dict({"repo_id": repo_id, "state": state, "verified": verified, "limit": limit, "offset": offset})
        )

    def register_object(
        self,
        *,
        repo_id: str | None = None,
        oid: str | None = None,
        size_bytes: int | None = None,
        storage_backend: str | None = None,
        content_type: str | None = None,
    ) -> LfsObjectModel:
        body = compact_dict(
            {
                "repo_id": repo_id,
                "oid": oid,
                "size_bytes": size_bytes,
                "storage_backend": storage_backend,
                "content_type": content_type,
            }
        )
        return self.parse_item(self._request("POST", "", json_body=body))

    def verify_object(self, object_id: str, *, observed_sha256: str | None = None) -> dict[str, Any]:
        seg = encode_path_segment(object_id, label="object_id")
        body = compact_dict({"observed_sha256": observed_sha256})
        return dict(self._request("POST", f"{seg}/verify", json_body=body))

    def object_pointer(self, object_id: str) -> str:
        seg = encode_path_segment(object_id, label="object_id")
        raw = self._request("GET", f"{seg}/pointer")
        return raw if isinstance(raw, str) else str(raw)

    def parse_pointer(self, pointer_text: str) -> dict[str, Any]:
        return dict(self._request("POST", "parse-pointer", json_body={"pointer_text": pointer_text}))

    def build_pointer(self, *, content: str | None = None, oid: str | None = None, size_bytes: int | None = None) -> dict[str, Any]:
        return dict(self._request("POST", "build-pointer", json_body=compact_dict({"content": content, "oid": oid, "size_bytes": size_bytes})))

    def batch(self, operation: str, objects: Sequence[Mapping[str, Any]], *, org: str = "anvil-labs", repo: str = "anvil-core") -> dict[str, Any]:
        return dict(self._request("POST", "batch", json_body={"operation": operation, "org": org, "repo": repo, "objects": list(objects)}))

    def storage_summary(self) -> dict[str, Any]:
        return dict(self._request("GET", "storage-summary"))

    def stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._request("GET", "stats", params=compact_dict({"repo_id": repo_id})))

    def list_locks(self, *, repo_id: str | None = None, state: str | None = None, limit: int = 50) -> list[LfsLockModel]:
        data = self._transport.request("GET", _LFS_LOCKS_PREFIX, params=compact_dict({"repo_id": repo_id, "state": state, "limit": limit}))
        return [LfsLockModel.from_payload(item) for item in (data.get("items") or [])]

    def acquire_lock(
        self,
        path: str,
        *,
        repo_id: str | None = None,
        owner_name: str = "anvil-agent",
        refspec: str = "refs/heads/main",
        reason: str = "",
        ttl_hours: int | None = None,
    ) -> LfsLockModel:
        body = compact_dict(
            {
                "repo_id": repo_id,
                "path": path,
                "owner_name": owner_name,
                "refspec": refspec,
                "reason": reason,
                "ttl_hours": ttl_hours,
            }
        )
        return LfsLockModel.from_payload(self._transport.request("POST", _LFS_LOCKS_PREFIX, json_body=body))

    def unlock(self, lock_id: str, *, actor_name: str = "", force: bool = False) -> dict[str, Any]:
        seg = encode_path_segment(lock_id, label="lock_id")
        body = compact_dict({"actor_name": actor_name or None, "force": force})
        return dict(self._transport.request("POST", f"{_LFS_LOCKS_PREFIX}/{seg}/unlock", json_body=body))

    def force_unlock(self, lock_id: str, *, actor_name: str = "admin-override") -> dict[str, Any]:
        seg = encode_path_segment(lock_id, label="lock_id")
        return dict(self._transport.request("POST", f"{_LFS_LOCKS_PREFIX}/{seg}/force-unlock", json_body={"actor_name": actor_name}))

    def verify_locks(self, *, repo_id: str | None = None, actor_name: str = "anvil-agent") -> dict[str, Any]:
        return dict(self._transport.request("POST", f"{_LFS_LOCKS_PREFIX}/verify", json_body=compact_dict({"repo_id": repo_id, "actor_name": actor_name})))

    def check_push_conflicts(self, changed_paths: Sequence[str], *, repo_id: str | None = None, actor_name: str = "anvil-agent") -> dict[str, Any]:
        return dict(
            self._transport.request(
                "POST",
                f"{_LFS_LOCKS_PREFIX}/check-push-conflicts",
                json_body=compact_dict({"repo_id": repo_id, "actor_name": actor_name, "changed_paths": list(changed_paths)}),
            )
        )

    def lock_stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_LFS_LOCKS_PREFIX}/stats", params=compact_dict({"repo_id": repo_id})))

    def list_ssh_keys(self, *, org_id: str | None = None, state: str | None = None, limit: int = 50) -> list[SshKeyModel]:
        data = self._transport.request("GET", _SSH_KEYS_PREFIX, params=compact_dict({"org_id": org_id, "state": state, "limit": limit}))
        return [SshKeyModel.from_payload(item) for item in (data.get("items") or [])]

    def register_ssh_key(
        self,
        *,
        title: str = "Agent Ed25519 Key",
        public_key: str | None = None,
        scopes: Sequence[str] = ("git:read", "git:write"),
        is_agent_key: bool = False,
        is_signing_key: bool = False,
    ) -> SshKeyModel:
        body = compact_dict(
            {
                "title": title,
                "public_key": public_key,
                "scopes_json": list(scopes),
                "is_agent_key": is_agent_key,
                "is_signing_key": is_signing_key,
            }
        )
        return SshKeyModel.from_payload(self._transport.request("POST", _SSH_KEYS_PREFIX, json_body=body))

    def revoke_ssh_key(self, key_id: str, *, reason: str = "manual_revocation") -> dict[str, Any]:
        seg = encode_path_segment(key_id, label="key_id")
        return dict(self._transport.request("POST", f"{_SSH_KEYS_PREFIX}/{seg}/revoke", json_body={"reason": reason}))

    def rotate_ssh_key(self, key_id: str, *, new_title: str = "Rotated Ed25519 Key", reason: str = "scheduled_rotation") -> dict[str, Any]:
        seg = encode_path_segment(key_id, label="key_id")
        return dict(self._transport.request("POST", f"{_SSH_KEYS_PREFIX}/{seg}/rotate", json_body={"new_title": new_title, "reason": reason}))

    def authorize_ssh_command(self, ssh_original_command: str, *, scopes: Sequence[str] = ("git:read",)) -> dict[str, Any]:
        return dict(
            self._transport.request(
                "POST",
                f"{_SSH_KEYS_PREFIX}/authorize-command",
                json_body={"ssh_original_command": ssh_original_command, "scopes": list(scopes)},
            )
        )

    def ssh_config(self, *, host_alias: str = "anvilgit", port: int = 2222) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_SSH_KEYS_PREFIX}/ssh-config", params={"host_alias": host_alias, "port": port}))

    def v2_health(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", "/api/v2/github-ai/lfs-ssh/health", params=compact_dict({"repo_id": repo_id})))

    def ssh_stats(self, *, org_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_SSH_KEYS_PREFIX}/stats", params=compact_dict({"org_id": org_id})))

    def parse_ssh_key(self, public_key: str) -> dict[str, Any]:
        return dict(self._transport.request("POST", f"{_SSH_KEYS_PREFIX}/parse", json_body={"public_key": public_key}))

    def clone_urls(self, org_slug: str, repo_slug: str) -> dict[str, Any]:
        o_seg = encode_path_segment(org_slug, label="org_slug")
        r_seg = encode_path_segment(repo_slug, label="repo_slug")
        return dict(self._transport.request("GET", f"{_SSH_KEYS_PREFIX}/clone-urls/{o_seg}/{r_seg}"))

    def extend_lock(self, lock_id: str, *, hours: int = 24) -> dict[str, Any]:
        seg = encode_path_segment(lock_id, label="lock_id")
        return dict(self._transport.request("POST", f"{_LFS_LOCKS_PREFIX}/{seg}/extend", json_body={"hours": hours}))

    def active_locks(self, *, repo_id: str | None = None) -> list[LfsLockModel]:
        resp = self._transport.request("GET", f"{_LFS_LOCKS_PREFIX}/active", params=compact_dict({"repo_id": repo_id}))
        return [LfsLockModel.from_payload(x) for x in (resp.get("items") or [])]

    def expired_locks(self, *, repo_id: str | None = None) -> list[LfsLockModel]:
        resp = self._transport.request("GET", f"{_LFS_LOCKS_PREFIX}/expired", params=compact_dict({"repo_id": repo_id}))
        return [LfsLockModel.from_payload(x) for x in (resp.get("items") or [])]

    def expire_overdue_locks(self) -> dict[str, Any]:
        return dict(self._transport.request("POST", f"{_LFS_LOCKS_PREFIX}/expire-overdue"))

    def batch_acquire_locks(
        self,
        paths: Sequence[str],
        *,
        repo_id: str | None = None,
        owner_name: str = "anvil-agent",
        refspec: str = "refs/heads/main",
        reason: str = "batch lock",
    ) -> dict[str, Any]:
        body = compact_dict(
            {"repo_id": repo_id, "owner_name": owner_name, "refspec": refspec, "paths": list(paths), "reason": reason}
        )
        return dict(self._transport.request("POST", f"{_LFS_LOCKS_PREFIX}/batch-acquire", json_body=body))

    def batch_unlock_locks(self, lock_ids: Sequence[str], *, actor_name: str = "", force: bool = False) -> dict[str, Any]:
        body = compact_dict({"lock_ids": list(lock_ids), "actor_name": actor_name or None, "force": force})
        return dict(self._transport.request("POST", f"{_LFS_LOCKS_PREFIX}/batch-unlock", json_body=body))

    def lock_owners_summary(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_LFS_LOCKS_PREFIX}/owners/summary", params=compact_dict({"repo_id": repo_id})))

    def lock_history(self, path: str, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_LFS_LOCKS_PREFIX}/history/path", params=compact_dict({"path": path, "repo_id": repo_id})))

    def batch_verify_objects(self, *, repo_id: str | None = None, expected_digests: Mapping[str, str] | None = None) -> dict[str, Any]:
        body = compact_dict({"repo_id": repo_id, "expected_digests": dict(expected_digests) if expected_digests else None})
        return dict(self._request("POST", "batch-verify", json_body=body))

    def gc_candidates(self, *, stale_days: int = 30, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._request("GET", "audit/gc-candidates", params=compact_dict({"stale_days": stale_days, "repo_id": repo_id})))

    def backend_breakdown(self) -> dict[str, Any]:
        return dict(self._request("GET", "audit/backends"))

    def content_type_summary(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._request("GET", "content-types/summary", params=compact_dict({"repo_id": repo_id})))

    def unverified_objects(self, *, repo_id: str | None = None) -> list[LfsObjectModel]:
        resp = self._request("GET", "audit/unverified", params=compact_dict({"repo_id": repo_id}))
        return [self.parse_item(x) for x in (resp.get("items") or [])]

    def plan_chunks(self, *, oid: str | None = None, size_bytes: int = 10_485_760, chunk_size_bytes: int = 4_194_304) -> dict[str, Any]:
        body = compact_dict({"oid": oid, "size_bytes": size_bytes, "chunk_size_bytes": chunk_size_bytes})
        return dict(self._request("POST", "plan-chunks", json_body=body))

    def verify_sshsig(self, armored_signature: str, *, namespace: str = "git") -> dict[str, Any]:
        return dict(self._transport.request("POST", f"{_SSH_KEYS_PREFIX}/verify-sshsig", json_body={"armored_signature": armored_signature, "namespace": namespace}))

    def detect_authorized_keys_drift(self, live_file_text: str, *, org_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("POST", f"{_SSH_KEYS_PREFIX}/detect-drift", json_body=compact_dict({"org_id": org_id, "live_file_text": live_file_text})))

    def authorized_keys_bundle(self, *, org_id: str | None = None) -> str:
        raw = self._transport.request("GET", f"{_SSH_KEYS_PREFIX}/authorized-keys", params=compact_dict({"org_id": org_id}))
        return raw if isinstance(raw, str) else str(raw)

    def weak_ssh_keys(self, *, org_id: str | None = None, stale_days: int = 90) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_SSH_KEYS_PREFIX}/audit/weak-keys", params=compact_dict({"org_id": org_id, "stale_days": stale_days})))

    def expire_overdue_ssh_keys(self) -> dict[str, Any]:
        return dict(self._transport.request("POST", f"{_SSH_KEYS_PREFIX}/expire-overdue"))

    def record_ssh_key_use(self, key_id: str) -> dict[str, Any]:
        seg = encode_path_segment(key_id, label="key_id")
        return dict(self._transport.request("POST", f"{_SSH_KEYS_PREFIX}/{seg}/record-use"))

    def delete_object(self, object_id: str) -> dict[str, Any]:
        seg = encode_path_segment(object_id, label="object_id")
        return dict(self._request("DELETE", seg))

    def delete_lock(self, lock_id: str) -> dict[str, Any]:
        seg = encode_path_segment(lock_id, label="lock_id")
        return dict(self._transport.request("DELETE", f"{_LFS_LOCKS_PREFIX}/{seg}"))

    def delete_ssh_key(self, key_id: str) -> dict[str, Any]:
        seg = encode_path_segment(key_id, label="key_id")
        return dict(self._transport.request("DELETE", f"{_SSH_KEYS_PREFIX}/{seg}"))

    def validate_lock_path(self, path: str) -> dict[str, Any]:
        return dict(self._transport.request("POST", f"{_LFS_LOCKS_PREFIX}/validate-path", json_body={"path": path}))

