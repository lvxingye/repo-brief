# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""TOML configuration loader and environment variable resolver."""

from __future__ import annotations

import os
import socket
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


def is_deepseek_endpoint(base_url: str) -> bool:
    """Return True if the configured LLM base URL points to DeepSeek API."""
    if not base_url:
        return False
    parsed = urlparse(base_url if "://" in base_url else f"https://{base_url}")
    host = (parsed.hostname or "").lower()
    return host == "deepseek.com" or host.endswith(".deepseek.com")


def _env_first(*names: str, default: str = "") -> str:
    """Return the first non-empty environment variable value among names."""
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return default


def _split_csv(value: str) -> list[str]:
    """Split a comma-separated string into stripped non-empty items."""
    return [item.strip() for item in value.split(",") if item.strip()]


def _local_hostname() -> str:
    """Return the local machine hostname for fallback sender construction."""
    return socket.gethostname().strip() or "localhost"


@dataclass
class GeneralConfig:
    title: str = "Repository & Kernel Mailing List Brief"
    lookback_days: int = 1
    cache_dir: str = ".cache/repo-brief"
    language: str = "zh-CN"
    max_workers: int = 4
    http_timeout: int = 30
    mode: str = "detailed"  # "detailed" | "concise"


@dataclass
class GitConfig:
    default_depth: int = 20
    clone_timeout: int = 60
    repos: list[GitRepoConfig] = field(default_factory=list)


@dataclass
class GitRepoConfig:
    name: str
    url: str
    branch: str = ""
    depth: int | None = None
    note: str = ""


@dataclass
class LoreListConfig:
    name: str
    query: str = ""
    since_days: int | None = None
    exclude_replies: bool = False
    max_entries: int = 40
    max_content_chars: int = 1000
    note: str = ""


@dataclass
class LoreConfig:
    base_url: str = "https://lore.kernel.org"
    lists: list[LoreListConfig] = field(default_factory=list)


@dataclass
class GitHubRepoConfig:
    repo: str
    branch: str = ""
    fetch_commits: bool = True
    max_commits: int = 20
    fetch_prs: bool = True
    max_prs: int = 15
    pr_state: str = "all"
    since_days: int | None = None
    max_body_chars: int = 800
    note: str = ""
    # What to watch, in order: "releases", "commits", "prs".
    interest: list[str] = field(default_factory=lambda: ["releases", "commits", "prs"])
    max_releases: int = 5
    max_release_notes_chars: int = 3000


_INTEREST_ALIASES = {
    "release": "releases",
    "releases": "releases",
    "commit": "commits",
    "commits": "commits",
    "pr": "prs",
    "prs": "prs",
    "pull": "prs",
    "pulls": "prs",
    "pull_requests": "prs",
}


def normalize_interest(values: list[Any]) -> list[str]:
    """Normalize interest names and order them as releases -> commits -> prs."""
    picked: set[str] = set()
    for raw in values:
        key = _INTEREST_ALIASES.get(str(raw).strip().lower())
        if not key:
            raise ValueError(f"Unknown interest '{raw}' (use releases, commits, prs)")
        picked.add(key)
    return [name for name in ("releases", "commits", "prs") if name in picked]


@dataclass
class ReleaseConfig:
    # When true (and LLM is configured), recent release notes are sent to the LLM for review.
    review: bool = False


@dataclass
class GitHubConfig:
    api_base: str = "https://api.github.com"
    token: str = ""
    repos: list[GitHubRepoConfig] = field(default_factory=list)


@dataclass
class LLMConfig:
    base_url: str = ""
    api_key: str = ""
    model: str = "deepseek-flash"
    thinking: str = "medium"
    max_tokens: int | None = None
    timeout: int = 300
    stream: bool = True
    progress_every: int = 100
    extra_body: dict[str, Any] = field(default_factory=dict)


@dataclass
class SearchConfig:
    enable_ds_search: bool = True
    enable_builtin_search: bool = True
    max_rounds: int = 2
    max_queries_per_round: int = 4
    results_per_query: int = 5
    ds_search_url: str = "https://api.deepseek.com/v1/tools/search"
    ds_api_key: str = ""
    ds_key_source: str = "none"  # "env" | "inherited_from_llm" | "none"
    extra_queries: list[str] = field(default_factory=list)
    builtin_tool_type: str = "auto"
    builtin_extra_body: dict[str, Any] = field(default_factory=dict)
    planner_model: str = ""


@dataclass
class PromptConfig:
    system_override: str = ""
    user_custom: str = ""
    user_custom_file: str = ""
    task_lead_in: str = ""


@dataclass
class MailIMAPConfig:
    enabled: bool = False
    host: str = ""
    port: int = 993
    sent_folder: str = "Sent"


@dataclass
class MailConfig:
    enabled: bool = True
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_security: str = "ssl"  # "ssl" | "starttls" | "none"
    username: str = ""
    password_env: str = "MAIL_PASS"
    password: str = ""
    from_addr: str = ""
    from_name: str = "Repo Brief"
    to_addrs: list[str] = field(default_factory=list)
    subject_prefix: str = "[Repo Brief]"
    timeout: int = 30
    delivery_mode: str = "smtp"  # "smtp" | "direct_mx"
    using_local_fallback: bool = False
    imap: MailIMAPConfig = field(default_factory=MailIMAPConfig)


@dataclass
class Config:
    """Complete runtime configuration combining TOML values and env secrets."""

    config_path: Path
    general: GeneralConfig = field(default_factory=GeneralConfig)
    lore: LoreConfig = field(default_factory=LoreConfig)
    github: GitHubConfig = field(default_factory=GitHubConfig)
    git: GitConfig = field(default_factory=GitConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    search: SearchConfig = field(default_factory=SearchConfig)
    prompt: PromptConfig = field(default_factory=PromptConfig)
    mail: MailConfig = field(default_factory=MailConfig)
    release: ReleaseConfig = field(default_factory=ReleaseConfig)

    def llm_configured(self) -> bool:
        """Return True when the LLM endpoint, API key, and model are all set."""
        return bool(self.llm.base_url and self.llm.api_key and self.llm.model)

    def resolve_cache_dir(self) -> Path:
        """Resolve cache directory relative to the config file when not absolute."""
        raw = Path(self.general.cache_dir)
        if raw.is_absolute():
            return raw
        return (self.config_path.parent / raw).resolve()

    def resolved_user_custom_prompt(self) -> str:
        """Return combined user custom prompt text from inline TOML and optional file."""
        parts: list[str] = []
        if self.prompt.user_custom.strip():
            parts.append(self.prompt.user_custom.strip())
        if self.prompt.user_custom_file.strip():
            custom_path = Path(self.prompt.user_custom_file)
            if not custom_path.is_absolute():
                custom_path = (self.config_path.parent / custom_path).resolve()
            if custom_path.is_file():
                text = custom_path.read_text(encoding="utf-8").strip()
                if text:
                    parts.append(text)
        return "\n\n".join(parts)

    def safe_summary(self) -> dict[str, Any]:
        """Return a secret-free summary dictionary safe for stdout/logs/meta.json."""
        return {
            "config_path": str(self.config_path),
            "title": self.general.title,
            "lookback_days": self.general.lookback_days,
            "mode": self.general.mode,
            "language": self.general.language,
            "cache_dir": str(self.resolve_cache_dir()),
            "lore_lists": len(self.lore.lists),
            "github_repos": len(self.github.repos),
            "github_token_set": bool(self.github.token),
            "git_repos": len(self.git.repos),
            "git_default_depth": self.git.default_depth,
            "llm_base_url": self.llm.base_url,
            "llm_model": self.llm.model,
            "llm_thinking": self.llm.thinking,
            "llm_api_key_set": bool(self.llm.api_key),
            "search_enable_ds": self.search.enable_ds_search,
            "search_enable_builtin": self.search.enable_builtin_search,
            "search_max_rounds": self.search.max_rounds,
            "search_ds_key_set": bool(self.search.ds_api_key),
            "search_ds_key_source": self.search.ds_key_source,
            "release_review": self.release.review,
            "llm_configured": self.llm_configured(),
            "mail_enabled": self.mail.enabled,
            "mail_smtp_host": self.mail.smtp_host,
            "mail_smtp_port": self.mail.smtp_port,
            "mail_smtp_security": self.mail.smtp_security,
            "mail_username": self.mail.username,
            "mail_from": self.mail.from_addr,
            "mail_delivery_mode": self.mail.delivery_mode,
            "mail_using_local_fallback": self.mail.using_local_fallback,
            "mail_password_set": bool(self.mail.password),
            "mail_to_count": len(self.mail.to_addrs),
        }

    def validate(self, *, need_llm: bool = True, need_mail: bool = True) -> None:
        """Validate essential non-secret and secret settings before running."""
        if self.general.lookback_days < 0:
            raise ValueError("general.lookback_days must be >= 0")
        if self.general.mode not in {"detailed", "concise"}:
            raise ValueError("general.mode must be 'detailed' or 'concise'")
        if self.git.default_depth < 1:
            raise ValueError("git.default_depth must be >= 1")
        if need_llm:
            if not self.llm.base_url:
                raise ValueError("LLM endpoint is missing (set LLM_BASE_URL or [llm].base_url)")
            if not self.llm.api_key:
                raise ValueError("LLM API key is missing (set LLM_API_KEY or OPENAI_API_KEY)")
            if not self.llm.model:
                raise ValueError("LLM model is missing (set LLM_MODEL or [llm].model)")
        if need_mail and self.mail.enabled:
            if not self.mail.from_addr:
                raise ValueError("Mail from_addr/username is missing")
            if not self.mail.to_addrs:
                raise ValueError("Mail recipients are missing (set [mail].to_addrs or MAIL_TO)")
            if self.mail.delivery_mode == "smtp":
                if not self.mail.smtp_host:
                    raise ValueError("Mail SMTP host is missing (set [mail].smtp_host or MAIL_SMTP_HOST)")
                if self.mail.smtp_security not in {"ssl", "starttls", "none"}:
                    raise ValueError("mail.smtp_security must be 'ssl', 'starttls', or 'none'")


def load_config(
    config_path: str | Path,
    *,
    lookback_days_override: int | None = None,
    mode_override: str | None = None,
) -> Config:
    """Load configuration from a TOML file and overlay environment variables."""
    path = Path(config_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Configuration file not found: {path}")

    with path.open("rb") as fh:
        raw: dict[str, Any] = tomllib.load(fh)

    g_raw = raw.get("general", {})
    general = GeneralConfig(
        title=str(g_raw.get("title", GeneralConfig.title)),
        lookback_days=int(
            lookback_days_override
            if lookback_days_override is not None
            else g_raw.get("lookback_days", GeneralConfig.lookback_days)
        ),
        cache_dir=str(g_raw.get("cache_dir", GeneralConfig.cache_dir)),
        language=str(g_raw.get("language", GeneralConfig.language)),
        max_workers=max(1, int(g_raw.get("max_workers", GeneralConfig.max_workers))),
        http_timeout=max(5, int(g_raw.get("http_timeout", GeneralConfig.http_timeout))),
        mode=str(mode_override or g_raw.get("mode", GeneralConfig.mode)).strip().lower(),
    )

    lore_raw = raw.get("lore", {})
    lore_lists = [
        LoreListConfig(
            name=str(item["name"]).strip().strip("/"),
            query=str(item.get("query", "")).strip(),
            since_days=int(item["since_days"]) if item.get("since_days") is not None else None,
            exclude_replies=bool(item.get("exclude_replies", False)),
            max_entries=max(1, int(item.get("max_entries", 40))),
            max_content_chars=max(100, int(item.get("max_content_chars", 1000))),
            note=str(item.get("note", "")).strip(),
        )
        for item in lore_raw.get("lists", [])
    ]
    lore = LoreConfig(
        base_url=str(lore_raw.get("base_url", LoreConfig.base_url)).rstrip("/"),
        lists=lore_lists,
    )

    gh_raw = raw.get("github", {})
    gh_repos = [
        GitHubRepoConfig(
            repo=str(item["repo"]).strip().strip("/"),
            branch=str(item.get("branch", "")).strip(),
            fetch_commits=bool(item.get("fetch_commits", True)),
            max_commits=max(1, int(item.get("max_commits", 20))),
            fetch_prs=bool(item.get("fetch_prs", True)),
            max_prs=max(1, int(item.get("max_prs", 15))),
            pr_state=str(item.get("pr_state", "all")).strip(),
            since_days=int(item["since_days"]) if item.get("since_days") is not None else None,
            max_body_chars=max(100, int(item.get("max_body_chars", 800))),
            note=str(item.get("note", "")).strip(),
            interest=(
                normalize_interest(list(item["interest"]))
                if "interest" in item
                else ["releases"]
                + (["commits"] if item.get("fetch_commits", True) else [])
                + (["prs"] if item.get("fetch_prs", True) else [])
            ),
            max_releases=max(1, int(item.get("max_releases", 5))),
            max_release_notes_chars=max(200, int(item.get("max_release_notes_chars", 3000))),
        )
        for item in gh_raw.get("repos", [])
    ]
    github = GitHubConfig(
        api_base=str(gh_raw.get("api_base", GitHubConfig.api_base)).rstrip("/"),
        token=_env_first("GITHUB_TOKEN", "GH_TOKEN"),
        repos=gh_repos,
    )

    git_raw = raw.get("git", {})
    git_default_depth = max(1, int(git_raw.get("default_depth", GitConfig.default_depth)))
    git_repos = [
        GitRepoConfig(
            name=str(item.get("name") or item["url"]).strip(),
            url=str(item["url"]).strip(),
            branch=str(item.get("branch", "")).strip(),
            depth=int(item["depth"]) if item.get("depth") is not None else None,
            note=str(item.get("note", "")).strip(),
        )
        for item in git_raw.get("repos", [])
    ]
    git_cfg = GitConfig(
        default_depth=git_default_depth,
        clone_timeout=max(10, int(git_raw.get("clone_timeout", GitConfig.clone_timeout))),
        repos=git_repos,
    )

    llm_raw = raw.get("llm", {})
    llm_base_url = _env_first("LLM_BASE_URL", "OPENAI_BASE_URL", default=str(llm_raw.get("base_url", "")).strip())
    llm_api_key = _env_first("LLM_API_KEY", "OPENAI_API_KEY")
    llm_model = _env_first("LLM_MODEL", default=str(llm_raw.get("model", LLMConfig.model)).strip())
    llm_thinking = _env_first("LLM_THINKING", default=str(llm_raw.get("thinking", "medium")).strip()).lower()
    if not llm_thinking:
        llm_thinking = "medium"
    llm = LLMConfig(
        base_url=llm_base_url.rstrip("/"),
        api_key=llm_api_key,
        model=llm_model,
        thinking=llm_thinking,
        max_tokens=int(llm_raw["max_tokens"]) if llm_raw.get("max_tokens") is not None else None,
        timeout=max(30, int(llm_raw.get("timeout", LLMConfig.timeout))),
        stream=bool(llm_raw.get("stream", True)),
        progress_every=max(1, int(llm_raw.get("progress_every", 100))),
        extra_body=dict(llm_raw.get("extra_body", {})),
    )

    s_raw = raw.get("search", {})
    ds_api_key = _env_first("DS_API_KEY", "DEEPSEEK_API_KEY")
    ds_key_source = "env" if ds_api_key else "none"
    # Automatically inherit LLM API key when LLM endpoint points to DeepSeek.
    if not ds_api_key and llm.api_key and is_deepseek_endpoint(llm.base_url):
        ds_api_key = llm.api_key
        ds_key_source = "inherited_from_llm"

    max_rounds = int(s_raw.get("max_rounds", 2))
    max_rounds = max(1, min(2, max_rounds))
    search_cfg = SearchConfig(
        enable_ds_search=bool(s_raw.get("enable_ds_search", True)),
        enable_builtin_search=bool(s_raw.get("enable_builtin_search", True)),
        max_rounds=max_rounds,
        max_queries_per_round=max(1, min(8, int(s_raw.get("max_queries_per_round", 4)))),
        results_per_query=max(1, min(20, int(s_raw.get("results_per_query", 5)))),
        ds_search_url=str(s_raw.get("ds_search_url", SearchConfig.ds_search_url)).strip(),
        ds_api_key=ds_api_key,
        ds_key_source=ds_key_source,
        extra_queries=[str(q).strip() for q in s_raw.get("extra_queries", []) if str(q).strip()],
        builtin_tool_type=str(s_raw.get("builtin_tool_type", "auto")).strip(),
        builtin_extra_body=dict(s_raw.get("builtin_extra_body", {})),
        planner_model=str(s_raw.get("planner_model", "")).strip(),
    )

    p_raw = raw.get("prompt", {})
    prompt_cfg = PromptConfig(
        system_override=str(p_raw.get("system_override", "")),
        user_custom=str(p_raw.get("user_custom", "")),
        user_custom_file=str(p_raw.get("user_custom_file", "")),
        task_lead_in=str(p_raw.get("task_lead_in", "")),
    )

    m_raw = raw.get("mail", {})
    imap_raw = m_raw.get("imap", {})
    password_env = str(m_raw.get("password_env", "MAIL_PASS")).strip() or "MAIL_PASS"
    mail_password = _env_first(password_env, "MAIL_PASSWORD", "MAIL_PASS")
    mail_username = _env_first("MAIL_USERNAME", "MAIL_USER", default=str(m_raw.get("username", "")).strip())
    mail_from = _env_first("MAIL_FROM", default=str(m_raw.get("from_addr", "")).strip()) or mail_username
    using_local_fallback = False
    if not mail_from:
        mail_from = f"brief@{_local_hostname()}"
        using_local_fallback = True
    mail_smtp_host = _env_first("MAIL_SMTP_HOST", default=str(m_raw.get("smtp_host", "")).strip())
    delivery_mode = "smtp" if mail_smtp_host else "direct_mx"
    mail_to_env = _env_first("MAIL_TO")
    mail_to = _split_csv(mail_to_env) if mail_to_env else [str(a).strip() for a in m_raw.get("to_addrs", []) if str(a).strip()]
    smtp_port_env = _env_first("MAIL_SMTP_PORT")
    smtp_port = int(smtp_port_env) if smtp_port_env else int(m_raw.get("smtp_port", 465))
    mail_cfg = MailConfig(
        enabled=bool(m_raw.get("enabled", True)),
        smtp_host=mail_smtp_host,
        smtp_port=smtp_port,
        smtp_security=_env_first(
            "MAIL_SMTP_SECURITY", default=str(m_raw.get("smtp_security", "ssl")).strip()
        ).lower(),
        username=mail_username,
        password_env=password_env,
        password=mail_password,
        from_addr=mail_from,
        from_name=_env_first("MAIL_FROM_NAME", default=str(m_raw.get("from_name", "Repo Brief")).strip()),
        to_addrs=mail_to,
        subject_prefix=str(m_raw.get("subject_prefix", "[Repo Brief]")).strip(),
        timeout=max(10, int(m_raw.get("timeout", 30))),
        delivery_mode=delivery_mode,
        using_local_fallback=using_local_fallback,
        imap=MailIMAPConfig(
            enabled=bool(imap_raw.get("enabled", False)),
            host=str(imap_raw.get("host", "")).strip(),
            port=int(imap_raw.get("port", 993)),
            sent_folder=str(imap_raw.get("sent_folder", "Sent")).strip(),
        ),
    )

    return Config(
        config_path=path,
        general=general,
        lore=lore,
        github=github,
        git=git_cfg,
        llm=llm,
        search=search_cfg,
        prompt=prompt_cfg,
        release=ReleaseConfig(review=bool(raw.get("release", {}).get("review", False))),
        mail=mail_cfg,
    )
