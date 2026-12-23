"""Evidence, freshness, total and rank (E03-S02 rules 9–13, 23–24). Pure functions.

Learned weights or half-lives later replace only this module.
"""

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from .. import conf
from ..text import contains_word, normalize

FEED_BASE = 60
FEED_URL_BONUS = 15
FEED_LONG_SUMMARY_BONUS = 10
FEED_LONG_SUMMARY_CHARS = 200
FEED_TREND_BONUS = 15
REPURPOSE_NO_RATIO = 60


def _round(value: float) -> int:
    """Round half up, so 62.5 → 63 (Python's round() would give 62)."""
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _round2(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def clamp(value: float, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, value))


def trend_evidence(topic_evidence_score: int | None) -> int:
    return clamp(int(topic_evidence_score or 0))


def matches_any_keyword(text: str, keywords) -> bool:
    haystack = normalize(text)
    return any(contains_word(haystack, keyword) for keyword in keywords)


def feed_item_evidence(*, url: str, summary: str, title: str, trend_keywords) -> int:
    score = FEED_BASE
    if url:
        score += FEED_URL_BONUS
    if len(summary or "") >= FEED_LONG_SUMMARY_CHARS:
        score += FEED_LONG_SUMMARY_BONUS
    if matches_any_keyword(f"{title}\n{summary}", trend_keywords):
        score += FEED_TREND_BONUS
    return clamp(score)


def repurpose_evidence(baseline_ratio) -> int:
    if baseline_ratio is None:
        return REPURPOSE_NO_RATIO
    return clamp(_round(50 + 25 * (float(baseline_ratio) - 1)), 50, 100)


def freshness(reference_time: datetime, now: datetime, half_life_days: float) -> int:
    age_days = max(0.0, (now - reference_time).total_seconds() / 86400)
    return clamp(_round(100 * 0.5 ** (age_days / half_life_days)))


def pre_score(evidence: int, freshness_score: int) -> float:
    """Ordering used for the candidate cap and batching (rule 8)."""
    return 0.75 * evidence + 0.25 * freshness_score


def total(evidence: int, goal_fit: int, freshness_score: int, *, duplicate: bool) -> Decimal:
    w = conf.weights()
    value = _round2(
        float(w["evidence"]) * evidence
        + float(w["goal_fit"]) * goal_fit
        + float(w["freshness"]) * freshness_score
    )
    if duplicate:
        value = _round2(value * Decimal(str(conf.duplicate_penalty())))
    return value


def rank_key(candidate) -> tuple:
    """Total desc, evidence desc, freshness desc, id asc (rule 24)."""
    return (
        -(candidate.total_score if candidate.total_score is not None else Decimal("-1")),
        -(candidate.evidence_score or 0),
        -(candidate.freshness_score or 0),
        candidate.pk,
    )
