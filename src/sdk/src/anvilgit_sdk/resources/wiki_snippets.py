"""Typed synchronous SDK resource for wiki pages, code snippets, and container/Helm artifacts."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from ..pagination import Page
from .base import (
    BaseSyncResource,
    ExportArtifact,
    FilterBuilder,
    coerce_bool,
    coerce_int,
    coerce_str_list,
    compact_dict,
    encode_path_segment,
    normalize_query_params,
)

WikiFormat = Literal["markdown", "rdoc", "asciidoc", "org"]
SnippetVisibility = Literal["private", "internal", "public"]
ArtifactKind = Literal["oci_image", "helm_chart", "sbom_bundle", "cosign_sig"]
ArtifactSignatureStatus = Literal["unsigned", "cosign_verified", "cosign_failed", "kms_signed"]

_SNIPPETS_PREFIX = "/api/v1/code-snippets"
_REGISTRY_PREFIX = "/api/v1/container-helm"

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
_WIKI_LINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]|\[[^\]]+\]\(([^)#\s]+)\)")
_SEMVER_TAG_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$")
_SLUG_STRIP_RE = re.compile(r"[^a-z0-9/_-]+")
_MULTI_DASH_RE = re.compile(r"-{2,}")
_DIGEST_RE = re.compile(r"^(?:sha256:)?[0-9a-fA-F]{16,64}$")
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("gitlab_token", re.compile(r"glpat-[A-Za-z0-9_-]{16,}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("bearer_literal", re.compile(r"Bearer\s+[A-Za-z0-9._-]{24,}")),
)
_EXTENSION_LANG_MAP: dict[str, str] = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".js": "javascript",
    ".rs": "rust",
    ".go": "go",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".sql": "sql",
    ".sh": "shell",
    ".md": "markdown",
    ".json": "json",
    ".toml": "toml",
}


@dataclass(slots=True)
class WikiPageRecord:
    """Typed wiki documentation page from /api/v1/wiki-pages."""

    id: str
    repo_id: str = ""
    slug: str = ""
    canonical_slug: str = ""
    title: str = ""
    format: str = "markdown"
    content: str = ""
    parent_slug: str = ""
    hierarchy_depth: int = 0
    version_number: int = 1
    word_count: int = 0
    reading_time_min: int = 1
    is_home: bool = False
    is_archived: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def effective_slug(self) -> str:
        return self.canonical_slug or self.slug

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> WikiPageRecord:
        text = str(data.get("content") or "")
        words = coerce_int(data.get("word_count"), len(text.split()))
        return cls(
            id=str(data.get("id") or ""),
            repo_id=str(data.get("repo_id") or ""),
            slug=str(data.get("slug") or ""),
            canonical_slug=str(data.get("canonical_slug") or ""),
            title=str(data.get("title") or ""),
            format=str(data.get("format") or "markdown"),
            content=text,
            parent_slug=str(data.get("parent_slug") or ""),
            hierarchy_depth=coerce_int(data.get("hierarchy_depth"), 0),
            version_number=coerce_int(data.get("version_number"), 1),
            word_count=words,
            reading_time_min=coerce_int(data.get("reading_time_min"), estimate_reading_time_minutes(text)),
            is_home=coerce_bool(data.get("is_home"), False),
            is_archived=coerce_bool(data.get("is_archived"), False),
            raw=dict(data),
        )


@dataclass(slots=True)
class CodeSnippetRecord:
    """Typed versioned code snippet from /api/v1/code-snippets."""

    id: str
    snippet_code: str = ""
    title: str = ""
    file_name: str = "snippet.py"
    language: str = "python"
    content: str = ""
    visibility: str = "internal"
    labels: list[str] = field(default_factory=list)
    line_count: int = 0
    fork_count: int = 0
    secret_flagged: bool = False
    is_archived: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def requires_rotation_review(self) -> bool:
        return self.secret_flagged and self.visibility != "private"

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> CodeSnippetRecord:
        body = str(data.get("content") or "")
        fname = str(data.get("file_name") or "snippet.py")
        return cls(
            id=str(data.get("id") or ""),
            snippet_code=str(data.get("snippet_code") or ""),
            title=str(data.get("title") or ""),
            file_name=fname,
            language=str(data.get("language") or infer_language_from_filename(fname)),
            content=body,
            visibility=str(data.get("visibility") or "internal"),
            labels=coerce_str_list(data.get("labels_json")),
            line_count=coerce_int(data.get("line_count"), len(body.splitlines())),
            fork_count=coerce_int(data.get("fork_count"), 0),
            secret_flagged=coerce_bool(data.get("secret_flagged"), False),
            is_archived=coerce_bool(data.get("is_archived"), False),
            raw=dict(data),
        )


@dataclass(slots=True)
class ContainerHelmArtifactRecord:
    """Typed OCI container image or Helm chart record from /api/v1/container-helm."""

    id: str
    artifact_code: str = ""
    artifact_kind: str = "oci_image"
    repository_path: str = ""
    tag: str = "latest"
    pull_ref: str = ""
    digest_sha256: str = ""
    size_bytes: int = 0
    vuln_critical: int = 0
    vuln_high: int = 0
    vuln_medium: int = 0
    vuln_low: int = 0
    signature_status: str = "unsigned"
    is_immutable: bool = False
    pull_count: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def vuln_risk_score(self) -> int:
        return calculate_oci_vuln_risk_score(self.vuln_critical, self.vuln_high, self.vuln_medium, self.vuln_low)

    @property
    def is_verified(self) -> bool:
        return self.signature_status in {"cosign_verified", "kms_signed"}

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> ContainerHelmArtifactRecord:
        repo_path = str(data.get("repository_path") or "")
        tag = str(data.get("tag") or "latest")
        digest = str(data.get("digest_sha256") or "")
        return cls(
            id=str(data.get("id") or ""),
            artifact_code=str(data.get("artifact_code") or ""),
            artifact_kind=str(data.get("artifact_kind") or "oci_image"),
            repository_path=repo_path,
            tag=tag,
            pull_ref=str(data.get("pull_ref") or build_oci_pull_reference(repo_path, tag, digest)),
            digest_sha256=digest,
            size_bytes=coerce_int(data.get("size_bytes"), 0),
            vuln_critical=coerce_int(data.get("vuln_critical"), 0),
            vuln_high=coerce_int(data.get("vuln_high"), 0),
            vuln_medium=coerce_int(data.get("vuln_medium"), 0),
            vuln_low=coerce_int(data.get("vuln_low"), 0),
            signature_status=str(data.get("signature_status") or "unsigned"),
            is_immutable=coerce_bool(data.get("is_immutable"), False),
            pull_count=coerce_int(data.get("pull_count"), 0),
            raw=dict(data),
        )


def normalize_wiki_slug_local(raw_slug: str) -> str:
    """Normalize wiki paths into lower-case slash-separated canonical slugs."""
    text = (raw_slug or "").strip().lower().replace("\\", "/").replace(" ", "-")
    text = _SLUG_STRIP_RE.sub("-", text)
    parts = [_MULTI_DASH_RE.sub("-", seg).strip("-") for seg in text.split("/") if seg and seg not in {".", ".."}]
    return "/".join(part for part in parts if part) or "home"


def extract_markdown_headings(content: str) -> list[dict[str, Any]]:
    """Extract ordered table-of-contents entries from Markdown heading lines."""
    toc: list[dict[str, Any]] = []
    for match in _HEADING_RE.finditer(content or ""):
        level = len(match.group(1))
        title = match.group(2).strip()
        anchor = normalize_wiki_slug_local(title).replace("/", "-")
        toc.append({"level": level, "title": title, "anchor": anchor})
    return toc


def estimate_reading_time_minutes(content: str, *, words_per_minute: int = 200) -> int:
    """Compute rounded-up estimated reading duration in minutes."""
    words = len((content or "").split())
    return max(1, math.ceil(words / max(60, words_per_minute))) if words > 0 else 1


def build_wiki_hierarchy_map(pages: Sequence[WikiPageRecord]) -> dict[str, list[str]]:
    """Group child wiki slugs under their parent_slug root."""
    tree: dict[str, list[str]] = defaultdict(list)
    for page in sorted(pages, key=lambda p: p.effective_slug):
        parent = page.parent_slug or "/"
        tree[parent].append(page.effective_slug)
    return dict(tree)


def infer_language_from_filename(file_name: str) -> str:
    """Infer syntax language identifier from file extension."""
    lower = (file_name or "").strip().lower()
    for ext, lang in _EXTENSION_LANG_MAP.items():
        if lower.endswith(ext):
            return lang
    return "text"


def scan_snippet_for_secret_hints(content: str) -> list[dict[str, Any]]:
    """Scan snippet content locally for common credential token prefixes without storing values."""
    findings: list[dict[str, Any]] = []
    for line_no, line in enumerate((content or "").splitlines(), start=1):
        for rule_id, pattern in _SECRET_PATTERNS:
            if pattern.search(line):
                findings.append({"rule_id": rule_id, "line": line_no, "severity": "high"})
    return findings


def calculate_oci_vuln_risk_score(critical: int, high: int, medium: int, low: int) -> int:
    """Compute weighted CVE exposure score matching backend schema formula."""
    return max(0, critical) * 15 + max(0, high) * 7 + max(0, medium) * 3 + max(0, low)


def validate_digest_format(digest: str) -> bool:
    """Return True when digest is a valid hex or sha256:-prefixed OCI content digest."""
    return bool(_DIGEST_RE.fullmatch((digest or "").strip()))


def build_oci_pull_reference(repository_path: str, tag: str, digest_sha256: str = "") -> str:
    """Format canonical pull reference preferring immutable digest when valid."""
    clean_repo = (repository_path or "").strip().strip("/")
    if not clean_repo:
        return ""
    if digest_sha256 and validate_digest_format(digest_sha256):
        norm = digest_sha256 if digest_sha256.startswith("sha256:") else f"sha256:{digest_sha256}"
        return f"{clean_repo}@{norm}"
    return f"{clean_repo}:{tag or 'latest'}"


def summarize_registry_posture(artifacts: Sequence[ContainerHelmArtifactRecord]) -> dict[str, Any]:
    """Aggregate signature coverage, immutability, and high/critical CVE counts across artifacts."""
    by_kind: Counter[str] = Counter()
    by_sig: Counter[str] = Counter()
    critical_total = high_total = immutable_count = verified_count = 0
    for art in artifacts:
        by_kind[art.artifact_kind] += 1
        by_sig[art.signature_status] += 1
        critical_total += art.vuln_critical
        high_total += art.vuln_high
        immutable_count += 1 if art.is_immutable else 0
        verified_count += 1 if art.is_verified else 0
    total = len(artifacts)
    return {
        "total": total,
        "verified_ratio": round(verified_count / total, 4) if total else 0.0,
        "immutable_count": immutable_count,
        "critical_cves": critical_total,
        "high_cves": high_total,
        "by_kind": dict(by_kind),
        "by_signature_status": dict(by_sig),
    }


def format_artifact_sbom_line(artifact: ContainerHelmArtifactRecord) -> str:
    """Format a compact compliance line summarizing an OCI or Helm artifact."""
    sig = "VERIFIED" if artifact.is_verified else artifact.signature_status.upper()
    return f"[{artifact.artifact_code or artifact.id[:8]}] {artifact.pull_ref} ({artifact.artifact_kind}) sig={sig} cves=C{artifact.vuln_critical}/H{artifact.vuln_high}/M{artifact.vuln_medium}/L{artifact.vuln_low}"


def extract_wiki_internal_links(content: str) -> list[str]:
    """Extract normalized internal wiki target slugs referenced via [[slug]] or relative Markdown links."""
    targets: list[str] = []
    seen: set[str] = set()
    for match in _WIKI_LINK_RE.finditer(content or ""):
        raw = (match.group(1) or match.group(2) or "").strip()
        if not raw or raw.startswith(("http://", "https://", "mailto:", "#")):
            continue
        cleaned = normalize_wiki_slug_local(raw.removesuffix(".md"))
        if cleaned not in seen:
            seen.add(cleaned)
            targets.append(cleaned)
    return targets


def classify_oci_tag_channel(tag: str) -> str:
    """Classify an OCI image or Helm chart tag into release, prerelease, floating, or digest channel."""
    token = (tag or "").strip().lower()
    if not token or token in {"latest", "edge", "nightly", "main", "dev"}:
        return "floating"
    if token.startswith("sha256:"):
        return "digest"
    semver_match = _SEMVER_TAG_RE.match(token)
    if semver_match:
        return "prerelease" if semver_match.group(4) else "stable"
    return "custom"


def summarize_snippet_languages(snippets: Sequence[CodeSnippetRecord]) -> dict[str, dict[str, int]]:
    """Aggregate snippet counts, total lines, and flagged secret counts per language."""
    summary: dict[str, dict[str, int]] = {}
    for snip in snippets:
        lang = snip.language or infer_language_from_filename(snip.file_name)
        bucket = summary.setdefault(lang, {"count": 0, "total_lines": 0, "secret_flagged": 0, "forks": 0})
        bucket["count"] += 1
        bucket["total_lines"] += max(0, snip.line_count)
        bucket["secret_flagged"] += 1 if snip.secret_flagged else 0
        bucket["forks"] += max(0, snip.fork_count)
    return dict(sorted(summary.items(), key=lambda pair: (-pair[1]["count"], pair[0])))


def _compose_resource_endpoint(prefix: str, obj_id: str | None = None, leaf: str = "") -> str:
    trimmed = prefix.strip().rstrip("/")
    if not trimmed.startswith("/api/"):
        raise ValueError(f"Expected /api/ prefix, got {prefix!r}")
    parts: list[str] = [trimmed]
    if obj_id is not None:
        parts.append(encode_path_segment(obj_id, label="artifact_or_snippet_id"))
    cleaned_leaf = leaf.strip().strip("/")
    if cleaned_leaf:
        parts.append(cleaned_leaf)
    return "/".join(parts)


def _paged_query(page: int, page_size: int, filters: Mapping[str, Any] | None = None) -> dict[str, Any]:
    bounded = max(1, min(200, int(page_size)))
    idx = max(1, int(page))
    query = FilterBuilder(filters).eq("limit", bounded).eq("offset", (idx - 1) * bounded).build()
    query["page"] = idx
    query["page_size"] = bounded
    return query


class WikiSnippetsResource(BaseSyncResource[WikiPageRecord]):
    """Synchronous client for /api/v1/wiki-pages, /api/v1/code-snippets, and /api/v1/container-helm."""

    resource_path = "/api/v1/wiki-pages"
    resource_name = "wiki_page"
    model_factory = staticmethod(WikiPageRecord.from_payload)

    def _call_other(
        self,
        verb: Literal["GET", "POST", "PATCH", "DELETE"],
        base: str,
        *,
        obj_id: str | None = None,
        leaf: str = "",
        params: Mapping[str, Any] | None = None,
        payload: Mapping[str, Any] | None = None,
    ) -> Any:
        target = _compose_resource_endpoint(base, obj_id=obj_id, leaf=leaf)
        return self._transport.request(
            verb,
            target,
            params=normalize_query_params(params),
            json_body=dict(payload) if payload is not None else None,
        )

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        format_name: str | None = None,
        is_archived: bool | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        extra = compact_dict({"repo_id": repo_id, "format": format_name, "is_archived": is_archived, "q": query})
        return self._list_raw_page(page=page, page_size=page_size, params=_paged_query(page, page_size, extra))

    def iter_all(self, *, page_size: int = 100, repo_id: str | None = None) -> list[WikiPageRecord]:
        return [WikiPageRecord.from_payload(r) for r in self._iter_raw_all(page_size=page_size, params=compact_dict({"repo_id": repo_id}))]

    def get(self, page_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get_item(page_id))

    def get_typed(self, page_id: str) -> WikiPageRecord:
        return WikiPageRecord.from_payload(self.get(page_id))

    def create(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        return self._expect_dict(self._post("", body=dict(payload or {})))

    def update(self, page_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        return self._expect_dict(self._patch_item(page_id, "", body=dict(changes)))

    def delete(self, page_id: str) -> dict[str, Any]:
        return self._expect_dict(self._delete_item(page_id))

    def stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return self._expect_dict(self._get("stats", params=compact_dict({"repo_id": repo_id})))

    def export(self, *, fmt: Literal["csv", "json", "jsonl"] = "csv", repo_id: str | None = None) -> ExportArtifact:
        return self._export_artifact("export", fmt=fmt, params=compact_dict({"format": fmt, "repo_id": repo_id}))

    def tree(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return self._expect_dict(self._get("tree", params=compact_dict({"repo_id": repo_id})))

    def normalize_slug(self, raw_slug: str) -> dict[str, Any]:
        return self._expect_dict(self._post("normalize-slug", body={"slug": raw_slug}))

    def render(self, page_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get_item(page_id, "render"))

    def revisions(self, page_id: str) -> dict[str, Any]:
        return self._expect_dict(self._get_item(page_id, "revisions"))

    def archive(self, page_id: str) -> dict[str, Any]:
        return self._expect_dict(self._post_item(page_id, "archive", body={}))

    def list_snippets(self, *, repo_id: str | None = None, language: str | None = None, visibility: str | None = None, page: int = 1, page_size: int = 50) -> dict[str, Any]:
        params = _paged_query(page, page_size, compact_dict({"repo_id": repo_id, "language": language, "visibility": visibility}))
        return self._expect_dict(self._call_other("GET", _SNIPPETS_PREFIX, params=params))

    def get_snippet(self, snippet_id: str) -> CodeSnippetRecord:
        return CodeSnippetRecord.from_payload(self._expect_dict(self._call_other("GET", _SNIPPETS_PREFIX, obj_id=snippet_id)))

    def create_snippet(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        return self._expect_dict(self._call_other("POST", _SNIPPETS_PREFIX, payload=dict(payload or {})))

    def update_snippet(self, snippet_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        return self._expect_dict(self._call_other("PATCH", _SNIPPETS_PREFIX, obj_id=snippet_id, payload=dict(changes)))

    def delete_snippet(self, snippet_id: str) -> dict[str, Any]:
        return self._expect_dict(self._call_other("DELETE", _SNIPPETS_PREFIX, obj_id=snippet_id))

    def snippets_stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return self._expect_dict(self._call_other("GET", _SNIPPETS_PREFIX, leaf="stats", params=compact_dict({"repo_id": repo_id})))

    def export_snippets(self, *, fmt: Literal["csv", "json"] = "csv") -> Any:
        return self._call_other("GET", _SNIPPETS_PREFIX, leaf="export", params={"format": fmt})

    def snippet_languages(self) -> dict[str, Any]:
        return self._expect_dict(self._call_other("GET", _SNIPPETS_PREFIX, leaf="languages"))

    def snippet_raw(self, snippet_id: str) -> Any:
        return self._call_other("GET", _SNIPPETS_PREFIX, obj_id=snippet_id, leaf="raw")

    def fork_snippet(self, snippet_id: str, *, title: str | None = None) -> dict[str, Any]:
        return self._expect_dict(self._call_other("POST", _SNIPPETS_PREFIX, obj_id=snippet_id, leaf="fork", payload=compact_dict({"title": title})))

    def scan_snippet_secrets(self, snippet_id: str) -> dict[str, Any]:
        return self._expect_dict(self._call_other("POST", _SNIPPETS_PREFIX, obj_id=snippet_id, leaf="secret-scan", payload={}))

    def archive_snippet(self, snippet_id: str) -> dict[str, Any]:
        return self._expect_dict(self._call_other("POST", _SNIPPETS_PREFIX, obj_id=snippet_id, leaf="archive", payload={}))

    def list_artifacts(self, *, repo_id: str | None = None, artifact_kind: str | None = None, signature_status: str | None = None, page: int = 1, page_size: int = 50) -> dict[str, Any]:
        params = _paged_query(page, page_size, compact_dict({"repo_id": repo_id, "artifact_kind": artifact_kind, "signature_status": signature_status}))
        return self._expect_dict(self._call_other("GET", _REGISTRY_PREFIX, params=params))

    def get_artifact(self, artifact_id: str) -> ContainerHelmArtifactRecord:
        return ContainerHelmArtifactRecord.from_payload(self._expect_dict(self._call_other("GET", _REGISTRY_PREFIX, obj_id=artifact_id)))

    def create_artifact(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        return self._expect_dict(self._call_other("POST", _REGISTRY_PREFIX, payload=dict(payload or {})))

    def update_artifact(self, artifact_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        return self._expect_dict(self._call_other("PATCH", _REGISTRY_PREFIX, obj_id=artifact_id, payload=dict(changes)))

    def delete_artifact(self, artifact_id: str) -> dict[str, Any]:
        return self._expect_dict(self._call_other("DELETE", _REGISTRY_PREFIX, obj_id=artifact_id))

    def registry_stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return self._expect_dict(self._call_other("GET", _REGISTRY_PREFIX, leaf="stats", params=compact_dict({"repo_id": repo_id})))

    def export_registry(self, *, fmt: Literal["csv", "json"] = "csv") -> Any:
        return self._call_other("GET", _REGISTRY_PREFIX, leaf="export", params={"format": fmt})

    def registry_posture(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return self._expect_dict(self._call_other("GET", _REGISTRY_PREFIX, leaf="posture", params=compact_dict({"repo_id": repo_id})))

    def oci_index(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return self._expect_dict(self._call_other("GET", _REGISTRY_PREFIX, leaf="oci-index", params=compact_dict({"repo_id": repo_id})))

    def helm_index(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return self._expect_dict(self._call_other("GET", _REGISTRY_PREFIX, leaf="helm-index", params=compact_dict({"repo_id": repo_id})))

    def record_pull(self, artifact_id: str) -> dict[str, Any]:
        return self._expect_dict(self._call_other("POST", _REGISTRY_PREFIX, obj_id=artifact_id, leaf="pull", payload={}))

    def sign_artifact(self, artifact_id: str, *, signature_status: ArtifactSignatureStatus = "cosign_verified") -> dict[str, Any]:
        return self._expect_dict(self._call_other("POST", _REGISTRY_PREFIX, obj_id=artifact_id, leaf="sign", payload={"signature_status": signature_status}))

    def artifact_vulnerabilities(self, artifact_id: str) -> dict[str, Any]:
        return self._expect_dict(self._call_other("GET", _REGISTRY_PREFIX, obj_id=artifact_id, leaf="vulnerabilities"))

    def artifact_manifest(self, artifact_id: str) -> dict[str, Any]:
        return self._expect_dict(self._call_other("GET", _REGISTRY_PREFIX, obj_id=artifact_id, leaf="manifest"))


__all__ = [
    "ArtifactKind",
    "ArtifactSignatureStatus",
    "CodeSnippetRecord",
    "ContainerHelmArtifactRecord",
    "SnippetVisibility",
    "WikiFormat",
    "WikiPageRecord",
    "WikiSnippetsResource",
    "build_oci_pull_reference",
    "build_wiki_hierarchy_map",
    "calculate_oci_vuln_risk_score",
    "classify_oci_tag_channel",
    "estimate_reading_time_minutes",
    "extract_markdown_headings",
    "extract_wiki_internal_links",
    "format_artifact_sbom_line",
    "infer_language_from_filename",
    "normalize_wiki_slug_local",
    "scan_snippet_for_secret_hints",
    "summarize_registry_posture",
    "summarize_snippet_languages",
    "validate_digest_format",
]
