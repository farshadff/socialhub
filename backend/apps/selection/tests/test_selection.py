import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest import mock, skipUnless

from django.db import connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from rest_framework.test import APITestCase

from apps.content.models import ContentItem
from apps.content.services import pipeline
from apps.selection.tests.factories import (
    make_candidate,
    make_feed_item,
    make_plan,
    make_repurpose_task,
    make_slot,
    make_topic,
    make_user,
)
from apps.core import clock, jobs
from apps.core.conflicts import StateConflict
from apps.core.models import IdempotencyKey
from apps.planning.models import PlanSlot
from apps.selection.models import Candidate
from apps.selection.services import confirm, proposal, ranking
from apps.selection.services.proposal import CandidateInfo, Match, SlotInfo, match

T0 = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)


class MatchTests(SimpleTestCase):
    def slots(self):
        return [
            SlotInfo(1, T0, "reel", "educate"),  # Saturday
            SlotInfo(2, T0 + timedelta(days=1), "story", None),  # Sunday
            SlotInfo(3, T0 + timedelta(days=2), "feed_post", "build_trust"),  # Monday
        ]

    def test_story_example(self):  # AC 1
        candidates = [
            CandidateInfo(11, ("reel", "story"), "educate"),
            CandidateInfo(12, ("feed_post",), "attract"),
            CandidateInfo(13, ("reel",), "educate"),
            CandidateInfo(14, ("story", "reel"), "engage"),
        ]
        self.assertEqual(
            match(self.slots(), candidates),
            [Match(11, 1, 3, 2), Match(12, 3, 3, 0), Match(14, 2, 3, 1)],
        )

    def test_empty_formats_fit_every_slot_with_one_point(self):
        self.assertEqual(match(self.slots(), [CandidateInfo(1, (), None)]), [Match(1, 2, 1, 1)])

    def test_incompatible_candidate_stays_unassigned(self):
        self.assertEqual(match(self.slots()[:1], [CandidateInfo(1, ("story",), None)]), [])

    def test_ties_go_to_the_earliest_slot(self):
        slots = [SlotInfo(9, T0 + timedelta(days=1), "reel", None), SlotInfo(8, T0, "reel", None)]
        self.assertEqual(match(slots, [CandidateInfo(1, ("reel",), None)])[0].slot_id, 8)

    def test_more_candidates_than_slots_and_determinism(self):
        candidates = [CandidateInfo(i, ("reel", "story", "feed_post"), None) for i in range(10)]
        first = match(self.slots(), candidates)
        self.assertEqual(len(first), 3)
        self.assertEqual(first, match(self.slots(), candidates))


class ProposalFixture:
    def setUp(self):
        super().setUp()
        patcher = mock.patch("apps.core.jobs._enqueue")
        patcher.start()
        self.addCleanup(patcher.stop)
        self._handlers = dict(pipeline._handlers)
        pipeline._handlers.clear()
        self.addCleanup(self._restore_handlers)
        self.plan = make_plan()
        self.account = self.plan.account

    def _restore_handlers(self):
        pipeline._handlers.clear()
        pipeline._handlers.update(self._handlers)

    def scored(self, rank, *, formats=("reel",), role="educate", total="70", kind="feed_item", **kw):
        return make_candidate(
            self.plan,
            kind=kind,
            rank=rank,
            total_score=Decimal(total),
            evidence_score=70,
            goal_fit_score=70,
            freshness_score=70,
            suggested_formats=list(formats),
            suggested_role=role,
            ranked_at=clock.now(),
            **kw,
        )


class ProposalBuildTests(ProposalFixture, TestCase):
    def test_duplicates_low_scores_and_past_slots_are_left_out(self):  # AC 2, 3, 4
        from apps.selection.tests.factories import make_item

        future = make_slot(self.plan, format="reel")
        make_slot(self.plan, format="reel", at=clock.now() - timedelta(hours=2))
        dup = self.scored(1, total="90")
        dup.duplicate_of = make_item(plan=self.plan, title="Recent post")
        dup.save()
        low = self.scored(2, total="35")
        good = self.scored(3, total="60")
        summary = proposal.build(self.plan)
        self.assertEqual(summary.proposed, 1)
        good.refresh_from_db()
        self.assertEqual((good.status, good.proposed_slot_id), ("proposed", future.pk))
        for c in (dup, low):
            c.refresh_from_db()
            self.assertEqual(c.status, "candidate")

    def test_read_marks_changed_slots(self):
        slot = make_slot(self.plan, format="reel")
        self.scored(1)
        proposal.build(self.plan)
        PlanSlot.objects.filter(pk=slot.pk).update(status="skipped")
        data = proposal.read(self.plan)
        self.assertEqual(data["assignments"], [])
        self.assertIn("slots_changed", data["warnings"])


class ConfirmAPITests(ProposalFixture, APITestCase):
    def setUp(self):
        super().setUp()
        self.user = make_user()
        self.client.force_authenticate(self.user)
        self.reel = make_slot(self.plan, format="reel", role="educate")
        self.post_slot = make_slot(self.plan, format="feed_post", role="build_trust")
        self.story = make_slot(self.plan, format="story")

    def confirm(self, assignments, key=None, plan=None):
        headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
        return self.client.post(
            "/api/v1/selection/confirm/",
            {"plan": (plan or self.plan).pk, "assignments": assignments},
            format="json",
            **headers,
        )

    def test_proposal_endpoint_shape(self):
        self.scored(1, formats=("reel", "story"))
        self.scored(2, formats=("feed_post",), role="attract")
        proposal.build(self.plan)
        data = self.client.get(
            "/api/v1/selection/proposal/", {"account": self.account.pk, "plan": self.plan.pk}
        ).json()
        self.assertEqual(len(data["assignments"]), 2)
        first = data["assignments"][0]
        self.assertEqual(first["fit"], {"format_points": 3, "role_points": 2,
                                        "format_match": True, "role_match": True})
        self.assertEqual([s["id"] for s in data["unfilled_slots"]], [self.story.pk])
        self.assertFalse(data["autopilot"])
        self.assertIsNotNone(data["ranked_at"])

    def test_three_assignments_create_items(self):  # AC 5, 6, 7, 15
        topic = make_topic(self.account, status="shortlisted")
        trend = self.scored(1, kind="trend", record=topic)
        feed_item = make_feed_item(self.account)
        attract = self.scored(2, formats=("feed_post",), role="attract", record=feed_item)
        task = make_repurpose_task(self.account)
        Candidate.objects.filter(repurpose_task=task).delete()
        repurpose = self.scored(3, kind="repurpose", record=task, formats=("story",), role="engage")
        advance = mock.Mock()
        with mock.patch.object(pipeline, "advance", advance), \
                self.captureOnCommitCallbacks(execute=True):
            response = self.confirm([
                {"candidate": trend.pk, "slot": self.reel.pk},
                {"candidate": attract.pk, "slot": self.post_slot.pk},
                {"candidate": repurpose.pk, "slot": self.story.pk},
            ])
        self.assertEqual(response.status_code, 201, response.json())
        body = response.json()
        self.assertEqual(body["open_slots_remaining"], 0)
        reel_item, post_item, story_item = body["created"]
        self.assertEqual((reel_item["media_kind"], reel_item["production_mode"]), ("video", "motion"))
        self.assertEqual(post_item["role"], "build_trust")  # slot role wins
        self.assertEqual(story_item["role"], "engage")  # slot has none → candidate's
        self.assertEqual((story_item["media_kind"], story_item["production_mode"]), ("image", "design"))
        for slot in (self.reel, self.post_slot, self.story):
            slot.refresh_from_db()
            self.assertEqual(slot.status, "reserved")
        for c in (trend, attract, repurpose):
            c.refresh_from_db()
            self.assertEqual(c.status, "selected")
        topic.refresh_from_db()
        feed_item.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual((topic.status, feed_item.status, task.status), ("used", "used", "used"))
        item = ContentItem.objects.get(pk=reel_item["id"])
        event = item.events.get()
        self.assertEqual((event.to_status, event.actor), ("selected", self.user))
        self.assertTrue(event.message.startswith("Selected for the reel slot on "))
        self.assertEqual(event.data["candidate_id"], trend.pk)
        self.assertEqual(advance.call_count, 3)

    def test_invalid_assignment_creates_nothing(self):  # AC 8 and all-or-nothing
        first, second = self.scored(1), self.scored(2, formats=("feed_post",))
        PlanSlot.objects.filter(pk=self.post_slot.pk).update(status="reserved")
        response = self.confirm([
            {"candidate": first.pk, "slot": self.reel.pk},
            {"candidate": second.pk, "slot": self.post_slot.pk},
        ])
        self.assertEqual(response.status_code, 400)
        fields = [(f["path"], f["code"]) for f in response.json()["error"]["fields"]]
        self.assertEqual(fields, [("assignments.1.slot", "slot_not_open")])
        self.assertFalse(ContentItem.objects.exists())

    def test_error_table(self):
        other_plan = make_plan(self.account, weeks_ahead=1)
        foreign = make_candidate(other_plan)
        selected = self.scored(1, status="selected")
        ok = self.scored(2)
        past = make_slot(self.plan, at=clock.now() - timedelta(minutes=5))
        cases = [
            ([], "assignments", "min_length"),
            ([{"candidate": ok.pk, "slot": self.reel.pk}] * 2, "assignments.1.candidate", "duplicate"),
            ([{"candidate": foreign.pk, "slot": self.reel.pk}], "assignments.0.candidate", "does_not_exist"),
            ([{"candidate": selected.pk, "slot": self.reel.pk}], "assignments.0.candidate", "not_selectable"),
            ([{"candidate": ok.pk, "slot": 999999}], "assignments.0.slot", "does_not_exist"),
            ([{"candidate": ok.pk, "slot": past.pk}], "assignments.0.slot", "slot_in_past"),
        ]
        for assignments, path, code in cases:
            with self.subTest(path=path, code=code):
                response = self.confirm(assignments)
                self.assertEqual(response.status_code, 400)
                fields = [(f["path"], f["code"]) for f in response.json()["error"]["fields"]]
                self.assertIn((path, code), fields)
        too_many = [{"candidate": i, "slot": i} for i in range(51)]
        self.assertEqual(self.confirm(too_many).json()["error"]["fields"][0]["code"], "max_length")

    def test_duplicate_flagged_candidate_is_accepted_from_a_person(self):
        from apps.selection.tests.factories import make_item

        dup = self.scored(1)
        dup.duplicate_of = make_item(plan=self.plan)
        dup.save()
        self.assertEqual(self.confirm([{"candidate": dup.pk, "slot": self.story.pk}]).status_code, 201)

    def test_draft_plan_is_refused(self):  # AC 11
        draft = make_plan(self.account, status="draft", weeks_ahead=1)
        response = self.confirm([{"candidate": 1, "slot": 1}], plan=draft)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["details"]["allowed_statuses"], ["active"])

    def test_idempotent_replay_and_reuse(self):  # AC 9, 10
        candidate = self.scored(1)
        body = [{"candidate": candidate.pk, "slot": self.reel.pk}]
        first = self.confirm(body, key="6f1c2b9e-3d0a-4a53")
        replay = self.confirm(body, key="6f1c2b9e-3d0a-4a53")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(replay.status_code, 201)
        self.assertEqual(replay.json(), first.json())
        self.assertEqual(replay["Idempotency-Replayed"], "true")
        self.assertEqual(ContentItem.objects.count(), 1)
        other = self.confirm([{"candidate": candidate.pk, "slot": self.story.pk}], key="6f1c2b9e-3d0a-4a53")
        self.assertEqual(other.status_code, 409)
        self.assertEqual(other.json()["error"]["details"]["reason"], "idempotency_key_reused")

    def test_failed_request_is_not_stored_and_keys_expire(self):
        bad = self.confirm([{"candidate": 999999, "slot": self.reel.pk}], key="retry-key-1")
        self.assertEqual(bad.status_code, 400)
        self.assertFalse(IdempotencyKey.objects.exists())
        candidate = self.scored(1)
        ok = self.confirm([{"candidate": candidate.pk, "slot": self.reel.pk}], key="retry-key-1")
        self.assertEqual(ok.status_code, 201)
        IdempotencyKey.objects.update(created_at=clock.now() - timedelta(hours=25))
        from apps.core.idempotency import prune

        self.assertEqual(prune(), 1)

    def test_short_key_is_rejected(self):
        self.assertEqual(self.confirm([], key="short").status_code, 400)

    def test_remaining_candidates_are_rematched(self):
        first = self.scored(1, formats=("reel", "story"))
        second = self.scored(2, formats=("reel", "story"))
        proposal.build(self.plan)
        second.refresh_from_db()
        self.assertEqual(second.proposed_slot_id, self.story.pk)
        self.confirm([{"candidate": first.pk, "slot": self.story.pk}])
        second.refresh_from_db()
        self.assertEqual((second.status, second.proposed_slot_id), ("proposed", self.reel.pk))


class AutopilotTests(ProposalFixture, TestCase):
    def setUp(self):
        super().setUp()
        # The fake provider suggests `feed_post` for feed items: four compatible slots.
        for _ in range(4):
            make_slot(self.plan, format="feed_post")
        for _ in range(4):
            make_feed_item(self.account, url="https://example.com/x", summary="x" * 300,
                           published_at=clock.now())

    def rank(self):
        job = jobs.start_job(ranking.JOB_KIND, target_id=self.plan.pk, account=self.account)
        jobs._celery_task(jobs.get_kind(job.kind).task).apply(args=[str(job.pk)]).get()
        job.refresh_from_db()
        return job

    def set_autopilot(self, on):
        self.account.autopilot = {"selection": on, "brief": False, "script": False}
        self.account.save()

    def test_autopilot_on_confirms_without_a_person(self):  # AC 12
        self.set_autopilot(True)
        job = self.rank()
        self.assertEqual(job.result["auto_confirmed"], 4)
        self.assertEqual(ContentItem.objects.filter(plan=self.plan).count(), 4)
        self.assertFalse(ContentItem.objects.filter(created_by__isnull=False).exists())

    def test_autopilot_off_confirms_nothing(self):  # AC 13
        self.set_autopilot(False)
        self.assertEqual(self.rank().result["auto_confirmed"], 0)
        self.assertFalse(ContentItem.objects.exists())

    def test_draft_plan_waits(self):
        self.set_autopilot(True)
        type(self.plan).objects.filter(pk=self.plan.pk).update(status="draft")
        self.assertEqual(self.rank().result["auto_confirmed"], 0)

    def test_failure_inside_auto_confirm_keeps_the_job_succeeded(self):
        self.set_autopilot(True)
        with mock.patch.object(confirm, "confirm", side_effect=StateConflict({"reason": "x"})):
            job = self.rank()
        self.assertEqual(job.status, "succeeded")
        self.assertEqual(job.result["auto_confirmed"], 0)
        self.assertEqual(job.result["warnings"], ["auto_confirm_failed:state_conflict"])


class ConcurrentConfirmTests(TransactionTestCase):
    @skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL transaction locks")
    def test_two_confirmations_for_one_slot(self):
        plan = make_plan()
        slot = make_slot(plan, format="reel")
        first = make_candidate(plan, suggested_formats=["reel"])
        second = make_candidate(plan, suggested_formats=["reel"])
        outcomes = []
        barrier = threading.Barrier(2)

        def run(candidate):
            try:
                barrier.wait()
                confirm.confirm(plan, [confirm.Assignment(candidate.pk, slot.pk)], actor=None)
                outcomes.append("ok")
            except StateConflict:
                outcomes.append("conflict")
            except Exception as exc:  # validation may see the reserved slot first
                outcomes.append(type(exc).__name__)
            finally:
                connection.close()

        with mock.patch.object(pipeline, "advance"):
            threads = [threading.Thread(target=run, args=(c,)) for c in (first, second)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(outcomes.count("ok"), 1, outcomes)
        self.assertEqual(ContentItem.objects.count(), 1)
        self.assertIn(outcomes[1] if outcomes[0] == "ok" else outcomes[0],
                      ("conflict", "ValidationError"))
