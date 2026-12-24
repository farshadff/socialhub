from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APITestCase

from apps.ai.errors import ProviderError
from apps.ai.registry import fake_builder
from apps.ai.providers.fake import fake_text
from apps.selection.tests.factories import (
    make_candidate,
    make_feed_item,
    make_item,
    make_plan,
    make_publication,
    make_repurpose_task,
    make_signal,
    make_slot,
    make_topic,
    make_user,
)
from apps.core import clock, jobs
from apps.selection.models import Candidate
from apps.selection.services import candidates as builder
from apps.selection.services import goal_fit, ranking

TASK = goal_fit.TASK


def fake_output(variables):
    return fake_builder(TASK)(variables, None)


def no_broker(test):
    patcher = mock.patch("apps.core.jobs._enqueue")
    patcher.start()
    test.addCleanup(patcher.stop)


def run_rank(plan):
    job = jobs.start_job(ranking.JOB_KIND, target_id=plan.pk, account=plan.account)
    jobs._celery_task(jobs.get_kind(job.kind).task).apply(args=[str(job.pk)]).get()
    job.refresh_from_db()
    return job


class RankFixture:
    """A plan with open slots, two shortlisted topics, three eligible feed items and one
    open repurpose task (Done-when 1)."""

    def setUp(self):
        super().setUp()
        no_broker(self)
        self.addCleanup(fake_text.clear)
        self.plan = make_plan()
        self.account = self.plan.account
        for fmt in ("reel", "story", "feed_post"):
            make_slot(self.plan, format=fmt)
        self.topics = [make_topic(self.account, f"Topic {i}", keywords=["desk"]) for i in range(2)]
        self.items = [
            make_feed_item(self.account, f"Feed {i}", url="https://example.com/x",
                           summary="desk " * 50, published_at=clock.now() - timedelta(days=1))
            for i in range(3)
        ]
        self.task = make_repurpose_task(self.account, ratio=2.0)


class BuilderTests(RankFixture, TestCase):
    def test_collects_all_kinds_and_moves_repurpose_task(self):  # AC 1 (builder part)
        built = builder.build(self.plan)
        self.assertEqual(built.created, 6)
        self.assertEqual(
            sorted(Candidate.objects.filter(plan=self.plan).values_list("kind", flat=True)),
            ["feed_item"] * 3 + ["repurpose"] + ["trend"] * 2,
        )
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "in_selection")
        repurpose = Candidate.objects.get(kind="repurpose")
        self.assertTrue(repurpose.title.startswith("Repurpose: Three packing mistakes"))
        self.assertIn({"title": "Original post", "url": "https://www.instagram.com/p/abc/"},
                      repurpose.sources)

    def test_excluded_inputs_and_stale_removal(self):  # AC 2 and 3
        dismissed = make_topic(self.account, "Dismissed", status="dismissed")
        ignored = make_feed_item(self.account, "Ignored", status="ignored")
        builder.build(self.plan)
        self.assertFalse(Candidate.objects.filter(topic=dismissed).exists())
        self.assertFalse(Candidate.objects.filter(feed_item=ignored).exists())
        topic = self.topics[0]
        topic.status = "dismissed"
        topic.save()
        result = builder.build(self.plan)
        self.assertEqual(result.removed, 1)
        self.assertFalse(Candidate.objects.filter(topic=topic).exists())

    def test_old_topics_are_left_out(self):
        old = make_topic(self.account, "Old")
        type(old).objects.filter(pk=old.pk).update(created_at=clock.now() - timedelta(days=30))
        builder.build(self.plan)
        self.assertFalse(Candidate.objects.filter(topic=old).exists())

    def test_trend_sources_skip_urlless_and_keep_eight_newest(self):
        signals = [make_signal(self.account, published_at=clock.now() - timedelta(hours=i))
                   for i in range(10)]
        signals.append(make_signal(self.account, url=""))
        topic = make_topic(self.account, "Many signals", signals=signals)
        builder.build(self.plan)
        sources = Candidate.objects.get(topic=topic).sources
        self.assertEqual(len(sources), 8)
        self.assertEqual(sources[0]["url"], signals[0].url)

    @override_settings(SOCIALHUB_SELECTION_MAX_CANDIDATES=4)
    def test_cap_keeps_best_pre_scores(self):
        result = builder.build(self.plan)
        self.assertEqual((result.created, result.not_scored), (4, 2))


class RankJobTests(RankFixture, TestCase):
    def test_full_run_with_fake_provider(self):  # AC 1
        job = run_rank(self.plan)
        self.assertEqual(job.status, "succeeded", job.error_detail)
        self.assertEqual(job.result["candidates"], 6)
        self.assertEqual(job.result["created"], 6)
        ranked = list(Candidate.objects.filter(plan=self.plan).order_by("rank"))
        self.assertEqual([c.rank for c in ranked], [1, 2, 3, 4, 5, 6])
        for c in ranked:
            self.assertIsNotNone(c.evidence_score)
            self.assertEqual(c.goal_fit_score, 40 + c.pk % 50)
            self.assertEqual(c.suggested_role, "educate")
            self.assertTrue(c.rationale)
            self.assertIsNotNone(c.total_score)
        feed = Candidate.objects.filter(plan=self.plan, kind="feed_item").first()
        self.assertEqual(feed.suggested_formats, ["feed_post"])  # AI fills an empty list
        trend = Candidate.objects.filter(kind="trend").first()
        self.assertEqual(trend.suggested_formats, ["reel"])  # own list kept
        self.assertGreater(job.result["proposed"], 0)

    def test_second_run_is_stable(self):
        run_rank(self.plan)
        first = dict(Candidate.objects.values_list("pk", "rank"))
        job = run_rank(self.plan)
        self.assertEqual(job.result["rescored"], 6)
        self.assertEqual(dict(Candidate.objects.values_list("pk", "rank")), first)

    def test_rejected_candidate_stays_untouched(self):  # AC 4
        run_rank(self.plan)
        rejected = Candidate.objects.filter(plan=self.plan).first()
        ranking.change_status(rejected, "rejected")
        rejected.refresh_from_db()
        scores = (rejected.total_score, rejected.goal_fit_score)
        run_rank(self.plan)
        rejected.refresh_from_db()
        self.assertEqual((rejected.status, rejected.rank), ("rejected", None))
        self.assertEqual((rejected.total_score, rejected.goal_fit_score), scores)

    @override_settings(SOCIALHUB_SELECTION_BATCH_SIZE=3)
    def test_provider_failure_on_second_batch_saves_nothing(self):  # AC 11
        run_rank(self.plan)
        before = dict(Candidate.objects.values_list("pk", "total_score"))
        calls = {"n": 0}

        def flaky(variables):
            calls["n"] += 1
            if calls["n"] == 2:
                raise ProviderError("unavailable", retryable=False)
            return fake_output(variables)

        fake_text.set(TASK, flaky)
        job = run_rank(self.plan)
        self.assertEqual((job.status, job.error_code), ("failed", "provider_error"))
        self.assertEqual(dict(Candidate.objects.values_list("pk", "total_score")), before)

    def test_missing_results_are_asked_once_more(self):
        seen = []

        def drop_first(variables):
            seen.append([c["candidate_id"] for c in variables["candidates"]])
            out = fake_output(variables)
            if len(seen) == 1:
                out["results"] = out["results"][1:]
            return out

        fake_text.set(TASK, drop_first)
        job = run_rank(self.plan)
        self.assertEqual(job.status, "succeeded")
        self.assertEqual(len(seen), 2)
        self.assertEqual(len(seen[1]), 1)

    def test_still_missing_after_repeat_fails(self):
        fake_text.set(TASK, lambda v: {"results": []})
        job = run_rank(self.plan)
        self.assertEqual((job.status, job.error_code), ("failed", "provider_error"))

    def test_unknown_ids_are_dropped(self):
        def with_stranger(variables):
            out = fake_output(variables)
            stranger = {**out["results"][0], "candidate_id": 999999}
            out["results"].append(stranger)
            return out

        fake_text.set(TASK, with_stranger)
        self.assertEqual(run_rank(self.plan).status, "succeeded")

    def test_closed_plan_fails_the_job(self):
        job = jobs.start_job(ranking.JOB_KIND, target_id=self.plan.pk, account=self.account)
        type(self.plan).objects.filter(pk=self.plan.pk).update(status="closed")
        jobs._celery_task(jobs.get_kind(job.kind).task).apply(args=[str(job.pk)]).get()
        job.refresh_from_db()
        self.assertEqual(job.status, "failed")


class DuplicateTests(RankFixture, TestCase):
    def test_title_match_with_recent_published_item(self):  # AC 9
        topic = make_topic(self.account, "Warehouse numbers at a glance!")
        old_plan = make_plan(self.account, status="closed", weeks_ahead=-3)
        recent = make_item("published", plan=old_plan, title="Warehouse numbers at a glance")
        type(recent).objects.filter(pk=recent.pk).update(created_at=clock.now() - timedelta(days=60))
        make_publication(recent, published_at=clock.now() - timedelta(days=10))
        run_rank(self.plan)
        candidate = Candidate.objects.get(topic=topic)
        self.assertEqual(candidate.duplicate_of_id, recent.pk)
        self.assertEqual(candidate.total_score, scoring_total(candidate, duplicate=True))
        half = scoring_total(candidate, duplicate=False) / 2
        self.assertAlmostEqual(float(candidate.total_score), float(half), delta=0.01)

    def test_ai_flag_outside_the_list_is_ignored(self):  # AC 10
        def flag_unknown(variables):
            out = fake_output(variables)
            for row in out["results"]:
                row["duplicate_of_content_item_id"] = 987654
            return out

        fake_text.set(TASK, flag_unknown)
        run_rank(self.plan)
        self.assertFalse(Candidate.objects.filter(duplicate_of__isnull=False).exists())

    def test_ai_flag_inside_the_list_is_kept(self):
        recent = make_item(plan=self.plan, title="Something else entirely")

        def flag(variables):
            ids = [r["id"] for r in variables["recent_content"]]
            self.assertIn(recent.pk, ids)
            out = fake_output(variables)
            out["results"][0]["duplicate_of_content_item_id"] = recent.pk
            return out

        fake_text.set(TASK, flag)
        run_rank(self.plan)
        self.assertEqual(Candidate.objects.filter(duplicate_of=recent).count(), 1)

    def test_repurpose_is_never_a_duplicate_of_its_source(self):
        source_item_id = self.task.source_publication.content_item_id

        def flag_source(variables):
            out = fake_output(variables)
            for row in out["results"]:
                row["duplicate_of_content_item_id"] = source_item_id
            return out

        fake_text.set(TASK, flag_source)
        run_rank(self.plan)
        self.assertIsNone(Candidate.objects.get(kind="repurpose").duplicate_of_id)


def scoring_total(candidate, *, duplicate):
    from apps.selection.services import scoring

    return scoring.total(candidate.evidence_score, candidate.goal_fit_score,
                         candidate.freshness_score, duplicate=duplicate)


class RankAPITests(RankFixture, APITestCase):
    def setUp(self):
        super().setUp()
        self.client.force_authenticate(make_user())

    def rank(self, plan_id):
        return self.client.post("/api/v1/selection/rank/", {"plan": plan_id}, format="json")

    def test_rank_returns_job_and_blocks_second_request(self):  # AC 12
        response = self.rank(self.plan.pk)
        self.assertEqual(response.status_code, 202)
        job = response.json()["job"]
        self.assertEqual((job["kind"], job["target_type"], job["target_id"]),
                         ("selection.rank", "plan", str(self.plan.pk)))
        again = self.rank(self.plan.pk)
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.json()["error"]["details"]["job"]["id"], job["id"])
        self.assertTrue(again.json()["error"]["retryable"])

    def test_closed_plan_and_unknown_plan(self):  # AC 14
        closed = make_plan(self.account, status="closed", weeks_ahead=-1)
        response = self.rank(closed.pk)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["details"]["allowed_statuses"], ["draft", "active"])
        self.assertEqual(self.rank(999999).status_code, 400)

    @override_settings(SOCIALHUB_AI_TEXT_PROVIDER="openrouter", OPENROUTER_API_KEY="")
    def test_missing_provider_key_is_503_before_any_job(self):
        response = self.rank(self.plan.pk)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "provider_not_configured")
        self.assertFalse(jobs.JobRun.objects.filter(kind="selection.rank").exists())

    def test_request_rank_returns_the_active_job(self):
        first = ranking.request_rank(self.plan, "research_completed")
        self.assertEqual(ranking.request_rank(self.plan, "research_completed").pk, first.pk)

    def test_list_filters_and_reject_restore(self):  # AC 13
        run_rank(self.plan)
        url = "/api/v1/candidates/"
        params = {"account": self.account.pk, "plan": self.plan.pk}
        rows = self.client.get(url, params).json()["results"]
        self.assertEqual([r["rank"] for r in rows], [1, 2, 3, 4, 5, 6])
        proposed = next(r for r in rows if r["status"] == "proposed")
        self.assertIsNotNone(proposed["proposed_slot"])
        response = self.client.patch(f"{url}{proposed['id']}/", {"status": "rejected"}, format="json")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual((data["status"], data["rank"], data["proposed_slot"]), ("rejected", None, None))
        rows = self.client.get(url, params).json()["results"]
        self.assertEqual([r["rank"] for r in rows], [1, 2, 3, 4, 5, None])  # nulls last
        restored = self.client.patch(f"{url}{proposed['id']}/", {"status": "candidate"}, format="json")
        self.assertIsNotNone(restored.json()["rank"])
        kinds = self.client.get(url, {**params, "kind": "trend,repurpose"}).json()["count"]
        self.assertEqual(kinds, 3)
        self.assertEqual(self.client.get(url, {**params, "duplicate": "true"}).json()["count"], 0)

    def test_patch_rules(self):
        candidate = make_candidate(self.plan, status="selected")
        url = f"/api/v1/candidates/{candidate.pk}/"
        response = self.client.patch(url, {"status": "rejected"}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["details"]["status"], "selected")
        other = make_candidate(self.plan)
        bad = self.client.patch(f"/api/v1/candidates/{other.pk}/", {"title": "x", "status": "rejected"},
                                format="json")
        self.assertEqual(bad.json()["error"]["fields"][0], {**bad.json()["error"]["fields"][0],
                                                           "path": "title", "code": "read_only"})

    def test_plan_is_required(self):
        response = self.client.get("/api/v1/candidates/", {"account": self.account.pk})
        self.assertEqual(response.json()["error"]["fields"][0]["path"], "plan")
