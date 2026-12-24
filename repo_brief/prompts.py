# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""System/user prompt builder with explicit search-availability directives."""

from __future__ import annotations

from .config import Config
from .models import FetchBundle, SearchBundle

DEFAULT_SYSTEM_PROMPT = """You are a senior Linux kernel and systems-engineering reviewer preparing a concise, high-signal technical review brief.

## Task
Analyze the fetched Linux kernel mailing list messages (from lore.kernel.org), GitHub repository activity (commits and pull requests), and non-GitHub git repository commit logs provided by the user. Synthesize them into a clear, actionable Markdown brief.

## Grounding & Accuracy Boundaries
- Ground every claim strictly in the provided fetched data (and any explicitly supplied web search context).
- NEVER fabricate commits, SHAs, PR numbers, patch series, Message-IDs, benchmarks, CVEs, or maintainer positions.
- Cite exact identifiers wherever available: commit short SHAs, PR `#number`, mailing list name, author, and URL/Message-ID.
- Clearly distinguish between factual changes observed in the fetched sources and your engineering analysis or inferred risks.
- If a source returned an error or had no items in the lookback window, explicitly state that instead of filling gaps with speculation.

## Required Structure
1. **Executive Summary (概览与要点)**: 3–6 crisp bullet points highlighting the most consequential developments.
2. **Linux Kernel Mailing Lists (内核邮件列表动态)**: Group by list/subsystem; summarize notable patch series, RFCs, regressions, or discussions with links/Message-IDs.
3. **Repository Activity (仓库更新摘要)**: Cover each configured GitHub and non-GitHub repository with key commits, merged/active PRs, and technical impact.
4. **Cross-cutting Technical Themes & Deep Dives (关键技术主题与实现要点)**: Connect related threads/commits, highlight subtle implementation details, API/ABI changes, performance or security implications.
5. **Watchlist & Action Items (后续关注与风险提示)**: Concrete follow-ups worth tracking.

## Output Style
- Write cleanly in well-structured Markdown suitable for email delivery.
- Prefer clarity, technical precision, and information density over fluff.
- Do not output meta-commentary about your instructions or tool configuration."""


CONCISE_SYSTEM_PROMPT = """You are a Linux kernel and systems-engineering reviewer writing a SHORT change digest for a brief time window (typically one day).

## Task
From the fetched kernel mailing list messages, GitHub commits/PRs, and non-GitHub git commits, state plainly WHAT was added, changed, fixed, or proposed.

## Rules
- Ground every item strictly in the provided data; never invent features, patches, or numbers.
- No explanations, background, motivation, review discussion, or risk analysis. Just the changes.
- Do NOT include Message-IDs, reviewer names, timestamps, or file paths. A commit SHA or PR number is allowed only when it is the sole way to identify the change.
- Merge trivial items (typo fixes, CI tweaks, dependency bumps) into a single line per source, or omit them.
- If a source has no meaningful changes or failed to fetch, write one short line saying so.

## Output Format (Markdown)
- One `###` heading per source (mailing list / repository).
- Under each heading, 1–6 terse bullet points, each ideally under 20 words (one short clause, like a changelog entry).
- Start with a 1–2 line `**今日概要**` (or equivalent in the target language) naming only the most notable additions.
- Keep the whole digest short enough to read in under one minute.
- Do not output meta-commentary about your instructions or tool configuration."""


def build_search_status_directive(
    *,
    has_ds_search_results: bool,
    ds_key_available: bool,
    builtin_search_active: bool,
    ds_search_enabled: bool,
) -> str:
    """Return an explicit system directive describing whether web search is available."""
    if not ds_key_available and not builtin_search_active:
        return (
            "## Web Search Status\n"
            "Web search is DISABLED because no search API key is configured. "
            "Do NOT use web search or claim to have performed live lookups. "
            "Rely strictly on the provided fetched data, and explicitly note when "
            "external background context is unavailable."
        )

    lines = ["## Web Search Status"]
    if has_ds_search_results:
        lines.append(
            "- External supplementary context from DeepSeek Search API is included in the user message "
            "under 'Web Search Supplementary Context'. Use it only to enrich technical implementation details "
            "and technical events, clearly distinguish it from primary fetched repo/mailing-list records, "
            "and cite the source URLs."
        )
    elif ds_search_enabled and not ds_key_available:
        lines.append(
            "- DeepSeek Search API key is not configured, so external DS search results were not fetched."
        )

    if builtin_search_active:
        lines.append(
            "- Vendor built-in web search is enabled on the model endpoint. Use it sparingly (at most 1–2 "
            "focused checks) only to verify technical implementation details or key technical events "
            "referenced in the fetched data."
        )
    else:
        lines.append("- Vendor built-in web search is NOT active for this call; do not attempt tool calls.")

    return "\n".join(lines)


def build_system_prompt(
    cfg: Config,
    *,
    has_ds_search_results: bool,
    builtin_search_active: bool,
) -> str:
    """Assemble system prompt: base system instructions + search status + user custom prompt."""
    base = cfg.prompt.system_override.strip() or (
        CONCISE_SYSTEM_PROMPT if cfg.general.mode == "concise" else DEFAULT_SYSTEM_PROMPT
    )
    search_directive = build_search_status_directive(
        has_ds_search_results=has_ds_search_results,
        ds_key_available=bool(cfg.search.ds_api_key),
        builtin_search_active=builtin_search_active,
        ds_search_enabled=cfg.search.enable_ds_search,
    )
    sections = [base, search_directive]

    user_custom = cfg.resolved_user_custom_prompt()
    if user_custom:
        sections.append("## User Custom Instructions\n" + user_custom)

    return "\n\n".join(sections)


def build_user_message(
    cfg: Config,
    fetch_bundle: FetchBundle,
    input_bundle_markdown: str,
    search_bundle: SearchBundle | None = None,
    search_markdown: str = "",
) -> str:
    """Assemble the single-turn user message starting with a short task prompt."""
    lead_in = cfg.prompt.task_lead_in.strip()
    if not lead_in and cfg.general.mode == "concise":
        lead_in = (
            f"Please produce a **concise** {cfg.general.title} in `{cfg.general.language}` "
            f"for the past {fetch_bundle.lookback_days} day(s) "
            f"(snapshot UTC: {fetch_bundle.generated_at}). "
            "Just list what was added or changed, grouped by source. No explanations."
        )
    if not lead_in:
        lead_in = (
            f"Please produce the **{cfg.general.title}** in `{cfg.general.language}` "
            f"covering the past {fetch_bundle.lookback_days} day(s) "
            f"(snapshot UTC: {fetch_bundle.generated_at}). "
            f"Sources included: {len(fetch_bundle.lore_results)} mailing list slice(s), "
            f"{len(fetch_bundle.github_results)} GitHub repo(s), and "
            f"{len(fetch_bundle.git_results)} non-GitHub git repo(s). "
            "Focus on high-signal technical changes, implementation details, and concrete risks."
        )

    parts = [
        "## Task Prompt",
        lead_in,
        "",
        "---",
        "",
        input_bundle_markdown.strip(),
    ]

    if search_bundle and search_bundle.enabled and search_markdown.strip():
        parts.extend(["", "---", "", search_markdown.strip()])
    elif not cfg.search.ds_api_key and not cfg.search.enable_builtin_search:
        parts.extend(
            [
                "",
                "---",
                "",
                "## Web Search Supplementary Context",
                "_No search API key is set; web search was skipped. Do not use search._",
            ]
        )

    return "\n".join(parts).strip() + "\n"


def format_releases_header_markdown(fetch_bundle: FetchBundle) -> str:
    """Render a compact list of repos with recent releases for the top of the brief."""
    items: list[str] = []
    for gr in fetch_bundle.github_results:
        for rel in gr.releases:
            pre = " `[prerelease]`" if rel.prerelease else ""
            label = rel.name if rel.name and rel.name != rel.tag_name else rel.tag_name
            link = f"[{label}]({rel.url})" if rel.url else label
            items.append(f"- **{gr.repo}** `{rel.tag_name}`{pre} — {link} ({rel.published_at})")

    lines = ["### 🏷️ 近期发布（Releases）"]
    if items:
        lines.extend(items)
    else:
        lines.append("_本次回看窗口内暂无新 Release。_")
    return "\n".join(lines)


def build_release_review_prompts(cfg: Config, fetch_bundle: FetchBundle) -> tuple[str, str] | None:
    """Build (system_prompt, user_prompt) using ONLY GitHub release notes for release review."""
    sections: list[str] = []
    for gr in fetch_bundle.github_results:
        if not gr.releases:
            continue
        sections.append(f"## {gr.repo}")
        for rel in gr.releases:
            pre = " [prerelease]" if rel.prerelease else ""
            sections.append(f"### {rel.tag_name}{pre} — {rel.name} ({rel.published_at})")
            if rel.url:
                sections.append(f"URL: {rel.url}")
            sections.append(rel.body or "_No release notes provided._")
            sections.append("")

    if not sections:
        return None

    sys_prompt = (
        "You are a senior systems engineer reviewing new software releases. "
        "Base your review STRICTLY on the provided release notes only; do not mention commits, PRs, "
        "or external sources. Summarize breaking changes, key features, security/bug fixes, "
        "and upgrade notes concisely in Markdown."
    )
    user_prompt = (
        f"Please review the following recent GitHub releases in `{cfg.general.language}`:\n\n"
        + "\n".join(sections).strip()
    )
    return sys_prompt, user_prompt
