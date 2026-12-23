"""Selection settings (ARCHITECTURE.md, Research and selection) with their defaults.

Each value is read through a function so tests can use `override_settings`.
"""

from django.conf import settings

DEFAULT_WEIGHTS = {"evidence": 0.45, "goal_fit": 0.40, "freshness": 0.15}
DEFAULT_HALF_LIVES = {"trend": 5, "feed_item": 10, "repurpose": 21}


def weights() -> dict[str, float]:
    return dict(getattr(settings, "SOCIALHUB_SELECTION_WEIGHTS", DEFAULT_WEIGHTS))


def half_life_days() -> dict[str, float]:
    return {
        **DEFAULT_HALF_LIVES,
        **getattr(settings, "SOCIALHUB_SELECTION_HALF_LIFE_DAYS", {}),
    }


def topic_max_age_days() -> int:
    return int(getattr(settings, "SOCIALHUB_SELECTION_TOPIC_MAX_AGE_DAYS", 21))


def max_candidates() -> int:
    return int(getattr(settings, "SOCIALHUB_SELECTION_MAX_CANDIDATES", 60))


def batch_size() -> int:
    return int(getattr(settings, "SOCIALHUB_SELECTION_BATCH_SIZE", 20))


def duplicate_penalty() -> float:
    return float(getattr(settings, "SOCIALHUB_SELECTION_DUPLICATE_PENALTY", 0.5))


def min_score() -> float:
    return float(getattr(settings, "SOCIALHUB_SELECTION_MIN_SCORE", 40))


def weights_problem(value) -> str | None:
    """A message when the weights are unusable, else None (E03-S02 rule 23)."""
    if not isinstance(value, dict) or set(value) != set(DEFAULT_WEIGHTS):
        return "SOCIALHUB_SELECTION_WEIGHTS must have exactly the keys evidence, goal_fit, freshness."
    try:
        numbers = [float(v) for v in value.values()]
    except (TypeError, ValueError):
        return "SOCIALHUB_SELECTION_WEIGHTS values must be numbers."
    if any(n < 0 for n in numbers):
        return "SOCIALHUB_SELECTION_WEIGHTS values must not be negative."
    if abs(sum(numbers) - 1.0) > 0.001:
        return f"SOCIALHUB_SELECTION_WEIGHTS must sum to 1.0 (got {sum(numbers):.3f})."
    return None
