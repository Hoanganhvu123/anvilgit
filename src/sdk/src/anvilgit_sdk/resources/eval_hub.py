"""Typed synchronous SDK resource for Agent Repo Cards, Eval Leaderboard, and Semantic AST Code Search."""

from __future__ import annotations

import math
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

_LEADERBOARD_PREFIX = "/api/v1/eval-leaderboard"
_GITHUB_AI_V2 = "/api/v2/github-ai"


@dataclass(slots=True)
class AgentCardModel:
    """Typed AI-readiness card returned by /api/v1/agent-cards."""

    id: str
    repo_id: str = ""
    card_code: str = ""
    source_file: str = "AGENTS.md"
    model_or_agent_name: str = ""
    primary_task: str = "coding-agent"
    license_spdx: str = "Apache-2.0"
    ai_readiness_score: float = 0.0
    readiness_grade: str = "C"
    has_agents_md: bool = False
    has_skill_md: bool = False
    has_model_card: bool = False
    is_verified: bool = False
    missing_sections: list[str] = field(default_factory=list)
    capabilities: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_featured_ready(self) -> bool:
        return self.ai_readiness_score >= 85.0 and self.is_verified

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> AgentCardModel:
        return cls(
            id=str(data.get("id", "")),
            repo_id=str(data.get("repo_id", "")),
            card_code=str(data.get("card_code", "")),
            source_file=str(data.get("source_file", "AGENTS.md")),
            model_or_agent_name=str(data.get("model_or_agent_name", "")),
            primary_task=str(data.get("primary_task", "coding-agent")),
            license_spdx=str(data.get("license_spdx", "Apache-2.0")),
            ai_readiness_score=float(data.get("ai_readiness_score") or 0.0),
            readiness_grade=str(data.get("readiness_grade", "C")),
            has_agents_md=coerce_bool(data.get("has_agents_md"), False),
            has_skill_md=coerce_bool(data.get("has_skill_md"), False),
            has_model_card=coerce_bool(data.get("has_model_card"), False),
            is_verified=coerce_bool(data.get("is_verified"), False),
            missing_sections=coerce_str_list(data.get("missing_sections_json")),
            capabilities=coerce_str_list(data.get("capabilities_json")),
            tools=coerce_str_list(data.get("tools_json")),
            raw=dict(data),
        )


@dataclass(slots=True)
class LeaderboardEntryModel:
    """Typed benchmark submission returned by /api/v1/eval-leaderboard."""

    id: str
    repo_id: str = ""
    entry_code: str = ""
    benchmark_suite: str = ""
    model_name: str = ""
    agent_harness: str = "anvil-agent"
    version_tag: str = "v3.0.0"
    overall_score: float = 0.0
    pass_rate_pct: float = 0.0
    tamper_block_rate_pct: float = 100.0
    avg_latency_sec: float = 0.0
    avg_cost_usd: float = 0.0
    cost_efficiency: float = 0.0
    tasks_total: int = 0
    tasks_passed: int = 0
    rank_position: int = 1
    rank_delta: int = 0
    verification_status: str = "verified"
    anomalies: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> LeaderboardEntryModel:
        return cls(
            id=str(data.get("id", "")),
            repo_id=str(data.get("repo_id", "")),
            entry_code=str(data.get("entry_code", "")),
            benchmark_suite=str(data.get("benchmark_suite", "")),
            model_name=str(data.get("model_name", "")),
            agent_harness=str(data.get("agent_harness", "anvil-agent")),
            version_tag=str(data.get("version_tag", "v3.0.0")),
            overall_score=float(data.get("overall_score") or 0.0),
            pass_rate_pct=float(data.get("pass_rate_pct") or 0.0),
            tamper_block_rate_pct=float(data.get("tamper_block_rate_pct") or 100.0),
            avg_latency_sec=float(data.get("avg_latency_sec") or 0.0),
            avg_cost_usd=float(data.get("avg_cost_usd") or 0.0),
            cost_efficiency=float(data.get("cost_efficiency") or 0.0),
            tasks_total=coerce_int(data.get("tasks_total"), 0),
            tasks_passed=coerce_int(data.get("tasks_passed"), 0),
            rank_position=coerce_int(data.get("rank_position"), 1),
            rank_delta=coerce_int(data.get("rank_delta"), 0),
            verification_status=str(data.get("verification_status", "verified")),
            anomalies=coerce_str_list(data.get("anomalies")),
            raw=dict(data),
        )


def compute_wilson_95_bounds(passed: int, total: int, *, z: float = 1.959964) -> tuple[float, float]:
    """Compute Wilson score 95% confidence interval percentages locally."""
    if total <= 0:
        return (0.0, 0.0)
    p = max(0.0, min(1.0, passed / total))
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)) / denom
    return (round(max(0.0, center - half) * 100.0, 2), round(min(1.0, center + half) * 100.0, 2))


def find_local_pareto_entries(entries: Sequence[LeaderboardEntryModel]) -> list[str]:
    """Identify Pareto-optimal submission codes balancing score, cost, and latency."""
    optimal: list[str] = []
    for cand in entries:
        dominated = False
        for peer in entries:
            if peer.entry_code == cand.entry_code:
                continue
            no_worse = (
                peer.overall_score >= cand.overall_score
                and peer.avg_cost_usd <= cand.avg_cost_usd
                and peer.avg_latency_sec <= cand.avg_latency_sec
            )
            strictly_better = (
                peer.overall_score > cand.overall_score
                or peer.avg_cost_usd < cand.avg_cost_usd
                or peer.avg_latency_sec < cand.avg_latency_sec
            )
            if no_worse and strictly_better:
                dominated = True
                break
        if not dominated:
            optimal.append(cand.entry_code)
    return sorted(optimal)


def build_semantic_search_query(
    term: str = "",
    *,
    language: str | None = None,
    path_prefix: str | None = None,
    symbol: str | None = None,
    extension: str | None = None,
    regex: str | None = None,
) -> str:
    """Assemble a qualified AST semantic code search query string safely."""
    parts: list[str] = []
    if language and language.strip():
        parts.append(f"lang:{language.strip().lower()}")
    if path_prefix and path_prefix.strip():
        parts.append(f"path:{path_prefix.strip()}")
    if symbol and symbol.strip():
        parts.append(f"symbol:{symbol.strip()}")
    if extension and extension.strip():
        parts.append(f"ext:{extension.strip().lstrip('.')}")
    if regex and regex.strip():
        parts.append(f"/{regex.strip()}/")
    if term and term.strip():
        parts.append(term.strip())
    return " ".join(parts) or "def"


def check_local_card_checklist(markdown_text: str) -> dict[str, bool]:
    """Quick offline check of essential AGENTS.md / SKILL.md readiness signals."""
    low = (markdown_text or "").lower()
    return {
        "has_license": any(tok in low for tok in ("apache-2.0", "mit", "bsd-3-clause", "license:")),
        "has_architecture": any(tok in low for tok in ("architecture", "monorepo", "overview", "layout")),
        "has_verify_commands": any(tok in low for tok in ("pytest", "ruff", "vitest", "tsc", "cargo test")),
        "has_safety_notes": any(tok in low for tok in ("ssrf", "traversal", "secret", "tamper", "safety")),
        "has_benchmarks": any(tok in low for tok in ("benchmark", "leaderboard", "pass rate", "tamper block")),
    }


def score_submission_cost_efficiency(overall_score: float, avg_cost_usd: float) -> float:
    """Return quality points earned per dollar spent (floored at $0.001)."""
    return round(max(0.0, float(overall_score)) / max(0.001, float(avg_cost_usd)), 2)


class EvalHubResource(BaseSyncResource[AgentCardModel]):
    """Synchronous client covering Agent Cards, Eval Leaderboard, and Semantic AST Search."""

    resource_path = "/api/v1/agent-cards"
    resource_name = "agent_card"

    def parse_item(self, payload: Mapping[str, Any]) -> AgentCardModel:
        return AgentCardModel.from_payload(payload)

    def list_cards(self, *, repo_id: str | None = None, grade: str | None = None, min_score: float = 0.0, limit: int = 50, offset: int = 0) -> Page[AgentCardModel]:
        return self.list_page(params=compact_dict({"repo_id": repo_id, "grade": grade, "min_score": min_score or None, "limit": limit, "offset": offset}))

    def upsert_card(
        self,
        *,
        repo_id: str | None = None,
        agents_md: str = "",
        skill_md: str = "",
        model_card_md: str = "",
    ) -> AgentCardModel:
        body = compact_dict({"repo_id": repo_id, "agents_md": agents_md or None, "skill_md": skill_md or None, "model_card_md": model_card_md or None})
        return self.parse_item(self._request("POST", "", json_body=body))

    def grade_preview(self, *, agents_md: str = "", skill_md: str = "", model_card_md: str = "") -> dict[str, Any]:
        return dict(self._request("POST", "grade", json_body={"agents_md": agents_md, "skill_md": skill_md, "model_card_md": model_card_md}))

    def audit_consistency(self, *, agents_md: str = "", skill_md: str = "", model_card_md: str = "", max_recommended_tokens: int = 8000) -> dict[str, Any]:
        return dict(
            self._request(
                "POST",
                "audit-consistency",
                json_body={
                    "agents_md": agents_md,
                    "skill_md": skill_md,
                    "model_card_md": model_card_md,
                    "max_recommended_tokens": max_recommended_tokens,
                },
            )
        )

    def top_cards(self, *, min_grade: str = "C", limit: int = 15) -> dict[str, Any]:
        return dict(self._request("GET", "top", params={"min_grade": min_grade, "limit": limit}))

    def card_by_repo(self, repo_id: str) -> AgentCardModel:
        seg = encode_path_segment(repo_id, label="repo_id")
        return self.parse_item(self._request("GET", f"repo/{seg}"))

    def card_stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._request("GET", "stats", params=compact_dict({"repo_id": repo_id})))

    def card_rubric(self, card_id: str) -> dict[str, Any]:
        seg = encode_path_segment(card_id, label="card_id")
        return dict(self._request("GET", f"{seg}/rubric"))

    def list_entries(self, *, benchmark_suite: str | None = None, model_name: str | None = None, verification_status: str | None = None, limit: int = 50) -> list[LeaderboardEntryModel]:
        data = self._transport.request(
            "GET",
            _LEADERBOARD_PREFIX,
            params=compact_dict({"benchmark_suite": benchmark_suite, "model_name": model_name, "verification_status": verification_status, "limit": limit}),
        )
        return [LeaderboardEntryModel.from_payload(item) for item in (data.get("items") or [])]

    def submit_entry(
        self,
        *,
        repo_id: str | None = None,
        benchmark_suite: str = "anvil-swe-v3",
        model_name: str = "anvil-coder-7b",
        agent_harness: str = "anvil-agent",
        overall_score: float = 88.5,
        pass_rate_pct: float = 84.0,
        tamper_block_rate_pct: float = 100.0,
        avg_cost_usd: float = 0.12,
        avg_latency_sec: float = 18.0,
        tasks_total: int = 100,
        tasks_passed: int = 84,
    ) -> LeaderboardEntryModel:
        payload = compact_dict(
            {
                "repo_id": repo_id,
                "benchmark_suite": benchmark_suite,
                "model_name": model_name,
                "agent_harness": agent_harness,
                "overall_score": overall_score,
                "pass_rate_pct": pass_rate_pct,
                "tamper_block_rate_pct": tamper_block_rate_pct,
                "avg_cost_usd": avg_cost_usd,
                "avg_latency_sec": avg_latency_sec,
                "tasks_total": tasks_total,
                "tasks_passed": tasks_passed,
            }
        )
        return LeaderboardEntryModel.from_payload(self._transport.request("POST", _LEADERBOARD_PREFIX, json_body=payload))

    def ranked_leaderboard(self, *, benchmark_suite: str | None = None, verified_only: bool = False) -> dict[str, Any]:
        return dict(
            self._transport.request(
                "GET",
                f"{_LEADERBOARD_PREFIX}/ranked",
                params=compact_dict({"benchmark_suite": benchmark_suite, "verified_only": verified_only}),
            )
        )

    def pareto(self, *, benchmark_suite: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_LEADERBOARD_PREFIX}/pareto", params=compact_dict({"benchmark_suite": benchmark_suite})))

    def suites(self) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_LEADERBOARD_PREFIX}/suites"))

    def compare(self, *, left_id: str | None = None, right_id: str | None = None, left: Mapping[str, Any] | None = None, right: Mapping[str, Any] | None = None) -> dict[str, Any]:
        body = compact_dict({"left_id": left_id, "right_id": right_id, "left": dict(left) if left else None, "right": dict(right) if right else None})
        return dict(self._transport.request("POST", f"{_LEADERBOARD_PREFIX}/compare", json_body=body))

    def verify_entry(self, entry_id: str) -> dict[str, Any]:
        seg = encode_path_segment(entry_id, label="entry_id")
        return dict(self._transport.request("POST", f"{_LEADERBOARD_PREFIX}/{seg}/verify"))

    def disqualify_entry(self, entry_id: str, *, reason: str = "Failed audit") -> dict[str, Any]:
        seg = encode_path_segment(entry_id, label="entry_id")
        return dict(self._transport.request("POST", f"{_LEADERBOARD_PREFIX}/{seg}/disqualify", json_body={"reason": reason}))

    def recompute_ranks(self, *, benchmark_suite: str = "") -> dict[str, Any]:
        return dict(self._transport.request("POST", f"{_LEADERBOARD_PREFIX}/recompute-ranks", json_body=compact_dict({"benchmark_suite": benchmark_suite or None})))

    def leaderboard_stats(self, *, benchmark_suite: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_LEADERBOARD_PREFIX}/stats", params=compact_dict({"benchmark_suite": benchmark_suite})))

    def search_code(self, query: str, *, repo_id: str | None = None, limit: int = 20) -> dict[str, Any]:
        """Run semantic AST trigram code search via API v2 hub (ReDoS regex returns HTTP 400)."""
        return dict(
            self._transport.request(
                "POST",
                f"{_GITHUB_AI_V2}/search/code",
                json_body=compact_dict({"query": query, "repo_id": repo_id, "limit": limit}),
            )
        )

    def v2_overview(self, *, repo_id: str | None = None) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_GITHUB_AI_V2}/overview", params=compact_dict({"repo_id": repo_id})))

    def v2_health(self) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_GITHUB_AI_V2}/health"))

    def v2_leaderboard_summary(self, *, benchmark_suite: str | None = None, verified_only: bool = False) -> dict[str, Any]:
        return dict(
            self._transport.request(
                "GET",
                f"{_GITHUB_AI_V2}/leaderboard/summary",
                params=compact_dict({"benchmark_suite": benchmark_suite, "verified_only": verified_only}),
            )
        )

    def harness_summary(self) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_LEADERBOARD_PREFIX}/harnesses/summary"))

    def model_matrix(self) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_LEADERBOARD_PREFIX}/models/matrix"))

    def export_markdown(self, *, benchmark_suite: str | None = None) -> str:
        raw = self._transport.request("GET", f"{_LEADERBOARD_PREFIX}/export-markdown", params=compact_dict({"benchmark_suite": benchmark_suite}))
        return raw if isinstance(raw, str) else str(raw)

    def get_card(self, card_id: str) -> AgentCardModel:
        seg = encode_path_segment(card_id, label="card_id")
        return self.parse_item(self._request("GET", seg))

    def update_card(self, card_id: str, fields: Mapping[str, Any]) -> AgentCardModel:
        seg = encode_path_segment(card_id, label="card_id")
        return self.parse_item(self._request("PATCH", seg, json_body=dict(fields)))

    def delete_card(self, card_id: str) -> dict[str, Any]:
        seg = encode_path_segment(card_id, label="card_id")
        return dict(self._request("DELETE", seg))

    def regrade_card(self, card_id: str) -> dict[str, Any]:
        seg = encode_path_segment(card_id, label="card_id")
        return dict(self._request("POST", f"{seg}/regrade"))

    def verify_card(self, card_id: str, *, verified: bool = True) -> dict[str, Any]:
        seg = encode_path_segment(card_id, label="card_id")
        return dict(self._request("POST", f"{seg}/verify", json_body={"verified": verified}))

    def card_badge_svg(self, card_id: str) -> str:
        seg = encode_path_segment(card_id, label="card_id")
        raw = self._request("GET", f"{seg}/badge")
        return raw if isinstance(raw, str) else str(raw)

    def card_grades_distribution(self) -> dict[str, Any]:
        return dict(self._request("GET", "grades"))

    def cards_missing_coverage(self) -> dict[str, Any]:
        return dict(self._request("GET", "missing-coverage"))

    def card_facets(self) -> dict[str, Any]:
        return dict(self._request("GET", "facets/tools-frameworks"))

    def card_license_distribution(self) -> dict[str, Any]:
        return dict(self._request("GET", "licenses/distribution"))

    def batch_audit_cards(self, *, max_recommended_tokens: int = 8000) -> dict[str, Any]:
        return dict(self._request("POST", "batch-audit", params={"max_recommended_tokens": max_recommended_tokens}))

    def batch_regrade_cards(self) -> dict[str, Any]:
        return dict(self._request("POST", "batch-regrade"))

    def get_entry(self, entry_id: str) -> LeaderboardEntryModel:
        seg = encode_path_segment(entry_id, label="entry_id")
        return LeaderboardEntryModel.from_payload(self._transport.request("GET", f"{_LEADERBOARD_PREFIX}/{seg}"))

    def update_entry(self, entry_id: str, fields: Mapping[str, Any]) -> LeaderboardEntryModel:
        seg = encode_path_segment(entry_id, label="entry_id")
        return LeaderboardEntryModel.from_payload(self._transport.request("PATCH", f"{_LEADERBOARD_PREFIX}/{seg}", json_body=dict(fields)))

    def delete_entry(self, entry_id: str) -> dict[str, Any]:
        seg = encode_path_segment(entry_id, label="entry_id")
        return dict(self._transport.request("DELETE", f"{_LEADERBOARD_PREFIX}/{seg}"))

    def entry_anomalies(self, entry_id: str) -> dict[str, Any]:
        seg = encode_path_segment(entry_id, label="entry_id")
        return dict(self._transport.request("POST", f"{_LEADERBOARD_PREFIX}/{seg}/anomalies"))

    def audit_all_anomalies(self) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_LEADERBOARD_PREFIX}/anomalies/audit"))

    def simulate_submission(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return dict(self._transport.request("POST", f"{_LEADERBOARD_PREFIX}/simulate-submission", json_body=dict(payload)))

    def v2_enums(self) -> dict[str, Any]:
        return dict(self._transport.request("GET", f"{_GITHUB_AI_V2}/enums"))

    def v2_grade_preview(self, *, agents_md: str = "", skill_md: str = "", model_card_md: str = "") -> dict[str, Any]:
        return dict(
            self._transport.request(
                "POST",
                f"{_GITHUB_AI_V2}/agent-cards/grade-preview",
                json_body={"agents_md": agents_md, "skill_md": skill_md, "model_card_md": model_card_md},
            )
        )

    def v2_export_csv(self, dataset: str, *, repo_id: str | None = None, limit: int = 200) -> str:
        raw = self._transport.request(
            "GET",
            f"{_GITHUB_AI_V2}/exports/csv",
            params=compact_dict({"dataset": dataset, "repo_id": repo_id, "limit": limit}),
        )
        return raw if isinstance(raw, str) else str(raw)

    def summarize_leaderboard_window(self, entries: Sequence[LeaderboardEntryModel]) -> dict[str, Any]:
        """Compute Wilson CIs, Pareto frontier, and best cost efficiency across a batch of entries."""
        if not entries:
            return {"count": 0, "top_model": None, "pareto_codes": [], "best_efficiency_code": None}
        best_score_entry = max(entries, key=lambda e: (e.overall_score, e.pass_rate_pct))
        best_eff_entry = max(entries, key=lambda e: score_submission_cost_efficiency(e.overall_score, e.avg_cost_usd))
        pareto_codes = find_local_pareto_entries(entries)
        ci_low, ci_high = compute_wilson_95_bounds(best_score_entry.tasks_passed, best_score_entry.tasks_total)
        return {
            "count": len(entries),
            "top_model": best_score_entry.model_name,
            "top_score": best_score_entry.overall_score,
            "top_pass_rate_ci_95": [ci_low, ci_high],
            "pareto_codes": pareto_codes,
            "best_efficiency_code": best_eff_entry.entry_code,
            "best_efficiency_value": score_submission_cost_efficiency(best_eff_entry.overall_score, best_eff_entry.avg_cost_usd),
        }

    def rank_cards_by_readiness(self, cards: Sequence[AgentCardModel]) -> list[AgentCardModel]:
        return sorted(cards, key=lambda c: (-c.ai_readiness_score, c.card_code))

    def filter_verified_entries(self, entries: Sequence[LeaderboardEntryModel]) -> list[LeaderboardEntryModel]:
        return [e for e in entries if e.verification_status == "verified" and not e.anomalies]

    def search_python_symbol(self, symbol_name: str, *, path_prefix: str | None = None, limit: int = 15) -> dict[str, Any]:
        q = build_semantic_search_query(language="python", symbol=symbol_name, path_prefix=path_prefix)
        return self.search_code(q, limit=limit)

    def evaluate_local_card_gap(self, markdown_text: str) -> dict[str, Any]:
        checks = check_local_card_checklist(markdown_text)
        missing = sorted(k for k, ok in checks.items() if not ok)
        score = round(((len(checks) - len(missing)) / len(checks)) * 100.0, 1)
        return {"checks": checks, "missing": missing, "estimated_completeness_pct": score}

    def check_regex_redos_preflight(self, pattern: str) -> dict[str, Any]:
        """Lightweight client-side check flagging nested quantifiers before AST search calls."""
        raw = (pattern or "").strip()
        reasons: list[str] = []
        if len(raw) > 128:
            reasons.append("regex_exceeds_128_chars")
        if any(tok in raw for tok in ("+)+", "*)*", "+)*", "*)+", ")+$")) and ("(" in raw):
            reasons.append("possible_nested_quantifier")
        if "(?=" in raw or "(?!" in raw or "(?<=" in raw or "(?<!" in raw:
            reasons.append("lookaround_disallowed")
        return {"safe": not reasons, "pattern": raw, "reasons": reasons}

    def compare_suite_snapshots(
        self,
        baseline: Sequence[LeaderboardEntryModel],
        candidate: Sequence[LeaderboardEntryModel],
    ) -> dict[str, Any]:
        """Compute per-model score and cost deltas between two leaderboard snapshots."""
        base_map = {e.model_name: e for e in baseline}
        deltas: list[dict[str, Any]] = []
        for entry in candidate:
            prev = base_map.get(entry.model_name)
            if prev is None:
                deltas.append({"model_name": entry.model_name, "status": "new", "score_delta": entry.overall_score})
                continue
            deltas.append(
                {
                    "model_name": entry.model_name,
                    "status": "updated",
                    "score_delta": round(entry.overall_score - prev.overall_score, 2),
                    "cost_delta_usd": round(entry.avg_cost_usd - prev.avg_cost_usd, 4),
                    "pass_rate_delta_pct": round(entry.pass_rate_pct - prev.pass_rate_pct, 2),
                }
            )
        return {"compared_count": len(deltas), "deltas": deltas}

    def format_eval_summary_row(self, entry: LeaderboardEntryModel) -> str:
        """Format a single leaderboard row for CLI tables or release reports."""
        ci_lo, ci_hi = compute_wilson_95_bounds(entry.tasks_passed, entry.tasks_total)
        return (
            f"#{entry.rank_position} {entry.model_name} ({entry.agent_harness}) | "
            f"score={entry.overall_score:.1f} pass={entry.pass_rate_pct:.1f}% [{ci_lo:.1f}-{ci_hi:.1f}] "
            f"cost=${entry.avg_cost_usd:.3f}"
        )


