"""Startup checks: selection weights must sum to 1.0, the other settings must be in range."""

from django.conf import settings
from django.core.checks import Error, register

from . import conf


@register()
def check_selection_settings(app_configs, **kwargs):
    errors = []
    problem = conf.weights_problem(conf.weights())
    if problem:
        errors.append(Error(problem, id="selection.E001"))
    half_lives = conf.half_life_days()
    if any(not isinstance(v, (int, float)) or v <= 0 for v in half_lives.values()):
        errors.append(
            Error("SOCIALHUB_SELECTION_HALF_LIFE_DAYS values must be positive.", id="selection.E002")
        )
    if not 0 < conf.duplicate_penalty() <= 1:
        errors.append(
            Error("SOCIALHUB_SELECTION_DUPLICATE_PENALTY must be in (0, 1].", id="selection.E003")
        )
    if not 1 <= conf.batch_size() <= 20:
        errors.append(Error("SOCIALHUB_SELECTION_BATCH_SIZE must be 1–20.", id="selection.E004"))
    if conf.max_candidates() < 1:
        errors.append(
            Error("SOCIALHUB_SELECTION_MAX_CANDIDATES must be at least 1.", id="selection.E005")
        )
    hashtags = getattr(settings, "SOCIALHUB_MAX_HASHTAGS", 5)
    if not isinstance(hashtags, int) or not 0 <= hashtags <= 30:
        errors.append(Error("SOCIALHUB_MAX_HASHTAGS must be an integer 0–30.", id="selection.E006"))
    return errors
