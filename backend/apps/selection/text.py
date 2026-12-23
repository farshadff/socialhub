"""Text helpers for feeds and candidates: HTML stripping, trimming, normalization."""

import html
import json
import re
import unicodedata
from html.parser import HTMLParser

_WS = re.compile(r"\s+")
_ZERO_WIDTH = dict.fromkeys(map(ord, "‌​‍⁠﻿"))


class _Stripper(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.first_img: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "img" and self.first_img is None:
            src = dict(attrs).get("src")
            if src:
                self.first_img = src
        if tag in ("br", "p", "div", "li"):
            self.parts.append(" ")

    def handle_data(self, data):
        self.parts.append(data)


def strip_html(value: str | None) -> str:
    if not value:
        return ""
    parser = _Stripper()
    parser.feed(value)
    parser.close()
    return collapse_ws(html.unescape("".join(parser.parts)))


def first_img_src(value: str | None) -> str | None:
    if not value:
        return None
    parser = _Stripper()
    parser.feed(value)
    parser.close()
    return parser.first_img


def collapse_ws(value: str) -> str:
    return _WS.sub(" ", value).strip()


def trim(value: str | None, limit: int) -> str:
    value = (value or "").strip()
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def normalize(value: str) -> str:
    """NFKC, zero-width characters removed, case-folded (keyword matching, E03-S02 rule 10)."""
    return unicodedata.normalize("NFKC", value or "").translate(_ZERO_WIDTH).casefold()


def normalize_title(value: str) -> str:
    """Case-folded with punctuation and whitespace removed (duplicate check, rule 19)."""
    text = normalize(value)
    return "".join(ch for ch in text if unicodedata.category(ch)[0] in ("L", "N", "M"))


def contains_word(haystack_normalized: str, keyword: str) -> bool:
    """Whole-word, case-insensitive match after normalization."""
    needle = normalize(keyword).strip()
    if not needle:
        return False
    pattern = r"(?<![\w])" + re.escape(needle) + r"(?![\w])"
    return re.search(pattern, haystack_normalized) is not None


def trim_payload(obj, limit: int = 8192):
    """JSON-safe copy of `obj` whose serialization is at most `limit` bytes.

    Long strings are shortened first; if that is not enough, keys are dropped from the end.
    """

    def size(value) -> int:
        return len(json.dumps(value, ensure_ascii=False, default=str).encode())

    data = json.loads(json.dumps(obj, ensure_ascii=False, default=str))
    if size(data) <= limit:
        return data
    if not isinstance(data, dict):
        return {"truncated": True, "value": str(data)[: limit // 2]}
    for cap in (2000, 500, 200, 50):
        data = {k: (v[:cap] if isinstance(v, str) else v) for k, v in data.items()}
        if size(data) <= limit:
            return {**data, "_truncated": True}
    keys = list(data)
    while keys and size(data) > limit:
        data.pop(keys.pop())
    data["_truncated"] = True
    return data
