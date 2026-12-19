# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""Fetcher for Linux kernel mailing lists via lore.kernel.org public-inbox Atom API."""

from __future__ import annotations

import html
import re
import urllib.parse
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from .config import LoreListConfig
from .http_utils import HTTPErrorInfo, http_request
from .models import LoreEntry, LoreResult

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


class _HTMLTextExtractor(HTMLParser):
    """Strip HTML/XHTML tags from Atom entry content while preserving line breaks."""

    _BREAK_TAGS = {"br", "p", "div", "pre", "li", "tr", "h1", "h2", "h3", "h4"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in self._BREAK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self._BREAK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def get_text(self) -> str:
        text = "".join(self._parts)
        text = html.unescape(text)
        # Collapse excessive blank lines while keeping basic paragraph structure.
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
        compact: list[str] = []
        last_blank = False
        for line in lines:
            if not line:
                if not last_blank:
                    compact.append("")
                last_blank = True
            else:
                compact.append(line)
                last_blank = False
        return "\n".join(compact).strip()


def _extract_entry_text(elem: ET.Element | None, limit: int) -> str:
    """Extract plain text from an Atom <content> or <summary> element."""
    if elem is None:
        return ""
    raw_xml = ET.tostring(elem, encoding="unicode", method="xml")
    # Remove outer tag wrapper if present before stripping inner XHTML tags.
    inner_match = re.match(r"^<[^>]+>(.*)</[^>]+>$", raw_xml, flags=re.DOTALL)
    inner = inner_match.group(1) if inner_match else raw_xml
    parser = _HTMLTextExtractor()
    parser.feed(inner)
    parser.close()
    text = parser.get_text()
    if len(text) > limit:
        return text[:limit].rstrip() + "..."
    return text


def build_lore_feed_url(
    base_url: str,
    cfg: LoreListConfig,
    default_lookback_days: int,
) -> tuple[str, str]:
    """Construct the Atom feed URL and effective Xapian query string."""
    since_days = cfg.since_days if cfg.since_days is not None else default_lookback_days
    query_parts: list[str] = []
    if since_days > 0:
        query_parts.append(f"rt:{since_days}.days.ago..")
    if cfg.query:
        query_parts.append(f"({cfg.query})")
    if cfg.exclude_replies:
        query_parts.append("NOT s:Re:")

    effective_query = " AND ".join(query_parts)
    list_base = f"{base_url.rstrip('/')}/{cfg.name.strip('/')}"
    if effective_query:
        encoded = urllib.parse.urlencode({"x": "A", "q": effective_query})
        return f"{list_base}/?{encoded}", effective_query
    return f"{list_base}/new.atom", ""


def parse_lore_atom(
    xml_bytes: bytes,
    *,
    list_name: str,
    max_entries: int,
    max_content_chars: int,
) -> list[LoreEntry]:
    """Parse a public-inbox Atom XML document into LoreEntry records."""
    root = ET.fromstring(xml_bytes)
    entries: list[LoreEntry] = []

    for node in root.findall("atom:entry", ATOM_NS):
        title_el = node.find("atom:title", ATOM_NS)
        author_name_el = node.find("atom:author/atom:name", ATOM_NS)
        author_email_el = node.find("atom:author/atom:email", ATOM_NS)
        updated_el = node.find("atom:updated", ATOM_NS)
        id_el = node.find("atom:id", ATOM_NS)
        link_el = node.find("atom:link[@rel='alternate']", ATOM_NS)
        if link_el is None:
            link_el = node.find("atom:link", ATOM_NS)
        content_el = node.find("atom:content", ATOM_NS)
        if content_el is None:
            content_el = node.find("atom:summary", ATOM_NS)

        raw_id = (id_el.text or "").strip() if id_el is not None else ""
        message_id = raw_id.removeprefix("urn:uuid:")
        link = link_el.attrib.get("href", "").strip() if link_el is not None else ""
        title = re.sub(r"\s+", " ", (title_el.text or "").strip()) if title_el is not None else "(no subject)"

        entries.append(
            LoreEntry(
                list_name=list_name,
                title=title,
                author_name=(author_name_el.text or "").strip() if author_name_el is not None else "",
                author_email=(author_email_el.text or "").strip() if author_email_el is not None else "",
                updated=(updated_el.text or "").strip() if updated_el is not None else "",
                link=link,
                message_id=message_id,
                snippet=_extract_entry_text(content_el, max_content_chars),
            )
        )
        if len(entries) >= max_entries:
            break

    return entries


def fetch_lore_list(
    base_url: str,
    cfg: LoreListConfig,
    *,
    default_lookback_days: int,
    timeout: int = 30,
) -> LoreResult:
    """Fetch one configured lore.kernel.org mailing list slice via Atom API."""
    feed_url, effective_query = build_lore_feed_url(base_url, cfg, default_lookback_days)
    result = LoreResult(
        list_name=cfg.name,
        query=effective_query,
        feed_url=feed_url,
        note=cfg.note,
    )
    headers = {"Accept": "application/atom+xml, application/xml;q=0.9, */*;q=0.8"}
    try:
        _, _, body = http_request(feed_url, headers=headers, timeout=timeout)
        result.entries = parse_lore_atom(
            body,
            list_name=cfg.name,
            max_entries=cfg.max_entries,
            max_content_chars=cfg.max_content_chars,
        )
    except HTTPErrorInfo as exc:
        # Public-inbox returns 404 when a Xapian search query matches zero messages.
        if exc.status == 404 and effective_query:
            result.entries = []
        else:
            result.error = str(exc)
    except Exception as exc:
        result.error = f"Failed to fetch lore list '{cfg.name}': {exc}"
    return result
