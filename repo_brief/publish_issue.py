# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""Publish dated review briefs and .md/.html source attachments to a GitHub Issue."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .http_utils import HTTPErrorInfo, http_request

DEFAULT_MAX_COMMENT_CHARS = 60000


def _gh_headers(token: str) -> dict[str, str]:
    """Build standard GitHub REST API headers without exposing token in logs."""
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "repo-brief/0.1",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def split_comment_chunks(
    header: str,
    body: str,
    *,
    max_chars: int = DEFAULT_MAX_COMMENT_CHARS,
) -> list[str]:
    """Split a long comment cleanly across line boundaries below GitHub's limit."""
    header_clean = header.strip()
    body_clean = body.strip()
    combined = f"{header_clean}\n\n---\n\n{body_clean}" if body_clean else header_clean
    if len(combined) <= max_chars:
        return [combined]

    # Reserve room for part banner and separator in each chunk.
    reserve = len(header_clean) + 120
    chunk_limit = max(2000, max_chars - reserve)

    parts: list[str] = []
    current_lines: list[str] = []
    current_len = 0

    for line in body_clean.splitlines():
        line_len = len(line) + 1
        if line_len > chunk_limit:
            if current_lines:
                parts.append("\n".join(current_lines).strip())
                current_lines = []
                current_len = 0
            for start in range(0, len(line), chunk_limit):
                parts.append(line[start : start + chunk_limit])
            continue
        if current_lines and current_len + line_len > chunk_limit:
            parts.append("\n".join(current_lines).strip())
            current_lines = [line]
            current_len = line_len
        else:
            current_lines.append(line)
            current_len += line_len

    if current_lines:
        parts.append("\n".join(current_lines).strip())

    total = len(parts)
    comments: list[str] = []
    for idx, part in enumerate(parts, start=1):
        if idx == 1:
            comments.append(f"{header_clean}\n\n> _(Part {idx}/{total})_\n\n---\n\n{part}")
        else:
            comments.append(f"### Continued _(Part {idx}/{total})_\n\n{part}")
    return comments


def _upload_raw_asset(
    upload_url_template: str,
    *,
    filename: str,
    data: bytes,
    content_type: str,
    token: str,
    timeout: int = 30,
) -> str:
    """Upload raw bytes to a GitHub Release upload_url and return browser_download_url."""
    base_upload = upload_url_template.split("{", 1)[0]
    query = urllib.parse.urlencode({"name": filename})
    url = f"{base_upload}?{query}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": content_type,
        "Content-Length": str(len(data)),
        "User-Agent": "repo-brief/0.1",
    }
    req = urllib.request.Request(url=url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            return str(payload.get("browser_download_url", ""))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:400] if exc.fp else ""
        raise HTTPErrorInfo(status=int(exc.code), url=url, body_preview=body) from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error uploading asset '{filename}': {exc.reason}") from None


def ensure_release_and_upload_assets(
    repo: str,
    token: str,
    *,
    tag: str,
    target_commitish: str,
    files: list[tuple[str, Path, str]],
    api_base: str = "https://api.github.com",
    timeout: int = 30,
) -> tuple[dict[str, str], list[str]]:
    """Ensure a rolling GitHub Release exists and upload .md/.html source files.

    Returns ``(uploaded_urls_by_filename, warnings)``. Never aborts Issue posting.
    """
    uploaded: dict[str, str] = {}
    warnings: list[str] = []
    if not files:
        return uploaded, warnings

    headers = _gh_headers(token)
    release: dict[str, Any] | None = None
    tag_url = f"{api_base.rstrip('/')}/repos/{repo}/releases/tags/{urllib.parse.quote(tag, safe='')}"

    try:
        _, _, body = http_request(tag_url, headers=headers, timeout=timeout)
        release = json.loads(body.decode("utf-8"))
    except HTTPErrorInfo as exc:
        if exc.status == 404:
            create_url = f"{api_base.rstrip('/')}/repos/{repo}/releases"
            payload: dict[str, Any] = {
                "tag_name": tag,
                "name": "Repo Brief Attachments",
                "body": (
                    "Rolling archive of generated Markdown (`.md`) and HTML (`.html`) "
                    "brief source files referenced from Issue comments."
                ),
                "draft": False,
                "prerelease": False,
            }
            if target_commitish:
                payload["target_commitish"] = target_commitish
            try:
                _, _, body = http_request(
                    create_url,
                    method="POST",
                    headers=headers,
                    json_body=payload,
                    timeout=timeout,
                )
                release = json.loads(body.decode("utf-8"))
            except Exception as create_exc:
                warnings.append(f"Failed to create release '{tag}': {create_exc}")
                return uploaded, warnings
        else:
            warnings.append(f"Failed to fetch release '{tag}': {exc}")
            return uploaded, warnings
    except Exception as exc:
        warnings.append(f"Failed to fetch release '{tag}': {exc}")
        return uploaded, warnings

    upload_url_template = str((release or {}).get("upload_url", ""))
    if not upload_url_template:
        warnings.append(f"Release '{tag}' did not return upload_url.")
        return uploaded, warnings

    existing_assets = {
        str(a.get("name", "")): int(a.get("id", 0))
        for a in ((release or {}).get("assets") or [])
        if a.get("name") and a.get("id")
    }

    for asset_name, file_path, content_type in files:
        if not file_path.is_file():
            warnings.append(f"Attachment file missing: {file_path}")
            continue
        # Delete existing asset of the same name so re-runs for the same run_id succeed cleanly.
        if asset_name in existing_assets:
            del_url = f"{api_base.rstrip('/')}/repos/{repo}/releases/assets/{existing_assets[asset_name]}"
            try:
                http_request(del_url, method="DELETE", headers=headers, timeout=timeout)
            except Exception as exc:
                warnings.append(f"Could not replace existing asset '{asset_name}': {exc}")
                continue
        try:
            dl_url = _upload_raw_asset(
                upload_url_template,
                filename=asset_name,
                data=file_path.read_bytes(),
                content_type=content_type,
                token=token,
                timeout=timeout,
            )
            if dl_url:
                uploaded[asset_name] = dl_url
        except Exception as exc:
            warnings.append(f"Failed to upload asset '{asset_name}': {exc}")

    return uploaded, warnings


def ensure_issue_exists(
    repo: str,
    token: str,
    issue_number: int,
    *,
    api_base: str = "https://api.github.com",
    timeout: int = 30,
    issue_title: str = "Repo Brief Archive",
) -> int:
    """Verify the target issue exists; auto-create it if missing.

    Note: GitHub assigns the next free number to new issues, so the created issue may
    differ from ``issue_number`` if other issues/PRs already consumed that number.
    """
    headers = _gh_headers(token)
    issue_url = f"{api_base.rstrip('/')}/repos/{repo}/issues/{issue_number}"
    try:
        _, _, body = http_request(issue_url, headers=headers, timeout=timeout)
        data = json.loads(body.decode("utf-8"))
        return int(data.get("number", issue_number))
    except HTTPErrorInfo as exc:
        if exc.status == 404:
            create_url = f"{api_base.rstrip('/')}/repos/{repo}/issues"
            payload = {
                "title": issue_title,
                "body": (
                    "Automated review briefs and `.md` / `.html` source file attachments "
                    "are posted as dated comments in this thread."
                ),
            }
            _, _, body = http_request(
                create_url,
                method="POST",
                headers=headers,
                json_body=payload,
                timeout=timeout,
            )
            created = json.loads(body.decode("utf-8"))
            return int(created.get("number", 1))
        raise


def post_issue_comment(
    repo: str,
    token: str,
    issue_number: int,
    body_text: str,
    *,
    api_base: str = "https://api.github.com",
    timeout: int = 30,
) -> str:
    """Post a single Markdown comment on the given GitHub Issue."""
    url = f"{api_base.rstrip('/')}/repos/{repo}/issues/{issue_number}/comments"
    _, _, resp_bytes = http_request(
        url,
        method="POST",
        headers=_gh_headers(token),
        json_body={"body": body_text},
        timeout=timeout,
    )
    data = json.loads(resp_bytes.decode("utf-8"))
    return str(data.get("html_url", ""))


def build_comment_header(
    *,
    title: str,
    date_local: str,
    time_local: str,
    time_utc: str,
    tz_label: str,
    model: str,
    search_items: int,
    search_rounds: int,
    uploaded_urls: dict[str, str],
    md_asset_name: str,
    html_asset_name: str,
    artifact_url: str,
    run_url: str,
    warnings: list[str],
) -> str:
    """Format the dated header and source attachment links for an Issue comment."""
    lines = [
        f"## 📅 {date_local} — {title}",
        "",
        f"- **生成时间**: `{time_local} ({tz_label})` / `{time_utc}`",
    ]
    if model:
        lines.append(f"- **模型**: `{model}` | **搜索补充**: {search_rounds} 轮 / {search_items} 条")
    if run_url:
        lines.append(f"- **运行记录**: {run_url}")

    lines.extend(["", "### 📎 源文件附件"])
    md_url = uploaded_urls.get(md_asset_name, "")
    html_url = uploaded_urls.get(html_asset_name, "")
    if md_url:
        lines.append(f"- Markdown 源文件: [{md_asset_name}]({md_url})")
    else:
        lines.append(f"- Markdown 源文件: `{md_asset_name}` _(Release 上传未成功，请从下方 Artifact 下载)_")
    if html_url:
        lines.append(f"- HTML 源文件: [{html_asset_name}]({html_url})")
    else:
        lines.append(f"- HTML 源文件: `{html_asset_name}` _(Release 上传未成功，请从下方 Artifact 下载)_")
    if artifact_url:
        lines.append(f"- Actions Artifact（完整缓存包）: [Download Artifact]({artifact_url})")

    if warnings:
        lines.append("")
        lines.append("> **附件提示**: " + "; ".join(warnings))

    return "\n".join(lines).strip()


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-brief-publish-issue",
        description="Upload .md/.html brief attachments and post dated comment to a GitHub Issue.",
    )
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""), help="owner/name repository.")
    parser.add_argument("--issue-number", type=int, default=1, help="Target Issue number (default: 1).")
    parser.add_argument("--latest-dir", required=True, help="Path to <cache_dir>/latest directory.")
    parser.add_argument("--release-tag", default="brief-attachments", help="Rolling GitHub Release tag.")
    parser.add_argument("--run-id", default="", help="Run ID suffix for attachment filenames.")
    parser.add_argument("--run-url", default="", help="Optional GitHub Actions run URL.")
    parser.add_argument("--artifact-url", default="", help="Optional GitHub Actions artifact URL.")
    parser.add_argument("--tz-offset-hours", type=int, default=8, help="Display timezone offset (default: +8).")
    parser.add_argument("--api-base", default="https://api.github.com", help="GitHub REST API base URL.")
    parser.add_argument("--issue-title", default="Repo Brief Archive", help="Title used if the issue must be created.")
    parser.add_argument("--mode-label", default="", help="Label appended to titles, e.g. 每日精简 / 每周详细.")
    parser.add_argument(
        "--notify-file",
        default="",
        help="Write a Server酱 Markdown body (issue link + .md link + full brief) to this path.",
    )
    parser.add_argument("--notify-max-bytes", type=int, default=30000, help="Max UTF-8 bytes for notify body.")
    parser.add_argument(
        "--skip-release",
        action="store_true",
        help="Do not create or upload assets to a GitHub Release (use Actions Artifact instead).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Render comment locally without calling GitHub API.")
    return parser


def _truncate_utf8(text: str, max_bytes: int) -> tuple[str, bool]:
    """Truncate text to at most ``max_bytes`` UTF-8 bytes without splitting characters."""
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text, False
    return raw[:max_bytes].decode("utf-8", errors="ignore").rstrip(), True


def build_notify_body(
    *,
    issue_url: str,
    md_url: str,
    brief_md: str,
    max_bytes: int = 30000,
) -> str:
    """Compose the Server酱 body: issue link, .md link, then the full brief text."""
    head_lines = [
        f"- Issue: {issue_url or '(未发布)'}",
        f"- Markdown: {md_url or '(未上传)'}",
        "",
        "---",
        "",
    ]
    head = "\n".join(head_lines)
    budget = max(1000, max_bytes - len(head.encode("utf-8")) - 200)
    body, truncated = _truncate_utf8(brief_md.strip(), budget)
    if truncated:
        body += "\n\n> 正文过长已截断，完整内容请查看上方 Issue 或 Markdown 链接。"
    return head + body + "\n"


def _write_outputs(values: dict[str, str]) -> None:
    """Append single-line key=value pairs to $GITHUB_OUTPUT when running in Actions."""
    gh_out = os.environ.get("GITHUB_OUTPUT", "")
    if not gh_out:
        return
    with open(gh_out, "a", encoding="utf-8") as fh:
        for key, val in values.items():
            fh.write(f"{key}={' '.join(str(val).splitlines()).strip()}\n")


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    latest_dir = Path(args.latest_dir).expanduser().resolve()
    brief_md_path = latest_dir / "brief.md"
    brief_html_path = latest_dir / "brief.html"
    meta_path = latest_dir / "meta.json"

    if not brief_md_path.is_file():
        raise FileNotFoundError(f"brief.md not found in {latest_dir}")

    brief_md = brief_md_path.read_text(encoding="utf-8").strip()
    meta: dict[str, Any] = {}
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))

    now_utc = datetime.now(timezone.utc)
    local_tz = timezone(timedelta(hours=args.tz_offset_hours))
    now_local = now_utc.astimezone(local_tz)
    date_local = now_local.strftime("%Y-%m-%d")
    time_local = now_local.strftime("%Y-%m-%d %H:%M:%S")
    time_utc = now_utc.strftime("%Y-%m-%d %H:%M:%S UTC")
    tz_label = f"UTC{args.tz_offset_hours:+d}"

    run_id = args.run_id.strip() or os.environ.get("GITHUB_RUN_ID", "").strip() or now_utc.strftime("%H%M%S")
    md_asset_name = f"brief-{date_local}-{run_id}.md"
    html_asset_name = f"brief-{date_local}-{run_id}.html"

    title = str((meta.get("config_summary") or {}).get("title") or "Repo Brief").strip()
    if args.mode_label.strip():
        title = f"{title}（{args.mode_label.strip()}）"
    notify_title = f"{date_local} 仓库更改概要"
    if args.mode_label.strip():
        notify_title += f"（{args.mode_label.strip()}）"
    model = str(meta.get("llm_model") or "").strip()
    search_items = int(meta.get("search_items") or 0)
    search_rounds = int(meta.get("search_rounds") or 0)

    uploaded_urls: dict[str, str] = {}
    warnings: list[str] = []
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""

    if not args.dry_run:
        if not args.repo:
            raise ValueError("--repo (or GITHUB_REPOSITORY) is required when not using --dry-run")
        if not token:
            raise ValueError("GITHUB_TOKEN (or GH_TOKEN) is required to publish Issue comments and assets")

        if not args.skip_release:
            files: list[tuple[str, Path, str]] = [
                (md_asset_name, brief_md_path, "text/markdown; charset=utf-8"),
                (html_asset_name, brief_html_path, "text/html; charset=utf-8"),
            ]
            target_sha = os.environ.get("GITHUB_SHA", "").strip()
            uploaded_urls, warnings = ensure_release_and_upload_assets(
                args.repo,
                token,
                tag=args.release_tag,
                target_commitish=target_sha,
                files=files,
                api_base=args.api_base,
            )
            for warn in warnings:
                print(f"[publish_issue] WARNING: {warn}", flush=True)

    header = build_comment_header(
        title=title,
        date_local=date_local,
        time_local=time_local,
        time_utc=time_utc,
        tz_label=tz_label,
        model=model,
        search_items=search_items,
        search_rounds=search_rounds,
        uploaded_urls=uploaded_urls,
        md_asset_name=md_asset_name,
        html_asset_name=html_asset_name,
        artifact_url=args.artifact_url.strip(),
        run_url=args.run_url.strip(),
        warnings=warnings,
    )
    chunks = split_comment_chunks(header, brief_md)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(chunks[0] + "\n\n")

    issue_url = ""
    comment_url = ""
    if args.dry_run:
        print(f"[publish_issue] DRY RUN: prepared {len(chunks)} comment chunk(s) for Issue #{args.issue_number}.")
        print(header)
    else:
        target_issue = ensure_issue_exists(
            args.repo,
            token,
            args.issue_number,
            api_base=args.api_base,
            issue_title=args.issue_title,
        )
        if target_issue != args.issue_number:
            print(
                f"[publish_issue] WARNING: Issue #{args.issue_number} did not exist; created Issue #{target_issue}.",
                flush=True,
            )
        issue_url = f"https://github.com/{args.repo}/issues/{target_issue}"
        for idx, chunk in enumerate(chunks, start=1):
            url = post_issue_comment(
                args.repo,
                token,
                target_issue,
                chunk,
                api_base=args.api_base,
            )
            if idx == 1:
                comment_url = url
            print(f"[publish_issue] Posted chunk {idx}/{len(chunks)} to Issue #{target_issue}: {url}", flush=True)

    md_url = uploaded_urls.get(md_asset_name, "")
    notify_file = ""
    if args.notify_file.strip():
        notify_path = Path(args.notify_file).expanduser().resolve()
        notify_path.parent.mkdir(parents=True, exist_ok=True)
        notify_path.write_text(
            build_notify_body(
                issue_url=comment_url or issue_url,
                md_url=md_url,
                brief_md=brief_md,
                max_bytes=args.notify_max_bytes,
            ),
            encoding="utf-8",
        )
        notify_file = str(notify_path)

    _write_outputs(
        {
            "issue_url": issue_url,
            "comment_url": comment_url,
            "md_url": md_url,
            "notify_title": notify_title,
            "notify_file": notify_file,
        }
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
