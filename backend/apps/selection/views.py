from django.db.models import F, OuterRef, Subquery
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ErrorDetail, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.content.models import ContentItem
from apps.core import jobs
from apps.core.exceptions import field_error
from apps.core.idempotency import idempotent
from apps.core.query import (
    bool_param,
    csv_param,
    date_param,
    int_param,
    ordering_param,
    require_account,
)
from apps.planning.models import WeeklyPlan

from .models import Candidate, FeedItem, FeedSource
from .serializers import (
    CandidatePatchSerializer,
    CandidateSerializer,
    ConfirmSerializer,
    FeedItemPatchSerializer,
    FeedItemSerializer,
    FeedSourceSerializer,
    ManualFeedItemSerializer,
    RankRequestSerializer,
    created_item_dict,
)
from .services import confirm, feeds, proposal, ranking


def _job_response(job):
    return Response({"job": jobs.job_payload(job)}, status=status.HTTP_202_ACCEPTED)


# --- feed sources ---------------------------------------------------------------------------


class FeedSourceViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = FeedSourceSerializer
    http_method_names = ["get", "post", "patch", "delete"]
    pagination_class = None  # at most 20 per account; still returned in the list envelope

    def get_queryset(self):
        return feeds.with_item_counts(FeedSource.objects.all())

    def list(self, request, *args, **kwargs):
        account = require_account(request)
        qs = self.get_queryset().filter(account=account)
        if kinds := csv_param(request, "kind", FeedSource.Kind.values):
            qs = qs.filter(kind__in=kinds)
        if (active := bool_param(request, "active")) is not None:
            qs = qs.filter(active=active)
        ordering = ordering_param(request, ("name", "-last_synced_at"), "name")
        if ordering == "name":
            qs = qs.order_by("name", "id")
        else:
            qs = qs.order_by(F("last_synced_at").desc(nulls_last=True), "id")
        data = self.get_serializer(qs, many=True).data
        return Response({"count": len(data), "next": None, "previous": None, "results": data})

    def perform_destroy(self, instance):
        feeds.delete_source(instance)

    @action(detail=True, methods=["post"])
    def sync(self, request, pk=None):
        source = self.get_object()
        if source.kind == FeedSource.Kind.MANUAL:
            raise field_error("kind", "not_syncable")
        job = jobs.start_job(
            "feeds.sync",
            target_id=source.pk,
            account=source.account,
            user=request.user,
            request_id=getattr(request, "request_id", None),
        )
        return _job_response(job)


# --- feed items -----------------------------------------------------------------------------


def _latest_content_item(field: str):
    return Subquery(
        ContentItem.objects.filter(candidate__feed_item=OuterRef("pk"))
        .order_by("-id")
        .values(field)[:1]
    )


class FeedItemViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    http_method_names = ["get", "post", "patch"]

    def get_queryset(self):
        return FeedItem.objects.select_related("source").annotate(
            latest_content_item_id=_latest_content_item("id"),
            latest_content_item_status=_latest_content_item("status"),
        )

    def get_serializer_class(self):
        return FeedItemSerializer

    def filter_queryset(self, queryset):
        if self.action != "list":
            return queryset
        request = self.request
        qs = queryset.filter(account=require_account(request))
        if (source := int_param(request, "source")) is not None:
            qs = qs.filter(source_id=source)
        if statuses := csv_param(request, "status", FeedItem.Status.values):
            qs = qs.filter(status__in=statuses)
        if search := request.query_params.get("search", "").strip():
            qs = qs.filter(title__icontains=search)
        if after := date_param(request, "published_after"):
            qs = qs.filter(published_at__date__gte=after)
        ordering = ordering_param(
            request, ("-published_at", "published_at", "-created_at"), "-published_at"
        )
        order = {
            "-published_at": [F("published_at").desc(nulls_last=True), "-id"],
            "published_at": [F("published_at").asc(nulls_last=True), "id"],
            "-created_at": ["-created_at", "-id"],
        }[ordering]
        return qs.order_by(*order)

    def create(self, request, *args, **kwargs):
        body = ManualFeedItemSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = dict(body.validated_data)
        account = data.pop("account")
        item = feeds.create_manual_item(account, **data)
        out = FeedItemSerializer(self.get_queryset().get(pk=item.pk)).data
        return Response(out, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        item = self.get_object()
        body = FeedItemPatchSerializer(item, data=request.data, partial=True)
        body.is_valid(raise_exception=True)
        data = dict(body.validated_data)
        new_status = data.pop("status", None)
        if data:
            for name, value in data.items():
                setattr(item, name, value)
            item.save(update_fields=[*data, "updated_at"])
        if new_status is not None:
            feeds.change_item_status(item, new_status)
        return Response(FeedItemSerializer(self.get_queryset().get(pk=item.pk)).data)

    def update(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)


# --- candidates -----------------------------------------------------------------------------


def _plan_for(request, account=None, *, param="plan"):
    plan_id = int_param(request, param, required=True)
    plan = WeeklyPlan.objects.select_related("account").filter(pk=plan_id).first()
    if plan is None or (account is not None and plan.account_id != account.pk):
        raise field_error(param, "does_not_exist")
    return plan


CANDIDATE_ORDERINGS = {
    "rank": [F("rank").asc(nulls_last=True), "id"],
    "-total_score": [F("total_score").desc(nulls_last=True), "id"],
    "-ranked_at": [F("ranked_at").desc(nulls_last=True), "id"],
}


class CandidateViewSet(mixins.ListModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = CandidateSerializer
    http_method_names = ["get", "patch"]

    def get_queryset(self):
        return Candidate.objects.select_related(
            "topic",
            "feed_item",
            "repurpose_task__source_publication",
            "duplicate_of",
            "proposed_slot",
        )

    def filter_queryset(self, queryset):
        if self.action != "list":
            return queryset
        request = self.request
        account = require_account(request)
        plan = _plan_for(request, account)
        qs = queryset.filter(plan=plan)
        if statuses := csv_param(request, "status", Candidate.Status.values):
            qs = qs.filter(status__in=statuses)
        if kinds := csv_param(request, "kind", Candidate.Kind.values):
            qs = qs.filter(kind__in=kinds)
        if (duplicate := bool_param(request, "duplicate")) is not None:
            qs = qs.filter(duplicate_of__isnull=not duplicate)
        ordering = ordering_param(request, tuple(CANDIDATE_ORDERINGS), "rank")
        return qs.order_by(*CANDIDATE_ORDERINGS[ordering])

    def partial_update(self, request, *args, **kwargs):
        candidate = self.get_object()
        body = CandidatePatchSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        updated = ranking.change_status(candidate, body.validated_data["status"])
        return Response(CandidateSerializer(self.get_queryset().get(pk=updated.pk)).data)

    def update(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)


# --- rank, proposal, confirm ----------------------------------------------------------------


class RankView(APIView):
    def post(self, request):
        body = RankRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        plan = WeeklyPlan.objects.select_related("account").filter(
            pk=body.validated_data["plan"]
        ).first()
        if plan is None:
            raise field_error("plan", "does_not_exist")
        job = ranking.start_rank(
            plan, user=request.user, request_id=getattr(request, "request_id", None)
        )
        return _job_response(job)


class ProposalView(APIView):
    def get(self, request):
        account = require_account(request)
        plan = _plan_for(request, account)
        return Response(proposal.read(plan))


class ConfirmView(APIView):
    @idempotent
    def post(self, request):
        body = ConfirmSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        plan = WeeklyPlan.objects.select_related("account").filter(
            pk=body.validated_data["plan"]
        ).first()
        if plan is None:
            raise ValidationError({"plan": [ErrorDetail("does_not_exist", code="does_not_exist")]})
        assignments = [
            confirm.Assignment(candidate=a["candidate"], slot=a["slot"])
            for a in body.validated_data["assignments"]
        ]
        items = confirm.confirm(plan, assignments, actor=request.user)
        return Response(
            {
                "plan": plan.pk,
                "created": [created_item_dict(item) for item in items],
                "open_slots_remaining": confirm.open_slots_remaining(plan),
            },
            status=status.HTTP_201_CREATED,
        )
