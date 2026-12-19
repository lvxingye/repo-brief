# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""Fetcher for non-GitHub git repositories via shallow bare git clone."""

from __future__ import annotations

import os
import subprocess
import tempfile

from .config import GitRepoConfig
from .models import GitCommit, GitRepoResult

_FIELD_SEP = "\x1f"
_RECORD_SEP = "\x1e"


def _git_env() -> dict[str, str]:
    """Build a non-interactive environment for git subprocesses."""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("LC_ALL", "C")
    return env


def _run_git_clone(url: str, dest: str, *, depth: int, branch: str, timeout: int) -> None:
    """Shallow-clone bare metadata into dest; try blobless filter first, then plain."""
    base_cmd = ["git", "clone", "--bare", "--depth", str(depth), "--single-branch"]
    if branch:
        base_cmd.extend(["--branch", branch])

    attempts = [
        base_cmd + ["--filter=blob:none", url, dest],
        base_cmd + [url, dest],
    ]
    last_err = ""
    for idx, cmd in enumerate(attempts):
        # Clean partial directory before fallback attempt.
        if idx > 0 and os.path.exists(dest):
            import shutil

            shutil.rmtree(dest, ignore_errors=True)
        proc = subprocess.run(
            cmd,
            env=_git_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode == 0:
            return
        last_err = (proc.stderr or proc.stdout).strip()
    raise RuntimeError(f"git clone failed: {last_err}")


def fetch_git_repo(
    cfg: GitRepoConfig,
    *,
    default_depth: int = 20,
    timeout: int = 60,
    max_body_chars: int = 600,
) -> GitRepoResult:
    """Fetch recent commit messages from a non-GitHub repository using shallow git."""
    depth = max(1, int(cfg.depth if cfg.depth is not None else default_depth))
    result = GitRepoResult(
        name=cfg.name,
        url=cfg.url,
        branch=cfg.branch,
        depth=depth,
        note=cfg.note,
    )

    with tempfile.TemporaryDirectory(prefix="repo-brief-git-") as tmpdir:
        repo_dir = os.path.join(tmpdir, "repo.git")
        try:
            _run_git_clone(cfg.url, repo_dir, depth=depth, branch=cfg.branch, timeout=timeout)
            fmt = _FIELD_SEP.join(["%H", "%h", "%an", "%ae", "%aI", "%s", "%b"]) + _RECORD_SEP
            log_proc = subprocess.run(
                ["git", "-C", repo_dir, "log", "-n", str(depth), f"--format={fmt}"],
                env=_git_env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=30,
                check=False,
            )
            if log_proc.returncode != 0:
                raise RuntimeError((log_proc.stderr or log_proc.stdout).strip())

            for record in log_proc.stdout.split(_RECORD_SEP):
                record = record.strip("\n\r")
                if not record:
                    continue
                fields = record.split(_FIELD_SEP)
                if len(fields) < 7:
                    continue
                sha, short_sha, author, email, date, subject, body = fields[:7]
                body = body.strip()
                if len(body) > max_body_chars:
                    body = body[:max_body_chars].rstrip() + "..."
                result.commits.append(
                    GitCommit(
                        sha=sha.strip(),
                        short_sha=short_sha.strip(),
                        author=author.strip(),
                        email=email.strip(),
                        date=date.strip(),
                        subject=subject.strip(),
                        body=body,
                    )
                )
        except Exception as exc:
            result.error = f"Failed to fetch git repo '{cfg.name}': {exc}"

    return result
