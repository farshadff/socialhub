"""`Idempotency-Key` support for create endpoints that must not run twice (API.md, Idempotency).

Usage on a DRF view method::

    @idempotent
    def post(self, request): ...

- No header: the request runs normally.
- First 2xx response for (user, method, path, key) is stored for 24 hours with a SHA-256 of the
  canonical JSON body; the same key and body replays it with `Idempotency-Replayed: true`.
- Same key, different body: `409 state_conflict` with `details.reason = idempotency_key_reused`.
- 4xx and 5xx responses are not stored, so the key can be reused after fixing the request.

Requests with the same key are serialised by an advisory lock, so a double click waits for the
first request and then gets its stored response.
"""

import hashlib
import json
from datetime import timedelta
from functools import wraps

from django.db import connection, transaction
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from . import clock
from .conflicts import StateConflict
from .exceptions import field_error
from .models import IdempotencyKey

HEADER = "Idempotency-Key"
REPLAYED_HEADER = "Idempotency-Replayed"
TTL = timedelta(hours=24)
MIN_LENGTH, MAX_LENGTH = 8, 64


def request_hash(data) -> str:
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _lock(user_id, method, path, key) -> None:
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            [f"idem:{user_id}:{method}:{path}:{key}"],
        )


def idempotent(view_method):
    @wraps(view_method)
    def wrapper(self, request, *args, **kwargs):
        key = request.headers.get(HEADER)
        if key is None:
            return view_method(self, request, *args, **kwargs)
        if not MIN_LENGTH <= len(key) <= MAX_LENGTH:
            raise field_error(HEADER, "invalid")

        method, path, user = request.method, request.path, request.user
        body_hash = request_hash(request.data)
        with transaction.atomic():
            _lock(user.pk, method, path, key)
            IdempotencyKey.objects.filter(
                user=user, method=method, path=path, key=key, created_at__lt=clock.now() - TTL
            ).delete()
            stored = IdempotencyKey.objects.filter(
                user=user, method=method, path=path, key=key
            ).first()
            if stored is not None:
                if stored.request_hash != body_hash:
                    raise StateConflict({"reason": "idempotency_key_reused"})
                return Response(
                    stored.response_body,
                    status=stored.response_status,
                    headers={REPLAYED_HEADER: "true"},
                )
            response = view_method(self, request, *args, **kwargs)
            if 200 <= response.status_code < 300:
                IdempotencyKey.objects.create(
                    user=user,
                    key=key,
                    method=method,
                    path=path,
                    request_hash=body_hash,
                    response_status=response.status_code,
                    response_body=json.loads(JSONRenderer().render(response.data) or b"null"),
                )
        return response

    return wrapper


def prune(now=None) -> int:
    deleted, _ = IdempotencyKey.objects.filter(created_at__lt=(now or clock.now()) - TTL).delete()
    return deleted
