"""Pure-Python Git unified diff, blame overlap, edit radius, Conventional Commits, patch, DAG, and stack helpers."""

from __future__ import annotations

import fnmatch
import math
import re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from typing import Any

from anvilgit_lfx.helpers.checksums import sha256_hex
from anvilgit_lfx.helpers.diff_stats import summarize_unified_diff
from anvilgit_lfx.helpers.patch_lines import parse_hunk_header
from anvilgit_lfx.helpers.ref_names import is_valid_ref_name

MAX_STACK_DEPTH = 5

_CONVENTIONAL_RE = re.compile(r"^(?P<type>[a-z][a-z0-9_-]*)(?:\((?P<scope>[^()\r\n]+)\))?(?P<bang>!)?: (?P<desc>.+)$")
_TRAILER_RE = re.compile(r"^([A-Za-z][A-Za-z0-9\-]*):\s*(.+)$")
_DIFF_HEADER_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")
_SENSITIVE_PATH_PATTERNS = (".github/workflows/**", "alembic/**", "**/migrations/**", "**/auth/**", "**/security/**", "pyproject.toml", "package-lock.json", "uv.lock")


@dataclass(frozen=True, slots=True)
class DiffLine:
    """Single line inside a unified diff hunk."""

    kind: str
    text: str
    old_lineno: int | None
    new_lineno: int | None


@dataclass(slots=True)
class DiffHunk:
    """Parsed unified diff hunk with line-number mappings."""

    old_start: int
    old_len: int
    new_start: int
    new_len: int
    header_context: str = ""
    lines: list[DiffLine] = field(default_factory=list)
    no_newline_eof: bool = False

    def added_lines(self) -> list[tuple[int, str]]:
        """Return (new_lineno, text) tuples for insertions."""
        return [(ln.new_lineno, ln.text) for ln in self.lines if ln.kind == "add" and ln.new_lineno is not None]

    def removed_lines(self) -> list[tuple[int, str]]:
        """Return (old_lineno, text) tuples for deletions."""
        return [(ln.old_lineno, ln.text) for ln in self.lines if ln.kind == "del" and ln.old_lineno is not None]


@dataclass(slots=True)
class FileDiff:
    """Parsed per-file unified diff metadata and hunks."""

    old_path: str
    new_path: str
    is_new: bool = False
    is_deleted: bool = False
    is_rename: bool = False
    is_copy: bool = False
    is_binary: bool = False
    similarity_index: int | None = None
    hunks: list[DiffHunk] = field(default_factory=list)

    @property
    def additions(self) -> int:
        """Count inserted lines across all hunks."""
        return sum(1 for h in self.hunks for ln in h.lines if ln.kind == "add")

    @property
    def deletions(self) -> int:
        """Count deleted lines across all hunks."""
        return sum(1 for h in self.hunks for ln in h.lines if ln.kind == "del")

    @property
    def effective_path(self) -> str:
        """Return target path (falling back to old_path on deletions)."""
        return self.old_path if self.is_deleted and self.new_path == "/dev/null" else self.new_path

    def touched_new_lines(self) -> list[int]:
        """Return sorted list of new-file line numbers touched by additions."""
        nums = {ln.new_lineno for h in self.hunks for ln in h.lines if ln.kind == "add" and ln.new_lineno is not None}
        return sorted(nums)


def parse_unified_diff(diff_text: str) -> list[FileDiff]:
    """Parse git unified diff text into structured FileDiff and DiffHunk records."""
    files: list[FileDiff] = []
    current_file: FileDiff | None = None
    current_hunk: DiffHunk | None = None
    old_cursor = new_cursor = 0

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            match = _DIFF_HEADER_RE.match(line)
            old_p, new_p = (match.group(1), match.group(2)) if match else ("unknown", "unknown")
            current_file = FileDiff(old_path=old_p, new_path=new_p)
            files.append(current_file)
            current_hunk = None
            continue
        if current_file is None:
            continue
        if line.startswith("new file mode "):
            current_file.is_new = True
        elif line.startswith("deleted file mode "):
            current_file.is_deleted = True
        elif line.startswith("rename from "):
            current_file.is_rename = True
            current_file.old_path = line[len("rename from ") :].strip()
        elif line.startswith("rename to "):
            current_file.is_rename = True
            current_file.new_path = line[len("rename to ") :].strip()
        elif line.startswith("copy from "):
            current_file.is_copy = True
            current_file.old_path = line[len("copy from ") :].strip()
        elif line.startswith("copy to "):
            current_file.is_copy = True
            current_file.new_path = line[len("copy to ") :].strip()
        elif line.startswith("similarity index "):
            digits = re.search(r"\d+", line)
            if digits:
                current_file.similarity_index = int(digits.group(0))
        elif line.startswith("Binary files ") or line == "GIT binary patch":
            current_file.is_binary = True
        elif line.startswith("--- "):
            raw_old = line[4:].strip()
            current_file.old_path = raw_old[2:] if raw_old.startswith("a/") else raw_old
        elif line.startswith("+++ "):
            raw_new = line[4:].strip()
            current_file.new_path = raw_new[2:] if raw_new.startswith("b/") else raw_new
        elif line.startswith("@@ "):
            parsed_hdr = parse_hunk_header(line)
            if parsed_hdr is None:
                continue
            old_s, old_l, new_s, new_l = parsed_hdr
            tail = line.split("@@", 2)[2].strip() if line.count("@@") >= 2 else ""
            current_hunk = DiffHunk(old_start=old_s, old_len=old_l, new_start=new_s, new_len=new_l, header_context=tail)
            current_file.hunks.append(current_hunk)
            old_cursor, new_cursor = old_s, new_s
        elif current_hunk is not None:
            if line.startswith("\\ No newline"):
                current_hunk.no_newline_eof = True
            elif line.startswith("+"):
                current_hunk.lines.append(DiffLine("add", line[1:], None, new_cursor))
                new_cursor += 1
            elif line.startswith("-"):
                current_hunk.lines.append(DiffLine("del", line[1:], old_cursor, None))
                old_cursor += 1
            elif line.startswith(" "):
                current_hunk.lines.append(DiffLine("ctx", line[1:], old_cursor, new_cursor))
                old_cursor += 1
                new_cursor += 1
    return files


class PatchConflictError(RuntimeError):
    """Raised when an in-memory unified patch hunk fails context verification."""


def apply_file_diff(original_text: str, file_diff: FileDiff, *, reverse: bool = False, fuzz: int = 0) -> str:
    """Apply or revert a FileDiff cleanly in memory with context checking and fuzz fallback."""
    if file_diff.is_binary:
        raise PatchConflictError(f"Cannot text-patch binary file {file_diff.effective_path}")
    trailing_nl = original_text.endswith("\n")
    work_lines = original_text.splitlines()
    hunks = sorted(file_diff.hunks, key=lambda h: (h.new_start if reverse else h.old_start), reverse=True)
    for hunk in hunks:
        expected: list[str] = []
        replacement: list[str] = []
        for dl in hunk.lines:
            if dl.kind == "ctx":
                expected.append(dl.text)
                replacement.append(dl.text)
            elif dl.kind == "del":
                if reverse:
                    replacement.append(dl.text)
                else:
                    expected.append(dl.text)
            elif dl.kind == "add":
                if reverse:
                    expected.append(dl.text)
                else:
                    replacement.append(dl.text)
        anchor = max(0, (hunk.new_start if reverse else hunk.old_start) - 1)
        matched_at: int | None = None
        for offset in range(0, fuzz + 1):
            candidates = (anchor,) if offset == 0 else (anchor - offset, anchor + offset)
            for pos in candidates:
                if pos < 0 or pos + len(expected) > len(work_lines):
                    continue
                if work_lines[pos : pos + len(expected)] == expected:
                    matched_at = pos
                    break
            if matched_at is not None:
                break
        if matched_at is None:
            raise PatchConflictError(f"Hunk mismatch in {file_diff.effective_path} at line {anchor + 1}")
        work_lines[matched_at : matched_at + len(expected)] = replacement
    joined = "\n".join(work_lines)
    if trailing_nl and work_lines:
        joined += "\n"
    return joined


@dataclass(frozen=True, slots=True)
class BlameSpan:
    """Contiguous line range attributed to one commit/author."""

    start_line: int
    end_line: int
    commit_sha: str
    author: str
    timestamp: int = 0


def compute_blame_overlaps(spans: list[BlameSpan], touched_lines: list[int]) -> dict[str, Any]:
    """Compute author and commit ownership overlap across touched line numbers."""
    touched = sorted({ln for ln in touched_lines if ln > 0})
    if not touched:
        return {"touched_count": 0, "matched_count": 0, "author_shares": {}, "hotspot_author": None, "overlaps": []}
    author_counts: Counter[str] = Counter()
    commit_counts: Counter[str] = Counter()
    overlaps: list[dict[str, Any]] = []
    for span in spans:
        hits = [ln for ln in touched if span.start_line <= ln <= span.end_line]
        if hits:
            author_counts[span.author] += len(hits)
            commit_counts[span.commit_sha] += len(hits)
            overlaps.append({"author": span.author, "commit_sha": span.commit_sha, "lines": hits, "count": len(hits)})
    matched = sum(author_counts.values())
    shares = {author: round(count / matched, 4) for author, count in author_counts.most_common()} if matched else {}
    hotspot = author_counts.most_common(1)[0][0] if author_counts else None
    return {
        "touched_count": len(touched),
        "matched_count": matched,
        "author_shares": shares,
        "commit_counts": dict(commit_counts.most_common()),
        "hotspot_author": hotspot,
        "overlaps": overlaps,
    }


def _directory_entropy(paths: list[str]) -> float:
    if not paths:
        return 0.0
    dirs = [p.rsplit("/", 1)[0] if "/" in p else "." for p in paths]
    counts = Counter(dirs)
    total = len(dirs)
    return -sum((c / total) * math.log2(c / total) for c in counts.values())


def score_edit_radius(diff_text: str, *, declared_scope: tuple[str, ...] = ()) -> dict[str, Any]:
    """Compute deterministic edit-radius risk score, entropy, collateral hits, and tier."""
    parsed = parse_unified_diff(diff_text)
    stats = summarize_unified_diff(diff_text)
    paths = [fd.effective_path for fd in parsed]
    dirs = {p.rsplit("/", 1)[0] if "/" in p else "." for p in paths}
    entropy = _directory_entropy(paths)
    sensitive_hits = sorted(p for p in paths if any(fnmatch.fnmatch(p, pat) for pat in _SENSITIVE_PATH_PATTERNS))
    collateral = sorted(p for p in paths if declared_scope and not any(fnmatch.fnmatch(p, pat) for pat in declared_scope))
    churn = stats["insertions"] + stats["deletions"]
    raw_score = (
        min(25.0, len(paths) * 3.5)
        + min(15.0, len(dirs) * 3.0)
        + min(20.0, stats["hunks"] * 2.0)
        + min(20.0, churn * 0.08)
        + min(10.0, entropy * 3.5)
        + min(20.0, len(sensitive_hits) * 10.0)
        + min(20.0, len(collateral) * 6.0)
    )
    score = round(min(100.0, raw_score), 2)
    tier = "critical" if score >= 75.0 else "high" if score >= 50.0 else "medium" if score >= 25.0 else "low"
    return {
        "files": len(paths),
        "directories": len(dirs),
        "hunks": stats["hunks"],
        "insertions": stats["insertions"],
        "deletions": stats["deletions"],
        "churn": churn,
        "directory_entropy": round(entropy, 4),
        "sensitive_files": sensitive_hits,
        "collateral_files": collateral,
        "score": score,
        "tier": tier,
        "fingerprint": sha256_hex(diff_text.encode("utf-8")),
    }


@dataclass(frozen=True, slots=True)
class ParsedCommitMessage:
    """Structured representation of a Conventional Commit message and trailers."""

    commit_type: str | None
    scope: str | None
    breaking: bool
    description: str
    body: str
    trailers: dict[str, tuple[str, ...]]
    is_conventional: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize parsed commit metadata."""
        return {
            "commit_type": self.commit_type,
            "scope": self.scope,
            "breaking": self.breaking,
            "description": self.description,
            "body": self.body,
            "trailers": {k: list(v) for k, v in self.trailers.items()},
            "is_conventional": self.is_conventional,
        }


def parse_commit_message(message: str) -> ParsedCommitMessage:
    """Parse Conventional Commit header, body paragraphs, and Git trailers."""
    lines = message.replace("\r\n", "\n").strip("\n").split("\n")
    subject = lines[0].strip() if lines else ""
    rest = lines[1:]
    while rest and not rest[0].strip():
        rest = rest[1:]
    trailers: dict[str, list[str]] = defaultdict(list)
    trailer_start = len(rest)
    if rest:
        idx = len(rest) - 1
        found_any = False
        while idx >= 0:
            raw = rest[idx].strip()
            if not raw:
                if found_any:
                    trailer_start = idx
                break
            match = _TRAILER_RE.match(raw)
            if not match:
                break
            key, val = match.group(1), match.group(2).strip()
            trailers[key].append(val)
            found_any = True
            trailer_start = idx
            idx -= 1
    body_lines = rest[:trailer_start] if trailers else rest
    body = "\n".join(body_lines).strip()
    ordered_trailers = {k: tuple(reversed(v)) for k, v in trailers.items()}
    match_hdr = _CONVENTIONAL_RE.match(subject)
    breaking_trailer = "BREAKING CHANGE" in message or "BREAKING-CHANGE" in ordered_trailers
    if match_hdr:
        return ParsedCommitMessage(
            commit_type=match_hdr.group("type"),
            scope=match_hdr.group("scope"),
            breaking=bool(match_hdr.group("bang")) or breaking_trailer,
            description=match_hdr.group("desc").strip(),
            body=body,
            trailers=ordered_trailers,
            is_conventional=True,
        )
    return ParsedCommitMessage(None, None, breaking_trailer, subject, body, ordered_trailers, False)


def format_commit_message(
    commit_type: str,
    description: str,
    *,
    scope: str | None = None,
    breaking: bool = False,
    body: str = "",
    trailers: dict[str, str | list[str]] | None = None,
) -> str:
    """Format a normalized Conventional Commit message with sorted trailers."""
    clean_type = commit_type.strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", clean_type):
        raise ValueError(f"Invalid commit type: {commit_type!r}")
    scope_part = f"({scope.strip()})" if scope else ""
    bang = "!" if breaking else ""
    chunks = [f"{clean_type}{scope_part}{bang}: {description.strip()}"]
    if body.strip():
        chunks.append(body.strip())
    if trailers:
        t_lines: list[str] = []
        for key in sorted(trailers.keys()):
            val = trailers[key]
            items = val if isinstance(val, list) else [val]
            for item in items:
                t_lines.append(f"{key}: {item}")
        if t_lines:
            chunks.append("\n".join(t_lines))
    return "\n\n".join(chunks) + "\n"


class CommitGraph:
    """In-memory commit DAG supporting ancestry, LCAs/merge-bases, ahead/behind, and topo sort."""

    def __init__(self) -> None:
        self._parents: dict[str, tuple[str, ...]] = {}
        self._children: dict[str, set[str]] = defaultdict(set)

    def add_commit(self, sha: str, parents: list[str] | tuple[str, ...] = ()) -> None:
        """Insert commit node and parent edges."""
        p_tuple = tuple(parents)
        self._parents[sha] = p_tuple
        for p in p_tuple:
            self._children[p].add(sha)
            self._parents.setdefault(p, ())

    def ancestors(self, sha: str, *, include_self: bool = True) -> set[str]:
        """Return all ancestor commit SHAs reachable from sha."""
        if sha not in self._parents:
            raise KeyError(f"Unknown commit: {sha}")
        seen: set[str] = set()
        stack = [sha]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(self._parents.get(cur, ()))
        if not include_self:
            seen.discard(sha)
        return seen

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        """Return True if ancestor is reachable from descendant."""
        return ancestor in self.ancestors(descendant, include_self=True)

    def lowest_common_ancestors(self, left: str, right: str) -> list[str]:
        """Return all lowest common ancestors (handles criss-cross merge graphs)."""
        common = self.ancestors(left) & self.ancestors(right)
        if not common:
            return []
        not_lca: set[str] = set()
        for sha in common:
            for parent in self._parents.get(sha, ()):
                if parent in common:
                    not_lca.add(parent)
        return sorted(common - not_lca)

    def merge_base(self, left: str, right: str) -> str | None:
        """Return canonical primary merge-base or None when histories are disjoint."""
        lcas = self.lowest_common_ancestors(left, right)
        return lcas[0] if lcas else None

    def ahead_behind(self, base: str, head: str) -> tuple[int, int]:
        """Return (ahead, behind) commit counts comparing head relative to base."""
        base_anc = self.ancestors(base)
        head_anc = self.ancestors(head)
        return (len(head_anc - base_anc), len(base_anc - head_anc))

    def topo_sort(self) -> list[str]:
        """Return parent-before-child topological ordering raising ValueError on cycle."""
        indegree = {sha: len(parents) for sha, parents in self._parents.items()}
        ready = deque(sorted(sha for sha, deg in indegree.items() if deg == 0))
        order: list[str] = []
        while ready:
            node = ready.popleft()
            order.append(node)
            for child in sorted(self._children.get(node, set())):
                indegree[child] -= 1
                if indegree[child] == 0:
                    ready.append(child)
        if len(order) != len(self._parents):
            raise ValueError("Cycle detected in commit DAG")
        return order

    def descendants(self, sha: str, *, include_self: bool = False) -> set[str]:
        """Return all descendant commit SHAs reachable forward from sha."""
        if sha not in self._parents:
            raise KeyError(f"Unknown commit: {sha}")
        visited: set[str] = set()
        queue: deque[str] = deque([sha])
        while queue:
            cur = queue.popleft()
            if cur in visited:
                continue
            visited.add(cur)
            for child in self._children.get(cur, set()):
                if child not in visited:
                    queue.append(child)
        if not include_self:
            visited.discard(sha)
        return visited

    def root_commits(self) -> list[str]:
        """Return sorted commit SHAs that have zero parents."""
        return sorted(sha for sha, parents in self._parents.items() if not parents)

    def rev_list_range(self, exclude_sha: str, include_sha: str) -> list[str]:
        """Return commits reachable from include_sha excluding exclude_sha ancestry."""
        included = self.ancestors(include_sha, include_self=True)
        excluded = self.ancestors(exclude_sha, include_self=True)
        targets = included - excluded
        return [sha for sha in self.topo_sort() if sha in targets]

    def summary(self) -> dict[str, Any]:
        """Return DAG topology counts including merge commits and root SHAs."""
        merges = [sha for sha, parents in self._parents.items() if len(parents) > 1]
        heads = sorted(sha for sha in self._parents if not self._children.get(sha))
        return {
            "commit_count": len(self._parents),
            "roots": self.root_commits(),
            "heads": heads,
            "merge_count": len(merges),
            "merges": sorted(merges),
        }


def render_unified_diff(file_diff: FileDiff) -> str:
    """Render a parsed FileDiff structure back into unified diff text."""
    lines: list[str] = [f"diff --git a/{file_diff.old_path} b/{file_diff.new_path}"]
    if file_diff.is_new:
        lines.append("new file mode 100644")
    elif file_diff.is_deleted:
        lines.append("deleted file mode 100644")
    if file_diff.is_rename:
        lines.append(f"rename from {file_diff.old_path}")
        lines.append(f"rename to {file_diff.new_path}")
    if file_diff.is_binary:
        lines.append(f"Binary files a/{file_diff.old_path} and b/{file_diff.new_path} differ")
        return "\n".join(lines) + "\n"
    old_hdr = "/dev/null" if file_diff.is_new else f"a/{file_diff.old_path}"
    new_hdr = "/dev/null" if file_diff.is_deleted else f"b/{file_diff.new_path}"
    lines.append(f"--- {old_hdr}")
    lines.append(f"+++ {new_hdr}")
    for hunk in file_diff.hunks:
        suffix = f" {hunk.header_context}" if hunk.header_context else ""
        lines.append(f"@@ -{hunk.old_start},{hunk.old_len} +{hunk.new_start},{hunk.new_len} @@{suffix}")
        prefix_map = {"add": "+", "del": "-", "ctx": " "}
        for dl in hunk.lines:
            lines.append(f"{prefix_map.get(dl.kind, ' ')}{dl.text}")
        if hunk.no_newline_eof:
            lines.append("\\ No newline at end of file")
    return "\n".join(lines) + "\n"


class StackValidationError(ValueError):
    """Raised when a stacked diff chain violates depth, ref, or dependency invariants."""


def build_stack_plan(layers: list[dict[str, Any]], *, root_branch: str = "main", max_depth: int = MAX_STACK_DEPTH) -> dict[str, Any]:
    """Validate stacked-diff dependency layers enforcing MAX_STACK_DEPTH and produce rebase order."""
    if not layers:
        raise StackValidationError("Stack must contain at least one layer")
    if len(layers) > max_depth:
        raise StackValidationError(f"Stack depth {len(layers)} exceeds MAX_STACK_DEPTH={max_depth}")
    by_branch: dict[str, dict[str, Any]] = {}
    children: dict[str, list[str]] = defaultdict(list)
    for item in layers:
        branch = str(item["branch"]).strip()
        parent = str(item.get("parent_branch") or root_branch).strip()
        if not is_valid_ref_name(f"refs/heads/{branch}"):
            raise StackValidationError(f"Invalid stack branch name: {branch!r}")
        if branch in by_branch:
            raise StackValidationError(f"Duplicate stack branch: {branch!r}")
        by_branch[branch] = dict(item, branch=branch, parent_branch=parent)
        children[parent].append(branch)
    roots = sorted(children.get(root_branch, []))
    if len(roots) != 1:
        raise StackValidationError(f"Expected exactly 1 root layer based on {root_branch!r}, found {len(roots)}")
    ordered: list[dict[str, Any]] = []
    visited: set[str] = set()
    cursor: str | None = roots[0]
    while cursor is not None:
        if cursor in visited:
            raise StackValidationError(f"Cycle detected in stack at {cursor!r}")
        visited.add(cursor)
        node = by_branch[cursor]
        ordered.append({"index": len(ordered), "branch": cursor, "parent_branch": node["parent_branch"], "head_sha": node.get("head_sha", ""), "trail_id": node.get("trail_id")})
        kids = sorted(children.get(cursor, []))
        if len(kids) > 1:
            raise StackValidationError(f"Forked stack unsupported at {cursor!r}: {kids}")
        cursor = kids[0] if kids else None
    if len(visited) != len(by_branch):
        orphans = sorted(set(by_branch) - visited)
        raise StackValidationError(f"Disconnected stack branches detected: {orphans}")
    downstream = {entry["branch"]: [e["branch"] for e in ordered[idx + 1 :]] for idx, entry in enumerate(ordered)}
    return {
        "root_branch": root_branch,
        "depth": len(ordered),
        "max_depth": max_depth,
        "ordered_layers": ordered,
        "restack_order": [entry["branch"] for entry in ordered],
        "downstream_map": downstream,
    }
