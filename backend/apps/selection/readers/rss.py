"""RSS and Atom reader (E03-S01 rule 11)."""

import calendar
import hashlib
from datetime import UTC, datetime

import feedparser

from ..text import first_img_src, strip_html, trim, trim_payload
from .base import RawItem, ReaderError, ReadResult, fetch

_PAYLOAD_KEYS = (
    "id", "title", "link", "summary", "published", "updated", "author", "tags",
    "media_content", "media_thumbnail", "enclosures",
)


def _struct_to_dt(value):
    if not value:
        return None
    try:
        return datetime.fromtimestamp(calendar.timegm(value), tz=UTC)
    except (OverflowError, TypeError, ValueError):
        return None


def _image_url(entry, summary_html: str) -> str:
    for key in ("media_content", "media_thumbnail"):
        for media in entry.get(key) or []:
            url = media.get("url")
            if url:
                return url
    for enclosure in entry.get("enclosures") or []:
        if str(enclosure.get("type", "")).startswith("image/") and enclosure.get("href"):
            return enclosure["href"]
    return first_img_src(summary_html) or ""


def map_entry(entry) -> RawItem | None:
    title = trim(strip_html(entry.get("title", "")), 300)
    summary_html = entry.get("summary") or ""
    if not summary_html:
        contents = entry.get("content") or []
        summary_html = contents[0].get("value", "") if contents else ""
    published = _struct_to_dt(entry.get("published_parsed")) or _struct_to_dt(
        entry.get("updated_parsed")
    )
    link = entry.get("link") or ""
    external_id = entry.get("id") or link
    if not external_id:
        seed = f"{entry.get('title', '')}{entry.get('published', '')}"
        external_id = hashlib.sha256(seed.encode()).hexdigest()
    if not title:
        return None
    payload = {key: entry.get(key) for key in _PAYLOAD_KEYS if entry.get(key) is not None}
    return RawItem(
        external_id=str(external_id)[:500],
        title=title,
        summary=trim(strip_html(summary_html), 2000),
        url=link,
        image_url=_image_url(entry, summary_html),
        published_at=published,
        payload=trim_payload(payload),
    )


def parse(body: bytes) -> ReadResult:
    parsed = feedparser.parse(body)
    if not parsed.entries and (parsed.bozo or not parsed.get("version")):
        raise ReaderError("parse_failed")
    items, skipped = [], 0
    for entry in parsed.entries:
        item = map_entry(entry)
        if item is None:
            skipped += 1
        else:
            items.append(item)
    return ReadResult(items=items, skipped=skipped)


class RSSReader:
    def read(self, source) -> ReadResult:
        from .base import user_agent

        body = fetch(
            source.url,
            headers={
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
                "User-Agent": user_agent(),
            },
        )
        return parse(body)
