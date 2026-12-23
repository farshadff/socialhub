"""Serve feeds from fixtures through httpx2.MockTransport with stubbed DNS (no network)."""

from contextlib import ExitStack
from pathlib import Path
from unittest import mock

import httpx2 as httpx

from apps.selection.readers.base import use_transport

FIXTURES = Path(__file__).parent / "fixtures"
PUBLIC_IP = "93.184.216.34"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


class FeedServer:
    """`routes` maps a URL to bytes, an int status, an (status, bytes, headers) tuple,
    or an exception instance to raise."""

    def __init__(self, routes: dict, resolve: dict | None = None):
        self.routes = routes
        self.resolve = resolve or {}
        self.requests: list[httpx.Request] = []
        self._stack = ExitStack()

    def _handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        value = self.routes.get(str(request.url), 404)
        if isinstance(value, BaseException):
            raise value
        if isinstance(value, int):
            return httpx.Response(value, content=b"")
        if isinstance(value, tuple):
            status, body, headers = value
            return httpx.Response(status, content=body, headers=headers)
        return httpx.Response(200, content=value)

    def _resolver(self, host: str) -> list[str]:
        return self.resolve.get(host, [PUBLIC_IP])

    def _addrinfo(self, host, *args, **kwargs):
        return [(None, None, None, None, (address, 0)) for address in self._resolver(host)]

    def __enter__(self):
        self._stack.enter_context(use_transport(httpx.MockTransport(self._handler)))
        self._stack.enter_context(mock.patch("apps.core.http.socket.getaddrinfo", self._addrinfo))
        self._stack.enter_context(mock.patch("apps.selection.services.feeds._sleep", lambda s: None))
        return self

    def __exit__(self, *exc):
        self._stack.close()
        return False
