"""JSON endpoint reader with a dot-path field mapping (E03-S01 rules 6 and 12)."""

import json
import os
from datetime import UTC, datetime

from django.utils.dateparse import parse_datetime

from ..text import strip_html, trim, trim_payload
from .base import RawItem, ReaderError, ReadResult, fetch, user_agent

_MISSING = object()


def walk(data, path: str):
    """Follow a dot path (`data.items`, `images.0.url`); `_MISSING` when it does not exist."""
    if path == "":
        return data
    current = data
    for part in path.split("."):
        if isinstance(current, dict):
            if part not in current:
                return _MISSING
            current = current[part]
        elif isinstance(current, list) and part.isdigit():
            index = int(part)
            if index >= len(current):
                return _MISSING
            current = current[index]
        else:
            return _MISSING
    return current


def parse_published(value) -> datetime | None:
    """ISO 8601 or Unix seconds; anything else is None."""
    if value is None or value is _MISSING or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromtimestamp(float(text), tz=UTC)
    except ValueError:
        pass
    parsed = parse_datetime(text.replace("Z", "+00:00"))
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _text(value) -> str:
    if value is _MISSING or value is None or isinstance(value, (dict, list)):
        return ""
    return str(value).strip()


def auth_header(env_name: str) -> tuple[str, str]:
    """Read one `Header-Name: value` from the environment. The value is never stored or logged."""
    raw = os.environ.get(env_name, "")
    name, sep, value = raw.partition(":")
    if not raw or not sep or not name.strip() or not value.strip():
        raise ReaderError("auth_header_missing")
    return name.strip(), value.strip()


def _optional(entry: dict, fields: dict, key: str):
    path = fields.get(key)
    return walk(entry, path) if path else _MISSING


def map_items(data, config: dict) -> ReadResult:
    items_node = walk(data, config.get("items_path", "") or "")
    if items_node is _MISSING or not isinstance(items_node, list):
        raise ReaderError("mapping_failed")
    fields = config.get("fields") or {}
    items, skipped = [], 0
    for entry in items_node:
        if not isinstance(entry, dict):
            skipped += 1
            continue
        external_id = _text(walk(entry, fields["external_id"]))
        title = trim(strip_html(_text(walk(entry, fields["title"]))), 300)
        if not external_id or not title:
            skipped += 1
            continue
        items.append(
            RawItem(
                external_id=external_id[:500],
                title=title,
                summary=trim(strip_html(_text(_optional(entry, fields, "summary"))), 2000),
                url=_text(_optional(entry, fields, "url")),
                image_url=_text(_optional(entry, fields, "image_url")),
                published_at=parse_published(_optional(entry, fields, "published_at")),
                payload=trim_payload(entry),
            )
        )
    return ReadResult(items=items, skipped=skipped)


class JSONAPIReader:
    def read(self, source) -> ReadResult:
        config = source.config or {}
        headers = {"Accept": "application/json", "User-Agent": user_agent()}
        env_name = config.get("auth_header_env")
        if env_name:
            if not source.url.startswith("https://") or os.environ.get(f"{env_name}_URL") != source.url:
                raise ReaderError("auth_header_missing")
            name, value = auth_header(env_name)
            headers[name] = value
        body = fetch(source.url, headers=headers, authenticated=bool(env_name))
        try:
            data = json.loads(body)
        except (UnicodeDecodeError, ValueError):
            raise ReaderError("parse_failed") from None
        return map_items(data, config)
