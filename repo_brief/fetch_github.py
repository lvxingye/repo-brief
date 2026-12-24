# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""Fetcher for GitHub repositories via REST API with automatic token fallback."""

from __future__ import annotations

import json
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

from .config import GitHubRepoConfig
from .http_utils import HTTPErrorInfo, http_request
from .models import GitHubCommit, GitHubPR, GitHubRelease, GitHubRepoResult


def _truncate(text: str | None, limit: int) -> str:
    """Trim whitespace and cap text length for compact brief inputs."""
    if not text:
        return ""
    cleaned = text.strip()
    if len(cleaned) > limit:
        return cleaned[:limit].rstrip() + "..."
    return cleaned


def _parse_iso_dt(value: str) -> datetime | None:
    """Parse an ISO-8601 timestamp returned by GitHub REST API."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _github_get_json(
    url: str,
    *,
    token: str,
    use_auth: bool,
    timeout: int,
) -> tuple[Any, bool, str]:
    """GET JSON from GitHub REST API, falling back to unauthenticated on 401/403.

    Returns ``(parsed_json, still_use_auth, warning_message)``.
    The token value is never included in warning messages or exceptions.
    """
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "repo-brief/0.1",
    }
    if use_auth and token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        _, _, body = http_request(url, headers=headers, timeout=timeout)
        return json.loads(body.decode("utf-8")), use_auth, ""
    except HTTPErrorInfo as exc:
        if use_auth and token and exc.status in {401, 403}:
            warning = (
                f"GitHub API returned HTTP {exc.status} with token; "
                "falling back to unauthenticated request."
            )
            headers.pop("Authorization", None)
            _, _, body = http_request(url, headers=headers, timeout=timeout)
            return json.loads(body.decode("utf-8")), False, warning
        raise


def fetch_github_repo(
    api_base: str,
    cfg: GitHubRepoConfig,
    *,
    token: str,
    default_lookback_days: int,
    timeout: int = 30,
) -> GitHubRepoResult:
    """Fetch repository metadata, recent commits, and PRs from GitHub REST API."""
    since_days = cfg.since_days if cfg.since_days is not None else default_lookback_days
    now = datetime.now(timezone.utc)
    since_dt = now - timedelta(days=max(0, since_days))
    since_iso = since_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    use_auth = bool(token)
    auth_mode = "token" if use_auth else "unauthenticated"
    result = GitHubRepoResult(
        repo=cfg.repo,
        note=cfg.note,
        interest=list(cfg.interest),
        auth_mode=auth_mode,
    )

    repo_url = f"{api_base.rstrip('/')}/repos/{cfg.repo}"
    try:
        meta, use_auth, warn = _github_get_json(repo_url, token=token, use_auth=use_auth, timeout=timeout)
        if warn:
            result.warnings.append(warn)
            result.auth_mode = "fallback_unauthenticated"
        result.description = _truncate(meta.get("description"), 500)
        result.default_branch = str(meta.get("default_branch", ""))
        result.stars = int(meta.get("stargazers_count", 0))
        result.topics = list(meta.get("topics") or [])
        result.html_url = str(meta.get("html_url", f"https://github.com/{cfg.repo}"))
    except Exception as exc:
        result.error = f"Failed to fetch GitHub repo metadata for '{cfg.repo}': {exc}"
        return result

    target_branch = cfg.branch or result.default_branch
    want_releases = "releases" in cfg.interest
    want_commits = "commits" in cfg.interest and cfg.fetch_commits
    want_prs = "prs" in cfg.interest and cfg.fetch_prs

    if want_releases:
        rel_params = urllib.parse.urlencode({"per_page": str(cfg.max_releases)})
        rel_url = f"{repo_url}/releases?{rel_params}"
        try:
            rel_data, use_auth, warn = _github_get_json(
                rel_url, token=token, use_auth=use_auth, timeout=timeout
            )
            if warn:
                result.warnings.append(warn)
                result.auth_mode = "fallback_unauthenticated"
            if isinstance(rel_data, list):
                for item in rel_data:
                    if item.get("draft"):
                        continue
                    pub_str = str(item.get("published_at") or item.get("created_at") or "")
                    pub_dt = _parse_iso_dt(pub_str)
                    if since_days > 0 and pub_dt is not None and pub_dt < since_dt:
                        continue
                    result.releases.append(
                        GitHubRelease(
                            tag_name=str(item.get("tag_name", "")).strip(),
                            name=str(item.get("name") or item.get("tag_name") or "").strip(),
                            published_at=pub_str,
                            url=str(item.get("html_url", "")),
                            prerelease=bool(item.get("prerelease", False)),
                            body=_truncate(item.get("body"), cfg.max_release_notes_chars),
                        )
                    )
                    if len(result.releases) >= cfg.max_releases:
                        break
        except Exception as exc:
            result.warnings.append(f"Releases fetch failed for '{cfg.repo}': {exc}")

    if want_commits:
        params: dict[str, str] = {"per_page": str(cfg.max_commits)}
        if since_days > 0:
            params["since"] = since_iso
        if target_branch:
            params["sha"] = target_branch
        commits_url = f"{repo_url}/commits?{urllib.parse.urlencode(params)}"
        try:
            commits_data, use_auth, warn = _github_get_json(
                commits_url, token=token, use_auth=use_auth, timeout=timeout
            )
            if warn:
                result.warnings.append(warn)
                result.auth_mode = "fallback_unauthenticated"
            if isinstance(commits_data, list):
                for item in commits_data[: cfg.max_commits]:
                    sha = str(item.get("sha", ""))
                    commit_obj = item.get("commit") or {}
                    author_obj = commit_obj.get("author") or {}
                    gh_author = (item.get("author") or {}).get("login")
                    author_name = str(author_obj.get("name") or gh_author or "unknown")
                    result.commits.append(
                        GitHubCommit(
                            sha=sha,
                            short_sha=sha[:12],
                            message=_truncate(commit_obj.get("message"), cfg.max_body_chars),
                            author=author_name,
                            date=str(author_obj.get("date", "")),
                            url=str(item.get("html_url", "")),
                        )
                    )
        except Exception as exc:
            result.warnings.append(f"Commits fetch failed for '{cfg.repo}': {exc}")

    if want_prs:
        pr_params = urllib.parse.urlencode(
            {
                "state": cfg.pr_state,
                "sort": "updated",
                "direction": "desc",
                "per_page": str(cfg.max_prs),
            }
        )
        prs_url = f"{repo_url}/pulls?{pr_params}"
        try:
            prs_data, use_auth, warn = _github_get_json(
                prs_url, token=token, use_auth=use_auth, timeout=timeout
            )
            if warn:
                result.warnings.append(warn)
                result.auth_mode = "fallback_unauthenticated"
            if isinstance(prs_data, list):
                for item in prs_data:
                    updated_str = str(item.get("updated_at", ""))
                    updated_dt = _parse_iso_dt(updated_str)
                    if since_days > 0 and updated_dt is not None and updated_dt < since_dt:
                        # Results are sorted by updated desc; older entries can be skipped.
                        continue
                    labels = [str(lbl.get("name", "")) for lbl in (item.get("labels") or []) if lbl.get("name")]
                    user_login = str((item.get("user") or {}).get("login", "unknown"))
                    merged_at = str(item.get("merged_at") or "")
                    state = "merged" if merged_at else str(item.get("state", ""))
                    result.prs.append(
                        GitHubPR(
                            number=int(item.get("number", 0)),
                            title=str(item.get("title", "")).strip(),
                            state=state,
                            merged_at=merged_at,
                            updated_at=updated_str,
                            author=user_login,
                            labels=labels,
                            body=_truncate(item.get("body"), cfg.max_body_chars),
                            url=str(item.get("html_url", "")),
                        )
                    )
                    if len(result.prs) >= cfg.max_prs:
                        break
        except Exception as exc:
            result.warnings.append(f"PRs fetch failed for '{cfg.repo}': {exc}")

    return result
