# agents.md — Coding & Maintenance Guide for `repo-brief`

This document is for AI coding agents and human contributors working in this repository.

## Design Philosophy
- **Pure Python 3.11+ standard library only.** Do not add third-party runtime dependencies or agent frameworks (uses `tomllib`, `urllib.request`, `smtplib`, `imaplib`, `email`, `xml.etree.ElementTree`, `html.parser`, `subprocess`, `dataclasses`, `concurrent.futures`).
- **Fixed, deterministic pipeline** — no client-side tool-calling loops:
  1. Fetch Linux kernel mailing lists (`lore.kernel.org` Atom API), GitHub repos (REST API with automatic unauthenticated fallback on HTTP 401/403), and non-GitHub git repos (shallow bare `git clone --depth <N>`).
  2. Cache fetched results locally (`fetched_raw.json` and `input_bundle.md`).
  3. Optional 1–2 round external enrichment using DeepSeek Search API (`POST /v1/tools/search`) when a search key is available.
  4. Single-turn OpenAI-compatible Chat Completions call (system prompt + search availability notice + user custom prompt; user task lead-in + fetched cache + injected search context), optionally with server-side vendor built-in search (`deepseek_web_search` on DeepSeek endpoints).
  5. Deliver the brief: GitHub Issue comment + Release `.md`/`.html` assets + Server酱 WeChat push (Actions), or multipart plain-text/HTML email via SMTP (local).
- Two summary modes: `detailed` (full review, default) and `concise` (just list what changed); select via `[general].mode` or `--mode`.
- Streaming LLM output prints `received N tokens in T seconds.` every `[llm].progress_every` tokens (default 100).

## Mandatory Python File Header
Every `.py` file in this repository MUST start (immediately after an optional `#!/usr/bin/env python3`) with:
```python
# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.
```

## Directory Layout
```text
.
├── agents.md                     # This guide (exact lowercase name at repo root)
├── main.py                       # CLI entry point
├── config.example.toml           # Sample TOML configuration (copy to config.toml)
├── README.md                     # User documentation
├── .github/workflows/
│   ├── daily-concise.yml         # Daily concise brief -> Issue #2 -> Server酱
│   └── weekly-detailed.yml       # Weekly detailed brief -> Issue #1 -> Server酱
└── repo_brief/
    ├── __init__.py               # Package version & exports
    ├── models.py                 # Dataclasses & JSON serialization
    ├── http_utils.py             # Shared urllib helper (gzip, retry, secret-safe errors)
    ├── config.py                 # TOML loader + env var overrides + DS key inheritance
    ├── fetch_lore.py             # lore.kernel.org public-inbox Atom fetcher
    ├── fetch_github.py           # GitHub REST API fetcher with token 401/403 fallback
    ├── fetch_git.py              # Non-GitHub shallow bare git fetcher
    ├── cache.py                  # Run cache & latest snapshot read/write
    ├── prompts.py                # System/user prompt builder & search directive injection
    ├── llm.py                    # Single-turn OpenAI-compatible client (streaming progress, thinking, built-in search)
    ├── search.py                 # 1–2 round DeepSeek Search API enrichment
    ├── mailer.py                 # Pure-Python Markdown->HTML converter & SMTP/IMAP sender
    ├── publish_issue.py          # Issue comment, Release .md/.html assets, Server酱 body & Actions outputs
    ├── serverchan.py             # Minimal Server酱 WeChat push client (local CLI)
    └── cli.py                    # Pipeline orchestration & CLI flags
```

## Configuration & Environment Variables
All non-sensitive parameters belong in TOML (`config.toml`). Secrets MUST come from environment variables:

| Env Var | Purpose | Fallback / Notes |
| --- | --- | --- |
| `LLM_BASE_URL` | OpenAI-compatible endpoint base URL | `OPENAI_BASE_URL`, then `[llm].base_url` |
| `LLM_API_KEY` | LLM API key | `OPENAI_API_KEY` |
| `LLM_MODEL` | Model name override | `[llm].model` |
| `LLM_THINKING` | Thinking intensity (`disabled`/`none`/`low`/`medium`/`high`/`max`) | Defaults to `medium` |
| `DS_API_KEY` | DeepSeek Search API key | `DEEPSEEK_API_KEY`; auto-inherits `LLM_API_KEY` when `LLM_BASE_URL` is `deepseek.com` |
| `GITHUB_TOKEN` | GitHub REST API token | `GH_TOKEN`; falls back to unauthenticated on HTTP 401/403 |
| `MAIL_PASS` | SMTP/IMAP password | Configurable via `[mail].password_env`, then `MAIL_PASSWORD`, then `MAIL_PASS` |
| `MAIL_USERNAME` | SMTP username override | `MAIL_USER`, then `[mail].username`; if sender unset, falls back to `brief@<hostname>` |
| `MAIL_SMTP_HOST` / `MAIL_SMTP_PORT` / `MAIL_SMTP_SECURITY` | SMTP server overrides | TOML `[mail]`; if `smtp_host` unset, falls back to direct MX port 25 delivery |
| `MAIL_FROM` / `MAIL_FROM_NAME` / `MAIL_TO` | Sender & comma-separated recipients | TOML `[mail]`; `MAIL_FROM` defaults to `MAIL_USERNAME`, then `brief@<hostname>` |
| `SERVERCHAN_SENDKEY` | Server酱 SendKey for WeChat push | Env var or local `.env` (gitignored); Actions secret of the same name |

## Security Rules (Strict)
- **NEVER** print, log, echo, commit, or write to cache/artifacts any secret value (`MAIL_PASS`, `MAIL_PASSWORD`, `LLM_API_KEY`, `DS_API_KEY`, `GITHUB_TOKEN`, `SERVERCHAN_SENDKEY`). The Server酱 endpoint URL contains the SendKey, so never print it or use `curl -v`.
- Always use `Config.safe_summary()` when logging configuration.
- Keep local verification data, credentials, and caches outside the committed source tree (`.cache/`, `config.toml`, `keys`, `mail.txt`, `.env`, `*.env` are gitignored).
- Never include authorization headers in HTTP error messages.

## Common Commands
```bash
# Fetch and cache only (no LLM, no email)
python3 main.py --config config.toml --fetch-only

# Full dry run (skip email)
python3 main.py --config config.toml --dry-run

# Re-run analysis from cached fetch bundle
python3 main.py --config config.toml --from-cache .cache/repo-brief/latest/fetched_raw.json --dry-run

# Disable search explicitly
python3 main.py --config config.toml --no-search --dry-run

# Concise one-day digest
python3 main.py --config config.toml --mode concise --lookback-days 1 --dry-run

# Send a Server酱 push (reads SERVERCHAN_SENDKEY from env or .env)
python3 -m repo_brief.serverchan --title "test" --desp "hello"
```

## GitHub Actions Notes
- Only two workflows exist: `daily-concise.yml` (daily, `--mode concise`, lookback 1, search off on schedule, Issue #2) and `weekly-detailed.yml` (Monday, `--mode detailed`, lookback 7, Issue #1). Both use `actions/checkout@v6` (SHA-256 compatible).
- Each run: `main.py --no-email` -> upload Artifact -> `repo_brief.publish_issue` (comment + Release assets, writes `notify_title`/`notify_file`/`comment_url`/`md_url` to `$GITHUB_OUTPUT`) -> `curl` to Server酱 with `desp@<notify_file>`.
- Never reference `secrets.*` inside `if:`; check secret presence inside the step script instead.
- The built-in Python SMTP mailer remains available for local runs.
