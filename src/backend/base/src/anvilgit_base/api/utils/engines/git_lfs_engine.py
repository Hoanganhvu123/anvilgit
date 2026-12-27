"""Git LFS Batch API, canonical pointer codec, chunked local/S3-compatible store, SHA-256 verification, and file lock FSM."""

from __future__ import annotations

import hashlib
import hmac
import math
import os
import re
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.db.models import LfsLock, LfsObject
from anvilgit_base.db.models_github_ai import validate_lfs_oid
from anvilgit_base.git_core.smart_http import TraversalBlockedError, validate_repo_slug

LFS_MEDIA_TYPE = "application/vnd.git-lfs+json"
LFS_POINTER_VERSION = "https://git-lfs.github.com/spec/v1"
LFS_V1_ALIASES = frozenset(
    {
        "http://git-media.io/v/2",
        "https://hawser.github.com/spec/v1",
        LFS_POINTER_VERSION,
    }
)
BLOB_SIZE_CUTOFF = 1024
DEFAULT_CHUNK_SIZE = 4 * 1024 * 1024
MAX_OBJECT_BYTES = 10 * 1024 * 1024 * 1024
MAX_BATCH_OBJECTS = 100
DEFAULT_ACTION_TTL_SECONDS = 3600
LFS_SUPPORTED_TRANSFERS = ("basic", "multipart-s3")
LFS_EXT_KEY_RE = re.compile(r"^ext-(\d+)-([A-Za-z0-9_.-]+)$")
LFS_LOCK_PATH_BAD_RE = re.compile(r"[\x00-\x1f\x7f]")
LFS_POINTER_MARKER_RE = re.compile(r"(?:git-media|hawser|git-lfs)")

LOCK_STATE_TRANSITIONS: dict[str, frozenset[str]] = {
    "active": frozenset({"released", "force_unlocked", "expired"}),
    "released": frozenset(),
    "force_unlocked": frozenset(),
    "expired": frozenset(),
}


class LfsError(Exception):
    """Base error mapped cleanly to Git LFS HTTP status responses."""

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class LfsPointerError(LfsError):
    """Raised when a candidate blob fails Git LFS v1 pointer syntax rules."""


class LfsLockConflictError(LfsError):
    """Raised when attempting to acquire a lock on an already-locked path."""

    def __init__(self, message: str, *, existing_lock: dict[str, Any] | None = None) -> None:
        super().__init__(message, status_code=409)
        self.existing_lock = existing_lock or {}


@dataclass(frozen=True)
class LfsPointerExtension:
    name: str
    priority: int
    oid: str
    oid_type: str = "sha256"


@dataclass(frozen=True)
class LfsPointer:
    version: str
    oid: str
    size: int
    oid_type: str = "sha256"
    extensions: tuple[LfsPointerExtension, ...] = ()
    canonical: bool = True

    def encode(self) -> str:
        """Serialize pointer in strict Git LFS v1 canonical key order."""
        if self.size == 0 and not self.extensions:
            return ""
        lines = [f"version {LFS_POINTER_VERSION}"]
        for ext in sorted(self.extensions, key=lambda item: item.priority):
            lines.append(f"ext-{ext.priority}-{ext.name} {ext.oid_type}:{ext.oid}")
        lines.append(f"oid {self.oid_type}:{self.oid}")
        lines.append(f"size {self.size}")
        return "\n".join(lines) + "\n"

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "oid": self.oid,
            "oid_type": self.oid_type,
            "size": self.size,
            "canonical": self.canonical,
            "extensions": [asdict(ext) for ext in self.extensions],
        }


@dataclass(frozen=True)
class ChunkManifest:
    oid: str
    total_size: int
    chunk_size: int
    chunks: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "oid": self.oid,
            "total_size": self.total_size,
            "chunk_size": self.chunk_size,
            "chunk_count": len(self.chunks),
            "chunks": list(self.chunks),
        }


@dataclass(frozen=True)
class S3TargetConfig:
    endpoint_url: str
    bucket: str
    region: str = "us-east-1"
    access_key: str = "anvil-lfs"
    secret_key: str = "anvil-lfs-dev-secret"
    prefix: str = "lfs-objects"
    use_path_style: bool = True


def _rfc3339_utc(dt: datetime) -> str:
    aware = dt.astimezone(timezone.utc) if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return aware.strftime("%Y-%m-%dT%H:%M:%SZ")


def strict_validate_slug(raw: str, *, label: str = "slug") -> str:
    """Validate org/repo slug and raise HTTP 400 on traversal or illegal chars."""
    try:
        return validate_repo_slug(raw, label=label)
    except TraversalBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def strict_validate_oid(raw: str) -> str:
    """Validate lowercase 64-hex SHA-256 OID or raise HTTP 400."""
    try:
        return validate_lfs_oid(raw)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def validate_lfs_lock_path(raw_path: str) -> str:
    """Normalize a repository-relative LFS lock path and reject traversal attempts."""
    if not isinstance(raw_path, str):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="LFS lock path must be a string")
    if LFS_LOCK_PATH_BAD_RE.search(raw_path) or "\\" in raw_path:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid control/backslash in LFS path: {raw_path!r}")
    stripped = raw_path.strip().replace("\\", "/")
    if not stripped or stripped.startswith("/") or stripped.endswith("/"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"LFS lock path must be relative file path: {raw_path!r}")
    segments = stripped.split("/")
    if any(seg in ("", ".", "..") for seg in segments):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Path traversal blocked in LFS lock path: {raw_path!r}")
    return "/".join(segments)


def compute_sha256_bytes(data: bytes) -> str:
    """Compute SHA-256 hex digest for raw object bytes."""
    return hashlib.sha256(data).hexdigest()


def is_lfs_pointer_blob(blob: bytes | str) -> bool:
    """Quickly test whether a Git blob fits Git LFS v1 pointer size and header marker."""
    raw = blob.encode("utf-8", errors="ignore") if isinstance(blob, str) else blob
    if not raw or len(raw) >= BLOB_SIZE_CUTOFF:
        return False
    text = raw.decode("utf-8", errors="strict") if isinstance(blob, bytes) else blob
    return bool(LFS_POINTER_MARKER_RE.search(text)) and text.startswith("version ")


def build_lfs_pointer(
    oid: str,
    size: int,
    *,
    extensions: Sequence[LfsPointerExtension] = (),
) -> LfsPointer:
    """Construct a validated canonical Git LFS v1 pointer."""
    normalized_oid = validate_lfs_oid(oid)
    if size < 0 or size > MAX_OBJECT_BYTES:
        raise LfsPointerError(f"Pointer size {size} out of bounds [0, {MAX_OBJECT_BYTES}]")
    seen_priorities: set[int] = set()
    ordered_exts: list[LfsPointerExtension] = []
    for ext in extensions:
        if ext.priority < 0 or ext.priority in seen_priorities:
            raise LfsPointerError(f"Invalid or duplicate extension priority: {ext.priority}")
        seen_priorities.add(ext.priority)
        ordered_exts.append(
            LfsPointerExtension(
                name=ext.name,
                priority=ext.priority,
                oid=validate_lfs_oid(ext.oid),
                oid_type="sha256",
            )
        )
    ordered_exts.sort(key=lambda item: item.priority)
    return LfsPointer(
        version=LFS_POINTER_VERSION,
        oid=normalized_oid,
        size=size,
        oid_type="sha256",
        extensions=tuple(ordered_exts),
        canonical=True,
    )


def build_lfs_pointer_from_bytes(payload: bytes) -> LfsPointer:
    """Digest arbitrary bytes and return their corresponding LFS pointer."""
    return build_lfs_pointer(compute_sha256_bytes(payload), len(payload))


def parse_lfs_pointer(raw: bytes | str) -> LfsPointer:
    """Parse and validate a Git LFS v1 pointer file modeled on git-lfs/lfs/pointer.go."""
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    if not text:
        empty_oid = hashlib.sha256(b"").hexdigest()
        return LfsPointer(version=LFS_POINTER_VERSION, oid=empty_oid, size=0, canonical=True)
    if len(text.encode("utf-8")) >= BLOB_SIZE_CUTOFF:
        raise LfsPointerError("Blob size exceeds Git LFS pointer cutoff (1024 bytes)")
    if not LFS_POINTER_MARKER_RE.search(text):
        raise LfsPointerError("Missing Git LFS pointer version header marker")

    kv: dict[str, str] = {}
    extensions: list[LfsPointerExtension] = []
    seen_priorities: set[int] = set()
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line:
            continue
        parts = line.split(" ", 1)
        if len(parts) != 2:
            raise LfsPointerError(f"Malformed pointer line {lineno}: {line!r}")
        key, val = parts[0].strip(), parts[1].strip()
        ext_match = LFS_EXT_KEY_RE.fullmatch(key)
        if ext_match:
            prio = int(ext_match.group(1))
            ext_name = ext_match.group(2)
            if prio in seen_priorities:
                raise LfsPointerError(f"Duplicate pointer extension priority: {prio}")
            seen_priorities.add(prio)
            if not val.startswith("sha256:"):
                raise LfsPointerError(f"Unsupported extension OID type in {key}: {val!r}")
            ext_oid = validate_lfs_oid(val.split(":", 1)[1])
            extensions.append(LfsPointerExtension(name=ext_name, priority=prio, oid=ext_oid))
            continue
        if key not in ("version", "oid", "size"):
            raise LfsPointerError(f"Unexpected pointer key '{key}' on line {lineno}")
        if key in kv:
            raise LfsPointerError(f"Duplicate pointer key '{key}'")
        kv[key] = val

    version = kv.get("version", "")
    if version not in LFS_V1_ALIASES:
        raise LfsPointerError(f"Invalid Git LFS pointer version: {version!r}")
    oid_field = kv.get("oid", "")
    if ":" not in oid_field:
        raise LfsPointerError(f"Invalid OID format: {oid_field!r}")
    oid_type, raw_oid = oid_field.split(":", 1)
    if oid_type != "sha256":
        raise LfsPointerError(f"Unsupported LFS hash algorithm: {oid_type!r}")
    norm_oid = validate_lfs_oid(raw_oid)
    size_raw = kv.get("size", "")
    if not size_raw.isdigit():
        raise LfsPointerError(f"Invalid pointer byte size: {size_raw!r}")
    size_val = int(size_raw)
    if size_val < 0 or size_val > MAX_OBJECT_BYTES:
        raise LfsPointerError(f"Pointer size out of allowed range: {size_val}")

    ptr = LfsPointer(
        version=version,
        oid=norm_oid,
        size=size_val,
        oid_type="sha256",
        extensions=tuple(sorted(extensions, key=lambda item: item.priority)),
        canonical=False,
    )
    is_canon = ptr.encode() == text
    return LfsPointer(
        version=ptr.version,
        oid=ptr.oid,
        size=ptr.size,
        oid_type=ptr.oid_type,
        extensions=ptr.extensions,
        canonical=is_canon,
    )


def plan_chunks(oid: str, total_size: int, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> ChunkManifest:
    """Partition an LFS object into deterministic content-addressed chunk descriptors."""
    norm_oid = validate_lfs_oid(oid)
    if total_size < 0:
        raise LfsError("total_size must be non-negative")
    eff_chunk_size = max(1024, min(chunk_size, 64 * 1024 * 1024))
    if total_size == 0:
        return ChunkManifest(oid=norm_oid, total_size=0, chunk_size=eff_chunk_size, chunks=())
    count = math.ceil(total_size / eff_chunk_size)
    chunks: list[dict[str, Any]] = []
    for idx in range(count):
        offset = idx * eff_chunk_size
        length = min(eff_chunk_size, total_size - offset)
        chunks.append(
            {
                "part_number": idx + 1,
                "offset": offset,
                "length": length,
                "chunk_rel_path": f"{norm_oid[:2]}/{norm_oid[2:4]}/{norm_oid}.part{idx + 1:05d}",
            }
        )
    return ChunkManifest(oid=norm_oid, total_size=total_size, chunk_size=eff_chunk_size, chunks=tuple(chunks))


def build_s3_object_key(org: str, repo: str, oid: str, *, prefix: str = "lfs-objects") -> str:
    """Build canonical S3-compatible sharded object key for MinIO/AWS/R2."""
    s_org = strict_validate_slug(org, label="org")
    s_repo = strict_validate_slug(repo, label="repo")
    s_oid = strict_validate_oid(oid)
    clean_prefix = prefix.strip("/")
    return f"{clean_prefix}/{s_org}/{s_repo}/sha256/{s_oid[:2]}/{s_oid[2:4]}/{s_oid}"


def sign_s3_compatible_transfer_url(
    config: S3TargetConfig,
    *,
    method: str,
    org: str,
    repo: str,
    oid: str,
    expires_in: int = DEFAULT_ACTION_TTL_SECONDS,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Generate deterministic HMAC-SHA256 SigV4-style presigned transfer metadata without boto3."""
    verb = method.upper()
    if verb not in ("GET", "PUT", "HEAD", "DELETE"):
        raise LfsError(f"Unsupported S3 transfer verb: {method}")
    anchor = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    amz_date = anchor.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = anchor.strftime("%Y%m%d")
    ttl = max(60, min(expires_in, 604_800))
    obj_key = build_s3_object_key(org, repo, oid, prefix=config.prefix)
    base = config.endpoint_url.rstrip("/")
    encoded_key = quote(obj_key, safe="/")
    host = base.split("://", 1)[-1].split("/", 1)[0]
    credential_scope = f"{date_stamp}/{config.region}/s3/aws4_request"
    canonical_qs = (
        f"X-Amz-Algorithm=AWS4-HMAC-SHA256"
        f"&X-Amz-Credential={quote(f'{config.access_key}/{credential_scope}', safe='')}"
        f"&X-Amz-Date={amz_date}"
        f"&X-Amz-Expires={ttl}"
        f"&X-Amz-SignedHeaders=host"
    )
    canonical_uri = f"/{config.bucket}/{encoded_key}" if config.use_path_style else f"/{encoded_key}"
    canonical_request = f"{verb}\n{canonical_uri}\n{canonical_qs}\nhost:{host}\n\nhost\nUNSIGNED-PAYLOAD"
    string_to_sign = (
        f"AWS4-HMAC-SHA256\n{amz_date}\n{credential_scope}\n"
        f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
    )
    k_date = hmac.new(f"AWS4{config.secret_key}".encode("utf-8"), date_stamp.encode("utf-8"), hashlib.sha256).digest()
    k_region = hmac.new(k_date, config.region.encode("utf-8"), hashlib.sha256).digest()
    k_service = hmac.new(k_region, b"s3", hashlib.sha256).digest()
    k_signing = hmac.new(k_service, b"aws4_request", hashlib.sha256).digest()
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    href = f"{base}{canonical_uri}?{canonical_qs}&X-Amz-Signature={signature}"
    return {
        "href": href,
        "bucket": config.bucket,
        "object_key": obj_key,
        "expires_in": ttl,
        "expires_at": _rfc3339_utc(anchor + timedelta(seconds=ttl)),
    }


class ChunkedLocalLfsStore:
    """Sandboxed content-addressed local LFS store with chunked write, atomic commit, and SHA-256 verification."""

    def __init__(self, root_dir: Path, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.chunk_size = max(1024, chunk_size)

    def _repo_root(self, org: str, repo: str) -> Path:
        s_org = strict_validate_slug(org, label="org")
        s_repo = strict_validate_slug(repo, label="repo")
        candidate = (self.root_dir / s_org / s_repo / "sha256").resolve()
        if not str(candidate).startswith(str(self.root_dir)):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="LFS storage path escaped root")
        return candidate

    def object_path(self, org: str, repo: str, oid: str) -> Path:
        s_oid = strict_validate_oid(oid)
        repo_dir = self._repo_root(org, repo)
        return (repo_dir / s_oid[:2] / s_oid[2:4] / s_oid).resolve()

    def chunk_dir(self, org: str, repo: str, oid: str) -> Path:
        s_oid = strict_validate_oid(oid)
        repo_dir = self._repo_root(org, repo)
        return (repo_dir / s_oid[:2] / s_oid[2:4] / f".chunks-{s_oid}").resolve()

    def exists(self, org: str, repo: str, oid: str) -> bool:
        return self.object_path(org, repo, oid).is_file()

    def stat_size(self, org: str, repo: str, oid: str) -> int | None:
        target = self.object_path(org, repo, oid)
        return target.stat().st_size if target.is_file() else None

    def put_object(
        self,
        org: str,
        repo: str,
        oid: str,
        payload: bytes,
        *,
        expected_size: int | None = None,
    ) -> dict[str, Any]:
        """Atomically persist object bytes after strict SHA-256 and size verification."""
        s_oid = strict_validate_oid(oid)
        if len(payload) > MAX_OBJECT_BYTES:
            raise LfsError("Payload exceeds MAX_OBJECT_BYTES", status_code=413)
        if expected_size is not None and len(payload) != expected_size:
            raise LfsError(f"Object size mismatch: expected {expected_size}, got {len(payload)}", status_code=422)
        actual_oid = compute_sha256_bytes(payload)
        if actual_oid != s_oid:
            raise LfsError(f"SHA-256 mismatch: declared {s_oid}, actual {actual_oid}", status_code=422)

        target = self.object_path(org, repo, s_oid)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".lfs-", dir=str(target.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                for offset in range(0, len(payload), self.chunk_size):
                    handle.write(payload[offset : offset + self.chunk_size])
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, target)
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)

        manifest = plan_chunks(s_oid, len(payload), chunk_size=self.chunk_size)
        return {
            "oid": s_oid,
            "size": len(payload),
            "chunk_count": max(1, len(manifest.chunks)),
            "chunk_size": self.chunk_size,
            "storage_uri": f"file://{target.as_posix()}",
            "verified": True,
        }

    def put_chunk(self, org: str, repo: str, oid: str, part_number: int, chunk_bytes: bytes) -> dict[str, Any]:
        """Write an individual upload chunk for resumable large model artifacts."""
        if part_number < 1 or part_number > 10_000:
            raise LfsError("part_number must be between 1 and 10000", status_code=400)
        cdir = self.chunk_dir(org, repo, oid)
        cdir.mkdir(parents=True, exist_ok=True)
        part_path = cdir / f"part-{part_number:05d}.bin"
        part_path.write_bytes(chunk_bytes)
        return {
            "part_number": part_number,
            "size": len(chunk_bytes),
            "chunk_sha256": compute_sha256_bytes(chunk_bytes),
        }

    def assemble_chunks(self, org: str, repo: str, oid: str, expected_parts: int) -> dict[str, Any]:
        """Reassemble uploaded parts in order, verify SHA-256, and commit final object."""
        s_oid = strict_validate_oid(oid)
        cdir = self.chunk_dir(org, repo, s_oid)
        if not cdir.is_dir():
            raise LfsError("No staged chunks found for OID", status_code=404)
        buffers: list[bytes] = []
        hasher = hashlib.sha256()
        for part_num in range(1, expected_parts + 1):
            part_path = cdir / f"part-{part_num:05d}.bin"
            if not part_path.is_file():
                raise LfsError(f"Missing chunk part {part_num}", status_code=422)
            raw = part_path.read_bytes()
            hasher.update(raw)
            buffers.append(raw)
        computed = hasher.hexdigest()
        if computed != s_oid:
            raise LfsError(f"Assembled SHA-256 mismatch: expected {s_oid}, got {computed}", status_code=422)
        result = self.put_object(org, repo, s_oid, b"".join(buffers))
        for part_file in cdir.glob("part-*.bin"):
            part_file.unlink(missing_ok=True)
        try:
            cdir.rmdir()
        except OSError:
            pass
        return result

    def read_object(self, org: str, repo: str, oid: str) -> bytes:
        target = self.object_path(org, repo, oid)
        if not target.is_file():
            raise LfsError(f"LFS object not found: {oid}", status_code=404)
        return target.read_bytes()

    def verify_object(self, org: str, repo: str, oid: str, *, expected_size: int | None = None) -> dict[str, Any]:
        """Stream-verify stored object bytes against its declared SHA-256 OID and size."""
        s_oid = strict_validate_oid(oid)
        target = self.object_path(org, repo, s_oid)
        if not target.is_file():
            return {"oid": s_oid, "exists": False, "verified": False, "reason": "missing"}
        hasher = hashlib.sha256()
        observed_size = 0
        with target.open("rb") as handle:
            while True:
                block = handle.read(65_536)
                if not block:
                    break
                hasher.update(block)
                observed_size += len(block)
        actual_oid = hasher.hexdigest()
        size_ok = expected_size is None or observed_size == expected_size
        hash_ok = actual_oid == s_oid
        return {
            "oid": s_oid,
            "actual_oid": actual_oid,
            "size": observed_size,
            "exists": True,
            "verified": bool(hash_ok and size_ok),
            "reason": "ok" if (hash_ok and size_ok) else ("hash_mismatch" if not hash_ok else "size_mismatch"),
        }

    def gc_unreferenced(self, org: str, repo: str, active_oids: Iterable[str]) -> dict[str, Any]:
        """Delete orphaned LFS objects not present in the active OID set."""
        keep = {strict_validate_oid(o) for o in active_oids}
        repo_dir = self._repo_root(org, repo)
        if not repo_dir.exists():
            return {"removed_oids": [], "reclaimed_bytes": 0}
        removed: list[str] = []
        reclaimed = 0
        for candidate in repo_dir.rglob("*"):
            if not candidate.is_file() or candidate.name.startswith("."):
                continue
            if re.fullmatch(r"[0-9a-f]{64}", candidate.name) and candidate.name not in keep:
                reclaimed += candidate.stat().st_size
                candidate.unlink()
                removed.append(candidate.name)
        return {"removed_oids": sorted(removed), "reclaimed_bytes": reclaimed}


def process_lfs_batch_request(
    *,
    operation: str,
    objects: Sequence[Mapping[str, Any]],
    org: str,
    repo: str,
    base_url: str,
    store: ChunkedLocalLfsStore,
    transfers: Sequence[str] = ("basic",),
    hash_algo: str = "sha256",
    auth_header: str | None = None,
    ttl_seconds: int = DEFAULT_ACTION_TTL_SECONDS,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Execute Git LFS Batch API negotiation with per-object error semantics."""
    op = (operation or "").strip().lower()
    if op not in ("download", "upload"):
        raise LfsError(f"Unsupported LFS batch operation: {operation!r}", status_code=422)
    if len(objects) > MAX_BATCH_OBJECTS:
        raise LfsError(f"Batch contains {len(objects)} objects (limit {MAX_BATCH_OBJECTS})", status_code=413)
    s_org = strict_validate_slug(org, label="org")
    s_repo = strict_validate_slug(repo, label="repo")
    chosen_transfer = "basic"
    for cand in transfers:
        if cand in LFS_SUPPORTED_TRANSFERS:
            chosen_transfer = cand
            break
    anchor = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    expires_at = _rfc3339_utc(anchor + timedelta(seconds=ttl_seconds))
    lfs_base = f"{base_url.rstrip('/')}/git/{s_org}/{s_repo}.git/info/lfs"
    headers_map: dict[str, str] = {"Accept": LFS_MEDIA_TYPE}
    if auth_header:
        headers_map["Authorization"] = auth_header

    response_objects: list[dict[str, Any]] = []
    for entry in objects:
        raw_oid = str(entry.get("oid", ""))
        raw_size = entry.get("size", -1)
        if hash_algo.lower() != "sha256":
            response_objects.append(
                {
                    "oid": raw_oid,
                    "size": raw_size,
                    "error": {"code": 409, "message": f"Unsupported hash algorithm: {hash_algo}"},
                }
            )
            continue
        try:
            oid = validate_lfs_oid(raw_oid)
        except ValueError:
            response_objects.append(
                {"oid": raw_oid, "size": raw_size, "error": {"code": 422, "message": "Invalid SHA-256 OID"}}
            )
            continue
        if not isinstance(raw_size, int) or raw_size < 0 or raw_size > MAX_OBJECT_BYTES:
            response_objects.append(
                {"oid": oid, "size": raw_size, "error": {"code": 422, "message": "Invalid object size"}}
            )
            continue

        present_size = store.stat_size(s_org, s_repo, oid)
        if op == "download":
            if present_size is None:
                response_objects.append(
                    {"oid": oid, "size": raw_size, "error": {"code": 404, "message": "Object does not exist"}}
                )
            else:
                response_objects.append(
                    {
                        "oid": oid,
                        "size": present_size,
                        "authenticated": True,
                        "actions": {
                            "download": {
                                "href": f"{lfs_base}/objects/{oid}",
                                "header": headers_map,
                                "expires_in": ttl_seconds,
                                "expires_at": expires_at,
                            }
                        },
                    }
                )
        else:
            if present_size is not None and present_size == raw_size:
                response_objects.append({"oid": oid, "size": raw_size, "authenticated": True})
            else:
                response_objects.append(
                    {
                        "oid": oid,
                        "size": raw_size,
                        "authenticated": True,
                        "actions": {
                            "upload": {
                                "href": f"{lfs_base}/objects/{oid}",
                                "header": {**headers_map, "Content-Type": "application/octet-stream"},
                                "expires_in": ttl_seconds,
                                "expires_at": expires_at,
                            },
                            "verify": {
                                "href": f"{lfs_base}/objects/verify",
                                "header": {**headers_map, "Content-Type": LFS_MEDIA_TYPE},
                                "expires_in": ttl_seconds,
                                "expires_at": expires_at,
                            },
                        },
                    }
                )

    return {"transfer": chosen_transfer, "objects": response_objects, "hash_algo": "sha256"}


def transition_lock_state(current: str, target: str) -> str:
    """Enforce valid Git LFS lock lifecycle state transitions."""
    allowed = LOCK_STATE_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise LfsError(f"Invalid LFS lock transition: {current} -> {target}", status_code=409)
    return target


def format_lfs_lock_payload(lock: LfsLock | Mapping[str, Any]) -> dict[str, Any]:
    """Format an LFS lock record per git-lfs docs/api/locking.md."""
    if isinstance(lock, Mapping):
        locked_at = lock.get("locked_at")
        return {
            "id": str(lock["id"]),
            "path": str(lock["path"]),
            "locked_at": locked_at if isinstance(locked_at, str) else _rfc3339_utc(locked_at),
            "owner": {"name": str(lock.get("owner_name", "unknown"))},
        }
    return {
        "id": lock.id,
        "path": lock.path,
        "locked_at": _rfc3339_utc(lock.locked_at),
        "owner": {"name": lock.owner_name},
    }


def partition_locks_for_verify(
    locks: Sequence[Mapping[str, Any]],
    *,
    actor_name: str,
    refspec: str | None = None,
    cursor: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Split active locks into ours/theirs buckets with deterministic cursor pagination."""
    capped = max(1, min(limit, 500))
    filtered = [
        item
        for item in locks
        if item.get("state", "active") == "active"
        and (not refspec or item.get("refspec") == refspec)
    ]
    filtered.sort(key=lambda item: str(item.get("path", "")))
    start_idx = 0
    if cursor and cursor.isdigit():
        start_idx = max(0, int(cursor))
    page = filtered[start_idx : start_idx + capped]
    next_cursor = str(start_idx + capped) if (start_idx + capped) < len(filtered) else ""
    ours: list[dict[str, Any]] = []
    theirs: list[dict[str, Any]] = []
    for item in page:
        rendered = format_lfs_lock_payload(item)
        if str(item.get("owner_name", "")) == actor_name:
            ours.append(rendered)
        else:
            theirs.append(rendered)
    out: dict[str, Any] = {"ours": ours, "theirs": theirs}
    if next_cursor:
        out["next_cursor"] = next_cursor
    return out


def check_push_lock_conflicts(
    changed_paths: Sequence[str],
    active_locks: Sequence[Mapping[str, Any]],
    *,
    actor_name: str,
) -> dict[str, Any]:
    """Detect whether pushed file paths collide with active locks held by other users."""
    normalized_paths = [validate_lfs_lock_path(p) for p in changed_paths]
    conflicts: list[dict[str, Any]] = []
    owned_touched: list[dict[str, Any]] = []
    for lock in active_locks:
        if lock.get("state", "active") != "active":
            continue
        locked_path = str(lock.get("path", ""))
        if locked_path not in normalized_paths:
            continue
        if str(lock.get("owner_name", "")) == actor_name:
            owned_touched.append({"path": locked_path, "lock_id": str(lock.get("id", ""))})
        else:
            conflicts.append(
                {
                    "path": locked_path,
                    "lock_id": str(lock.get("id", "")),
                    "owner": str(lock.get("owner_name", "unknown")),
                }
            )
    return {"allowed": not conflicts, "conflicts": conflicts, "owned_locks_touched": owned_touched}


def sync_lfs_object_record(
    session: Session,
    *,
    org_id: str,
    repo_id: str,
    oid: str,
    size_bytes: int,
    storage_uri: str,
    storage_backend: str = "local_chunked",
    chunk_count: int = 1,
    verified: bool = True,
    uploaded_by_id: str | None = None,
) -> LfsObject:
    """Upsert an LfsObject ORM row following upload verification."""
    s_oid = strict_validate_oid(oid)
    existing = session.execute(
        select(LfsObject).where(LfsObject.repo_id == repo_id, LfsObject.oid == s_oid)
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if existing is not None:
        existing.size_bytes = size_bytes
        existing.storage_uri = storage_uri
        existing.storage_backend = storage_backend
        existing.chunk_count = max(1, chunk_count)
        existing.verified = verified
        existing.state = "verified" if verified else "corrupt"
        existing.last_verified_at = now
        session.flush()
        return existing
    record = LfsObject(
        org_id=org_id,
        repo_id=repo_id,
        uploaded_by_id=uploaded_by_id,
        oid=s_oid,
        hash_algo="sha256",
        size_bytes=size_bytes,
        storage_backend=storage_backend,
        storage_uri=storage_uri,
        chunk_count=max(1, chunk_count),
        chunk_size_bytes=DEFAULT_CHUNK_SIZE,
        verified=verified,
        state="verified" if verified else "pending",
        last_verified_at=now if verified else None,
    )
    session.add(record)
    session.flush()
    return record


def create_db_lfs_lock(
    session: Session,
    *,
    org_id: str,
    repo_id: str,
    path: str,
    owner_name: str,
    owner_id: str | None = None,
    refspec: str = "refs/heads/main",
    reason: str = "",
) -> LfsLock:
    """Create or re-activate an exclusive LFS file lock in DB (409 on active conflict)."""
    norm_path = validate_lfs_lock_path(path)
    existing = session.execute(
        select(LfsLock).where(LfsLock.repo_id == repo_id, LfsLock.path == norm_path, LfsLock.refspec == refspec)
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if existing is not None:
        if existing.state == "active":
            raise LfsLockConflictError(
                f"Path '{norm_path}' is already locked by {existing.owner_name}",
                existing_lock=format_lfs_lock_payload(existing),
            )
        existing.owner_id = owner_id
        existing.owner_name = owner_name
        existing.state = "active"
        existing.reason = reason
        existing.locked_at = now
        existing.unlocked_at = None
        existing.unlocked_by_id = None
        session.flush()
        return existing
    code_hash = hashlib.sha256(f"{repo_id}:{norm_path}:{refspec}".encode("utf-8")).hexdigest()[:6].upper()
    row = LfsLock(
        org_id=org_id,
        repo_id=repo_id,
        owner_id=owner_id,
        lock_code=f"LCK-{code_hash}",
        path=norm_path,
        refspec=refspec,
        owner_name=owner_name,
        state="active",
        reason=reason,
        locked_at=now,
    )
    session.add(row)
    session.flush()
    return row


def unlock_db_lfs_lock(
    session: Session,
    *,
    lock_row: LfsLock,
    actor_name: str,
    actor_id: str | None = None,
    force: bool = False,
) -> LfsLock:
    """Release an active LFS lock respecting ownership unless force=True."""
    if lock_row.state != "active":
        raise LfsError(f"Lock '{lock_row.id}' is already in state '{lock_row.state}'", status_code=409)
    if lock_row.owner_name != actor_name and not force:
        raise LfsError("Only the lock owner can unlock without force=true", status_code=403)
    target_state = "force_unlocked" if (force and lock_row.owner_name != actor_name) else "released"
    lock_row.state = transition_lock_state(lock_row.state, target_state)
    lock_row.unlocked_by_id = actor_id
    lock_row.unlocked_at = datetime.now(timezone.utc)
    session.flush()
    return lock_row
