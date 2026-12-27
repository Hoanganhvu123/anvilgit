"""Token-aware chunking, PII/secret redaction, ANSI/CI log segmentation, similarity, markdown, and template helpers."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from anvilgit_lfx.helpers.slugs import validate_slug

_ANSI_ESCAPE_RE = re.compile(r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\)|\[[0-?]*[ -/]*[@-~]|[@-Z\\-_])")
_TOKEN_PART_RE = re.compile(r"[\u4e00-\u9fff]|[A-Za-z0-9_]+|[^\sA-Za-z0-9_]")
_FENCE_OPEN_RE = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_CHECKLIST_RE = re.compile(r"^\s*[-*+]\s+\[([ xX])\]\s+(.+)$")
_PYTEST_SUMMARY_RE = re.compile(r"(?:(\d+)\s+passed)?(?:,?\s*(\d+)\s+failed)?(?:,?\s*(\d+)\s+skipped)?(?:,?\s*(\d+)\s+error)?\s+in\s+([\d.]+)s")
_EXIT_CODE_RE = re.compile(r"(?i)exit(?:ed with)?\s+(?:code|status)\s*[:=]?\s*(\d+)")
_REDACTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    ("bearer_header", re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[A-Za-z0-9._\-+/=]+")),
    ("url_secret_param", re.compile(r"([?&](?:token|api_key|apikey|access_token|sig|signature|secret)=)[^&\s'\"]+")),
    ("anvilgit_key", re.compile(r"\bag_(?:live|test)_[A-Za-z0-9_\-]{12,64}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{16,64}\b")),
    ("aws_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("ipv4", re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")),
    ("phone", re.compile(r"\b(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")),
)
_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
_TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.\-]+)(?:\|([a-zA-Z0-9_: \-]+))?\s*\}\}")


def estimate_tokens(text: str) -> int:
    """Estimate LLM token count deterministically across prose, code, and CJK text."""
    if not text:
        return 0
    total = 0.0
    for part in _TOKEN_PART_RE.findall(text):
        if "\u4e00" <= part[0] <= "\u9fff":
            total += 1.0
        elif part.isalnum() or "_" in part:
            length = len(part)
            total += 1.0 if length <= 4 else math_ceil_div(length, 3.6)
        else:
            total += 0.65
    return max(1, int(round(total)))


def math_ceil_div(num: int, denom: float) -> float:
    """Return floating chunk estimate for long identifiers."""
    return max(1.0, num / denom)


def _split_markdown_blocks(text: str) -> list[tuple[str, str]]:
    """Split markdown into ordered (kind, text) blocks preserving fenced code regions."""
    lines = text.splitlines()
    blocks: list[tuple[str, str]] = []
    buf: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    def _flush(kind: str) -> None:
        if buf:
            content = "\n".join(buf).strip("\n")
            if content:
                blocks.append((kind, content))
            buf.clear()

    for line in lines:
        if in_fence:
            buf.append(line)
            if line.strip().startswith(fence_char * fence_len) and line.strip().strip(fence_char) == "":
                _flush("code")
                in_fence = False
            continue
        match = _FENCE_OPEN_RE.match(line)
        if match:
            _flush("prose")
            fence_char = match.group(2)[0]
            fence_len = len(match.group(2))
            buf.append(line)
            in_fence = True
            continue
        if not line.strip():
            _flush("prose")
            continue
        if _HEADING_RE.match(line):
            _flush("prose")
            blocks.append(("heading", line.strip()))
            continue
        buf.append(line)
    _flush("code" if in_fence else "prose")
    return blocks


def chunk_markdown_by_tokens(
    text: str,
    *,
    max_tokens: int = 256,
    overlap_blocks: int = 0,
) -> list[dict[str, Any]]:
    """Chunk markdown within token budgets preserving fenced code blocks and heading context."""
    if max_tokens < 16:
        raise ValueError("max_tokens must be >= 16")
    blocks = _split_markdown_blocks(text)
    chunks: list[dict[str, Any]] = []
    current_blocks: list[tuple[str, str]] = []
    current_tokens = 0
    heading_stack: list[tuple[int, str]] = []

    def _emit() -> None:
        if not current_blocks:
            return
        body = "\n\n".join(item[1] for item in current_blocks)
        chunks.append({
            "index": len(chunks),
            "text": body,
            "tokens": estimate_tokens(body),
            "headings": [h[1] for h in heading_stack],
            "has_code": any(item[0] == "code" for item in current_blocks),
        })

    for kind, block_text in blocks:
        if kind == "heading":
            hdr = _HEADING_RE.match(block_text)
            if hdr:
                level = len(hdr.group(1))
                title = hdr.group(2).strip()
                heading_stack = [h for h in heading_stack if h[0] < level] + [(level, title)]
        btok = estimate_tokens(block_text)
        if btok > max_tokens and kind != "code":
            if current_blocks:
                _emit()
                current_blocks.clear()
                current_tokens = 0
            words = block_text.split()
            slice_buf: list[str] = []
            for word in words:
                candidate = " ".join([*slice_buf, word])
                if slice_buf and estimate_tokens(candidate) > max_tokens:
                    part = " ".join(slice_buf)
                    chunks.append({"index": len(chunks), "text": part, "tokens": estimate_tokens(part), "headings": [h[1] for h in heading_stack], "has_code": False})
                    slice_buf = [word]
                else:
                    slice_buf.append(word)
            if slice_buf:
                part = " ".join(slice_buf)
                current_blocks = [("prose", part)]
                current_tokens = estimate_tokens(part)
            continue
        if current_blocks and current_tokens + btok > max_tokens:
            _emit()
            if overlap_blocks > 0:
                current_blocks = current_blocks[-overlap_blocks:]
                current_tokens = sum(estimate_tokens(item[1]) for item in current_blocks)
            else:
                current_blocks = []
                current_tokens = 0
        current_blocks.append((kind, block_text))
        current_tokens += btok
    _emit()
    return chunks


def _passes_luhn(digits: str) -> bool:
    nums = [int(ch) for ch in digits]
    checksum = 0
    parity = len(nums) % 2
    for idx, val in enumerate(nums):
        if idx % 2 == parity:
            val *= 2
            if val > 9:
                val -= 9
        checksum += val
    return checksum % 10 == 0


def redact_sensitive_text(text: str, *, extra_patterns: dict[str, str] | None = None) -> tuple[str, dict[str, int]]:
    """Redact secrets, tokens, emails, IPs, phones, and Luhn-valid cards from log output."""
    counts: Counter[str] = Counter()
    cleaned = text
    for label, pattern in _REDACTION_PATTERNS:
        def _repl(match: re.Match[str], lbl: str = label) -> str:
            counts[lbl] += 1
            if lbl in ("bearer_header", "url_secret_param"):
                return f"{match.group(1)}[REDACTED:{lbl}]"
            return f"[REDACTED:{lbl}]"
        cleaned = pattern.sub(_repl, cleaned)

    def _card_repl(match: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19 and _passes_luhn(digits):
            counts["payment_card"] += 1
            return "[REDACTED:payment_card]"
        return match.group(0)

    cleaned = _CARD_RE.sub(_card_repl, cleaned)
    if extra_patterns:
        for label, raw_re in sorted(extra_patterns.items()):
            compiled = re.compile(raw_re)
            def _custom(match: re.Match[str], lbl: str = label) -> str:
                counts[lbl] += 1
                return f"[REDACTED:{lbl}]"
            cleaned = compiled.sub(_custom, cleaned)
    return cleaned, dict(sorted(counts.items()))


def strip_ansi(text: str) -> str:
    """Remove ANSI CSI/OSC/SGR escape sequences from terminal output."""
    return _ANSI_ESCAPE_RE.sub("", text)


def segment_ci_log(raw_log: str) -> dict[str, Any]:
    """Strip ANSI codes and segment CI log into sections, errors, warnings, test summary, and exit code."""
    clean = strip_ansi(raw_log).replace("\r\n", "\n")
    sections: list[dict[str, Any]] = []
    errors: list[str] = []
    warnings: list[str] = []
    exit_code: int | None = None
    active_section: dict[str, Any] | None = None
    test_summary: dict[str, Any] = {}

    for line_no, line in enumerate(clean.split("\n"), start=1):
        if line.startswith("::group::"):
            if active_section is not None:
                sections.append(active_section)
            active_section = {"name": line[len("::group::") :].strip(), "start_line": line_no, "lines": []}
            continue
        if line.startswith("::endgroup::") and active_section is not None:
            active_section["end_line"] = line_no
            sections.append(active_section)
            active_section = None
            continue
        if active_section is not None:
            active_section["lines"].append(line)
        lowered = line.lower()
        if "::error" in lowered or lowered.startswith(("error:", "failed ", "traceback (most recent call last)")):
            errors.append(line.strip())
        elif "::warning" in lowered or lowered.startswith(("warning:", "warn:")):
            warnings.append(line.strip())
        exit_hit = _EXIT_CODE_RE.search(line)
        if exit_hit:
            exit_code = int(exit_hit.group(1))
        sum_hit = _PYTEST_SUMMARY_RE.search(line)
        if sum_hit and any(sum_hit.groups()[:4]):
            test_summary = {
                "passed": int(sum_hit.group(1) or 0),
                "failed": int(sum_hit.group(2) or 0),
                "skipped": int(sum_hit.group(3) or 0),
                "errors": int(sum_hit.group(4) or 0),
                "duration_s": float(sum_hit.group(5)),
            }
    if active_section is not None:
        sections.append(active_section)
    return {
        "line_count": len(clean.split("\n")),
        "sections": [{"name": s["name"], "line_count": len(s["lines"]), "start_line": s["start_line"]} for s in sections],
        "errors": errors,
        "warnings": warnings,
        "test_summary": test_summary,
        "exit_code": exit_code,
    }


def _split_identifier_words(raw: str) -> list[str]:
    step1 = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", raw)
    step2 = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", step1)
    return [w.lower() for w in re.findall(r"[A-Za-z0-9]+", step2) if w]


def to_snake_case(value: str) -> str:
    """Convert arbitrary identifier text to snake_case."""
    return "_".join(_split_identifier_words(value))


def to_kebab_case(value: str) -> str:
    """Convert arbitrary identifier text to kebab-case."""
    return "-".join(_split_identifier_words(value))


def to_camel_case(value: str) -> str:
    """Convert arbitrary identifier text to camelCase."""
    words = _split_identifier_words(value)
    if not words:
        return ""
    return words[0] + "".join(w.capitalize() for w in words[1:])


def to_pascal_case(value: str) -> str:
    """Convert arbitrary identifier text to PascalCase."""
    return "".join(w.capitalize() for w in _split_identifier_words(value))


def normalize_slug_safe(value: str, *, label: str = "slug") -> str:
    """Normalize arbitrary phrase into a validated AnvilGit slug."""
    candidate = to_kebab_case(value)[:64].strip("-.")
    return validate_slug(candidate, label=label)


def token_jaccard_similarity(left: str, right: str) -> float:
    """Compute Jaccard similarity over lowercased alphanumeric tokens."""
    a = set(re.findall(r"[a-z0-9]+", left.lower()))
    b = set(re.findall(r"[a-z0-9]+", right.lower()))
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return round(len(a & b) / len(a | b), 4)


def levenshtein_distance(left: str, right: str) -> int:
    """Compute classic Levenshtein edit distance in O(min(m, n)) space."""
    if left == right:
        return 0
    if len(left) < len(right):
        left, right = right, left
    if not right:
        return len(left)
    prev = list(range(len(right) + 1))
    for i, ch_l in enumerate(left, start=1):
        curr = [i]
        for j, ch_r in enumerate(right, start=1):
            cost = 0 if ch_l == ch_r else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def levenshtein_ratio(left: str, right: str) -> float:
    """Compute normalized Levenshtein similarity ratio in [0.0, 1.0]."""
    max_len = max(len(left), len(right))
    if max_len == 0:
        return 1.0
    return round(1.0 - (levenshtein_distance(left, right) / max_len), 4)


def find_closest_matches(query: str, candidates: list[str], *, limit: int = 3, min_score: float = 0.35) -> list[dict[str, Any]]:
    """Rank candidates by blended token-Jaccard and Levenshtein similarity."""
    scored: list[dict[str, Any]] = []
    q_norm = query.strip().lower()
    for item in candidates:
        c_norm = item.strip().lower()
        jac = token_jaccard_similarity(q_norm, c_norm)
        lev = levenshtein_ratio(q_norm, c_norm)
        score = round(0.55 * jac + 0.45 * lev, 4)
        if score >= min_score:
            scored.append({"candidate": item, "score": score, "jaccard": jac, "levenshtein": lev})
    scored.sort(key=lambda r: (-r["score"], r["candidate"]))
    return scored[: max(1, limit)]


@dataclass(frozen=True, slots=True)
class MarkdownTable:
    """Parsed GFM pipe table."""

    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    start_line: int


def extract_headings(markdown: str) -> list[dict[str, Any]]:
    """Extract markdown headings outside fenced code blocks with anchor slugs."""
    items: list[dict[str, Any]] = []
    for kind, content in _split_markdown_blocks(markdown):
        if kind != "heading":
            continue
        match = _HEADING_RE.match(content)
        if not match:
            continue
        level = len(match.group(1))
        title = match.group(2).strip()
        items.append({"level": level, "title": title, "anchor": to_kebab_case(title)})
    return items


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip().strip("|")
    cells = re.split(r"(?<!\\)\|", stripped)
    return [c.replace("\\|", "|").strip() for c in cells]


def extract_tables(markdown: str) -> list[MarkdownTable]:
    """Extract GitHub-Flavored Markdown tables handling escaped pipes."""
    lines = markdown.splitlines()
    tables: list[MarkdownTable] = []
    idx = 0
    while idx + 1 < len(lines):
        if "|" in lines[idx] and re.fullmatch(r"\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*", lines[idx + 1]):
            headers = tuple(_split_table_row(lines[idx]))
            rows: list[tuple[str, ...]] = []
            start = idx + 1
            idx += 2
            while idx < len(lines) and "|" in lines[idx] and lines[idx].strip():
                rows.append(tuple(_split_table_row(lines[idx])))
                idx += 1
            tables.append(MarkdownTable(headers=headers, rows=tuple(rows), start_line=start))
            continue
        idx += 1
    return tables


def extract_checklists(markdown: str) -> dict[str, Any]:
    """Extract markdown task checklist items with completion ratio."""
    items: list[dict[str, Any]] = []
    current_section = ""
    for line_no, line in enumerate(markdown.splitlines(), start=1):
        hdr = _HEADING_RE.match(line)
        if hdr:
            current_section = hdr.group(2).strip()
            continue
        chk = _CHECKLIST_RE.match(line)
        if chk:
            items.append({"line_no": line_no, "checked": chk.group(1).lower() == "x", "text": chk.group(2).strip(), "section": current_section})
    done = sum(1 for i in items if i["checked"])
    return {"total": len(items), "done": done, "ratio": round(done / len(items), 4) if items else 0.0, "items": items}


def extract_code_blocks(markdown: str) -> list[dict[str, Any]]:
    """Extract fenced code blocks with language tag, line range, and body text."""
    blocks: list[dict[str, Any]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    lang = ""
    start_line = 0
    buf: list[str] = []
    for line_no, line in enumerate(markdown.splitlines(), start=1):
        if in_fence:
            if line.strip().startswith(fence_char * fence_len) and line.strip().strip(fence_char) == "":
                blocks.append({"language": lang, "start_line": start_line, "end_line": line_no, "code": "\n".join(buf)})
                in_fence = False
                buf = []
            else:
                buf.append(line)
            continue
        match = _FENCE_OPEN_RE.match(line)
        if match:
            in_fence = True
            fence_char = match.group(2)[0]
            fence_len = len(match.group(2))
            lang = match.group(3).strip().split(" ", 1)[0].lower()
            start_line = line_no
    if in_fence:
        blocks.append({"language": lang, "start_line": start_line, "end_line": start_line + len(buf), "code": "\n".join(buf)})
    return blocks


def wrap_prose_preserving_code(markdown: str, *, width: int = 88) -> str:
    """Wrap prose paragraphs to width while leaving fenced code blocks and headings verbatim."""
    if width < 20:
        raise ValueError("width must be >= 20")
    out_parts: list[str] = []
    for kind, content in _split_markdown_blocks(markdown):
        if kind != "prose":
            out_parts.append(content)
            continue
        words = content.replace("\n", " ").split()
        lines: list[str] = []
        current: list[str] = []
        cur_len = 0
        for word in words:
            projected = cur_len + len(word) + (1 if current else 0)
            if current and projected > width:
                lines.append(" ".join(current))
                current = [word]
                cur_len = len(word)
            else:
                current.append(word)
                cur_len = projected
        if current:
            lines.append(" ".join(current))
        out_parts.append("\n".join(lines))
    return "\n\n".join(out_parts)


def truncate_diff_excerpt(diff_text: str, *, max_lines: int = 80, context_tail: int = 4) -> str:
    """Truncate unified diff excerpt while preserving file/hunk headers and explicit markers."""
    lines = diff_text.splitlines()
    if len(lines) <= max_lines:
        return diff_text
    if max_lines < 10:
        raise ValueError("max_lines must be >= 10")
    head_budget = max(4, max_lines - context_tail - 1)
    kept: list[str] = []
    omitted = 0
    for idx, line in enumerate(lines):
        is_structural = line.startswith(("diff --git ", "--- ", "+++ ", "@@ "))
        if idx < head_budget or idx >= len(lines) - context_tail or is_structural:
            if omitted > 0 and idx >= len(lines) - context_tail:
                kept.append(f"[... truncated {omitted} lines ...]")
                omitted = 0
            elif omitted > 0 and is_structural:
                kept.append(f"[... truncated {omitted} lines ...]")
                omitted = 0
            kept.append(line)
        else:
            omitted += 1
    if omitted > 0:
        kept.append(f"[... truncated {omitted} lines ...]")
    return "\n".join(kept)


class TemplateRenderError(KeyError):
    """Raised when strict template rendering encounters a missing or unsafe key."""


def render_template(template: str, variables: dict[str, Any], *, strict: bool = True) -> dict[str, Any]:
    """Render single-pass {{key|filter}} template preventing recursive injection and missing keys."""
    used: set[str] = set()
    missing: list[str] = []

    def _lookup(path: str) -> tuple[bool, Any]:
        parts = path.split(".")
        if any(p.startswith("__") for p in parts):
            raise TemplateRenderError(f"Unsafe template key blocked: {path!r}")
        cur: Any = variables
        for part in parts:
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                return False, None
        return True, cur

    def _apply_filter(val: Any, spec: str | None) -> str:
        text = "" if val is None else str(val)
        if not spec:
            return text
        if spec == "upper":
            return text.upper()
        if spec == "lower":
            return text.lower()
        if spec == "strip":
            return text.strip()
        if spec == "slug":
            return to_kebab_case(text)
        if spec.startswith("default:"):
            return text if text else spec[len("default:") :]
        raise TemplateRenderError(f"Unknown template filter: {spec!r}")

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        filt = match.group(2)
        found, value = _lookup(key)
        if not found:
            if filt and filt.startswith("default:"):
                return filt[len("default:") :]
            missing.append(key)
            if strict:
                raise TemplateRenderError(f"Missing template variable: {key!r}")
            return match.group(0)
        used.add(key)
        return _apply_filter(value, filt)

    rendered = _TEMPLATE_VAR_RE.sub(_replace, template)
    top_keys = set(variables.keys())
    used_top = {k.split(".", 1)[0] for k in used}
    return {"rendered": rendered, "used_keys": sorted(used), "unused_keys": sorted(top_keys - used_top), "missing_keys": sorted(set(missing))}
