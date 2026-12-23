"""Query-parameter helpers shared by list endpoints (API.md, Account scope and Shapes)."""

from datetime import date, datetime

from django.utils.dateparse import parse_date, parse_datetime

from .exceptions import field_error


def require_account(request, param: str = "account"):
    """The `?account=` of a list endpoint; 400 on `account` when missing or unknown."""
    from apps.accounts.models import InstagramAccount

    raw = request.query_params.get(param)
    if raw in (None, ""):
        raise field_error(param, "required")
    try:
        return InstagramAccount.objects.get(pk=int(raw))
    except (ValueError, InstagramAccount.DoesNotExist):
        raise field_error(param, "does_not_exist") from None


def csv_param(request, param: str, allowed=None) -> list[str]:
    """Comma-separated filter values; 400 `invalid_choice` for a value outside `allowed`."""
    raw = request.query_params.get(param)
    if raw in (None, ""):
        return []
    values = [part.strip() for part in raw.split(",") if part.strip()]
    if allowed is not None:
        allowed = {str(a) for a in allowed}
        if any(value not in allowed for value in values):
            raise field_error(param, "invalid_choice")
    return values


def bool_param(request, param: str) -> bool | None:
    raw = request.query_params.get(param)
    if raw in (None, ""):
        return None
    if raw.lower() in ("true", "1"):
        return True
    if raw.lower() in ("false", "0"):
        return False
    raise field_error(param, "invalid")


def int_param(request, param: str, *, required: bool = False) -> int | None:
    raw = request.query_params.get(param)
    if raw in (None, ""):
        if required:
            raise field_error(param, "required")
        return None
    try:
        return int(raw)
    except ValueError:
        raise field_error(param, "invalid") from None


def datetime_param(request, param: str) -> datetime | None:
    raw = request.query_params.get(param)
    if raw in (None, ""):
        return None
    value = parse_datetime(raw)
    if value is None:
        raise field_error(param, "invalid")
    return value


def date_param(request, param: str) -> date | None:
    raw = request.query_params.get(param)
    if raw in (None, ""):
        return None
    value = parse_date(raw)
    if value is None:
        raise field_error(param, "invalid")
    return value


def ordering_param(request, allowed: tuple[str, ...], default: str) -> str:
    raw = request.query_params.get("ordering") or default
    if raw not in allowed:
        raise field_error("ordering", "invalid_choice")
    return raw
