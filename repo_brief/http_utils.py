# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""Shared stdlib HTTP helper with gzip handling, retries, and secret-safe errors."""

from __future__ import annotations

import gzip
import json
import time
import urllib.error
import urllib.request
import zlib
from typing import Any

RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


class HTTPErrorInfo(RuntimeError):
    """HTTP error raised without exposing authorization headers or secret tokens."""

    def __init__(self, status: int, url: str, body_preview: str = "") -> None:
        self.status = status
        self.url = url
        self.body_preview = body_preview
        detail = f" — {body_preview}" if body_preview else ""
        super().__init__(f"HTTP {status} for {url}{detail}")


def _decompress_body(data: bytes, content_encoding: str) -> bytes:
    """Decompress gzip or deflate HTTP payloads when advertised by the server."""
    enc = (content_encoding or "").strip().lower()
    if not data:
        return data
    if enc == "gzip":
        return gzip.decompress(data)
    if enc == "deflate":
        try:
            return zlib.decompress(data)
        except zlib.error:
            return zlib.decompress(data, -zlib.MAX_WBITS)
    return data


def _redact_preview(raw_bytes: bytes, limit: int = 500) -> str:
    """Build a short error body preview capped in length."""
    text = raw_bytes.decode("utf-8", errors="replace").strip()
    if len(text) > limit:
        return text[:limit] + "..."
    return text


def http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    timeout: int = 30,
    retries: int = 2,
    backoff_seconds: float = 1.0,
) -> tuple[int, dict[str, str], bytes]:
    """Perform an HTTP request using urllib with transient retry and decompression.

    Returns a tuple of ``(status_code, lower_cased_headers, body_bytes)``.
    Authorization headers are never included in raised exceptions.
    """
    req_headers: dict[str, str] = {
        "Accept-Encoding": "gzip, deflate",
        "User-Agent": "repo-brief/0.1 (+https://github.com)",
    }
    if headers:
        req_headers.update(headers)

    payload: bytes | None = None
    if json_body is not None:
        payload = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json; charset=utf-8")

    attempt = 0
    while True:
        req = urllib.request.Request(
            url=url,
            data=payload,
            headers=req_headers,
            method=method.upper(),
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", resp.getcode()))
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                raw_data = resp.read()
                data = _decompress_body(raw_data, resp_headers.get("content-encoding", ""))
                return status, resp_headers, data
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            resp_headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
            raw_err = exc.read() if exc.fp is not None else b""
            try:
                err_data = _decompress_body(raw_err, resp_headers.get("content-encoding", ""))
            except Exception:
                err_data = raw_err

            if status in RETRYABLE_STATUSES and attempt < retries:
                delay = backoff_seconds * (2 ** attempt)
                retry_after = resp_headers.get("retry-after", "")
                if retry_after.isdigit():
                    delay = min(max(float(retry_after), 0.5), 15.0)
                time.sleep(delay)
                attempt += 1
                continue

            raise HTTPErrorInfo(status=status, url=url, body_preview=_redact_preview(err_data)) from None
        except urllib.error.URLError as exc:
            if attempt < retries:
                time.sleep(backoff_seconds * (2 ** attempt))
                attempt += 1
                continue
            reason = str(exc.reason)
            raise RuntimeError(f"Network error for {url}: {reason}") from None
