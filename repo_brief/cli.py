# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""Command-line orchestrator for the fixed repo-brief pipeline."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
from datetime import datetime, timezone
from typing import Any

from .cache import (
    create_run_cache_dir,
    format_fetch_bundle_markdown,
    load_fetch_bundle,
    save_fetch_bundle,
    save_json_artifact,
    save_search_bundle,
    save_text_artifact,
    sync_latest_dir,
)
from .config import Config, is_deepseek_endpoint, load_config
from .fetch_git import fetch_git_repo
from .fetch_github import fetch_github_repo
from .fetch_lore import fetch_lore_list
from .llm import call_chat_completion
from .mailer import markdown_to_html, send_brief_email
from .models import FetchBundle, SearchBundle
from .prompts import (
    build_release_review_prompts,
    build_system_prompt,
    build_user_message,
    format_releases_header_markdown,
)
from .search import format_search_context_markdown, run_search_enrichment


def _log(msg: str) -> None:
    """Print timestamped progress line to stdout."""
    now = datetime.now(timezone.utc).strftime("%H:%M:%S")
    print(f"[{now} UTC] {msg}", flush=True)


def fetch_all_sources(cfg: Config) -> FetchBundle:
    """Fetch all configured lore mailing lists, GitHub repos, and git repos."""
    bundle = FetchBundle(
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        lookback_days=cfg.general.lookback_days,
    )

    lore_futures: dict[int, concurrent.futures.Future[Any]] = {}
    gh_futures: dict[int, concurrent.futures.Future[Any]] = {}
    git_futures: dict[int, concurrent.futures.Future[Any]] = {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=cfg.general.max_workers) as pool:
        for idx, l_cfg in enumerate(cfg.lore.lists):
            lore_futures[idx] = pool.submit(
                fetch_lore_list,
                cfg.lore.base_url,
                l_cfg,
                default_lookback_days=cfg.general.lookback_days,
                timeout=cfg.general.http_timeout,
            )
        for idx, gh_cfg in enumerate(cfg.github.repos):
            gh_futures[idx] = pool.submit(
                fetch_github_repo,
                cfg.github.api_base,
                gh_cfg,
                token=cfg.github.token,
                default_lookback_days=cfg.general.lookback_days,
                timeout=cfg.general.http_timeout,
            )
        for idx, git_cfg in enumerate(cfg.git.repos):
            git_futures[idx] = pool.submit(
                fetch_git_repo,
                git_cfg,
                default_depth=cfg.git.default_depth,
                timeout=cfg.git.clone_timeout,
            )

        bundle.lore_results = [lore_futures[i].result() for i in range(len(cfg.lore.lists))]
        bundle.github_results = [gh_futures[i].result() for i in range(len(cfg.github.repos))]
        bundle.git_results = [git_futures[i].result() for i in range(len(cfg.git.repos))]

    return bundle


def _builtin_search_will_run(cfg: Config) -> bool:
    """Determine if vendor built-in search can be enabled on the configured endpoint."""
    if not cfg.search.enable_builtin_search:
        return False
    if cfg.search.builtin_extra_body:
        return True
    return is_deepseek_endpoint(cfg.llm.base_url) and cfg.search.builtin_tool_type in {
        "auto",
        "deepseek_web_search",
    }


def build_arg_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="repo-brief",
        description="Fetch kernel mailing lists and repo activity, summarize via LLM, and send brief by email.",
    )
    parser.add_argument("--config", default="config.toml", help="Path to TOML configuration file.")
    parser.add_argument("--lookback-days", type=int, default=None, help="Override general.lookback_days.")
    parser.add_argument("--from-cache", default=None, help="Load fetched_raw.json instead of fetching live sources.")
    parser.add_argument("--no-search", action="store_true", help="Disable both DS search API and built-in search.")
    parser.add_argument("--no-email", "--dry-run", dest="no_email", action="store_true", help="Skip sending email.")
    parser.add_argument("--fetch-only", action="store_true", help="Only fetch sources and write local cache.")
    parser.add_argument(
        "--mode",
        choices=["detailed", "concise"],
        default=None,
        help="Summary mode: detailed (full review) or concise (just list what changed).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the repo-brief pipeline end-to-end."""
    args = build_arg_parser().parse_args(argv)
    cfg = load_config(args.config, lookback_days_override=args.lookback_days, mode_override=args.mode)

    if args.no_search:
        cfg.search.enable_ds_search = False
        cfg.search.enable_builtin_search = False

    send_mail = cfg.mail.enabled and not args.no_email and not args.fetch_only
    cfg.validate(need_llm=False, need_mail=send_mail)

    _log("Loaded configuration (secrets redacted): " + json.dumps(cfg.safe_summary(), ensure_ascii=False))

    cache_root = cfg.resolve_cache_dir()
    run_dir = create_run_cache_dir(cache_root)
    _log(f"Run cache directory: {run_dir}")

    # Step 1: Fetch sources (or load from local cache).
    if args.from_cache:
        _log(f"Loading fetched bundle from cache: {args.from_cache}")
        fetch_bundle = load_fetch_bundle(args.from_cache)
    else:
        _log(
            f"Fetching {len(cfg.lore.lists)} lore list(s), "
            f"{len(cfg.github.repos)} GitHub repo(s), "
            f"{len(cfg.git.repos)} git repo(s)..."
        )
        fetch_bundle = fetch_all_sources(cfg)

    raw_path, input_md_path = save_fetch_bundle(run_dir, fetch_bundle)
    input_bundle_md = input_md_path.read_text(encoding="utf-8")
    _log(
        f"Cached fetch bundle: {raw_path.name} and {input_md_path.name} "
        f"({len(input_bundle_md)} chars)."
    )

    if args.fetch_only:
        sync_latest_dir(cache_root, run_dir)
        _log("Fetch-only mode completed.")
        return 0

    releases_header = format_releases_header_markdown(fetch_bundle)
    release_review_md = ""
    llm_configured = cfg.llm_configured()

    if not llm_configured:
        _log("LLM parameters not configured; skipping release review and LLM brief generation.")
        search_bundle = SearchBundle(enabled=False, mode="llm_unconfigured")
        save_search_bundle(run_dir, search_bundle)
        brief_md = f"{releases_header}\n\n---\n\n_未配置 LLM 参数，已跳过 LLM 总结与 Release Review。_\n\n{input_bundle_md.strip()}"
        llm_model_used = ""
        llm_finish = "skipped"
        llm_usage: dict[str, Any] = {}
        llm_warnings: list[str] = []
        reasoning_text = ""
    else:
        # Optional Release Review (uses ONLY release notes).
        if cfg.release.review:
            rel_prompts = build_release_review_prompts(cfg, fetch_bundle)
            if rel_prompts is None:
                _log("Release review enabled, but no recent releases found; skipping.")
            else:
                rel_sys, rel_user = rel_prompts
                _log("Running LLM release review (release notes only)...")
                rel_resp = call_chat_completion(
                    cfg.llm,
                    system_prompt=rel_sys,
                    user_prompt=rel_user,
                    enable_builtin_search=False,
                    search_cfg=cfg.search,
                )
                if rel_resp.content.strip():
                    release_review_md = "### 🔍 Release Review\n\n" + rel_resp.content.strip()

        # Step 2: Optional 1-2 round DeepSeek Search API enrichment after fetch completes.
        if cfg.search.enable_ds_search and cfg.search.ds_api_key:
            _log(f"Running DeepSeek Search API enrichment (max_rounds={cfg.search.max_rounds})...")
            search_bundle = run_search_enrichment(cfg, fetch_bundle)
            _log(
                f"Search finished: rounds={search_bundle.rounds_executed}, "
                f"queries={len(search_bundle.queries)}, items={len(search_bundle.items)}."
            )
        else:
            reason = "disabled by config/flag" if not cfg.search.enable_ds_search else "no DS search key configured"
            _log(f"Skipping external DS Search API ({reason}).")
            search_bundle = SearchBundle(enabled=False, mode=reason)

        save_search_bundle(run_dir, search_bundle)
        search_md = format_search_context_markdown(search_bundle)

        # Step 3: Single-turn LLM analysis (no client-side tool-calling loop).
        builtin_active = _builtin_search_will_run(cfg)
        system_prompt = build_system_prompt(
            cfg,
            has_ds_search_results=bool(search_bundle.items),
            builtin_search_active=builtin_active,
        )
        user_prompt = build_user_message(
            cfg,
            fetch_bundle,
            input_bundle_md,
            search_bundle=search_bundle,
            search_markdown=search_md,
        )

        _log(
            f"Calling LLM model='{cfg.llm.model}' thinking='{cfg.llm.thinking}' "
            f"builtin_search={builtin_active} input_chars={len(system_prompt) + len(user_prompt)}..."
        )
        llm_resp = call_chat_completion(
            cfg.llm,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            enable_builtin_search=builtin_active,
            search_cfg=cfg.search,
        )
        for warn in llm_resp.warnings:
            _log(f"LLM warning: {warn}")

        body_md = llm_resp.content.strip()
        if not body_md:
            raise RuntimeError("LLM returned empty brief content.")

        top_blocks = [releases_header]
        if release_review_md:
            top_blocks.append(release_review_md)
        top_blocks.append("---\n\n" + body_md)
        brief_md = "\n\n".join(top_blocks)

        llm_model_used = llm_resp.model
        llm_finish = llm_resp.raw_finish_reason
        llm_usage = llm_resp.usage
        llm_warnings = llm_resp.warnings
        reasoning_text = llm_resp.reasoning_content

    date_tag = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    email_subject = f"{cfg.mail.subject_prefix} {cfg.general.title} ({date_tag})".strip()
    brief_html = markdown_to_html(brief_md, title=email_subject)

    save_text_artifact(run_dir, "brief.md", brief_md + "\n")
    save_text_artifact(run_dir, "brief.html", brief_html)
    if reasoning_text:
        save_text_artifact(run_dir, "reasoning.md", reasoning_text + "\n")

    meta: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "config_summary": cfg.safe_summary(),
        "llm_model": llm_model_used,
        "llm_finish_reason": llm_finish,
        "llm_usage": llm_usage,
        "llm_warnings": llm_warnings,
        "search_enabled": search_bundle.enabled,
        "search_rounds": search_bundle.rounds_executed,
        "search_items": len(search_bundle.items),
        "email_subject": email_subject,
        "mode": cfg.general.mode,
        "email_sent": False,
    }

    # Step 4: Send email via SMTP (or direct MX fallback) and optional IMAP Sent copy.
    if send_mail:
        if cfg.mail.delivery_mode == "direct_mx":
            _log(
                f"Sending email to {len(cfg.mail.to_addrs)} recipient(s) via "
                f"direct MX (from={cfg.mail.from_addr})..."
            )
        else:
            _log(
                f"Sending email to {len(cfg.mail.to_addrs)} recipient(s) via "
                f"{cfg.mail.smtp_host}:{cfg.mail.smtp_port} ({cfg.mail.smtp_security})..."
            )
        send_brief_email(
            cfg.mail,
            subject=email_subject,
            markdown_body=brief_md,
            html_body=brief_html,
        )
        meta["email_sent"] = True
        _log("Email delivered successfully.")
    else:
        _log("Email delivery skipped (--no-email / [mail].enabled=false).")

    save_json_artifact(run_dir, "meta.json", meta)
    latest_dir = sync_latest_dir(cache_root, run_dir)
    _log(f"Artifacts saved to {run_dir} and synced to {latest_dir}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
