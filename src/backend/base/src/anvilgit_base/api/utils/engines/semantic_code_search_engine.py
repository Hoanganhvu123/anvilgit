"""Trigram + Python/TypeScript/Rust AST symbol & snippet search engine with ReDoS guard and context highlighter."""

from __future__ import annotations

import ast
import math
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.db.models import AgentRepoCard, CodeSnippet, CommitRecord, WikiPage

MAX_REGEX_LENGTH = 256
MAX_QUERY_TERMS = 24
MAX_RESULTS_LIMIT = 100
DEFAULT_CONTEXT_LINES = 2
MAX_REPEAT_QUANTIFIER = 128

LANGUAGE_BY_EXT: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".rs": "rust",
    ".md": "markdown",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".toml": "toml",
    ".sql": "sql",
    ".go": "go",
}

NESTED_QUANTIFIER_RE = re.compile(
    r"\((?:[^()\\]|\\.)*[+*](?:[^()\\]|\\.)*\)\s*(?:[+*]|\{\d+,?\d*\})"
)
ALT_OVERLAP_QUANT_RE = re.compile(
    r"\(([^()|]+)\|([^()|]+)\)\s*[+*]"
)
BACKREF_RE = re.compile(r"\\[1-9]")
LOOKAROUND_RE = re.compile(r"\(\?(?:=|!|<=|<!)")
BRACE_QUANT_RE = re.compile(r"\{(\d+)(?:,(\d*))?\}")
QUALIFIER_RE = re.compile(r'(?P<neg>-)?(?P<key>lang|path|symbol|ext|regex):(?P<val>"[^"]+"|/\S+/|\S+)')
QUOTED_PHRASE_RE = re.compile(r'"([^"]+)"')
TOKEN_SPLIT_RE = re.compile(r"[A-Za-z0-9_./-]+")

TS_EXPORT_FN_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\s*(?:<[^>]+>)?\s*\((?P<params>[^)]*)\)"
)
TS_CLASS_RE = re.compile(
    r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)(?:\s+extends\s+[A-Za-z0-9_.$<>]+)?"
)
TS_INTERFACE_RE = re.compile(
    r"^\s*(?:export\s+)?interface\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)"
)
TS_TYPE_RE = re.compile(
    r"^\s*(?:export\s+)?type\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\s*="
)
TS_ARROW_RE = re.compile(
    r"^\s*(?:export\s+)?const\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\s*(?::[^=]+)?=\s*(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][A-Za-z0-9_$]*)\s*=>"
)
TS_IMPORT_RE = re.compile(r"""^\s*import\s+.+?\s+from\s+['"]([^'"]+)['"]""")

RUST_FN_RE = re.compile(
    r"^\s*(?P<vis>pub(?:\([^)]+\))?\s+)?(?:async\s+|const\s+|unsafe\s+)*fn\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?:<[^>]+>)?\s*\((?P<params>[^)]*)\)"
)
RUST_STRUCT_RE = re.compile(
    r"^\s*(?P<vis>pub(?:\([^)]+\))?\s+)?struct\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
)
RUST_ENUM_RE = re.compile(
    r"^\s*(?P<vis>pub(?:\([^)]+\))?\s+)?enum\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
)
RUST_TRAIT_RE = re.compile(
    r"^\s*(?P<vis>pub(?:\([^)]+\))?\s+)?trait\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
)
RUST_IMPL_RE = re.compile(
    r"^\s*impl(?:<[^>]+>)?\s+(?:[A-Za-z0-9_:<>]+\s+for\s+)?(?P<name>[A-Za-z_][A-Za-z0-9_:]*)"
)
RUST_MOD_RE = re.compile(
    r"^\s*(?P<vis>pub(?:\([^)]+\))?\s+)?mod\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
)
RUST_USE_RE = re.compile(r"^\s*(?:pub\s+)?use\s+([^;]+);")
MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


@dataclass(frozen=True)
class CodeSymbol:
    name: str
    kind: str
    line_start: int
    line_end: int
    language: str
    signature: str = ""
    docstring: str = ""
    parent: str = ""
    exported: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class IndexedDocument:
    doc_id: str
    path: str
    language: str
    content: str
    source_kind: str = "snippet"
    title: str = ""
    symbols: tuple[CodeSymbol, ...] = ()
    imports: tuple[str, ...] = ()
    line_count: int = 0
    popularity: float = 1.0


@dataclass(frozen=True)
class ParsedSearchQuery:
    raw: str
    terms: tuple[str, ...]
    phrases: tuple[str, ...]
    excluded: tuple[str, ...]
    languages: tuple[str, ...]
    path_prefixes: tuple[str, ...]
    symbol_filters: tuple[str, ...]
    extensions: tuple[str, ...]
    regex_pattern: str | None


def detect_language(path: str, explicit: str | None = None) -> str:
    """Resolve canonical language identifier from explicit label or file extension."""
    if explicit and explicit.strip():
        norm = explicit.strip().lower()
        if norm in ("py", "python3"):
            return "python"
        if norm in ("ts", "tsx"):
            return "typescript"
        if norm in ("js", "jsx"):
            return "javascript"
        if norm in ("rs",):
            return "rust"
        return norm
    lower = (path or "").lower()
    for ext, lang in LANGUAGE_BY_EXT.items():
        if lower.endswith(ext):
            return lang
    return "text"


def extract_trigrams(text: str) -> list[str]:
    """Generate unique lowercase UTF-8 character trigrams preserving word boundaries."""
    lower = (text or "").lower()
    if len(lower) < 3:
        return [lower] if lower else []
    grams = {lower[i : i + 3] for i in range(len(lower) - 2)}
    return sorted(grams)


def validate_regex_safe(pattern: str) -> re.Pattern[str]:
    """Validate and compile a regex rejecting ReDoS-prone constructs with HTTP 400."""
    if not isinstance(pattern, str) or not pattern:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Regex pattern must be non-empty")
    if len(pattern) > MAX_REGEX_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Regex pattern exceeds MAX_REGEX_LENGTH={MAX_REGEX_LENGTH}",
        )
    if BACKREF_RE.search(pattern):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Regex backreferences blocked (ReDoS guard)")
    if LOOKAROUND_RE.search(pattern):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Regex lookarounds blocked (ReDoS guard)")
    if NESTED_QUANTIFIER_RE.search(pattern):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Nested quantifiers blocked (ReDoS guard)")
    if "(.*)*" in pattern or "(.+)+" in pattern or "(a+)+$" in pattern or "([a-zA-Z]+)*" in pattern:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Catastrophic backtracking pattern blocked")

    for alt_match in ALT_OVERLAP_QUANT_RE.finditer(pattern):
        left, right = alt_match.group(1), alt_match.group(2)
        if left == right or left.startswith(right) or right.startswith(left):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Overlapping quantified alternation blocked (ReDoS guard)",
            )

    for q_match in BRACE_QUANT_RE.finditer(pattern):
        lo = int(q_match.group(1))
        hi_raw = q_match.group(2)
        hi = int(hi_raw) if hi_raw else lo
        if lo > MAX_REPEAT_QUANTIFIER or hi > MAX_REPEAT_QUANTIFIER:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Regex quantifier repetition exceeds {MAX_REPEAT_QUANTIFIER} (ReDoS guard)",
            )

    group_depth = 0
    max_depth = 0
    escaped = False
    for ch in pattern:
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == "(":
            group_depth += 1
            max_depth = max(max_depth, group_depth)
        elif ch == ")":
            group_depth = max(0, group_depth - 1)
    if max_depth > 5:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Regex group nesting exceeds 5 (ReDoS guard)")

    try:
        return re.compile(pattern, re.IGNORECASE | re.MULTILINE)
    except re.error as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid regex syntax: {exc}") from exc


def extract_python_symbols(code: str) -> tuple[list[CodeSymbol], list[str]]:
    """Extract classes, functions, async methods, signatures, and imports via Python AST."""
    symbols: list[CodeSymbol] = []
    imports: list[str] = []
    try:
        tree = ast.parse(code or "")
    except SyntaxError:
        return symbols, imports

    def _visit(body: Sequence[ast.stmt], parent: str = "") -> None:
        for node in body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                imports.append(mod if mod else ".")
            elif isinstance(node, ast.ClassDef):
                bases = [ast.unparse(b) for b in node.bases] if hasattr(ast, "unparse") else []
                sig = f"class {node.name}({', '.join(bases)})" if bases else f"class {node.name}"
                symbols.append(
                    CodeSymbol(
                        name=node.name,
                        kind="class",
                        line_start=node.lineno,
                        line_end=getattr(node, "end_lineno", node.lineno) or node.lineno,
                        language="python",
                        signature=sig,
                        docstring=(ast.get_docstring(node) or "")[:160],
                        parent=parent,
                        exported=not node.name.startswith("_"),
                    )
                )
                _visit(node.body, parent=node.name)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
                args_txt = ", ".join(a.arg for a in node.args.args)
                kind = "method" if parent else ("async_function" if isinstance(node, ast.AsyncFunctionDef) else "function")
                symbols.append(
                    CodeSymbol(
                        name=node.name,
                        kind=kind,
                        line_start=node.lineno,
                        line_end=getattr(node, "end_lineno", node.lineno) or node.lineno,
                        language="python",
                        signature=f"{prefix} {node.name}({args_txt})",
                        docstring=(ast.get_docstring(node) or "")[:160],
                        parent=parent,
                        exported=not node.name.startswith("_"),
                    )
                )

    _visit(tree.body)
    return symbols, sorted(set(imports))


def _estimate_brace_block_end(lines: Sequence[str], start_idx: int) -> int:
    depth = 0
    seen_open = False
    for idx in range(start_idx, min(len(lines), start_idx + 400)):
        line = lines[idx]
        opens = line.count("{")
        closes = line.count("}")
        if opens > 0:
            seen_open = True
        depth += opens - closes
        if seen_open and depth <= 0:
            return idx + 1
    return start_idx + 1


def extract_typescript_symbols(code: str, *, language: str = "typescript") -> tuple[list[CodeSymbol], list[str]]:
    """Extract TypeScript/JavaScript functions, classes, interfaces, types, and arrow components."""
    symbols: list[CodeSymbol] = []
    imports: list[str] = []
    lines = (code or "").splitlines()
    for idx, line in enumerate(lines):
        imp_match = TS_IMPORT_RE.match(line)
        if imp_match:
            imports.append(imp_match.group(1))
            continue
        exported = line.lstrip().startswith("export ")
        for pattern, kind in (
            (TS_CLASS_RE, "class"),
            (TS_INTERFACE_RE, "interface"),
            (TS_TYPE_RE, "type"),
            (TS_EXPORT_FN_RE, "function"),
            (TS_ARROW_RE, "arrow_function"),
        ):
            match = pattern.match(line)
            if match:
                name = match.group("name")
                end_line = _estimate_brace_block_end(lines, idx) if kind != "type" else idx + 1
                symbols.append(
                    CodeSymbol(
                        name=name,
                        kind=kind,
                        line_start=idx + 1,
                        line_end=end_line,
                        language=language,
                        signature=line.strip()[:160],
                        exported=exported or not name.startswith("_"),
                    )
                )
                break
    return symbols, sorted(set(imports))


def extract_rust_symbols(code: str) -> tuple[list[CodeSymbol], list[str]]:
    """Extract Rust fn, struct, enum, trait, impl, mod, and use declarations."""
    symbols: list[CodeSymbol] = []
    imports: list[str] = []
    lines = (code or "").splitlines()
    for idx, line in enumerate(lines):
        use_match = RUST_USE_RE.match(line)
        if use_match:
            imports.append(use_match.group(1).strip())
            continue
        for pattern, kind in (
            (RUST_FN_RE, "fn"),
            (RUST_STRUCT_RE, "struct"),
            (RUST_ENUM_RE, "enum"),
            (RUST_TRAIT_RE, "trait"),
            (RUST_IMPL_RE, "impl"),
            (RUST_MOD_RE, "mod"),
        ):
            match = pattern.match(line)
            if match:
                vis = (match.groupdict().get("vis") or "").strip()
                name = match.group("name")
                end_line = _estimate_brace_block_end(lines, idx) if "{" in line else idx + 1
                symbols.append(
                    CodeSymbol(
                        name=name,
                        kind=kind,
                        line_start=idx + 1,
                        line_end=end_line,
                        language="rust",
                        signature=line.strip()[:160],
                        exported=vis.startswith("pub"),
                    )
                )
                break
    return symbols, sorted(set(imports))


def extract_markdown_headings(code: str) -> tuple[list[CodeSymbol], list[str]]:
    symbols: list[CodeSymbol] = []
    for idx, line in enumerate((code or "").splitlines(), start=1):
        hm = MD_HEADING_RE.match(line)
        if hm:
            symbols.append(
                CodeSymbol(
                    name=hm.group(2).strip(),
                    kind=f"h{len(hm.group(1))}",
                    line_start=idx,
                    line_end=idx,
                    language="markdown",
                    signature=line.strip()[:140],
                )
            )
    return symbols, []


def extract_symbols(code: str, language: str) -> tuple[list[CodeSymbol], list[str]]:
    """Dispatch symbol and import extraction based on canonical language name."""
    if language == "python":
        return extract_python_symbols(code)
    if language in ("typescript", "javascript"):
        return extract_typescript_symbols(code, language=language)
    if language == "rust":
        return extract_rust_symbols(code)
    if language == "markdown":
        return extract_markdown_headings(code)
    return [], []


def parse_search_query(raw_query: str) -> ParsedSearchQuery:
    """Parse GitHub-style code search query qualifiers, phrases, exclusions, and regex literals."""
    text = (raw_query or "").strip()
    langs: list[str] = []
    paths: list[str] = []
    symbols: list[str] = []
    exts: list[str] = []
    excluded: list[str] = []
    regex_pat: str | None = None

    def _consume_qual(match: re.Match[str]) -> str:
        nonlocal regex_pat
        neg = bool(match.group("neg"))
        key = match.group("key").lower()
        val = match.group("val").strip()
        if val.startswith('"') and val.endswith('"'):
            val = val[1:-1]
        if key == "lang":
            langs.append(detect_language("", val))
        elif key == "path":
            paths.append(val.lower().replace("\\", "/"))
        elif key == "symbol":
            symbols.append(val.lower())
        elif key == "ext":
            exts.append(val.lower().lstrip("."))
        elif key == "regex":
            stripped = val[1:-1] if (len(val) >= 2 and val.startswith("/") and val.endswith("/")) else val
            regex_pat = stripped
        if neg and val:
            excluded.append(val.lower())
        return " "

    remainder = QUALIFIER_RE.sub(_consume_qual, text)
    if regex_pat is None:
        slash_match = re.search(r"(?<!\S)/((?:\\/|[^/\s])+)/(?!\S)", remainder)
        if slash_match:
            regex_pat = slash_match.group(1)
            remainder = remainder[: slash_match.start()] + " " + remainder[slash_match.end() :]
    phrases = [p.strip() for p in QUOTED_PHRASE_RE.findall(remainder) if p.strip()]
    remainder = QUOTED_PHRASE_RE.sub(" ", remainder)
    terms: list[str] = []
    for tok in remainder.split():
        if tok.startswith("-") and len(tok) > 1:
            excluded.append(tok[1:].lower())
        else:
            cleaned = tok.strip().lower()
            if cleaned:
                terms.append(cleaned)
    return ParsedSearchQuery(
        raw=text,
        terms=tuple(terms[:MAX_QUERY_TERMS]),
        phrases=tuple(phrases),
        excluded=tuple(excluded),
        languages=tuple(langs),
        path_prefixes=tuple(paths),
        symbol_filters=tuple(symbols),
        extensions=tuple(exts),
        regex_pattern=regex_pat,
    )


def build_snippet_context(
    content: str,
    match_spans: Sequence[tuple[int, int, int]],
    *,
    context_lines: int = DEFAULT_CONTEXT_LINES,
    max_windows: int = 3,
) -> list[dict[str, Any]]:
    """Render deduplicated before/match/after line windows with exact highlight column spans."""
    lines = (content or "").splitlines()
    if not lines or not match_spans:
        return []
    spans_by_line: dict[int, list[list[int]]] = defaultdict(list)
    for lineno, col_start, col_end in match_spans:
        if 1 <= lineno <= len(lines):
            spans_by_line[lineno].append([col_start, col_end])

    sorted_lines = sorted(spans_by_line.keys())
    merged_ranges: list[tuple[int, int]] = []
    for ln in sorted_lines:
        lo = max(1, ln - context_lines)
        hi = min(len(lines), ln + context_lines)
        if merged_ranges and lo <= merged_ranges[-1][1] + 1:
            merged_ranges[-1] = (merged_ranges[-1][0], max(merged_ranges[-1][1], hi))
        else:
            merged_ranges.append((lo, hi))

    windows: list[dict[str, Any]] = []
    for lo, hi in merged_ranges[:max_windows]:
        rendered_lines: list[dict[str, Any]] = []
        for lnum in range(lo, hi + 1):
            rendered_lines.append(
                {
                    "lineno": lnum,
                    "text": lines[lnum - 1][:300],
                    "is_match": lnum in spans_by_line,
                    "highlights": spans_by_line.get(lnum, []),
                }
            )
        windows.append({"start_line": lo, "end_line": hi, "lines": rendered_lines})
    return windows


def _find_match_spans(
    content: str,
    terms: Sequence[str],
    phrases: Sequence[str],
    compiled_regex: re.Pattern[str] | None,
) -> list[tuple[int, int, int]]:
    spans: list[tuple[int, int, int]] = []
    lines = (content or "").splitlines()
    lower_terms = [t.lower() for t in terms if t]
    lower_phrases = [p.lower() for p in phrases if p]
    for idx, line in enumerate(lines, start=1):
        low = line.lower()
        for ph in lower_phrases:
            pos = low.find(ph)
            if pos >= 0:
                spans.append((idx, pos, pos + len(ph)))
        for term in lower_terms:
            pos = low.find(term)
            if pos >= 0:
                spans.append((idx, pos, pos + len(term)))
        if compiled_regex is not None:
            for rm in compiled_regex.finditer(line):
                spans.append((idx, rm.start(), rm.end()))
                if len(spans) >= 24:
                    return spans
        if len(spans) >= 24:
            break
    return spans


class TrigramCodeIndex:
    """In-memory trigram inverted index with BM25-inspired relevance ranking and symbol boosting."""

    def __init__(self) -> None:
        self.docs: dict[str, IndexedDocument] = {}
        self.postings: dict[str, set[str]] = defaultdict(set)
        self.doc_tf: dict[str, Counter[str]] = {}
        self.symbol_map: dict[str, set[str]] = defaultdict(set)
        self.total_length: int = 0

    def add_document(
        self,
        doc_id: str,
        path: str,
        content: str,
        *,
        language: str | None = None,
        source_kind: str = "snippet",
        title: str = "",
        popularity: float = 1.0,
    ) -> IndexedDocument:
        """Index or replace a document, extracting language symbols and trigrams."""
        if doc_id in self.docs:
            self.remove_document(doc_id)
        lang = detect_language(path, language)
        symbols, imports = extract_symbols(content, lang)
        doc = IndexedDocument(
            doc_id=doc_id,
            path=path,
            language=lang,
            content=content or "",
            source_kind=source_kind,
            title=title or path,
            symbols=tuple(symbols),
            imports=tuple(imports),
            line_count=len((content or "").splitlines()),
            popularity=max(0.1, float(popularity)),
        )
        self.docs[doc_id] = doc
        combined_text = f"{path}\n{title}\n{content}"
        for gram in extract_trigrams(combined_text):
            self.postings[gram].add(doc_id)
        tokens = [t.lower() for t in TOKEN_SPLIT_RE.findall(combined_text)]
        self.doc_tf[doc_id] = Counter(tokens)
        self.total_length += len(tokens)
        for sym in symbols:
            self.symbol_map[sym.name.lower()].add(doc_id)
        return doc

    def remove_document(self, doc_id: str) -> bool:
        """Delete a document from posting lists, symbol tables, and term frequencies."""
        doc = self.docs.pop(doc_id, None)
        if doc is None:
            return False
        tf = self.doc_tf.pop(doc_id, Counter())
        self.total_length = max(0, self.total_length - sum(tf.values()))
        combined = f"{doc.path}\n{doc.title}\n{doc.content}"
        for gram in extract_trigrams(combined):
            bucket = self.postings.get(gram)
            if bucket is not None:
                bucket.discard(doc_id)
                if not bucket:
                    self.postings.pop(gram, None)
        for sym in doc.symbols:
            s_bucket = self.symbol_map.get(sym.name.lower())
            if s_bucket is not None:
                s_bucket.discard(doc_id)
                if not s_bucket:
                    self.symbol_map.pop(sym.name.lower(), None)
        return True

    def _candidate_doc_ids(self, parsed: ParsedSearchQuery) -> set[str]:
        seeds = list(parsed.terms) + list(parsed.phrases)
        if not seeds:
            return set(self.docs.keys())
        candidate_sets: list[set[str]] = []
        for seed in seeds:
            grams = extract_trigrams(seed)
            gram_hits: set[str] | None = None
            for gram in grams:
                bucket = self.postings.get(gram, set())
                gram_hits = set(bucket) if gram_hits is None else (gram_hits & bucket)
            if gram_hits is not None:
                candidate_sets.append(gram_hits)
        if not candidate_sets:
            return set(self.docs.keys())
        result = candidate_sets[0]
        for extra in candidate_sets[1:]:
            result &= extra
        return result

    def search(
        self,
        raw_query: str,
        *,
        limit: int = 20,
        context_lines: int = DEFAULT_CONTEXT_LINES,
    ) -> dict[str, Any]:
        """Run trigram-pruned, qualifier-filtered, BM25-ranked semantic code search."""
        parsed = parse_search_query(raw_query)
        compiled_regex = validate_regex_safe(parsed.regex_pattern) if parsed.regex_pattern else None
        capped_limit = max(1, min(limit, MAX_RESULTS_LIMIT))
        doc_count = max(1, len(self.docs))
        avg_dl = max(1.0, self.total_length / doc_count)

        candidates = self._candidate_doc_ids(parsed)
        if parsed.symbol_filters:
            sym_candidates: set[str] = set()
            for sym_q in parsed.symbol_filters:
                for sym_name, ids in self.symbol_map.items():
                    if sym_q in sym_name:
                        sym_candidates |= ids
            candidates = candidates & sym_candidates if (parsed.terms or parsed.phrases) else sym_candidates

        scored: list[dict[str, Any]] = []
        k1 = 1.4
        b = 0.72
        for doc_id in candidates:
            doc = self.docs[doc_id]
            low_path = doc.path.lower()
            low_content = doc.content.lower()
            if parsed.languages and doc.language not in parsed.languages:
                continue
            if parsed.extensions and not any(low_path.endswith(f".{ext}") for ext in parsed.extensions):
                continue
            if parsed.path_prefixes and not any(pref in low_path for pref in parsed.path_prefixes):
                continue
            if any(ex in low_content or ex in low_path for ex in parsed.excluded):
                continue
            if parsed.phrases and not all(ph.lower() in low_content for ph in parsed.phrases):
                continue
            if compiled_regex is not None and not compiled_regex.search(doc.content):
                continue

            tf_map = self.doc_tf[doc_id]
            dl = max(1, sum(tf_map.values()))
            bm25 = 0.0
            for term in parsed.terms:
                df = sum(1 for d_tf in self.doc_tf.values() if d_tf.get(term, 0) > 0)
                idf = math.log(1.0 + (doc_count - df + 0.5) / (df + 0.5))
                tf = tf_map.get(term, 0)
                if tf > 0:
                    bm25 += idf * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * dl / avg_dl))
                if term in low_path:
                    bm25 += 2.2
            sym_hits: list[dict[str, Any]] = []
            for sym in doc.symbols:
                low_name = sym.name.lower()
                if any(sf == low_name for sf in parsed.symbol_filters):
                    bm25 += 5.5
                    sym_hits.append(sym.to_dict())
                elif any(sf in low_name for sf in parsed.symbol_filters) or any(t in low_name for t in parsed.terms):
                    bm25 += 2.8
                    sym_hits.append(sym.to_dict())
            for ph in parsed.phrases:
                bm25 += 3.0 * low_content.count(ph.lower())
            if compiled_regex is not None:
                bm25 += 2.0
            score = round((bm25 + 0.5) * math.log1p(doc.popularity + 1.0), 4)
            spans = _find_match_spans(doc.content, parsed.terms, parsed.phrases, compiled_regex)
            if not spans and sym_hits:
                spans = [(sym_hits[0]["line_start"], 0, min(40, len(sym_hits[0]["signature"])))]
            scored.append(
                {
                    "doc_id": doc.doc_id,
                    "source_kind": doc.source_kind,
                    "path": doc.path,
                    "title": doc.title,
                    "language": doc.language,
                    "score": score,
                    "symbol_hits": sym_hits[:6],
                    "total_symbols": len(doc.symbols),
                    "contexts": build_snippet_context(doc.content, spans, context_lines=context_lines),
                }
            )

        scored.sort(key=lambda item: (-item["score"], item["path"]))
        return {
            "query": raw_query,
            "total_hits": len(scored),
            "results": scored[:capped_limit],
            "qualifiers": {
                "languages": list(parsed.languages),
                "paths": list(parsed.path_prefixes),
                "symbols": list(parsed.symbol_filters),
                "extensions": list(parsed.extensions),
                "regex": parsed.regex_pattern,
            },
        }

    def stats(self) -> dict[str, int]:
        return {
            "documents": len(self.docs),
            "unique_trigrams": len(self.postings),
            "unique_symbols": len(self.symbol_map),
            "total_tokens": self.total_length,
        }


def search_forge_corpus(
    session: Session,
    query: str,
    *,
    repo_id: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Index live DB CodeSnippets, WikiPages, AgentRepoCards, and CommitRecords and execute search."""
    idx = TrigramCodeIndex()
    snip_stmt = select(CodeSnippet)
    wiki_stmt = select(WikiPage)
    card_stmt = select(AgentRepoCard)
    commit_stmt = select(CommitRecord)
    if repo_id:
        snip_stmt = snip_stmt.where(CodeSnippet.repo_id == repo_id)
        wiki_stmt = wiki_stmt.where(WikiPage.repo_id == repo_id)
        card_stmt = card_stmt.where(AgentRepoCard.repo_id == repo_id)
        commit_stmt = commit_stmt.where(CommitRecord.repo_id == repo_id)

    for snip in session.execute(snip_stmt).scalars().all():
        idx.add_document(
            f"snippet:{snip.id}",
            snip.file_name,
            snip.content,
            language=snip.language,
            source_kind="snippet",
            title=snip.title,
            popularity=1.0 + snip.view_count / 25.0,
        )
    for page in session.execute(wiki_stmt).scalars().all():
        idx.add_document(
            f"wiki:{page.id}",
            f"wiki/{page.canonical_slug}.md",
            page.content,
            language="markdown",
            source_kind="wiki",
            title=page.title,
            popularity=1.5 if page.is_home else 1.0,
        )
    for card in session.execute(card_stmt).scalars().all():
        idx.add_document(
            f"card:{card.id}",
            card.source_file,
            card.raw_markdown,
            language="markdown",
            source_kind="agent_card",
            title=card.model_or_agent_name or card.card_code,
            popularity=1.8,
        )
    for commit in session.execute(commit_stmt).scalars().all():
        idx.add_document(
            f"commit:{commit.id}",
            f"commits/{commit.sha[:12]}",
            f"{commit.subject}\n{commit.body}",
            language="text",
            source_kind="commit",
            title=commit.subject,
            popularity=1.0,
        )

    result = idx.search(query, limit=limit)
    result["index_stats"] = idx.stats()
    return result
