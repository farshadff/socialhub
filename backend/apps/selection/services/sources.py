"""Status changes on source records owned by other stories (trend topics belong to E02)."""


def mark_topic_used(topic_id: int) -> None:
    from apps.research.services import topics

    if topic_id is not None:
        topics.mark_used(topic_id)


def release_topic(topic_id: int) -> None:
    """A released idea goes back to `shortlisted` (E03-S04 rule 15)."""
    from apps.research.services import topics

    if topic_id is not None:
        topics.release(topic_id)
