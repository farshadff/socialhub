from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import (
    CandidateViewSet,
    ConfirmView,
    FeedItemViewSet,
    FeedSourceViewSet,
    ProposalView,
    RankView,
)

router = SimpleRouter()
router.register("feeds/sources", FeedSourceViewSet, basename="feed-source")
router.register("feeds/items", FeedItemViewSet, basename="feed-item")
router.register("candidates", CandidateViewSet, basename="candidate")

urlpatterns = [
    path("selection/rank/", RankView.as_view(), name="selection-rank"),
    path("selection/proposal/", ProposalView.as_view(), name="selection-proposal"),
    path("selection/confirm/", ConfirmView.as_view(), name="selection-confirm"),
    *router.urls,
]
