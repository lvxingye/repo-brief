# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""Post-fetch DeepSeek Search API enrichment (1-2 rounds, zero agent framework)."""

from __future__ import annotations

import json
import re
from typing import Any

from .config import Config
from .http_utils import http_request
from .llm import call_chat_completion
from .models import FetchBundle, SearchBundle, SearchItem


def _build_compact_digest(bundle: FetchBundle, max_chars: int = 12000) -> str:
    """Create a concise index of fetched subjects/commits/PRs for query planning."""
    lines: list[str] = [f"Lookback: {bundle.lookback_days} day(s)"]

    for lr in bundle.lore_results:
        if lr.entries:
            lines.append(f"\n[Lore: {lr.list_name}]")
            for entry in lr.entries[:25]:
                lines.append(f"- {entry.title}")

    for gr in bundle.github_results:
        if gr.commits or gr.prs:
            lines.append(f"\n[GitHub: {gr.repo}]")
            for c in gr.commits[:20]:
                first = (c.message.splitlines() or [""])[0]
                lines.append(f"- commit {c.short_sha}: {first}")
            for pr in gr.prs[:20]:
                lines.append(f"- PR #{pr.number} ({pr.state}): {pr.title}")

    for gr in bundle.git_results:
        if gr.commits:
            lines.append(f"\n[Git: {gr.name}]")
            for c in gr.commits[:20]:
                lines.append(f"- commit {c.short_sha}: {c.subject}")

    digest = "\n".join(lines).strip()
    if len(digest) > max_chars:
        return digest[:max_chars].rstrip() + "\n...(truncated)"
    return digest


def _parse_query_list(text: str, limit: int) -> list[str]:
    """Extract a JSON list of search query strings from an LLM response."""
    cleaned = text.strip()
    # Strip optional markdown code fences.
    fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()

    parsed: Any = None
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"(\{.*\}|\[.*\])", cleaned, flags=re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group(1))
            except json.JSONDecodeError:
                return []
        else:
            return []

    raw_queries: Any = parsed.get("queries", []) if isinstance(parsed, dict) else parsed
    if not isinstance(raw_queries, list):
        return []

    queries: list[str] = []
    seen: set[str] = set()
    for item in raw_queries:
        q = str(item).strip()
        if q and q.lower() not in seen:
            seen.add(q.lower())
            queries.append(q)
        if len(queries) >= limit:
            break
    return queries


def _plan_search_queries(
    cfg: Config,
    digest: str,
    *,
    round_num: int,
    prior_results: list[SearchItem],
    prior_queries: list[str],
) -> tuple[list[str], list[str]]:
    """Ask the LLM (without tool calling or thinking) for focused search queries."""
    max_q = cfg.search.max_queries_per_round
    sys_prompt = (
        "You plan focused web search queries to enrich a technical Linux kernel and repository review brief. "
        "Return ONLY valid JSON of the form {\"queries\": [\"...\"]}. "
        "Do not include explanations or markdown prose. "
        "Queries should clarify notable technical implementation details, RFCs, regressions, CVEs, "
        "or major upstream technical events mentioned in the digest."
    )

    if round_num == 1:
        user_prompt = (
            f"Based on this fetched digest, propose up to {max_q} specific web search queries "
            "(English technical keywords work best) to gather helpful background context.\n\n"
            f"Digest:\n{digest}"
        )
    else:
        prior_summary = "\n".join(
            f"- [{item.query}] {item.title}: {(item.snippet or item.summary)[:220]}"
            for item in prior_results[:20]
        )
        user_prompt = (
            f"Round {round_num} follow-up: review the digest, queries already executed, and Round 1 findings. "
            f"Propose up to {max_q} NEW follow-up queries ONLY if important technical gaps remain; "
            "otherwise return {\"queries\": []}.\n\n"
            f"Already queried: {json.dumps(prior_queries, ensure_ascii=False)}\n\n"
            f"Round 1 findings:\n{prior_summary}\n\n"
            f"Digest:\n{digest}"
        )

    resp = call_chat_completion(
        cfg.llm,
        system_prompt=sys_prompt,
        user_prompt=user_prompt,
        model_override=cfg.search.planner_model,
        thinking_override="disabled",
        enable_builtin_search=False,
        max_tokens_override=512,
        stream=False,
    )
    return _parse_query_list(resp.content, max_q), resp.warnings


def deepseek_search(
    search_url: str,
    api_key: str,
    query: str,
    *,
    count: int = 5,
    ori_question: str = "",
    timeout: int = 30,
) -> list[SearchItem]:
    """Execute one query against DeepSeek Search API (POST /v1/tools/search)."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json; charset=utf-8",
    }
    payload: dict[str, Any] = {
        "query": query,
        "count": max(1, min(50, count)),
        "need_content": False,
    }
    if ori_question:
        payload["ori_question"] = ori_question[:2000]

    _, _, body = http_request(
        search_url,
        method="POST",
        headers=headers,
        json_body=payload,
        timeout=timeout,
        retries=2,
    )
    data = json.loads(body.decode("utf-8"))
    raw_results = data.get("results") or []
    items: list[SearchItem] = []
    for entry in raw_results:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url", "")).strip()
        title = str(entry.get("title", "")).strip()
        if not url and not title:
            continue
        items.append(
            SearchItem(
                query=query,
                title=title,
                url=url,
                snippet=str(entry.get("snippet", "")).strip(),
                summary=str(entry.get("summary", "")).strip(),
                rerank_score=float(entry.get("rerank_score") or 0.0),
            )
        )
    return items


def run_search_enrichment(cfg: Config, fetch_bundle: FetchBundle) -> SearchBundle:
    """Run 1-2 rounds of DeepSeek Search API enrichment after fetching completes."""
    if not cfg.search.enable_ds_search:
        return SearchBundle(enabled=False, mode="disabled")
    if not cfg.search.ds_api_key:
        return SearchBundle(
            enabled=False,
            mode="no_key",
            warnings=["DeepSeek Search API key not configured; skipping external DS search."],
        )

    bundle = SearchBundle(enabled=True, mode=f"ds_search ({cfg.search.ds_key_source})")
    digest = _build_compact_digest(fetch_bundle)
    if not digest:
        bundle.warnings.append("Fetched digest is empty; skipping DS search.")
        return bundle

    seen_urls: set[str] = set()
    seen_queries: set[str] = set()
    max_rounds = max(1, min(2, cfg.search.max_rounds))
    ori_question = f"Supplementary technical context for {cfg.general.title}"

    for round_num in range(1, max_rounds + 1):
        try:
            planned, plan_warns = _plan_search_queries(
                cfg,
                digest,
                round_num=round_num,
                prior_results=bundle.items,
                prior_queries=bundle.queries,
            )
            bundle.warnings.extend(plan_warns)
        except Exception as exc:
            bundle.warnings.append(f"Search query planning failed in round {round_num}: {exc}")
            planned = []

        if round_num == 1 and cfg.search.extra_queries:
            planned = list(cfg.search.extra_queries) + planned

        # Deduplicate queries across rounds.
        round_queries: list[str] = []
        for q in planned:
            key = q.strip().lower()
            if key and key not in seen_queries:
                seen_queries.add(key)
                round_queries.append(q.strip())

        if not round_queries:
            break

        bundle.rounds_executed = round_num
        round_added = 0
        for q in round_queries:
            bundle.queries.append(q)
            try:
                found = deepseek_search(
                    cfg.search.ds_search_url,
                    cfg.search.ds_api_key,
                    q,
                    count=cfg.search.results_per_query,
                    ori_question=ori_question,
                    timeout=cfg.general.http_timeout,
                )
            except Exception as exc:
                bundle.warnings.append(f"DS search query failed ('{q}'): {exc}")
                continue

            for item in found:
                dedupe_key = item.url or item.title
                if dedupe_key in seen_urls:
                    continue
                seen_urls.add(dedupe_key)
                bundle.items.append(item)
                round_added += 1

        if round_num == 1 and round_added == 0:
            break

    return bundle


def format_search_context_markdown(bundle: SearchBundle) -> str:
    """Render supplementary search results as Markdown for final brief generation."""
    if not bundle.enabled or not bundle.items:
        return ""

    lines = [
        "## Web Search Supplementary Context",
        f"- Mode: `{bundle.mode}` | Rounds: {bundle.rounds_executed} | Queries: {len(bundle.queries)}",
        "",
    ]
    for idx, item in enumerate(bundle.items, start=1):
        score = f" (score: {item.rerank_score:.2f})" if item.rerank_score else ""
        lines.append(f"### {idx}. {item.title}{score}")
        lines.append(f"- Query: `{item.query}`")
        if item.url:
            lines.append(f"- URL: {item.url}")
        detail = item.summary or item.snippet
        if detail:
            lines.append(f"- Summary: {detail}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"
