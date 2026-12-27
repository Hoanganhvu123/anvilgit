"""Pure-Python Git loose object store, parser/serializer, bare repo initializer, and atomic ref updater."""

from __future__ import annotations

import hashlib
import os
import re
import time
import zlib
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

ZERO_OID_SHA1 = "0" * 40
ZERO_OID_SHA256 = "0" * 64
_HEX_RE = re.compile(r"^[0-9a-f]+$")
_SIG_RE = re.compile(r"^(?P<name>[^<>\n]*?)\s*<(?P<email>[^<>\n]+)>\s+(?P<ts>-?\d+)\s+(?P<tz>[+-]\d{4})$")
_REF_NAME_INVALID_RE = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]")

MODE_TREE = "40000"
MODE_BLOB = "100644"
MODE_EXEC = "100755"
MODE_SYMLINK = "120000"
MODE_GITLINK = "160000"
VALID_OBJECT_TYPES = frozenset({"blob", "tree", "commit", "tag"})


class GitObjectError(Exception):
    """Base error for pure-Python Git object store operations."""


class ObjectNotFoundError(GitObjectError):
    """Raised when a Git object OID is absent from the store."""


class CorruptObjectError(GitObjectError):
    """Raised when decompression, header framing, or OID verification fails."""


class RefUpdateError(GitObjectError):
    """Raised on invalid ref names or compare-and-swap lock conflicts."""


class RepositoryLayoutError(GitObjectError):
    """Raised when a path is not a valid Git bare repository layout."""


@dataclass(frozen=True)
class GitSignature:
    name: str
    email: str
    timestamp: int
    tz_offset: str = "+0000"

    def format_line(self) -> str:
        clean_name = self.name.replace("<", "").replace(">", "").replace("\n", " ").strip()
        clean_email = self.email.replace("<", "").replace(">", "").replace("\n", "").strip()
        if not re.fullmatch(r"[+-]\d{4}", self.tz_offset):
            raise GitObjectError(f"Invalid timezone offset: {self.tz_offset!r}")
        return f"{clean_name} <{clean_email}> {int(self.timestamp)} {self.tz_offset}"


@dataclass(frozen=True)
class GitObject:
    oid: str
    obj_type: str
    data: bytes
    object_format: str = "sha1"

    @property
    def size(self) -> int:
        return len(self.data)

    def raw_frame(self) -> bytes:
        header = f"{self.obj_type} {len(self.data)}\x00".encode("ascii")
        return header + self.data


@dataclass(frozen=True)
class TreeEntry:
    mode: str
    name: str
    oid: str

    @property
    def is_tree(self) -> bool:
        return self.mode in ("40000", "040000")

    @property
    def is_executable(self) -> bool:
        return self.mode == MODE_EXEC

    @property
    def is_symlink(self) -> bool:
        return self.mode == MODE_SYMLINK

    @property
    def is_submodule(self) -> bool:
        return self.mode == MODE_GITLINK

    def normalized_mode(self) -> str:
        return "40000" if self.is_tree else self.mode

    def sort_key(self) -> bytes:
        raw = self.name.encode("utf-8")
        return raw + b"/" if self.is_tree else raw


@dataclass(frozen=True)
class TreeObject:
    oid: str
    entries: tuple[TreeEntry, ...]
    object_format: str = "sha1"

    def lookup(self, name: str) -> TreeEntry | None:
        for entry in self.entries:
            if entry.name == name:
                return entry
        return None


@dataclass(frozen=True)
class CommitObject:
    oid: str
    tree_oid: str
    parents: tuple[str, ...]
    author: GitSignature
    committer: GitSignature
    message: str
    encoding: str | None = None
    gpgsig: str | None = None
    extra_headers: tuple[tuple[str, str], ...] = ()
    object_format: str = "sha1"

    @property
    def subject(self) -> str:
        return self.message.splitlines()[0].strip() if self.message.strip() else ""

    @property
    def is_merge(self) -> bool:
        return len(self.parents) > 1

    @property
    def is_root(self) -> bool:
        return len(self.parents) == 0

    def trailers(self) -> dict[str, list[str]]:
        lines = self.message.rstrip().splitlines()
        found: dict[str, list[str]] = {}
        for line in reversed(lines):
            if not line.strip():
                break
            match = re.match(r"^([A-Za-z0-9-]+):\s+(.+)$", line)
            if not match:
                break
            key, val = match.group(1), match.group(2).strip()
            found.setdefault(key, []).insert(0, val)
        return found


@dataclass(frozen=True)
class TagObject:
    oid: str
    target_oid: str
    target_type: str
    tag_name: str
    tagger: GitSignature | None
    message: str
    object_format: str = "sha1"


@dataclass
class RepoStats:
    repo_path: str
    object_format: str
    head_ref: str
    head_oid: str | None
    loose_object_count: int
    loose_object_bytes: int
    packfile_count: int
    ref_count: int
    branch_count: int
    tag_count: int
    corrupt_objects: list[str] = field(default_factory=list)


def zero_oid(object_format: str = "sha1") -> str:
    if object_format == "sha256":
        return ZERO_OID_SHA256
    if object_format == "sha1":
        return ZERO_OID_SHA1
    raise GitObjectError(f"Unsupported object format: {object_format!r}")


def oid_byte_length(object_format: str = "sha1") -> int:
    if object_format == "sha256":
        return 32
    if object_format == "sha1":
        return 20
    raise GitObjectError(f"Unsupported object format: {object_format!r}")


def object_format_for_oid(oid: str) -> str:
    clean = oid.strip().lower()
    if not _HEX_RE.match(clean):
        raise GitObjectError(f"Non-hex OID: {oid!r}")
    if len(clean) == 40:
        return "sha1"
    if len(clean) == 64:
        return "sha256"
    raise GitObjectError(f"Invalid OID length {len(clean)} for {oid!r}")


def validate_oid(oid: str, expected_format: str | None = None) -> str:
    clean = oid.strip().lower()
    fmt = object_format_for_oid(clean)
    if expected_format and fmt != expected_format:
        raise GitObjectError(f"OID format mismatch: got {fmt}, expected {expected_format}")
    return clean


def compute_object_id(obj_type: str, data: bytes, object_format: str = "sha1") -> str:
    if obj_type not in VALID_OBJECT_TYPES:
        raise GitObjectError(f"Unsupported object type: {obj_type!r}")
    header = f"{obj_type} {len(data)}\x00".encode("ascii")
    if object_format == "sha1":
        digest = hashlib.sha1(header + data, usedforsecurity=False).hexdigest()
    elif object_format == "sha256":
        digest = hashlib.sha256(header + data).hexdigest()
    else:
        raise GitObjectError(f"Unsupported object format: {object_format!r}")
    return digest


def parse_signature(raw: str) -> GitSignature:
    match = _SIG_RE.match(raw.strip())
    if not match:
        raise CorruptObjectError(f"Malformed Git signature: {raw!r}")
    return GitSignature(
        name=match.group("name").strip(),
        email=match.group("email").strip(),
        timestamp=int(match.group("ts")),
        tz_offset=match.group("tz"),
    )


def parse_commit(data: bytes, *, oid: str = "", object_format: str = "sha1") -> CommitObject:
    text = data.decode("utf-8", errors="surrogateescape")
    if "\n\n" in text:
        header_block, message = text.split("\n\n", 1)
    else:
        header_block, message = text, ""
    tree_oid = ""
    parents: list[str] = []
    author: GitSignature | None = None
    committer: GitSignature | None = None
    encoding: str | None = None
    gpgsig_lines: list[str] = []
    extra_headers: list[tuple[str, str]] = []
    in_gpgsig = False
    for line in header_block.splitlines():
        if in_gpgsig:
            if line.startswith(" "):
                gpgsig_lines.append(line[1:])
                continue
            in_gpgsig = False
        if " " not in line:
            raise CorruptObjectError(f"Invalid commit header line: {line!r}")
        key, val = line.split(" ", 1)
        if key == "tree":
            tree_oid = validate_oid(val, object_format)
        elif key == "parent":
            parents.append(validate_oid(val, object_format))
        elif key == "author":
            author = parse_signature(val)
        elif key == "committer":
            committer = parse_signature(val)
        elif key == "encoding":
            encoding = val.strip()
        elif key == "gpgsig":
            in_gpgsig = True
            gpgsig_lines.append(val)
        else:
            extra_headers.append((key, val))
    if not tree_oid or author is None or committer is None:
        raise CorruptObjectError("Commit missing required tree, author, or committer header")
    resolved_oid = oid or compute_object_id("commit", data, object_format)
    return CommitObject(
        oid=resolved_oid,
        tree_oid=tree_oid,
        parents=tuple(parents),
        author=author,
        committer=committer,
        message=message,
        encoding=encoding,
        gpgsig="\n".join(gpgsig_lines) if gpgsig_lines else None,
        extra_headers=tuple(extra_headers),
        object_format=object_format,
    )


def serialize_commit(
    tree_oid: str,
    parents: list[str] | tuple[str, ...],
    author: GitSignature,
    committer: GitSignature,
    message: str,
    *,
    object_format: str = "sha1",
    encoding: str | None = None,
    extra_headers: list[tuple[str, str]] | None = None,
) -> bytes:
    lines = [f"tree {validate_oid(tree_oid, object_format)}"]
    for parent in parents:
        lines.append(f"parent {validate_oid(parent, object_format)}")
    lines.append(f"author {author.format_line()}")
    lines.append(f"committer {committer.format_line()}")
    if encoding:
        lines.append(f"encoding {encoding}")
    for key, val in extra_headers or []:
        if "\n" in key or "\n" in val or " " in key:
            raise GitObjectError(f"Invalid commit header ({key!r}, {val!r})")
        lines.append(f"{key} {val}")
    body = message if message.endswith("\n") else f"{message}\n"
    return ("\n".join(lines) + "\n\n" + body).encode("utf-8")


def parse_tree(data: bytes, *, oid: str = "", object_format: str = "sha1") -> TreeObject:
    raw_len = oid_byte_length(object_format)
    pos = 0
    total = len(data)
    entries: list[TreeEntry] = []
    while pos < total:
        space_idx = data.find(b" ", pos)
        if space_idx == -1:
            raise CorruptObjectError("Tree entry missing mode separator")
        mode_raw = data[pos:space_idx].decode("ascii")
        if not re.fullmatch(r"[0-7]{5,6}", mode_raw):
            raise CorruptObjectError(f"Invalid tree mode: {mode_raw!r}")
        nul_idx = data.find(b"\x00", space_idx + 1)
        if nul_idx == -1:
            raise CorruptObjectError("Tree entry missing NUL terminator")
        name = data[space_idx + 1 : nul_idx].decode("utf-8", errors="surrogateescape")
        if not name or "/" in name or name in (".", ".."):
            raise CorruptObjectError(f"Unsafe tree entry name: {name!r}")
        oid_end = nul_idx + 1 + raw_len
        if oid_end > total:
            raise CorruptObjectError("Truncated tree entry OID bytes")
        entry_oid = data[nul_idx + 1 : oid_end].hex()
        entries.append(TreeEntry(mode=mode_raw, name=name, oid=entry_oid))
        pos = oid_end
    resolved_oid = oid or compute_object_id("tree", data, object_format)
    return TreeObject(oid=resolved_oid, entries=tuple(entries), object_format=object_format)


def serialize_tree(entries: list[TreeEntry] | tuple[TreeEntry, ...], *, object_format: str = "sha1") -> bytes:
    ordered = sorted(entries, key=lambda entry: entry.sort_key())
    seen: set[str] = set()
    chunks: list[bytes] = []
    for entry in ordered:
        if entry.name in seen:
            raise GitObjectError(f"Duplicate tree entry name: {entry.name!r}")
        if not entry.name or "/" in entry.name or entry.name in (".", ".."):
            raise GitObjectError(f"Unsafe tree entry name: {entry.name!r}")
        seen.add(entry.name)
        valid_oid = validate_oid(entry.oid, object_format)
        mode_str = entry.normalized_mode()
        chunks.append(f"{mode_str} {entry.name}\x00".encode("utf-8") + bytes.fromhex(valid_oid))
    return b"".join(chunks)


def parse_tag(data: bytes, *, oid: str = "", object_format: str = "sha1") -> TagObject:
    text = data.decode("utf-8", errors="surrogateescape")
    header_block, message = text.split("\n\n", 1) if "\n\n" in text else (text, "")
    target_oid = ""
    target_type = ""
    tag_name = ""
    tagger: GitSignature | None = None
    for line in header_block.splitlines():
        if " " not in line:
            raise CorruptObjectError(f"Invalid tag header line: {line!r}")
        key, val = line.split(" ", 1)
        if key == "object":
            target_oid = validate_oid(val, object_format)
        elif key == "type":
            target_type = val.strip()
        elif key == "tag":
            tag_name = val.strip()
        elif key == "tagger":
            tagger = parse_signature(val)
    if not target_oid or target_type not in VALID_OBJECT_TYPES or not tag_name:
        raise CorruptObjectError("Tag object missing required object/type/tag fields")
    resolved_oid = oid or compute_object_id("tag", data, object_format)
    return TagObject(
        oid=resolved_oid,
        target_oid=target_oid,
        target_type=target_type,
        tag_name=tag_name,
        tagger=tagger,
        message=message,
        object_format=object_format,
    )


def serialize_tag(
    target_oid: str,
    target_type: str,
    tag_name: str,
    message: str,
    *,
    tagger: GitSignature | None = None,
    object_format: str = "sha1",
) -> bytes:
    if target_type not in VALID_OBJECT_TYPES:
        raise GitObjectError(f"Invalid tag target type: {target_type!r}")
    if not tag_name or "\n" in tag_name:
        raise GitObjectError(f"Invalid tag name: {tag_name!r}")
    lines = [
        f"object {validate_oid(target_oid, object_format)}",
        f"type {target_type}",
        f"tag {tag_name}",
    ]
    if tagger is not None:
        lines.append(f"tagger {tagger.format_line()}")
    body = message if message.endswith("\n") else f"{message}\n"
    return ("\n".join(lines) + "\n\n" + body).encode("utf-8")


def validate_ref_name(ref_name: str) -> str:
    if not ref_name or ref_name.startswith("/") or ref_name.endswith("/") or ref_name.endswith("."):
        raise RefUpdateError(f"Invalid ref name: {ref_name!r}")
    if ref_name == "HEAD":
        return ref_name
    if ".." in ref_name or "@{" in ref_name or "//" in ref_name or ref_name.endswith(".lock"):
        raise RefUpdateError(f"Invalid ref sequence: {ref_name!r}")
    if _REF_NAME_INVALID_RE.search(ref_name):
        raise RefUpdateError(f"Disallowed character in ref name: {ref_name!r}")
    for part in ref_name.split("/"):
        if not part or part.startswith(".") or part.endswith(".lock"):
            raise RefUpdateError(f"Invalid ref component: {part!r}")
    return ref_name


def parse_packed_refs(content: str) -> dict[str, str]:
    refs: dict[str, str] = {}
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("^"):
            continue
        parts = stripped.split(None, 1)
        if len(parts) != 2:
            continue
        oid, ref_name = parts[0].strip().lower(), parts[1].strip()
        if _HEX_RE.match(oid) and len(oid) in (40, 64):
            refs[ref_name] = oid
    return refs


def format_packed_refs(refs: dict[str, str]) -> str:
    lines = ["# pack-refs with: peeled fully-peeled sorted"]
    for ref_name in sorted(refs):
        lines.append(f"{validate_oid(refs[ref_name])} {validate_ref_name(ref_name)}")
    return "\n".join(lines) + "\n"


def _atomic_write_bytes(target: Path, payload: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.{os.getpid()}.{time.monotonic_ns()}.tmp")
    try:
        with open(tmp_path, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except OSError:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def init_bare_repo(
    repo_path: Path,
    *,
    default_branch: str = "main",
    object_format: str = "sha1",
) -> Path:
    if object_format not in ("sha1", "sha256"):
        raise RepositoryLayoutError(f"Unsupported object format: {object_format!r}")
    validate_ref_name(f"refs/heads/{default_branch}")
    root = repo_path.resolve()
    for subdir in ("hooks", "info", "objects/info", "objects/pack", "refs/heads", "refs/tags"):
        (root / subdir).mkdir(parents=True, exist_ok=True)
    head_file = root / "HEAD"
    if not head_file.exists():
        _atomic_write_bytes(head_file, f"ref: refs/heads/{default_branch}\n".encode("ascii"))
    config_file = root / "config"
    if not config_file.exists():
        fmt_section = f"\n[extensions]\n\tobjectformat = {object_format}\n" if object_format == "sha256" else ""
        repo_ver = "1" if object_format == "sha256" else "0"
        cfg = (
            "[core]\n"
            f"\trepositoryformatversion = {repo_ver}\n"
            "\tfilemode = false\n"
            "\tbare = true\n"
            "\tlogallrefupdates = false\n"
            "[http]\n"
            "\treceivepack = true\n"
            "\tuploadpack = true\n"
            f"{fmt_section}"
        )
        _atomic_write_bytes(config_file, cfg.encode("utf-8"))
    desc_file = root / "description"
    if not desc_file.exists():
        _atomic_write_bytes(desc_file, b"AnvilGit bare repository\n")
    exclude_file = root / "info" / "exclude"
    if not exclude_file.exists():
        _atomic_write_bytes(exclude_file, b"# anvilgit excludes\n")
    return root


class BareObjectStore:
    """Pure-Python Git bare repository object store and atomic ref engine."""

    def __init__(self, repo_path: Path, *, object_format: str = "sha1") -> None:
        self.repo_path = repo_path.resolve()
        self.objects_dir = self.repo_path / "objects"
        self.refs_dir = self.repo_path / "refs"
        self.object_format = self._detect_object_format(object_format)
        if not self.objects_dir.is_dir() or not (self.repo_path / "HEAD").is_file():
            raise RepositoryLayoutError(f"Not a bare Git repository: {self.repo_path}")

    def _detect_object_format(self, fallback: str) -> str:
        cfg_path = self.repo_path / "config"
        if cfg_path.is_file():
            text = cfg_path.read_text(encoding="utf-8", errors="ignore").lower()
            if "objectformat = sha256" in text or "objectformat=sha256" in text:
                return "sha256"
        return fallback

    def _loose_path(self, oid: str) -> Path:
        clean = validate_oid(oid, self.object_format)
        return self.objects_dir / clean[:2] / clean[2:]

    def has_object(self, oid: str) -> bool:
        return self._loose_path(oid).is_file()

    def write_loose_object(self, obj_type: str, data: bytes, *, compression: int = -1) -> str:
        oid = compute_object_id(obj_type, data, self.object_format)
        target = self._loose_path(oid)
        if target.is_file():
            return oid
        raw = f"{obj_type} {len(data)}\x00".encode("ascii") + data
        compressed = zlib.compress(raw, level=compression)
        _atomic_write_bytes(target, compressed)
        return oid

    def read_loose_object(self, oid: str, *, verify_hash: bool = True) -> GitObject:
        clean = validate_oid(oid, self.object_format)
        path = self._loose_path(clean)
        if not path.is_file():
            raise ObjectNotFoundError(f"Object not found: {clean}")
        try:
            raw = zlib.decompress(path.read_bytes())
        except zlib.error as exc:
            raise CorruptObjectError(f"Failed to decompress object {clean}: {exc}") from exc
        nul_idx = raw.find(b"\x00")
        if nul_idx == -1:
            raise CorruptObjectError(f"Missing header terminator in object {clean}")
        header = raw[:nul_idx].decode("ascii", errors="strict")
        if " " not in header:
            raise CorruptObjectError(f"Malformed object header in {clean}: {header!r}")
        obj_type, size_str = header.split(" ", 1)
        if obj_type not in VALID_OBJECT_TYPES:
            raise CorruptObjectError(f"Invalid object type in {clean}: {obj_type!r}")
        try:
            declared_size = int(size_str)
        except ValueError as exc:
            raise CorruptObjectError(f"Invalid object size in {clean}: {size_str!r}") from exc
        body = raw[nul_idx + 1 :]
        if len(body) != declared_size:
            raise CorruptObjectError(f"Size mismatch for {clean}: header={declared_size} actual={len(body)}")
        if verify_hash:
            actual = compute_object_id(obj_type, body, self.object_format)
            if actual != clean:
                raise CorruptObjectError(f"OID mismatch: expected={clean} actual={actual}")
        return GitObject(oid=clean, obj_type=obj_type, data=body, object_format=self.object_format)

    def write_blob(self, content: bytes) -> str:
        return self.write_loose_object("blob", content)

    def write_tree(self, entries: list[TreeEntry] | tuple[TreeEntry, ...]) -> str:
        return self.write_loose_object("tree", serialize_tree(entries, object_format=self.object_format))

    def write_commit(
        self,
        tree_oid: str,
        parents: list[str] | tuple[str, ...],
        author: GitSignature,
        committer: GitSignature,
        message: str,
        *,
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> str:
        payload = serialize_commit(
            tree_oid,
            parents,
            author,
            committer,
            message,
            object_format=self.object_format,
            extra_headers=extra_headers,
        )
        return self.write_loose_object("commit", payload)

    def write_tag(
        self,
        target_oid: str,
        target_type: str,
        tag_name: str,
        message: str,
        *,
        tagger: GitSignature | None = None,
    ) -> str:
        payload = serialize_tag(
            target_oid,
            target_type,
            tag_name,
            message,
            tagger=tagger,
            object_format=self.object_format,
        )
        return self.write_loose_object("tag", payload)

    def read_commit(self, oid: str) -> CommitObject:
        obj = self.read_loose_object(oid)
        if obj.obj_type != "commit":
            raise CorruptObjectError(f"Expected commit object, got {obj.obj_type} for {oid}")
        return parse_commit(obj.data, oid=obj.oid, object_format=self.object_format)

    def read_tree(self, oid: str) -> TreeObject:
        obj = self.read_loose_object(oid)
        if obj.obj_type != "tree":
            raise CorruptObjectError(f"Expected tree object, got {obj.obj_type} for {oid}")
        return parse_tree(obj.data, oid=obj.oid, object_format=self.object_format)

    def read_tag(self, oid: str) -> TagObject:
        obj = self.read_loose_object(oid)
        if obj.obj_type != "tag":
            raise CorruptObjectError(f"Expected tag object, got {obj.obj_type} for {oid}")
        return parse_tag(obj.data, oid=obj.oid, object_format=self.object_format)

    def iter_loose_oids(self) -> Iterator[str]:
        if not self.objects_dir.is_dir():
            return
        expected_tail = 38 if self.object_format == "sha1" else 62
        for fanout in sorted(self.objects_dir.iterdir()):
            if not fanout.is_dir() or len(fanout.name) != 2 or not _HEX_RE.match(fanout.name):
                continue
            for leaf in sorted(fanout.iterdir()):
                if leaf.is_file() and len(leaf.name) == expected_tail and _HEX_RE.match(leaf.name):
                    yield f"{fanout.name}{leaf.name}"

    def read_head(self) -> str:
        return (self.repo_path / "HEAD").read_text(encoding="utf-8").strip()

    def _safe_ref_file(self, ref_name: str) -> Path:
        clean = validate_ref_name(ref_name)
        target = (self.repo_path / clean).resolve()
        if not target.is_relative_to(self.repo_path):
            raise RefUpdateError(f"Ref escapes repository root: {ref_name!r}")
        return target

    def list_refs(self, prefix: str = "refs/") -> dict[str, str]:
        refs: dict[str, str] = {}
        packed_file = self.repo_path / "packed-refs"
        if packed_file.is_file():
            for name, oid in parse_packed_refs(packed_file.read_text(encoding="utf-8", errors="ignore")).items():
                if name.startswith(prefix):
                    refs[name] = oid
        if self.refs_dir.is_dir():
            for path in sorted(self.refs_dir.rglob("*")):
                if not path.is_file() or path.name.endswith(".lock"):
                    continue
                rel = path.relative_to(self.repo_path).as_posix()
                if not rel.startswith(prefix):
                    continue
                value = path.read_text(encoding="utf-8").strip()
                if value.startswith("ref: "):
                    resolved = self.resolve_ref(value[5:].strip())
                    if resolved:
                        refs[rel] = resolved
                elif _HEX_RE.match(value.lower()) and len(value) in (40, 64):
                    refs[rel] = value.lower()
        return dict(sorted(refs.items()))

    def resolve_ref(self, ref_or_oid: str, *, _depth: int = 0) -> str | None:
        if _depth > 8:
            raise RefUpdateError(f"Symbolic ref recursion too deep: {ref_or_oid!r}")
        target = ref_or_oid.strip()
        if _HEX_RE.match(target.lower()) and len(target) in (40, 64):
            return target.lower()
        if target == "HEAD":
            head_val = self.read_head()
            if head_val.startswith("ref: "):
                return self.resolve_ref(head_val[5:].strip(), _depth=_depth + 1)
            return head_val.lower() if _HEX_RE.match(head_val.lower()) else None
        validate_ref_name(target)
        ref_file = self._safe_ref_file(target)
        if ref_file.is_file():
            content = ref_file.read_text(encoding="utf-8").strip()
            if content.startswith("ref: "):
                return self.resolve_ref(content[5:].strip(), _depth=_depth + 1)
            return content.lower() if _HEX_RE.match(content.lower()) else None
        packed_file = self.repo_path / "packed-refs"
        if packed_file.is_file():
            packed = parse_packed_refs(packed_file.read_text(encoding="utf-8", errors="ignore"))
            return packed.get(target)
        return None

    def update_ref_atomic(self, ref_name: str, new_oid: str, *, expected_old_oid: str | None = None) -> None:
        clean_ref = validate_ref_name(ref_name)
        valid_new = validate_oid(new_oid, self.object_format)
        ref_file = self._safe_ref_file(clean_ref)
        ref_file.parent.mkdir(parents=True, exist_ok=True)
        lock_file = ref_file.with_name(f"{ref_file.name}.lock")
        try:
            fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError as exc:
            raise RefUpdateError(f"Ref lock already held for {clean_ref}") from exc
        try:
            current = self.resolve_ref(clean_ref) or zero_oid(self.object_format)
            if expected_old_oid is not None:
                valid_old = validate_oid(expected_old_oid, self.object_format)
                if current != valid_old:
                    raise RefUpdateError(f"CAS mismatch on {clean_ref}: expected={valid_old} current={current}")
            os.write(fd, f"{valid_new}\n".encode("ascii"))
            os.fsync(fd)
            os.close(fd)
            fd = -1
            os.replace(lock_file, ref_file)
        finally:
            if fd != -1:
                os.close(fd)
            if lock_file.exists():
                lock_file.unlink(missing_ok=True)

    def delete_ref_atomic(self, ref_name: str, *, expected_old_oid: str | None = None) -> bool:
        clean_ref = validate_ref_name(ref_name)
        current = self.resolve_ref(clean_ref)
        if expected_old_oid is not None:
            valid_old = validate_oid(expected_old_oid, self.object_format)
            if (current or zero_oid(self.object_format)) != valid_old:
                raise RefUpdateError(f"CAS mismatch deleting {clean_ref}")
        ref_file = self._safe_ref_file(clean_ref)
        if ref_file.is_file():
            ref_file.unlink()
            return True
        return False

    def walk_tree_entries(self, tree_oid: str, *, prefix: str = "") -> list[tuple[str, TreeEntry]]:
        tree = self.read_tree(tree_oid)
        results: list[tuple[str, TreeEntry]] = []
        for entry in tree.entries:
            rel_path = f"{prefix}/{entry.name}" if prefix else entry.name
            if entry.is_tree:
                results.extend(self.walk_tree_entries(entry.oid, prefix=rel_path))
            else:
                results.append((rel_path, entry))
        return results

    def read_blob_at_path(self, ref_or_commit: str, file_path: str) -> bytes:
        commit_oid = self.resolve_ref(ref_or_commit)
        if not commit_oid:
            raise ObjectNotFoundError(f"Unresolvable ref: {ref_or_commit}")
        commit = self.read_commit(commit_oid)
        parts = [part for part in file_path.strip("/").split("/") if part and part != "."]
        if not parts or ".." in parts:
            raise GitObjectError(f"Invalid repository file path: {file_path!r}")
        current_tree_oid = commit.tree_oid
        for idx, segment in enumerate(parts):
            tree = self.read_tree(current_tree_oid)
            entry = tree.lookup(segment)
            if entry is None:
                raise ObjectNotFoundError(f"Path not found in {ref_or_commit}: {file_path}")
            if idx < len(parts) - 1:
                if not entry.is_tree:
                    raise GitObjectError(f"Path segment is not a tree: {segment}")
                current_tree_oid = entry.oid
            else:
                if entry.is_tree:
                    raise GitObjectError(f"Path refers to a directory, not a blob: {file_path}")
                blob = self.read_loose_object(entry.oid)
                return blob.data
        raise ObjectNotFoundError(file_path)

    def log_commits(self, ref_or_commit: str, *, limit: int = 50, author_filter: str | None = None) -> list[CommitObject]:
        start_oid = self.resolve_ref(ref_or_commit)
        if not start_oid:
            return []
        visited: set[str] = set()
        queue: deque[str] = deque([start_oid])
        results: list[CommitObject] = []
        needle = author_filter.lower() if author_filter else None
        while queue and len(results) < max(1, limit):
            current = queue.popleft()
            if current in visited:
                continue
            visited.add(current)
            commit = self.read_commit(current)
            if needle is None or needle in commit.author.name.lower() or needle in commit.author.email.lower():
                results.append(commit)
            for parent_oid in commit.parents:
                if parent_oid not in visited:
                    queue.append(parent_oid)
        results.sort(key=lambda item: item.committer.timestamp, reverse=True)
        return results[:limit]

    def verify_all_objects(self) -> list[str]:
        corrupt: list[str] = []
        for oid in self.iter_loose_oids():
            try:
                self.read_loose_object(oid, verify_hash=True)
            except CorruptObjectError:
                corrupt.append(oid)
        return corrupt

    def compute_repo_stats(self) -> RepoStats:
        loose_count = 0
        loose_bytes = 0
        for oid in self.iter_loose_oids():
            loose_count += 1
            loose_bytes += self._loose_path(oid).stat().st_size
        pack_dir = self.objects_dir / "pack"
        pack_count = len(list(pack_dir.glob("*.pack"))) if pack_dir.is_dir() else 0
        refs = self.list_refs("refs/")
        head_raw = self.read_head()
        head_oid = self.resolve_ref("HEAD")
        branches = sum(1 for name in refs if name.startswith("refs/heads/"))
        tags = sum(1 for name in refs if name.startswith("refs/tags/"))
        return RepoStats(
            repo_path=str(self.repo_path),
            object_format=self.object_format,
            head_ref=head_raw,
            head_oid=head_oid,
            loose_object_count=loose_count,
            loose_object_bytes=loose_bytes,
            packfile_count=pack_count,
            ref_count=len(refs),
            branch_count=branches,
            tag_count=tags,
            corrupt_objects=self.verify_all_objects(),
        )
