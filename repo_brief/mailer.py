# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""Pure-stdlib Markdown-to-HTML renderer and SMTP/IMAP email sender."""

from __future__ import annotations

import html
import imaplib
import random
import re
import shutil
import smtplib
import socket
import ssl
import struct
import subprocess
import time
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

from .config import MailConfig

_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_CODE_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")


def _format_inline(text: str) -> str:
    """Convert inline Markdown (code, bold, italic, links) safely into HTML."""
    # Preserve inline code spans before escaping/formatting the rest.
    placeholders: dict[str, str] = {}

    def _stash_code(match: re.Match[str]) -> str:
        key = f"\x00CODE{len(placeholders)}\x00"
        placeholders[key] = f"<code>{html.escape(match.group(1))}</code>"
        return key

    work = _CODE_RE.sub(_stash_code, text)
    work = html.escape(work)
    work = _LINK_RE.sub(lambda m: f'<a href="{html.escape(m.group(2), quote=True)}">{m.group(1)}</a>', work)
    work = _BOLD_RE.sub(r"<strong>\1</strong>", work)
    work = _ITALIC_RE.sub(r"<em>\1</em>", work)
    for key, val in placeholders.items():
        work = work.replace(html.escape(key), val).replace(key, val)
    return work


def markdown_to_html(markdown_text: str, *, title: str = "Repo Brief") -> str:
    """Convert a subset of Markdown into clean, email-friendly HTML."""
    lines = markdown_text.splitlines()
    out: list[str] = []
    in_code = False
    code_buf: list[str] = []
    in_ul = False
    in_ol = False
    in_quote = False
    table_buf: list[str] = []

    def close_lists() -> None:
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    def close_quote() -> None:
        nonlocal in_quote
        if in_quote:
            out.append("</blockquote>")
            in_quote = False

    def flush_table() -> None:
        nonlocal table_buf
        if not table_buf:
            return
        rows = [
            [cell.strip() for cell in row.strip().strip("|").split("|")]
            for row in table_buf
        ]
        table_buf = []
        if not rows:
            return
        out.append("<table>")
        out.append("<thead><tr>" + "".join(f"<th>{_format_inline(c)}</th>" for c in rows[0]) + "</tr></thead>")
        start_idx = 1
        if len(rows) > 1 and all(re.fullmatch(r":?-+:?", c.replace(" ", "")) for c in rows[1]):
            start_idx = 2
        if len(rows) > start_idx:
            out.append("<tbody>")
            for row in rows[start_idx:]:
                out.append("<tr>" + "".join(f"<td>{_format_inline(c)}</td>" for c in row) + "</tr>")
            out.append("</tbody>")
        out.append("</table>")

    for line in lines:
        stripped = line.strip()

        if stripped.startswith("```"):
            flush_table()
            close_lists()
            close_quote()
            if in_code:
                out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
                code_buf = []
                in_code = False
            else:
                in_code = True
            continue

        if in_code:
            code_buf.append(line)
            continue

        if stripped.startswith("|") and stripped.endswith("|") and "|" in stripped[1:-1]:
            close_lists()
            close_quote()
            table_buf.append(stripped)
            continue
        flush_table()

        if not stripped:
            close_lists()
            close_quote()
            continue

        if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", stripped):
            close_lists()
            close_quote()
            out.append("<hr />")
            continue

        heading_match = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading_match:
            close_lists()
            close_quote()
            level = len(heading_match.group(1))
            out.append(f"<h{level}>{_format_inline(heading_match.group(2))}</h{level}>")
            continue

        if stripped.startswith(">"):
            close_lists()
            if not in_quote:
                out.append("<blockquote>")
                in_quote = True
            out.append(f"<p>{_format_inline(stripped[1:].strip())}</p>")
            continue
        close_quote()

        ul_match = re.match(r"^[-*+]\s+(.*)$", stripped)
        if ul_match:
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_format_inline(ul_match.group(1))}</li>")
            continue

        ol_match = re.match(r"^\d+\.\s+(.*)$", stripped)
        if ol_match:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if not in_ol:
                out.append("<ol>")
                in_ol = True
            out.append(f"<li>{_format_inline(ol_match.group(1))}</li>")
            continue

        close_lists()
        out.append(f"<p>{_format_inline(stripped)}</p>")

    if in_code:
        out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
    flush_table()
    close_lists()
    close_quote()

    body_html = "\n".join(out)
    safe_title = html.escape(title)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{safe_title}</title>
<style>
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Noto Sans CJK SC", sans-serif;
    line-height: 1.65;
    color: #1f2328;
    background: #f6f8fa;
    margin: 0;
    padding: 20px;
  }}
  .container {{
    max-width: 820px;
    margin: 0 auto;
    background: #ffffff;
    border: 1px solid #d0d7de;
    border-radius: 8px;
    padding: 28px 32px;
  }}
  h1, h2, h3, h4 {{ color: #0f172a; margin-top: 1.3em; margin-bottom: 0.5em; }}
  h1 {{ font-size: 1.55em; border-bottom: 2px solid #d0d7de; padding-bottom: 0.3em; margin-top: 0; }}
  h2 {{ font-size: 1.25em; border-bottom: 1px solid #eaeef2; padding-bottom: 0.25em; }}
  h3 {{ font-size: 1.08em; }}
  p, li {{ font-size: 0.96em; }}
  ul, ol {{ padding-left: 1.4em; }}
  code {{
    background: #eff1f3;
    padding: 0.12em 0.35em;
    border-radius: 4px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.9em;
  }}
  pre {{
    background: #f6f8fa;
    border: 1px solid #d0d7de;
    border-radius: 6px;
    padding: 12px 14px;
    overflow-x: auto;
  }}
  pre code {{ background: transparent; padding: 0; }}
  blockquote {{
    border-left: 4px solid #d0d7de;
    color: #57606a;
    margin: 0.8em 0;
    padding: 0.2em 1em;
  }}
  table {{ border-collapse: collapse; width: 100%; margin: 1em 0; font-size: 0.92em; }}
  th, td {{ border: 1px solid #d0d7de; padding: 6px 10px; text-align: left; }}
  th {{ background: #f6f8fa; }}
  a {{ color: #0969da; text-decoration: none; }}
  hr {{ border: none; border-top: 1px solid #d0d7de; margin: 1.4em 0; }}
</style>
</head>
<body>
<div class="container">
{body_html}
</div>
</body>
</html>
"""


def build_email_message(
    mail_cfg: MailConfig,
    *,
    subject: str,
    markdown_body: str,
    html_body: str,
) -> EmailMessage:
    """Build a UTF-8 multipart/alternative EmailMessage."""
    msg = EmailMessage()
    msg["Subject"] = subject
    if mail_cfg.from_name:
        try:
            msg["From"] = Address(display_name=mail_cfg.from_name, addr_spec=mail_cfg.from_addr)
        except Exception:
            msg["From"] = formataddr((mail_cfg.from_name, mail_cfg.from_addr))
    else:
        msg["From"] = mail_cfg.from_addr
    msg["To"] = ", ".join(mail_cfg.to_addrs)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=mail_cfg.from_addr.split("@")[-1] if "@" in mail_cfg.from_addr else None)
    msg.set_content(markdown_body, subtype="plain", charset="utf-8")
    msg.add_alternative(html_body, subtype="html", charset="utf-8")
    return msg


def _append_sent_imap(mail_cfg: MailConfig, msg: EmailMessage) -> None:
    """Optionally append the sent message to an IMAP Sent folder."""
    if not (mail_cfg.imap.enabled and mail_cfg.imap.host and mail_cfg.username and mail_cfg.password):
        return
    context = ssl.create_default_context()
    with imaplib.IMAP4_SSL(mail_cfg.imap.host, mail_cfg.imap.port, ssl_context=context) as imap:
        imap.login(mail_cfg.username, mail_cfg.password)
        imap.append(
            mail_cfg.imap.sent_folder,
            "\\Seen",
            imaplib.Time2Internaldate(time.time()),
            msg.as_bytes(),
        )


def _decode_dns_name(packet: bytes, offset: int) -> tuple[str, int]:
    """Decode a possibly compressed RFC 1035 domain name from a DNS packet."""
    labels: list[str] = []
    jumped = False
    end_offset = offset
    seen_offsets: set[int] = set()
    while offset < len(packet):
        if offset in seen_offsets:
            break
        seen_offsets.add(offset)
        length = packet[offset]
        if length == 0:
            if not jumped:
                end_offset = offset + 1
            break
        if (length & 0xC0) == 0xC0:
            if offset + 1 >= len(packet):
                break
            pointer = ((length & 0x3F) << 8) | packet[offset + 1]
            if not jumped:
                end_offset = offset + 2
                jumped = True
            offset = pointer
            continue
        offset += 1
        labels.append(packet[offset : offset + length].decode("ascii", errors="ignore"))
        offset += length
    return ".".join(labels).rstrip("."), end_offset


def _parse_dns_mx_response(packet: bytes, expected_txid: int | None = None) -> list[str]:
    """Parse MX records sorted by preference from a raw DNS response packet."""
    if len(packet) < 12:
        return []
    txid, flags, qdcount, ancount, _, _ = struct.unpack("!HHHHHH", packet[:12])
    if expected_txid is not None and txid != expected_txid:
        return []
    if (flags & 0x000F) != 0 or ancount == 0:
        return []

    offset = 12
    for _ in range(qdcount):
        _, offset = _decode_dns_name(packet, offset)
        offset += 4  # QTYPE + QCLASS

    records: list[tuple[int, str]] = []
    for _ in range(ancount):
        if offset >= len(packet):
            break
        _, offset = _decode_dns_name(packet, offset)
        if offset + 10 > len(packet):
            break
        rtype, rclass, _, rdlength = struct.unpack("!HHIH", packet[offset : offset + 10])
        offset += 10
        rdata_end = offset + rdlength
        if rtype == 15 and rclass == 1 and rdlength >= 3 and rdata_end <= len(packet):
            pref = struct.unpack("!H", packet[offset : offset + 2])[0]
            exchange, _ = _decode_dns_name(packet, offset + 2)
            if exchange:
                records.append((pref, exchange))
        offset = rdata_end

    records.sort(key=lambda item: item[0])
    return [host for _, host in records]


def _read_nameservers() -> list[str]:
    """Read nameserver IP addresses from /etc/resolv.conf."""
    resolv = Path("/etc/resolv.conf")
    servers: list[str] = []
    if resolv.is_file():
        for line in resolv.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[0].lower() == "nameserver":
                servers.append(parts[1])
    return servers


def _dns_query_mx_udp(domain: str, *, timeout: float = 5.0) -> list[str]:
    """Perform a minimal pure-stdlib UDP DNS MX lookup."""
    servers = _read_nameservers()
    if not servers:
        return []

    txid = random.randint(0, 0xFFFF)
    header = struct.pack("!HHHHHH", txid, 0x0100, 1, 0, 0, 0)
    qname = b"".join(bytes([len(lbl)]) + lbl.encode("idna") for lbl in domain.strip(".").split(".") if lbl) + b"\x00"
    query = header + qname + struct.pack("!HH", 15, 1)  # QTYPE=MX, QCLASS=IN

    for server in servers:
        family = socket.AF_INET6 if ":" in server else socket.AF_INET
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as sock:
                sock.settimeout(timeout)
                sock.sendto(query, (server, 53))
                resp, _ = sock.recvfrom(4096)
            hosts = _parse_dns_mx_response(resp, expected_txid=txid)
            if hosts:
                return hosts
        except OSError:
            continue
    return []


def resolve_mx_hosts(domain: str) -> list[str]:
    """Resolve MX hosts for domain using dig/host/nslookup with UDP DNS fallback."""
    rows: list[tuple[int, str]] = []
    if shutil.which("dig"):
        proc = subprocess.run(
            ["dig", "+short", "MX", domain],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
            check=False,
        )
        for line in proc.stdout.splitlines():
            parts = line.strip().split()
            if len(parts) == 2 and parts[0].isdigit():
                rows.append((int(parts[0]), parts[1].rstrip(".")))
    elif shutil.which("host"):
        proc = subprocess.run(
            ["host", "-t", "MX", domain],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
            check=False,
        )
        for line in proc.stdout.splitlines():
            if "handled by" in line:
                tail = line.split("handled by", 1)[1].strip().split()
                if len(tail) == 2 and tail[0].isdigit():
                    rows.append((int(tail[0]), tail[1].rstrip(".")))
    elif shutil.which("nslookup"):
        proc = subprocess.run(
            ["nslookup", "-type=MX", domain],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
            check=False,
        )
        for line in proc.stdout.splitlines():
            if "mail exchanger =" in line:
                tail = line.split("mail exchanger =", 1)[1].strip().split()
                if len(tail) == 2 and tail[0].isdigit():
                    rows.append((int(tail[0]), tail[1].rstrip(".")))

    if rows:
        rows.sort(key=lambda item: item[0])
        return [host for _, host in rows]

    return _dns_query_mx_udp(domain)


def _send_direct_mx(mail_cfg: MailConfig, msg: EmailMessage) -> None:
    """Deliver mail directly to each recipient domain's MX server on port 25."""
    by_domain: dict[str, list[str]] = {}
    for addr in mail_cfg.to_addrs:
        if "@" not in addr:
            raise ValueError(f"Invalid recipient email address: {addr}")
        domain = addr.rsplit("@", 1)[1].strip().lower()
        by_domain.setdefault(domain, []).append(addr)

    helo_host = (
        mail_cfg.from_addr.rsplit("@", 1)[1].strip()
        if "@" in mail_cfg.from_addr
        else (socket.gethostname().strip() or "localhost")
    )

    for domain, recipients in by_domain.items():
        mx_hosts = resolve_mx_hosts(domain)
        if not mx_hosts:
            raise RuntimeError(f"Could not resolve MX records for recipient domain '{domain}'.")
        last_exc: Exception | None = None
        delivered = False
        for mx in mx_hosts:
            try:
                with smtplib.SMTP(mx, 25, local_hostname=helo_host, timeout=mail_cfg.timeout) as smtp:
                    smtp.ehlo(helo_host)
                    smtp.send_message(msg, from_addr=mail_cfg.from_addr, to_addrs=recipients)
                delivered = True
                break
            except Exception as exc:
                last_exc = exc
        if not delivered:
            raise RuntimeError(
                f"Direct MX delivery failed for domain '{domain}' via {mx_hosts}: {last_exc}"
            ) from last_exc


def send_brief_email(
    mail_cfg: MailConfig,
    *,
    subject: str,
    markdown_body: str,
    html_body: str,
) -> None:
    """Deliver the review brief email over configured SMTP or direct MX fallback.

    Passwords are read strictly from environment-backed config and never logged.
    """
    msg = build_email_message(
        mail_cfg,
        subject=subject,
        markdown_body=markdown_body,
        html_body=html_body,
    )

    if mail_cfg.delivery_mode == "direct_mx" or not mail_cfg.smtp_host:
        _send_direct_mx(mail_cfg, msg)
        return

    context = ssl.create_default_context()

    if mail_cfg.smtp_security == "ssl":
        with smtplib.SMTP_SSL(
            mail_cfg.smtp_host,
            mail_cfg.smtp_port,
            timeout=mail_cfg.timeout,
            context=context,
        ) as smtp:
            if mail_cfg.username and mail_cfg.password:
                smtp.login(mail_cfg.username, mail_cfg.password)
            smtp.send_message(msg)
    elif mail_cfg.smtp_security == "starttls":
        with smtplib.SMTP(
            mail_cfg.smtp_host,
            mail_cfg.smtp_port,
            timeout=mail_cfg.timeout,
        ) as smtp:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
            if mail_cfg.username and mail_cfg.password:
                smtp.login(mail_cfg.username, mail_cfg.password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(
            mail_cfg.smtp_host,
            mail_cfg.smtp_port,
            timeout=mail_cfg.timeout,
        ) as smtp:
            if mail_cfg.username and mail_cfg.password:
                smtp.login(mail_cfg.username, mail_cfg.password)
            smtp.send_message(msg)

    if mail_cfg.imap.enabled:
        _append_sent_imap(mail_cfg, msg)
