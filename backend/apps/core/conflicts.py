"""`409 state_conflict` with `details` (API.md: data changed, key reused, resource referenced)."""

from rest_framework import status

from .exceptions import CodedAPIException


class StateConflict(CodedAPIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "state_conflict"
    default_code = "state_conflict"
    error_code = "state_conflict"
