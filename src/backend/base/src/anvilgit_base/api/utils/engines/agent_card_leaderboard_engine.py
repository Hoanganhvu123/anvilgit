"""AGENTS.md / SKILL.md / MODEL_CARD.md parser, AI-readiness rubric grader, and benchmark leaderboard ranker."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.gitlab_ci_parser_engine import (
    GitLabCiParseError,
    parse_gitlab_ci_yaml,
)
from anvilgit_base.db.models import EvalLeaderboardEntry
from anvilgit_base.db.models_github_ai import calculate_rank_deltas, compute_readiness_grade

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)
HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$", re.MULTILINE)
CODE_BLOCK_RE = re.compile(r"```([a-zA-Z0-9_-]*)\n(.*?)```", re.DOTALL)
TABLE_ROW_RE = re.compile(r"^\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*(?:\|\s*([^|\n]+?)\s*)?\|$", re.MULTILINE)
PCT_METRIC_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
VERIFY_CMD_RE = re.compile(r"\b(?:pytest|ruff|mypy|vitest|jest|npm\s+test|cargo\s+test|make\s+test|alembic|go\s+test|tsc)\b", re.IGNORECASE)
SAFETY_KW_RE = re.compile(r"\b(?:ssrf|traversal|secret|security|never\s+commit|rbac|guard|allowlist|tamper|owasp|sandbox|redos|hmac)\b", re.IGNORECASE)
TOOL_KW_RE = re.compile(r"\b(?:mcp|openapi|sdk|rest\s+api|graphql|cli|webhook|tool|endpoint|grpc)\b", re.IGNORECASE)
BENCH_KW_RE = re.compile(r"\b(?:benchmarks?|evals?|swe-bench|accuracy|pass\s*rate|latency|rubric|f1|scores?|leaderboards?)\b", re.IGNORECASE)
LICENSE_RE = re.compile(r"\b(Apache-2\.0|MIT|BSD-3-Clause|BSD-2-Clause|GPL-3\.0|AGPL-3\.0|MPL-2\.0|ISC|Proprietary)\b")

BENCHMARK_SUITES: tuple[str, ...] = (
    "anvil-swe-bench",
    "trail-integrity",
    "tamper-resistance",
    "multi-file-refactor",
    "ci-repair",
    "mcp-tooling",
)

RUBRIC_MAX_POINTS: dict[str, int] = {
    "architecture_overview": 15,
    "verification_commands": 20,
    "safety_guardrails": 20,
    "tooling_and_contracts": 15,
    "evals_and_benchmarks": 15,
    "structure_and_metadata": 15,
}


@dataclass(frozen=True)
class ParsedAgentCard:
    source_file: str
    content_sha256: str
    frontmatter: dict[str, Any]
    headings: list[str]
    commands: list[str]
    capabilities: list[str]
    tools: list[str]
    frameworks: list[str]
    safety_notes: list[str]
    eval_claims: list[dict[str, Any]]
    license_spdx: str
    model_or_agent_name: str
    primary_task: str
    word_count: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _split_frontmatter(markdown: str) -> tuple[dict[str, Any], str]:
    normalized = (markdown or "").replace("\r\n", "\n").lstrip("\ufeff")
    match = FRONTMATTER_RE.match(normalized)
    if not match:
        return {}, normalized
    fm_raw, body = match.group(1), match.group(2)
    try:
        parsed = parse_gitlab_ci_yaml(fm_raw)
        return parsed if isinstance(parsed, dict) else {}, body
    except GitLabCiParseError:
        return {}, normalized


def _extract_list_field(frontmatter: Mapping[str, Any], key: str) -> list[str]:
    val = frontmatter.get(key)
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str) and val.strip():
        return [item.strip() for item in val.split(",") if item.strip()]
    return []


def _extract_eval_claims_from_tables(body: str) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    for match in TABLE_ROW_RE.finditer(body):
        col1 = match.group(1).strip()
        col2 = match.group(2).strip()
        col3 = (match.group(3) or "").strip()
        if set(col1) <= {"-", ":"} or col1.lower() in ("benchmark", "suite", "metric", "test"):
            continue
        pct_match = PCT_METRIC_RE.search(f"{col2} {col3}")
        num_val: float | None = None
        if pct_match:
            num_val = float(pct_match.group(1))
        else:
            bare_num = re.search(r"(\d+(?:\.\d+)?)", col2)
            if bare_num:
                num_val = float(bare_num.group(1))
        if num_val is not None:
            claims.append(
                {
                    "metric": col1[:80],
                    "value": round(num_val, 2),
                    "unit": "pct" if pct_match else "score",
                    "notes": col3[:120],
                }
            )
        if len(claims) >= 24:
            break
    return claims


def parse_agent_markdown_card(raw_markdown: str, *, source_file: str = "AGENTS.md") -> ParsedAgentCard:
    """Parse AGENTS.md, SKILL.md, or MODEL_CARD.md extracting frontmatter, commands, tools, safety, and claims."""
    digest = hashlib.sha256((raw_markdown or "").encode("utf-8")).hexdigest()
    frontmatter, body = _split_frontmatter(raw_markdown)
    headings = [m.group(2).strip() for m in HEADING_RE.finditer(body)]
    commands: list[str] = []
    for lang, block in CODE_BLOCK_RE.findall(body):
        if lang.lower() in ("bash", "sh", "shell", "powershell", "ps1", "console", ""):
            for ln in block.splitlines():
                stripped = ln.strip().lstrip("$").strip()
                if stripped and not stripped.startswith("#") and VERIFY_CMD_RE.search(stripped):
                    commands.append(stripped[:160])

    safety_notes: list[str] = []
    for line in body.splitlines():
        clean = line.strip().lstrip("-* ").strip()
        if 12 <= len(clean) <= 220 and SAFETY_KW_RE.search(clean):
            safety_notes.append(clean)
        if len(safety_notes) >= 12:
            break

    tools = _extract_list_field(frontmatter, "tools")
    if not tools:
        found_tools = {m.group(0).lower().replace(" ", "_") for m in TOOL_KW_RE.finditer(body)}
        tools = sorted(found_tools)[:12]

    capabilities = _extract_list_field(frontmatter, "capabilities")
    if not capabilities:
        capabilities = [h for h in headings if len(h) <= 64][:8]

    frameworks = _extract_list_field(frontmatter, "frameworks")
    if not frameworks:
        lower_body = body.lower()
        for fw in ("fastapi", "sqlalchemy", "react", "vite", "tailwind", "pytorch", "transformers", "langchain", "alembic", "pydantic"):
            if fw in lower_body:
                frameworks.append(fw)

    license_spdx = str(frontmatter.get("license", "")).strip()
    if not license_spdx:
        lic_match = LICENSE_RE.search(body)
        license_spdx = lic_match.group(1) if lic_match else ""

    eval_claims = _extract_eval_claims_from_tables(body)
    if not eval_claims and isinstance(frontmatter.get("benchmarks"), list):
        for b in frontmatter["benchmarks"]:
            if isinstance(b, Mapping):
                eval_claims.append(dict(b))

    model_name = str(frontmatter.get("name") or frontmatter.get("model") or (headings[0] if headings else source_file)).strip()[:160]
    primary_task = str(frontmatter.get("task") or frontmatter.get("primary_task") or "coding-agent").strip()[:120]
    word_count = len(re.findall(r"[A-Za-z0-9_]+", body))
    return ParsedAgentCard(
        source_file=source_file,
        content_sha256=digest,
        frontmatter=frontmatter,
        headings=headings,
        commands=commands[:16],
        capabilities=capabilities,
        tools=tools,
        frameworks=frameworks,
        safety_notes=safety_notes,
        eval_claims=eval_claims,
        license_spdx=license_spdx,
        model_or_agent_name=model_name,
        primary_task=primary_task,
        word_count=word_count,
    )


def grade_ai_readiness(
    card: ParsedAgentCard,
    *,
    has_agents_md: bool = False,
    has_skill_md: bool = False,
    has_model_card: bool = False,
) -> dict[str, Any]:
    """Deterministically grade repository AI-readiness on a 100-point weighted rubric."""
    missing: list[str] = []
    recommendations: list[str] = []
    breakdown: dict[str, float] = {}
    joined_headings = " ".join(card.headings).lower()

    arch_pts = 0.0
    if any(k in joined_headings for k in ("architecture", "overview", "structure", "monorepo", "layout")):
        arch_pts += 7.0
    if card.word_count >= 120:
        arch_pts += 5.0
    elif card.word_count >= 40:
        arch_pts += 2.5
    if card.frameworks:
        arch_pts += 3.0
    if arch_pts < 10:
        missing.append("architecture_overview")
        recommendations.append("Add an Architecture / Layout section listing core packages and stack.")
    breakdown["architecture_overview"] = min(float(RUBRIC_MAX_POINTS["architecture_overview"]), arch_pts)

    cmd_pts = min(14.0, len(card.commands) * 4.5)
    if any(k in joined_headings for k in ("test", "verify", "command", "build", "lint")):
        cmd_pts += 6.0
    if cmd_pts < 10:
        missing.append("verification_commands")
        recommendations.append("Include fenced shell commands for pytest, ruff/tsc, and build verification.")
    breakdown["verification_commands"] = min(float(RUBRIC_MAX_POINTS["verification_commands"]), cmd_pts)

    sec_pts = min(14.0, len(card.safety_notes) * 3.5)
    if any(k in joined_headings for k in ("security", "safety", "guardrail", "rule", "constraint", "policy")):
        sec_pts += 6.0
    if sec_pts < 10:
        missing.append("safety_guardrails")
        recommendations.append("Document explicit SSRF, path-traversal, secret, and assertion-tamper guardrails.")
    breakdown["safety_guardrails"] = min(float(RUBRIC_MAX_POINTS["safety_guardrails"]), sec_pts)

    tool_pts = min(10.0, len(card.tools) * 2.5)
    if card.capabilities:
        tool_pts += min(5.0, len(card.capabilities) * 1.5)
    if tool_pts < 8:
        missing.append("tooling_and_contracts")
        recommendations.append("Declare exposed MCP tools, REST/OpenAPI endpoints, or SDK resources.")
    breakdown["tooling_and_contracts"] = min(float(RUBRIC_MAX_POINTS["tooling_and_contracts"]), tool_pts)

    eval_pts = min(10.0, len(card.eval_claims) * 3.5)
    if BENCH_KW_RE.search(" ".join(card.headings)):
        eval_pts += 5.0
    if eval_pts < 8:
        missing.append("evals_and_benchmarks")
        recommendations.append("Publish a reproducible benchmark table (pass rate, tamper block rate, latency, cost).")
    breakdown["evals_and_benchmarks"] = min(float(RUBRIC_MAX_POINTS["evals_and_benchmarks"]), eval_pts)

    meta_pts = 0.0
    if card.frontmatter:
        meta_pts += 5.0
    if card.license_spdx:
        meta_pts += 4.0
    if has_agents_md:
        meta_pts += 2.0
    if has_skill_md:
        meta_pts += 2.0
    if has_model_card:
        meta_pts += 2.0
    if meta_pts < 8:
        missing.append("structure_and_metadata")
        recommendations.append("Add YAML frontmatter with name, license (SPDX), task, and ship AGENTS.md + SKILL.md.")
    breakdown["structure_and_metadata"] = min(float(RUBRIC_MAX_POINTS["structure_and_metadata"]), meta_pts)

    raw_total = sum(Decimal(str(v)) for v in breakdown.values())
    total_score = float(raw_total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    grade = compute_readiness_grade(total_score)
    return {
        "ai_readiness_score": total_score,
        "readiness_grade": grade,
        "rubric_breakdown": {k: round(v, 2) for k, v in breakdown.items()},
        "missing_sections": missing,
        "recommendations": recommendations,
        "badge": {
            "label": "AI-Ready",
            "grade": grade,
            "score": total_score,
            "color": "#10b981" if total_score >= 85 else ("#f59e0b" if total_score >= 65 else "#ef4444"),
        },
    }


def parse_and_grade_agent_card(
    *,
    agents_md: str = "",
    skill_md: str = "",
    model_card_md: str = "",
) -> dict[str, Any]:
    """Combine AGENTS.md, SKILL.md, and MODEL_CARD.md into a unified card payload + AI-readiness grade."""
    parts: list[tuple[str, str]] = []
    if agents_md.strip():
        parts.append(("AGENTS.md", agents_md))
    if skill_md.strip():
        parts.append(("SKILL.md", skill_md))
    if model_card_md.strip():
        parts.append(("MODEL_CARD.md", model_card_md))
    if not parts:
        combined_raw = ""
        source_label = "AGENTS.md"
    elif len(parts) == 1:
        source_label, combined_raw = parts[0]
    else:
        source_label = "COMBINED"
        combined_raw = "\n\n".join(text for _, text in parts)

    parsed_list = [parse_agent_markdown_card(text, source_file=name) for name, text in parts]
    primary = parse_agent_markdown_card(combined_raw, source_file=source_label)
    if parsed_list:
        merged_fm: dict[str, Any] = {}
        for pc in parsed_list:
            merged_fm.update(pc.frontmatter)
        primary = ParsedAgentCard(
            source_file=source_label,
            content_sha256=primary.content_sha256,
            frontmatter=merged_fm,
            headings=primary.headings,
            commands=sorted({c for pc in parsed_list for c in pc.commands})[:16],
            capabilities=sorted({c for pc in parsed_list for c in pc.capabilities})[:16],
            tools=sorted({t for pc in parsed_list for t in pc.tools})[:16],
            frameworks=sorted({f for pc in parsed_list for f in pc.frameworks})[:16],
            safety_notes=sorted({s for pc in parsed_list for s in pc.safety_notes})[:12],
            eval_claims=[c for pc in parsed_list for c in pc.eval_claims][:24],
            license_spdx=next((pc.license_spdx for pc in parsed_list if pc.license_spdx), ""),
            model_or_agent_name=parsed_list[0].model_or_agent_name,
            primary_task=parsed_list[0].primary_task,
            word_count=sum(pc.word_count for pc in parsed_list),
        )
    grade = grade_ai_readiness(
        primary,
        has_agents_md=bool(agents_md.strip()),
        has_skill_md=bool(skill_md.strip()),
        has_model_card=bool(model_card_md.strip()),
    )
    return {
        "source_file": source_label,
        "has_agents_md": bool(agents_md.strip()),
        "has_skill_md": bool(skill_md.strip()),
        "has_model_card": bool(model_card_md.strip()),
        "raw_markdown": combined_raw,
        "parsed": primary.to_dict(),
        **grade,
    }


def wilson_confidence_interval(passed: int, total: int, *, z: float = 1.96) -> tuple[float, float]:
    """Compute Wilson 95% score confidence interval for benchmark pass rate in [0, 100]."""
    if total <= 0:
        return 0.0, 0.0
    phat = max(0.0, min(1.0, passed / total))
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (phat + z2 / (2.0 * total)) / denom
    half = (z * math.sqrt((phat * (1.0 - phat) + z2 / (4.0 * total)) / total)) / denom
    low = max(0.0, (center - half) * 100.0)
    high = min(100.0, (center + half) * 100.0)
    return round(low, 2), round(high, 2)


def detect_leaderboard_anomalies(entry: Mapping[str, Any]) -> list[str]:
    """Flag statistically suspicious benchmark submissions before publication."""
    flags: list[str] = []
    total = int(entry.get("tasks_total", 0))
    passed = int(entry.get("tasks_passed", 0))
    score = float(entry.get("overall_score", 0.0))
    latency = float(entry.get("avg_latency_sec", 0.0))
    cost = float(entry.get("avg_cost_usd", 0.0))
    if total > 0 and passed > total:
        flags.append("passed_exceeds_total")
    if total > 0 and total < 5 and score >= 95.0:
        flags.append("tiny_sample_high_score")
    if total >= 10 and latency <= 0.0:
        flags.append("zero_latency_suspicious")
    if total >= 10 and cost < 0.0:
        flags.append("negative_cost")
    if total > 0:
        calc_pass = (passed / total) * 100.0
        claimed = float(entry.get("pass_rate_pct", calc_pass))
        if abs(calc_pass - claimed) > 2.5:
            flags.append("pass_rate_mismatch")
    return flags


def compute_pareto_frontier(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    """Identify entry codes on the (overall_score MAX, avg_cost_usd MIN) Pareto frontier."""
    frontier: list[str] = []
    for candidate in entries:
        c_score = float(candidate.get("overall_score", 0.0))
        c_cost = float(candidate.get("avg_cost_usd", 0.0))
        dominated = False
        for other in entries:
            if other is candidate:
                continue
            o_score = float(other.get("overall_score", 0.0))
            o_cost = float(other.get("avg_cost_usd", 0.0))
            if o_score >= c_score and o_cost <= c_cost and (o_score > c_score or o_cost < c_cost):
                dominated = True
                break
        if not dominated:
            frontier.append(str(candidate.get("entry_code", "")))
    return sorted(frontier)


def rank_leaderboard_entries(
    entries: Sequence[Mapping[str, Any]],
    *,
    benchmark_suite: str | None = None,
    verified_only: bool = False,
) -> dict[str, Any]:
    """Rank benchmark entries deterministically with tie-breakers, Wilson CIs, deltas, and Pareto flags."""
    filtered = [
        dict(e)
        for e in entries
        if (not benchmark_suite or e.get("benchmark_suite") == benchmark_suite)
        and (not verified_only or e.get("verification_status") == "verified")
        and e.get("verification_status") != "disqualified"
    ]
    filtered.sort(
        key=lambda e: (
            -float(e.get("overall_score", 0.0)),
            -float(e.get("tamper_block_rate_pct", 0.0)),
            -float(e.get("pass_rate_pct", 0.0)),
            float(e.get("avg_cost_usd", 0.0)),
            float(e.get("avg_latency_sec", 0.0)),
            str(e.get("entry_code", "")),
        )
    )
    previous_ranks = {
        str(e["entry_code"]): int(e["previous_rank"])
        for e in filtered
        if e.get("previous_rank") is not None
    }
    current_ranks = {str(e["entry_code"]): rank for rank, e in enumerate(filtered, start=1)}
    deltas = calculate_rank_deltas(previous_ranks, current_ranks)
    pareto_codes = set(compute_pareto_frontier(filtered))

    ranked: list[dict[str, Any]] = []
    for idx, item in enumerate(filtered, start=1):
        code = str(item.get("entry_code", ""))
        total = int(item.get("tasks_total", 0))
        passed = int(item.get("tasks_passed", 0))
        ci_low, ci_high = wilson_confidence_interval(passed, total)
        anomalies = detect_leaderboard_anomalies(item)
        item.update(
            {
                "rank_position": idx,
                "rank_delta": deltas.get(code, 0),
                "pass_rate_ci_95": [ci_low, ci_high],
                "is_pareto_optimal": code in pareto_codes,
                "anomalies": anomalies,
            }
        )
        ranked.append(item)

    return {
        "benchmark_suite": benchmark_suite or "all",
        "total_entries": len(ranked),
        "pareto_frontier_codes": sorted(pareto_codes),
        "entries": ranked,
    }


def recompute_db_leaderboard_ranks(session: Session, *, benchmark_suite: str) -> list[EvalLeaderboardEntry]:
    """Recompute and persist canonical rank_position, previous_rank, and rank_delta for one benchmark suite."""
    rows = list(
        session.execute(
            select(EvalLeaderboardEntry).where(EvalLeaderboardEntry.benchmark_suite == benchmark_suite)
        ).scalars().all()
    )
    payloads = [
        {
            "entry_code": r.entry_code,
            "benchmark_suite": r.benchmark_suite,
            "overall_score": r.overall_score,
            "tamper_block_rate_pct": r.tamper_block_rate_pct,
            "pass_rate_pct": r.pass_rate_pct,
            "avg_cost_usd": r.avg_cost_usd,
            "avg_latency_sec": r.avg_latency_sec,
            "tasks_total": r.tasks_total,
            "tasks_passed": r.tasks_passed,
            "previous_rank": r.rank_position,
            "verification_status": r.verification_status,
        }
        for r in rows
    ]
    ranking = rank_leaderboard_entries(payloads, benchmark_suite=benchmark_suite)
    by_code = {r.entry_code: r for r in rows}
    ordered: list[EvalLeaderboardEntry] = []
    for item in ranking["entries"]:
        row = by_code[item["entry_code"]]
        row.previous_rank = row.rank_position
        row.rank_position = int(item["rank_position"])
        row.rank_delta = int(item["rank_delta"])
        ordered.append(row)
    session.flush()
    return ordered


def audit_card_consistency(
    card_bundle: Mapping[str, Any],
    *,
    max_recommended_tokens: int = 8000,
) -> dict[str, Any]:
    """Audit combined AGENTS/SKILL/MODEL card for token bloat, missing license, and weak evidence."""
    raw_md = str(card_bundle.get("raw_markdown", ""))
    parsed = card_bundle.get("parsed", {}) if isinstance(card_bundle.get("parsed"), Mapping) else {}
    est_tokens = max(1, len(raw_md) // 4) if raw_md else 0
    issues: list[dict[str, str]] = []
    if est_tokens > max_recommended_tokens:
        issues.append(
            {
                "code": "prompt_context_oversized",
                "severity": "warning",
                "detail": f"Estimated {est_tokens} tokens exceeds recommended {max_recommended_tokens} agent context budget.",
            }
        )
    if not parsed.get("license_spdx"):
        issues.append(
            {
                "code": "missing_spdx_license",
                "severity": "high",
                "detail": "No SPDX license declaration detected in frontmatter or markdown body.",
            }
        )
    if not parsed.get("commands"):
        issues.append(
            {
                "code": "missing_verify_commands",
                "severity": "high",
                "detail": "No executable verification command (pytest/ruff/vitest/tsc/cargo) found.",
            }
        )
    if not parsed.get("safety_notes"):
        issues.append(
            {
                "code": "missing_safety_policy",
                "severity": "medium",
                "detail": "Card lacks explicit SSRF/traversal/secret/tamper guardrail notes.",
            }
        )
    claims = parsed.get("eval_claims") or []
    for cl in claims:
        if isinstance(cl, Mapping) and cl.get("unit") == "pct" and float(cl.get("value", 0)) > 100.0:
            issues.append(
                {
                    "code": "impossible_percentage_claim",
                    "severity": "critical",
                    "detail": f"Claim '{cl.get('metric')}' exceeds 100% ({cl.get('value')}%).",
                }
            )
    score = float(card_bundle.get("ai_readiness_score", 0.0))
    return {
        "healthy": not any(i["severity"] in ("critical", "high") for i in issues),
        "estimated_tokens": est_tokens,
        "issue_count": len(issues),
        "issues": issues,
        "meets_featured_threshold": score >= 85.0 and not any(i["severity"] == "critical" for i in issues),
    }


def compare_leaderboard_submissions(left: Mapping[str, Any], right: Mapping[str, Any]) -> dict[str, Any]:
    """Compare two benchmark submissions side-by-side returning deltas and winner verdict."""
    def _delta(field_name: str) -> float:
        return round(float(left.get(field_name, 0.0)) - float(right.get(field_name, 0.0)), 4)

    score_d = _delta("overall_score")
    pass_d = _delta("pass_rate_pct")
    tamper_d = _delta("tamper_block_rate_pct")
    cost_d = _delta("avg_cost_usd")
    lat_d = _delta("avg_latency_sec")
    tok_d = int(left.get("tokens_per_task", 0)) - int(right.get("tokens_per_task", 0))

    if score_d > 0.0 or (score_d == 0.0 and cost_d < 0.0):
        winner = str(left.get("entry_code", "left"))
    elif score_d < 0.0 or (score_d == 0.0 and cost_d > 0.0):
        winner = str(right.get("entry_code", "right"))
    else:
        winner = "tie"
    return {
        "left_code": str(left.get("entry_code", "left")),
        "right_code": str(right.get("entry_code", "right")),
        "winner": winner,
        "deltas": {
            "overall_score": score_d,
            "pass_rate_pct": pass_d,
            "tamper_block_rate_pct": tamper_d,
            "avg_cost_usd": cost_d,
            "avg_latency_sec": lat_d,
            "tokens_per_task": tok_d,
        },
        "left_cost_efficiency": round(
            float(left.get("overall_score", 0.0)) / max(0.001, float(left.get("avg_cost_usd", 0.0))), 2
        ),
        "right_cost_efficiency": round(
            float(right.get("overall_score", 0.0)) / max(0.001, float(right.get("avg_cost_usd", 0.0))), 2
        ),
    }


def export_leaderboard_markdown(ranking: Mapping[str, Any]) -> str:
    """Format a ranked benchmark leaderboard snapshot as GitHub Flavored Markdown."""
    suite = str(ranking.get("benchmark_suite", "all"))
    lines = [
        f"## Benchmark Leaderboard: `{suite}`",
        "",
        "| Rank | Entry | Model | Harness | Score | Pass Rate (95% CI) | Tamper Block | Cost ($) | Pareto |",
        "| ---: | --- | --- | --- | ---: | --- | ---: | ---: | :---: |",
    ]
    for item in ranking.get("entries", []):
        ci = item.get("pass_rate_ci_95", [0.0, 0.0])
        pareto_mark = "YES" if item.get("is_pareto_optimal") else "-"
        delta = int(item.get("rank_delta", 0))
        rank_label = f"{item.get('rank_position', 1)}" + (f" (+{delta})" if delta > 0 else (f" ({delta})" if delta < 0 else ""))
        lines.append(
            f"| {rank_label} | `{item.get('entry_code', '')}` | {item.get('model_name', '')} | "
            f"{item.get('agent_harness', '')} | {float(item.get('overall_score', 0)):.1f} | "
            f"{float(item.get('pass_rate_pct', 0)):.1f}% [{ci[0]:.1f}-{ci[1]:.1f}] | "
            f"{float(item.get('tamper_block_rate_pct', 0)):.1f}% | "
            f"{float(item.get('avg_cost_usd', 0)):.3f} | {pareto_mark} |"
        )
    return "\n".join(lines) + "\n"


def upsert_agent_repo_card(
    session: Session,
    *,
    org_id: str,
    repo_id: str,
    card_code: str,
    agents_md: str = "",
    skill_md: str = "",
    model_card_md: str = "",
    updated_by_id: str | None = None,
) -> Any:
    """Parse, grade, and upsert an AgentRepoCard ORM row for a repository."""
    from anvilgit_base.db.models import AgentRepoCard

    bundle = parse_and_grade_agent_card(agents_md=agents_md, skill_md=skill_md, model_card_md=model_card_md)
    parsed = bundle["parsed"]
    existing = session.execute(select(AgentRepoCard).where(AgentRepoCard.repo_id == repo_id)).scalar_one_or_none()
    fields = {
        "source_file": bundle["source_file"],
        "raw_markdown": bundle["raw_markdown"],
        "content_sha256": parsed["content_sha256"],
        "model_or_agent_name": parsed["model_or_agent_name"],
        "primary_task": parsed["primary_task"],
        "license_spdx": parsed["license_spdx"] or "Apache-2.0",
        "capabilities_json": parsed["capabilities"],
        "tools_json": parsed["tools"],
        "frameworks_json": parsed["frameworks"],
        "safety_notes_json": parsed["safety_notes"],
        "eval_claims_json": parsed["eval_claims"],
        "ai_readiness_score": bundle["ai_readiness_score"],
        "readiness_grade": bundle["readiness_grade"],
        "rubric_breakdown_json": bundle["rubric_breakdown"],
        "missing_sections_json": bundle["missing_sections"],
        "has_agents_md": bundle["has_agents_md"],
        "has_skill_md": bundle["has_skill_md"],
        "has_model_card": bundle["has_model_card"],
        "updated_by_id": updated_by_id,
    }
    if existing is not None:
        for k, v in fields.items():
            setattr(existing, k, v)
        session.flush()
        return existing
    card = AgentRepoCard(org_id=org_id, repo_id=repo_id, card_code=card_code, is_verified=bundle["ai_readiness_score"] >= 80.0, **fields)
    session.add(card)
    session.flush()
    return card
