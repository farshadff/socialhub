"""PostgreSQL advisory transaction locks for selection writes."""

from django.db import connection

_PLAN_NAMESPACE = 3003  # any fixed int; keeps plan locks apart from other lock users


def lock_plan(plan_id: int) -> None:
    """Serialise rank writing, reject/restore and confirm for one plan (E03-S02 Locking).

    Must be called inside a transaction; the lock is released at commit or rollback.
    """
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [_PLAN_NAMESPACE, int(plan_id)])
