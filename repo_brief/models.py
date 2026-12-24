# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""Dataclass models shared across fetchers, cache, search, LLM, and mailer."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class LoreEntry:
    """Single message entry parsed from a lore.kernel.org Atom feed."""

    list_name: str
    title: str
    author_name: str
    author_email: str
    updated: str
    link: str
    message_id: str
    snippet: str


@dataclass
class LoreResult:
    """Fetch result for one configured kernel mailing list slice."""

    list_name: str
    query: str
    feed_url: str = ""
    note: str = ""
    entries: list[LoreEntry] = field(default_factory=list)
    error: str = ""


@dataclass
class GitHubCommit:
    """Summary of a GitHub repository commit."""

    sha: str
    short_sha: str
    message: str
    author: str
    date: str
    url: str


@dataclass
class GitHubPR:
    """Summary of a GitHub pull request."""

    number: int
    title: str
    state: str
    merged_at: str
    updated_at: str
    author: str
    labels: list[str] = field(default_factory=list)
    body: str = ""
    url: str = ""


@dataclass
class GitHubRelease:
    """Summary of a published GitHub release."""

    tag_name: str
    name: str
    published_at: str
    url: str
    prerelease: bool = False
    body: str = ""


@dataclass
class GitHubRepoResult:
    """Fetch result for one GitHub repository."""

    repo: str
    description: str = ""
    default_branch: str = ""
    stars: int = 0
    topics: list[str] = field(default_factory=list)
    html_url: str = ""
    note: str = ""
    interest: list[str] = field(default_factory=list)
    releases: list[GitHubRelease] = field(default_factory=list)
    commits: list[GitHubCommit] = field(default_factory=list)
    prs: list[GitHubPR] = field(default_factory=list)
    auth_mode: str = "unauthenticated"
    warnings: list[str] = field(default_factory=list)
    error: str = ""


@dataclass
class GitCommit:
    """Summary of a commit fetched via shallow git clone."""

    sha: str
    short_sha: str
    author: str
    email: str
    date: str
    subject: str
    body: str = ""


@dataclass
class GitRepoResult:
    """Fetch result for one non-GitHub git repository."""

    name: str
    url: str
    branch: str = ""
    depth: int = 20
    note: str = ""
    commits: list[GitCommit] = field(default_factory=list)
    error: str = ""


@dataclass
class FetchBundle:
    """Complete snapshot of all fetched data cached prior to LLM analysis."""

    generated_at: str
    lookback_days: int
    lore_results: list[LoreResult] = field(default_factory=list)
    github_results: list[GitHubRepoResult] = field(default_factory=list)
    git_results: list[GitRepoResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize bundle to a JSON-compatible dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FetchBundle:
        """Reconstruct a FetchBundle from cached JSON data."""
        lore_results = [
            LoreResult(
                list_name=lr.get("list_name", ""),
                query=lr.get("query", ""),
                feed_url=lr.get("feed_url", ""),
                note=lr.get("note", ""),
                entries=[LoreEntry(**e) for e in lr.get("entries", [])],
                error=lr.get("error", ""),
            )
            for lr in data.get("lore_results", [])
        ]
        github_results = [
            GitHubRepoResult(
                repo=gr.get("repo", ""),
                description=gr.get("description", ""),
                default_branch=gr.get("default_branch", ""),
                stars=int(gr.get("stars", 0)),
                topics=list(gr.get("topics", [])),
                html_url=gr.get("html_url", ""),
                note=gr.get("note", ""),
                interest=list(gr.get("interest", [])),
                releases=[GitHubRelease(**r) for r in gr.get("releases", [])],
                commits=[GitHubCommit(**c) for c in gr.get("commits", [])],
                prs=[GitHubPR(**p) for p in gr.get("prs", [])],
                auth_mode=gr.get("auth_mode", "unauthenticated"),
                warnings=list(gr.get("warnings", [])),
                error=gr.get("error", ""),
            )
            for gr in data.get("github_results", [])
        ]
        git_results = [
            GitRepoResult(
                name=gr.get("name", ""),
                url=gr.get("url", ""),
                branch=gr.get("branch", ""),
                depth=int(gr.get("depth", 20)),
                note=gr.get("note", ""),
                commits=[GitCommit(**c) for c in gr.get("commits", [])],
                error=gr.get("error", ""),
            )
            for gr in data.get("git_results", [])
        ]
        return cls(
            generated_at=data.get("generated_at", ""),
            lookback_days=int(data.get("lookback_days", 1)),
            lore_results=lore_results,
            github_results=github_results,
            git_results=git_results,
        )


@dataclass
class SearchItem:
    """Single result item returned by DeepSeek Search API."""

    query: str
    title: str
    url: str
    snippet: str = ""
    summary: str = ""
    rerank_score: float = 0.0


@dataclass
class SearchBundle:
    """Result of the optional 1-2 round web search enrichment phase."""

    enabled: bool = False
    mode: str = "disabled"
    rounds_executed: int = 0
    queries: list[str] = field(default_factory=list)
    items: list[SearchItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize search bundle to a JSON-compatible dictionary."""
        return asdict(self)


@dataclass
class LLMResponse:
    """Normalized response from a single OpenAI-compatible chat completion call."""

    content: str
    reasoning_content: str = ""
    model: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    raw_finish_reason: str = ""
    warnings: list[str] = field(default_factory=list)
