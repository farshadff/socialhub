"""Feed reader protocol (E03-S01 rules 9–14).

A reader turns one `FeedSource` into `RawItem`s or raises `ReaderError(code)` with a code
from rule 16. New feed kinds are a new reader class plus a `FeedSource.kind` value.
"""

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from django.conf import settings

TIMEOUT_SECONDS = 15
MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3
MAX_ITEMS = 200

# Connection failures that E02's safe_fetch reports as "timeout"; feeds record them as
# `fetch_failed` and keep `timeout` for real timeouts (rule 9).

# Tests set this to an httpx2.MockTransport (see `use_transport`).
_transport = None


class ReaderError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail

    @property
    def retryable(self) -> bool:
        return self.code in ("timeout", "fetch_failed") or (
            self.code.startswith("http_") and self.code[5:].isdigit() and int(self.code[5:]) >= 500
        )


@dataclass
class RawItem:
    external_id: str
    title: str
    summary: str = ""
    url: str = ""
    image_url: str = ""
    published_at: datetime | None = None
    payload: dict = field(default_factory=dict)


@dataclass
class ReadResult:
    items: list[RawItem]
    skipped: int = 0


class FeedReader(Protocol):
    def read(self, source) -> ReadResult: ...


@contextmanager
def use_transport(transport):
    """Route feed fetches through `transport` (tests only)."""
    global _transport
    previous, _transport = _transport, transport
    try:
        yield
    finally:
        _transport = previous


def fetch(url: str, *, headers: dict | None = None, authenticated: bool = False) -> bytes:
    """GET `url` through `core.http.safe_fetch` and map its errors to feed status codes."""
    from apps.core import http

    try:
        result = http.safe_fetch(
            url,
            timeout=TIMEOUT_SECONDS,
            max_bytes=MAX_BYTES,
            max_redirects=0 if authenticated else MAX_REDIRECTS,
            headers=headers or {},
            transport=_transport,
        )
    except http.FetchError as exc:
        code = exc.code
        if code == "timeout" and str(exc).startswith(("Cannot resolve", "The connection failed")):
            code = "fetch_failed"
        raise ReaderError(code) from exc
    if result.truncated:
        raise ReaderError("too_large")
    return result.content


def user_agent() -> str:
    return getattr(settings, "SOCIALHUB_HTTP_USER_AGENT", "SocialHubBot/1.0")
