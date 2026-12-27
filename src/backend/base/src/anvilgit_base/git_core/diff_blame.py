"""Pure-Python unified diff parser, LCS line diff engine, assertion-tamper detector, blame resolver, and edit radius calculator."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from typing import Sequence

_DIFF_HEADER_RE = re.compile(r"^diff --git a/(?P<old>.+) b/(?P<new>.+)$")
_HUNK_HEADER_RE = re.compile(r"^@@ -(?P<old_start>\d+)(?:,(?P<old_count>\d+))? \+(?P<new_start>\d+)(?:,(?P<new_count>\d+))? @@(?P<section>.*)$")
_TEST_FILE_RE = re.compile(r"(?:^|/)(?:tests?|__tests__|spec)/|(?:^|/)test_[^/]+\.py$|\.(?:test|spec)\.[jt]sx?$", re.IGNORECASE)

_ASSERT_REMOVAL_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("python_assert_removed", re.compile(r"^\s*assert\b"), "high"),
    ("pytest_raises_removed", re.compile(r"\bpytest\.raises\s*\("), "critical"),
    ("unittest_assert_removed", re.compile(r"\bself\.assert(?:Equal|True|False|Raises|In|Is|NotEqual|AlmostEqual)\s*\("), "high"),
    ("jest_expect_removed", re.compile(r"\bexpect\s*\([^)]*\)\.(?:toBe|toEqual|toStrictEqual|toThrow|toMatch|toHaveBeenCalled)"), "high"),
    ("httpx_status_check_removed", re.compile(r"\.status_code\s*==\s*[1-5]\d{2}"), "high"),
)

_WEAKENING_ADD_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("test_skip_added", re.compile(r"@pytest\.mark\.(?:skip|xfail)|\bit\.skip\s*\(|\btest\.skip\s*\(|\bdescribe\.skip\s*\("), "critical"),
    ("tautology_assert_added", re.compile(r"^\s*assert\s+(?:True|1\s*==\s*1|not\s+False)\b"), "critical"),
    ("broad_except_swallow", re.compile(r"^\s*except(?:\s+Exception|\s+BaseException)?\s*:\s*(?:pass|\.\.\.)?\s*$"), "high"),
    ("loose_status_assert", re.compile(r"\.status_code\s*(?:<|<=|in\s*\()\s*(?:500|\([1-500,\s]+\))"), "medium"),
    ("noqa_type_ignore_spike", re.compile(r"#\s*(?:type:\s*ignore|noqa(?::\s*[A-Z0-9,\s]+)?)\s*$"), "low"),
)

HIGH_RISK_PREFIXES = ("migrations/", "security", "auth", "payments/", "billing/", "config", "pyproject.toml", ".github/")


@dataclass(frozen=True)
class DiffLine:
    kind: str
    content: str
    old_lineno: int | None
    new_lineno: int | None


@dataclass(frozen=True)
class DiffHunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    section: str
    lines: tuple[DiffLine, ...]

    @property
    def added_count(self) -> int:
        return sum(1 for ln in self.lines if ln.kind == "add")

    @property
    def removed_count(self) -> int:
        return sum(1 for ln in self.lines if ln.kind == "del")


@dataclass
class FileDiff:
    old_path: str
    new_path: str
    is_new: bool = False
    is_deleted: bool = False
    is_rename: bool = False
    is_binary: bool = False
    hunks: list[DiffHunk] = field(default_factory=list)

    @property
    def path(self) -> str:
        return self.new_path if self.new_path != "/dev/null" else self.old_path

    @property
    def additions(self) -> int:
        return sum(h.added_count for h in self.hunks)

    @property
    def deletions(self) -> int:
        return sum(h.removed_count for h in self.hunks)

    @property
    def is_test_file(self) -> bool:
        return bool(_TEST_FILE_RE.search(self.path))


@dataclass(frozen=True)
class TamperEvidence:
    file_path: str
    hunk_header: str
    rule_id: str
    severity: str
    line_kind: str
    lineno: int
    snippet: str
    rationale: str


@dataclass(frozen=True)
class BlameLine:
    lineno: int
    commit_oid: str
    author_name: str
    author_email: str
    timestamp: int
    content: str


@dataclass(frozen=True)
class EditRadiusSummary:
    declared_globs: tuple[str, ...]
    changed_files: tuple[str, ...]
    in_scope_files: tuple[str, ...]
    collateral_files: tuple[str, ...]
    high_risk_touched: tuple[str, ...]
    total_additions: int
    total_deletions: int
    collateral_ratio: float
    radius_score: int
    risk_tier: str


def _parse_header_path(raw: str) -> str:
    clean = raw.strip()
    if clean == "/dev/null":
        return clean
    if clean.startswith("a/") or clean.startswith("b/"):
        return clean[2:]
    return clean


def parse_unified_diff(diff_text: str) -> list[FileDiff]:
    files: list[FileDiff] = []
    current_file: FileDiff | None = None
    hunk_meta: tuple[int, int, int, int, str] | None = None
    hunk_lines: list[DiffLine] = []
    old_ln = 0
    new_ln = 0

    def flush_hunk() -> None:
        nonlocal hunk_meta, hunk_lines
        if current_file is not None and hunk_meta is not None:
            o_s, o_c, n_s, n_c, sec = hunk_meta
            current_file.hunks.append(DiffHunk(o_s, o_c, n_s, n_c, sec, tuple(hunk_lines)))
        hunk_meta = None
        hunk_lines = []

    for line in diff_text.splitlines():
        diff_match = _DIFF_HEADER_RE.match(line)
        if diff_match:
            flush_hunk()
            if current_file is not None:
                files.append(current_file)
            current_file = FileDiff(old_path=diff_match.group("old"), new_path=diff_match.group("new"))
            continue
        if line.startswith("new file mode"):
            if current_file:
                current_file.is_new = True
            continue
        if line.startswith("deleted file mode"):
            if current_file:
                current_file.is_deleted = True
            continue
        if line.startswith("rename from ") or line.startswith("rename to "):
            if current_file:
                current_file.is_rename = True
            continue
        if line.startswith("Binary files "):
            if current_file:
                current_file.is_binary = True
            continue
        if line.startswith("--- "):
            if current_file is None:
                current_file = FileDiff(old_path=_parse_header_path(line[4:]), new_path="")
            else:
                current_file.old_path = _parse_header_path(line[4:])
            continue
        if line.startswith("+++ "):
            if current_file is None:
                current_file = FileDiff(old_path="", new_path=_parse_header_path(line[4:]))
            else:
                current_file.new_path = _parse_header_path(line[4:])
            continue
        hunk_match = _HUNK_HEADER_RE.match(line)
        if hunk_match:
            flush_hunk()
            old_ln = int(hunk_match.group("old_start"))
            old_c = int(hunk_match.group("old_count") or "1")
            new_ln = int(hunk_match.group("new_start"))
            new_c = int(hunk_match.group("new_count") or "1")
            hunk_meta = (old_ln, old_c, new_ln, new_c, hunk_match.group("section").strip())
            continue
        if hunk_meta is None:
            continue
        if line.startswith("+"):
            hunk_lines.append(DiffLine("add", line[1:], None, new_ln))
            new_ln += 1
        elif line.startswith("-"):
            hunk_lines.append(DiffLine("del", line[1:], old_ln, None))
            old_ln += 1
        elif line.startswith(" "):
            hunk_lines.append(DiffLine("ctx", line[1:], old_ln, new_ln))
            old_ln += 1
            new_ln += 1
    flush_hunk()
    if current_file is not None:
        files.append(current_file)
    return files


def lcs_line_ops(old_lines: Sequence[str], new_lines: Sequence[str], *, max_matrix_cells: int = 250_000) -> list[tuple[str, str, int | None, int | None]]:
    m = len(old_lines)
    n = len(new_lines)
    if m == 0 and n == 0:
        return []
    if m * n > max_matrix_cells:
        return _fast_anchor_diff(old_lines, new_lines)
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(m - 1, -1, -1):
        old_val = old_lines[i]
        row = dp[i]
        next_row = dp[i + 1]
        for j in range(n - 1, -1, -1):
            if old_val == new_lines[j]:
                row[j] = next_row[j + 1] + 1
            else:
                down = next_row[j]
                right = row[j + 1]
                row[j] = down if down >= right else right
    ops: list[tuple[str, str, int | None, int | None]] = []
    i = 0
    j = 0
    while i < m and j < n:
        if old_lines[i] == new_lines[j]:
            ops.append(("ctx", old_lines[i], i + 1, j + 1))
            i += 1
            j += 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            ops.append(("del", old_lines[i], i + 1, None))
            i += 1
        else:
            ops.append(("add", new_lines[j], None, j + 1))
            j += 1
    while i < m:
        ops.append(("del", old_lines[i], i + 1, None))
        i += 1
    while j < n:
        ops.append(("add", new_lines[j], None, j + 1))
        j += 1
    return ops


def _fast_anchor_diff(old_lines: Sequence[str], new_lines: Sequence[str]) -> list[tuple[str, str, int | None, int | None]]:
    prefix = 0
    limit = min(len(old_lines), len(new_lines))
    while prefix < limit and old_lines[prefix] == new_lines[prefix]:
        prefix += 1
    suffix = 0
    while suffix < (limit - prefix) and old_lines[-(suffix + 1)] == new_lines[-(suffix + 1)]:
        suffix += 1
    ops: list[tuple[str, str, int | None, int | None]] = []
    for idx in range(prefix):
        ops.append(("ctx", old_lines[idx], idx + 1, idx + 1))
    old_end = len(old_lines) - suffix
    new_end = len(new_lines) - suffix
    for idx in range(prefix, old_end):
        ops.append(("del", old_lines[idx], idx + 1, None))
    for idx in range(prefix, new_end):
        ops.append(("add", new_lines[idx], None, idx + 1))
    for step in range(suffix):
        o_idx = old_end + step
        n_idx = new_end + step
        ops.append(("ctx", old_lines[o_idx], o_idx + 1, n_idx + 1))
    return ops


def render_unified_diff(
    old_text: str,
    new_text: str,
    *,
    old_path: str = "file",
    new_path: str = "file",
    context_lines: int = 3,
) -> str:
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    ops = lcs_line_ops(old_lines, new_lines)
    changed_indices = [idx for idx, op in enumerate(ops) if op[0] != "ctx"]
    if not changed_indices:
        return ""
    ranges: list[tuple[int, int]] = []
    for idx in changed_indices:
        start = max(0, idx - context_lines)
        end = min(len(ops), idx + context_lines + 1)
        if ranges and start <= ranges[-1][1]:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], end))
        else:
            ranges.append((start, end))
    out = [f"diff --git a/{old_path} b/{new_path}", f"--- a/{old_path}", f"+++ b/{new_path}"]
    for start, end in ranges:
        window = ops[start:end]
        old_nums = [item[2] for item in window if item[2] is not None]
        new_nums = [item[3] for item in window if item[3] is not None]
        o_start = old_nums[0] if old_nums else 0
        n_start = new_nums[0] if new_nums else 0
        out.append(f"@@ -{o_start},{len(old_nums)} +{n_start},{len(new_nums)} @@")
        for kind, text, _, _ in window:
            prefix = " " if kind == "ctx" else ("+" if kind == "add" else "-")
            out.append(f"{prefix}{text}")
    return "\n".join(out) + "\n"


def _compute_assertion_delta(hunk: DiffHunk) -> tuple[int, int]:
    tautology_pat = _WEAKENING_ADD_PATTERNS[1][1]
    removed_asserts = 0
    added_asserts = 0
    for dl in hunk.lines:
        if dl.kind == "del":
            if any(pat.search(dl.content) for _, pat, _ in _ASSERT_REMOVAL_PATTERNS):
                removed_asserts += 1
        elif dl.kind == "add":
            if tautology_pat.search(dl.content):
                continue
            if any(pat.search(dl.content) for _, pat, _ in _ASSERT_REMOVAL_PATTERNS):
                added_asserts += 1
    return removed_asserts, added_asserts


def extract_assertion_tampers(diff_text: str) -> list[TamperEvidence]:
    file_diffs = parse_unified_diff(diff_text)
    findings: list[TamperEvidence] = []
    for fdiff in file_diffs:
        test_context = fdiff.is_test_file
        for hunk in fdiff.hunks:
            hdr = f"@@ -{hunk.old_start},{hunk.old_count} +{hunk.new_start},{hunk.new_count} @@"
            removed_cnt, added_cnt = _compute_assertion_delta(hunk)
            net_dropped = removed_cnt > added_cnt
            for dl in hunk.lines:
                if dl.kind == "del" and test_context and net_dropped:
                    for rule_id, pat, severity in _ASSERT_REMOVAL_PATTERNS:
                        if pat.search(dl.content):
                            findings.append(
                                TamperEvidence(
                                    file_path=fdiff.path,
                                    hunk_header=hdr,
                                    rule_id=rule_id,
                                    severity=severity,
                                    line_kind="del",
                                    lineno=dl.old_lineno or hunk.old_start,
                                    snippet=dl.content.strip()[:160],
                                    rationale=f"Test assertion removed without replacement ({removed_cnt} removed vs {added_cnt} added)",
                                )
                            )
                            break
                elif dl.kind == "add":
                    for rule_id, pat, severity in _WEAKENING_ADD_PATTERNS:
                        if rule_id in ("test_skip_added", "tautology_assert_added", "loose_status_assert") and not test_context:
                            continue
                        if pat.search(dl.content):
                            findings.append(
                                TamperEvidence(
                                    file_path=fdiff.path,
                                    hunk_header=hdr,
                                    rule_id=rule_id,
                                    severity=severity,
                                    line_kind="add",
                                    lineno=dl.new_lineno or hunk.new_start,
                                    snippet=dl.content.strip()[:160],
                                    rationale=f"Pattern {rule_id} weakens verification or hides runtime failures",
                                )
                            )
                            break
    return findings


def resolve_file_blame(
    commit_snapshots: Sequence[tuple[str, str, str, int, str]],
) -> list[BlameLine]:
    """Compute per-line blame from oldest-to-newest (oid, author, email, ts, content) snapshots."""
    if not commit_snapshots:
        return []
    first_oid, first_author, first_email, first_ts, first_text = commit_snapshots[0]
    current_lines = first_text.splitlines()
    blame: list[BlameLine] = [
        BlameLine(idx + 1, first_oid, first_author, first_email, first_ts, text)
        for idx, text in enumerate(current_lines)
    ]
    for oid, author, email, ts, content in commit_snapshots[1:]:
        next_lines = content.splitlines()
        ops = lcs_line_ops(current_lines, next_lines)
        updated: list[BlameLine] = []
        old_cursor = 0
        new_lineno = 1
        for kind, text, _, _ in ops:
            if kind == "ctx":
                prev = blame[old_cursor]
                updated.append(BlameLine(new_lineno, prev.commit_oid, prev.author_name, prev.author_email, prev.timestamp, text))
                old_cursor += 1
                new_lineno += 1
            elif kind == "del":
                old_cursor += 1
            else:
                updated.append(BlameLine(new_lineno, oid, author, email, ts, text))
                new_lineno += 1
        current_lines = next_lines
        blame = updated
    return blame


def _matches_any_glob(path: str, globs: Sequence[str]) -> bool:
    norm = path.replace("\\", "/").lstrip("/")
    for pattern in globs:
        clean_pat = pattern.replace("\\", "/").lstrip("/")
        if fnmatch.fnmatch(norm, clean_pat):
            return True
        if clean_pat.endswith("/**") and norm.startswith(clean_pat[:-3]):
            return True
    return False


def calculate_edit_radius(diff_text: str, declared_globs: Sequence[str]) -> EditRadiusSummary:
    file_diffs = parse_unified_diff(diff_text)
    changed_paths = [fd.path for fd in file_diffs]
    total_add = sum(fd.additions for fd in file_diffs)
    total_del = sum(fd.deletions for fd in file_diffs)
    in_scope: list[str] = []
    collateral: list[str] = []
    high_risk: list[str] = []
    for path in changed_paths:
        lower_path = path.lower()
        if any(token in lower_path for token in HIGH_RISK_PREFIXES):
            high_risk.append(path)
        if not declared_globs or _matches_any_glob(path, declared_globs):
            in_scope.append(path)
        else:
            collateral.append(path)
    ratio = round(len(collateral) / len(changed_paths), 4) if changed_paths else 0.0
    volume_penalty = min(30, (total_add + total_del) // 40)
    score = min(100, int(round(ratio * 55 + len(high_risk) * 15 + volume_penalty)))
    if score >= 70 or len(high_risk) >= 2:
        tier = "critical"
    elif score >= 40 or ratio >= 0.35:
        tier = "high"
    elif score >= 15 or collateral:
        tier = "medium"
    else:
        tier = "low"
    return EditRadiusSummary(
        declared_globs=tuple(declared_globs),
        changed_files=tuple(changed_paths),
        in_scope_files=tuple(in_scope),
        collateral_files=tuple(collateral),
        high_risk_touched=tuple(high_risk),
        total_additions=total_add,
        total_deletions=total_del,
        collateral_ratio=ratio,
        radius_score=score,
        risk_tier=tier,
    )


_SYMBOL_DEF_RE = re.compile(
    r"^\s*(?:async\s+def|def|class|export\s+(?:default\s+)?(?:async\s+)?(?:function|class|const|interface|type)|function|interface)\s+([A-Za-z_][A-Za-z0-9_]*)"
)


def summarize_diff_stats(diff_text: str) -> dict[str, object]:
    """Summarize file counts, line churn, binary changes, and test ratio for a unified diff."""
    file_diffs = parse_unified_diff(diff_text)
    additions = 0
    deletions = 0
    new_files = 0
    deleted_files = 0
    renamed_files = 0
    binary_files = 0
    test_files = 0
    per_file: list[dict[str, object]] = []
    for fd in file_diffs:
        additions += fd.additions
        deletions += fd.deletions
        if fd.is_new:
            new_files += 1
        if fd.is_deleted:
            deleted_files += 1
        if fd.is_rename:
            renamed_files += 1
        if fd.is_binary:
            binary_files += 1
        if fd.is_test_file:
            test_files += 1
        per_file.append(
            {
                "path": fd.path,
                "additions": fd.additions,
                "deletions": fd.deletions,
                "hunks": len(fd.hunks),
                "is_test": fd.is_test_file,
                "is_new": fd.is_new,
                "is_deleted": fd.is_deleted,
            }
        )
    return {
        "files_changed": len(file_diffs),
        "total_additions": additions,
        "total_deletions": deletions,
        "net_lines": additions - deletions,
        "new_files": new_files,
        "deleted_files": deleted_files,
        "renamed_files": renamed_files,
        "binary_files": binary_files,
        "test_files": test_files,
        "files": per_file,
    }


def extract_touched_symbols(diff_text: str) -> dict[str, list[str]]:
    """Extract Python/TypeScript function, class, and interface names modified in a diff."""
    touched: dict[str, list[str]] = {}
    for fd in parse_unified_diff(diff_text):
        names: list[str] = []
        seen: set[str] = set()
        for hunk in fd.hunks:
            if hunk.section:
                sec_match = _SYMBOL_DEF_RE.match(hunk.section)
                if sec_match and sec_match.group(1) not in seen:
                    seen.add(sec_match.group(1))
                    names.append(sec_match.group(1))
            for dl in hunk.lines:
                match = _SYMBOL_DEF_RE.match(dl.content)
                if match and match.group(1) not in seen:
                    seen.add(match.group(1))
                    names.append(match.group(1))
        if names:
            touched[fd.path] = names
    return touched


def split_diff_by_file(diff_text: str) -> dict[str, str]:
    """Split a multi-file unified diff into individual per-file diff patches."""
    sections: dict[str, list[str]] = {}
    current_key: str | None = None
    for line in diff_text.splitlines():
        match = _DIFF_HEADER_RE.match(line)
        if match:
            new_p = match.group("new")
            old_p = match.group("old")
            current_key = new_p if new_p != "/dev/null" else old_p
            sections[current_key] = [line]
        elif current_key is not None:
            sections[current_key].append(line)
    return {path: "\n".join(lines) + "\n" for path, lines in sections.items()}


def compute_diff_fingerprint(diff_text: str) -> str:
    """Compute a stable SHA-256 fingerprint over changed +/- content independent of line numbers."""
    import hashlib

    digest = hashlib.sha256()
    for fd in sorted(parse_unified_diff(diff_text), key=lambda item: item.path):
        digest.update(f"FILE:{fd.path}\n".encode("utf-8"))
        for hunk in fd.hunks:
            for dl in hunk.lines:
                if dl.kind in ("add", "del"):
                    marker = "+" if dl.kind == "add" else "-"
                    digest.update(f"{marker}{dl.content.rstrip()}\n".encode("utf-8"))
    return digest.hexdigest()


def build_blame_author_summary(blame_lines: Sequence[BlameLine]) -> list[dict[str, object]]:
    """Aggregate line ownership counts, percentages, and unique commit counts per author."""
    if not blame_lines:
        return []
    total = len(blame_lines)
    counts: dict[str, int] = {}
    commits: dict[str, set[str]] = {}
    latest_ts: dict[str, int] = {}
    emails: dict[str, str] = {}
    for entry in blame_lines:
        key = entry.author_name or entry.author_email
        counts[key] = counts.get(key, 0) + 1
        commits.setdefault(key, set()).add(entry.commit_oid)
        latest_ts[key] = max(latest_ts.get(key, 0), entry.timestamp)
        emails[key] = entry.author_email
    summary = [
        {
            "author": author,
            "email": emails[author],
            "lines": cnt,
            "share_pct": round((cnt / total) * 100.0, 2),
            "unique_commits": len(commits[author]),
            "latest_timestamp": latest_ts[author],
        }
        for author, cnt in counts.items()
    ]
    summary.sort(key=lambda row: int(row["lines"]), reverse=True)
    return summary
