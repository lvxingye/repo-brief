# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""Local cache writer/reader for fetched bundles, search results, and generated briefs."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import FetchBundle, SearchBundle


def create_run_cache_dir(cache_root: Path) -> Path:
    """Create a timestamped cache directory for the current run."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_dir = cache_root / stamp
    counter = 1
    while run_dir.exists():
        run_dir = cache_root / f"{stamp}-{counter}"
        counter += 1
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def sync_latest_dir(cache_root: Path, run_dir: Path) -> Path:
    """Copy run_dir contents into cache_root/latest without relying on symlinks."""
    latest_dir = cache_root / "latest"
    if latest_dir.exists():
        shutil.rmtree(latest_dir)
    shutil.copytree(run_dir, latest_dir)
    return latest_dir


def format_fetch_bundle_markdown(bundle: FetchBundle) -> str:
    """Render fetched mailing lists, GitHub repos, and git repos into readable Markdown."""
    lines: list[str] = [
        "# Fetched Input Bundle",
        f"- Generated at (UTC): {bundle.generated_at}",
        f"- Lookback window: {bundle.lookback_days} day(s)",
        "",
    ]

    if bundle.lore_results:
        lines.append("## 1. Linux Kernel Mailing Lists (lore.kernel.org)")
        lines.append("")
        for lr in bundle.lore_results:
            lines.append(f"### List: `{lr.list_name}`")
            if lr.note:
                lines.append(f"- Note: {lr.note}")
            if lr.query:
                lines.append(f"- Query: `{lr.query}`")
            if lr.error:
                lines.append(f"- ERROR: {lr.error}")
                lines.append("")
                continue
            lines.append(f"- Messages fetched: {len(lr.entries)}")
            lines.append("")
            for entry in lr.entries:
                author = f"{entry.author_name} <{entry.author_email}>" if entry.author_email else entry.author_name
                lines.append(f"#### {entry.title}")
                lines.append(f"- Author: {author} | Updated: {entry.updated}")
                if entry.link:
                    lines.append(f"- Link: {entry.link}")
                if entry.message_id:
                    lines.append(f"- Message-ID: `{entry.message_id}`")
                if entry.snippet:
                    lines.append("")
                    lines.append(entry.snippet)
                lines.append("")
    else:
        lines.append("## 1. Linux Kernel Mailing Lists")
        lines.append("_No mailing lists configured._")
        lines.append("")

    if bundle.github_results:
        lines.append("## 2. GitHub Repositories")
        lines.append("")
        for gr in bundle.github_results:
            lines.append(f"### GitHub: `{gr.repo}`")
            if gr.html_url:
                lines.append(f"- URL: {gr.html_url}")
            if gr.description:
                lines.append(f"- Description: {gr.description}")
            if gr.note:
                lines.append(f"- Note: {gr.note}")
            lines.append(f"- Default branch: `{gr.default_branch}` | Stars: {gr.stars} | Auth mode: `{gr.auth_mode}`")
            if gr.topics:
                lines.append(f"- Topics: {', '.join(gr.topics)}")
            for warn in gr.warnings:
                lines.append(f"- Warning: {warn}")
            if gr.error:
                lines.append(f"- ERROR: {gr.error}")
                lines.append("")
                continue

            lines.append("")
            lines.append(f"#### Releases ({len(gr.releases)})")
            if not gr.releases:
                lines.append("_No releases in the lookback window._")
            for rel in gr.releases:
                pre_tag = " [prerelease]" if rel.prerelease else ""
                lines.append(f"- **{rel.tag_name}**{pre_tag} ({rel.name}) — {rel.published_at}")
                if rel.url:
                    lines.append(f"  - URL: {rel.url}")
                if rel.body:
                    snippet = rel.body.replace("\n", "\n  > ")
                    lines.append(f"  > {snippet}")

            lines.append("")
            lines.append(f"#### Commits ({len(gr.commits)})")
            if not gr.commits:
                lines.append("_No commits in the lookback window._")
            for c in gr.commits:
                first_line, *rest = c.message.splitlines() or ["(empty message)"]
                lines.append(f"- `{c.short_sha}` **{first_line}** — {c.author} ({c.date})")
                if c.url:
                    lines.append(f"  - URL: {c.url}")
                if rest:
                    body = "\n  > ".join(line for line in rest if line.strip())
                    if body:
                        lines.append(f"  > {body}")

            lines.append("")
            lines.append(f"#### Pull Requests ({len(gr.prs)})")
            if not gr.prs:
                lines.append("_No PRs updated in the lookback window._")
            for pr in gr.prs:
                labels = f" [{', '.join(pr.labels)}]" if pr.labels else ""
                lines.append(f"- **#{pr.number}** [{pr.state}]{labels} {pr.title} — @{pr.author} (updated {pr.updated_at})")
                if pr.url:
                    lines.append(f"  - URL: {pr.url}")
                if pr.body:
                    snippet = pr.body.replace("\n", "\n  > ")
                    lines.append(f"  > {snippet}")
            lines.append("")
    else:
        lines.append("## 2. GitHub Repositories")
        lines.append("_No GitHub repositories configured._")
        lines.append("")

    if bundle.git_results:
        lines.append("## 3. Non-GitHub Git Repositories (Shallow Clone)")
        lines.append("")
        for gr in bundle.git_results:
            lines.append(f"### Git Repo: `{gr.name}`")
            lines.append(f"- URL: {gr.url} | Branch: `{gr.branch or 'HEAD'}` | Depth: {gr.depth}")
            if gr.note:
                lines.append(f"- Note: {gr.note}")
            if gr.error:
                lines.append(f"- ERROR: {gr.error}")
                lines.append("")
                continue
            lines.append(f"- Commits fetched: {len(gr.commits)}")
            lines.append("")
            for c in gr.commits:
                lines.append(f"- `{c.short_sha}` **{c.subject}** — {c.author} ({c.date})")
                if c.body:
                    body = c.body.replace("\n", "\n  > ")
                    lines.append(f"  > {body}")
            lines.append("")
    else:
        lines.append("## 3. Non-GitHub Git Repositories")
        lines.append("_No non-GitHub git repositories configured._")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def save_fetch_bundle(run_dir: Path, bundle: FetchBundle) -> tuple[Path, Path]:
    """Write fetched_raw.json and input_bundle.md into run_dir."""
    raw_path = run_dir / "fetched_raw.json"
    md_path = run_dir / "input_bundle.md"
    raw_path.write_text(json.dumps(bundle.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(format_fetch_bundle_markdown(bundle), encoding="utf-8")
    return raw_path, md_path


def load_fetch_bundle(path: str | Path) -> FetchBundle:
    """Load a previously cached FetchBundle from fetched_raw.json."""
    target = Path(path).expanduser().resolve()
    data = json.loads(target.read_text(encoding="utf-8"))
    return FetchBundle.from_dict(data)


def save_search_bundle(run_dir: Path, bundle: SearchBundle) -> Path:
    """Write search_results.json into run_dir."""
    out = run_dir / "search_results.json"
    out.write_text(json.dumps(bundle.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def save_text_artifact(run_dir: Path, filename: str, content: str) -> Path:
    """Write a UTF-8 text artifact (brief.md, brief.html, reasoning.md) into run_dir."""
    out = run_dir / filename
    out.write_text(content, encoding="utf-8")
    return out


def save_json_artifact(run_dir: Path, filename: str, payload: dict[str, Any]) -> Path:
    """Write a secret-free JSON metadata artifact into run_dir."""
    out = run_dir / filename
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out
