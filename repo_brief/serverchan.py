# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""Minimal Server酱 (ServerChan) WeChat push client using only the standard library.

The SendKey is read from the ``SERVERCHAN_SENDKEY`` environment variable (or a local
``.env`` file) and is never printed. Endpoint selection follows the official SDK:

- ``scx-<uid>-...``  -> Server酱 Max  ``https://<uid>.max.ft07.com/<key>.send``
- ``sctp<num>t...``  -> Server酱³     ``https://<num>.push.ft07.com/send/<key>.send``
- otherwise (SCT...) -> Server酱 Turbo ``https://sctapi.ftqq.com/<key>.send``
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def load_dotenv(path: str | Path = ".env") -> None:
    """Load KEY=VALUE pairs from a .env file into os.environ (existing values win)."""
    env_path = Path(path)
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, val = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def resolve_endpoint(sendkey: str) -> str:
    """Return the push endpoint for a SendKey based on its prefix."""
    if sendkey.startswith("scx-"):
        match = re.match(r"^scx-([1-9][0-9]*)-", sendkey)
        if not match:
            raise ValueError("Invalid Server酱 Max SendKey format (expected scx-<uid>-<token>).")
        return f"https://{match.group(1)}.max.ft07.com/{sendkey}.send"
    if sendkey.startswith("sctp"):
        match = re.match(r"^sctp([0-9]+)t", sendkey)
        if not match:
            raise ValueError("Invalid Server酱³ SendKey format (expected sctp<num>t<token>).")
        return f"https://{match.group(1)}.push.ft07.com/send/{sendkey}.send"
    return f"https://sctapi.ftqq.com/{sendkey}.send"


def send(
    sendkey: str,
    title: str,
    desp: str = "",
    *,
    short: str = "",
    tags: str = "",
    timeout: int = 20,
) -> dict:
    """Send one push message. Returns the parsed JSON response (code 0 means success)."""
    fields = {"title": title[:100], "desp": desp}
    if short:
        fields["short"] = short
    if tags:
        fields["tags"] = tags
    data = urllib.parse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(
        resolve_endpoint(sendkey),
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Never include the endpoint URL here: it contains the SendKey.
        body = exc.read().decode("utf-8", errors="replace")[:300] if exc.fp else ""
        raise RuntimeError(f"Server酱 HTTP {exc.code}: {body}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Server酱 network error: {exc.reason}") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="repo-brief-serverchan", description="Send a Server酱 WeChat push.")
    parser.add_argument("--title", required=True, help="Message title (Turbo truncates beyond 32 chars).")
    parser.add_argument("--desp", default="", help="Markdown body text.")
    parser.add_argument("--desp-file", default="", help="Read Markdown body from this file instead of --desp.")
    parser.add_argument("--short", default="", help="Optional card summary.")
    parser.add_argument("--tags", default="", help="Optional tags separated by '|'.")
    parser.add_argument("--env-file", default=".env", help="Optional .env file providing SERVERCHAN_SENDKEY.")
    args = parser.parse_args(argv)

    load_dotenv(args.env_file)
    sendkey = os.environ.get("SERVERCHAN_SENDKEY", "").strip()
    if not sendkey:
        print("[serverchan] SERVERCHAN_SENDKEY is not set; skipping push.", flush=True)
        return 2

    desp = Path(args.desp_file).read_text(encoding="utf-8") if args.desp_file else args.desp
    result = send(sendkey, args.title, desp, short=args.short, tags=args.tags)
    code = result.get("code")
    print(f"[serverchan] code={code} message={result.get('message', '')}", flush=True)
    return 0 if code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
