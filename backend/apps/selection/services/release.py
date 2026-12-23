"""Return a selected idea to the candidates when its item is cancelled (E03-S04 rule 15)."""

from apps.core import clock

from ..models import Candidate, FeedItem, RepurposeTask
from . import sources


def release_candidate(candidate_id: int) -> None:
    """Candidate → `candidate` (no rank until the next ranking); its source → usable again.

    Runs inside the cancel transaction.
    """
    candidate = Candidate.objects.select_for_update().get(pk=candidate_id)
    if candidate.status != Candidate.Status.SELECTED:
        return
    candidate.status = Candidate.Status.CANDIDATE
    candidate.rank = None
    candidate.proposed_slot = None
    candidate.ranked_at = None
    candidate.save(update_fields=["status", "rank", "proposed_slot", "ranked_at", "updated_at"])
    if candidate.kind == Candidate.Kind.TREND:
        sources.release_topic(candidate.topic_id)
    elif candidate.kind == Candidate.Kind.FEED_ITEM:
        FeedItem.objects.filter(pk=candidate.feed_item_id, status=FeedItem.Status.USED).update(
            status=FeedItem.Status.ELIGIBLE, updated_at=clock.now()
        )
    else:
        RepurposeTask.objects.filter(
            pk=candidate.repurpose_task_id, status=RepurposeTask.Status.USED
        ).update(status=RepurposeTask.Status.OPEN, updated_at=clock.now())
