import json
from datetime import UTC, datetime, timedelta
from unittest import mock

import httpx2 as httpx
from django.test import TestCase, override_settings
from rest_framework.test import APITestCase

from apps.selection.tests.factories import (
    make_account,
    make_candidate,
    make_feed_item,
    make_item,
    make_plan,
    make_source,
    make_user,
)
from apps.core import clock, jobs
from apps.core.models import JobRun
from apps.selection import tasks
from apps.selection.models import FeedItem, FeedSource
from apps.selection.readers import ReaderError
from apps.selection.readers.json_api import map_items, parse_published, walk
from apps.selection.readers.rss import parse
from apps.selection.services import feeds

from .helpers import FeedServer, fixture

FEED_URL = "https://example.com/feed.xml"
API_URL = "https://api.example.com/v1/products"
NOW = datetime(2026, 11, 22, 8, 0, tzinfo=UTC)
JSON_CONFIG = {
    "items_path": "data.items",
    "fields": {
        "external_id": "id",
        "title": "name",
        "summary": "description",
        "url": "links.web",
        "image_url": "images.0.url",
        "published_at": "created_at",
    },
}


def frozen(moment=NOW):
    return mock.patch("apps.core.clock.now", return_value=moment)


class RSSReaderTests(TestCase):
    def test_rss2_mapping(self):
        result = parse(fixture("rss2.xml"))
        first, second, third = result.items
        self.assertEqual(first.external_id, "https://example.com/blog/how-we-cut-delivery-time")
        self.assertEqual(first.title, "How we cut delivery time by 30%")
        self.assertEqual(first.summary, "A look at the three changes in our warehouse process.")
        self.assertEqual(first.image_url, "https://example.com/media/delivery.jpg")
        self.assertEqual(first.published_at, datetime(2026, 11, 21, 6, 30, tzinfo=UTC))
        self.assertEqual(second.image_url, "https://example.com/figures.png")  # first <img>
        self.assertEqual(third.image_url, "https://example.com/cover.jpg")  # image enclosure
        self.assertIsNone(third.published_at)
        self.assertLessEqual(len(json.dumps(first.payload)), 8192)

    def test_atom_uses_content_when_no_summary(self):
        (item,) = parse(fixture("atom.xml")).items
        self.assertEqual(item.external_id, "urn:uuid:entry-1")
        self.assertEqual(item.summary, "Opening hours, address and the launch-day offer.")
        self.assertEqual(item.url, "https://example.com/news/showroom")

    def test_missing_guid_falls_back_to_link_then_hash(self):
        linked, bare = parse(fixture("no_guid.xml")).items
        self.assertEqual(linked.external_id, "https://example.com/a")
        self.assertEqual(len(bare.external_id), 64)

    def test_malformed_xml_is_parse_failed(self):
        with self.assertRaises(ReaderError) as ctx:
            parse(fixture("malformed.xml"))
        self.assertEqual(ctx.exception.code, "parse_failed")

    def test_summary_is_trimmed_to_2000(self):
        body = (
            "<rss version='2.0'><channel><title>x</title><item><guid>1</guid><title>T</title>"
            f"<description>{'word ' * 900}</description></item></channel></rss>"
        ).encode()
        (item,) = parse(body).items
        self.assertLessEqual(len(item.summary), 2000)


class JSONReaderTests(TestCase):
    def test_nested_paths_unix_timestamps_and_skips(self):
        result = map_items(json.loads(fixture("products.json")), JSON_CONFIG)
        lamp, chair = result.items
        self.assertEqual((lamp.external_id, lamp.title), ("p1", "Lamp"))
        self.assertEqual(lamp.url, "https://example.com/p/lamp")
        self.assertEqual(lamp.image_url, "https://example.com/i/lamp.jpg")
        self.assertEqual(chair.external_id, "2")
        self.assertEqual(chair.published_at, datetime.fromtimestamp(1795000000, tz=UTC))
        self.assertEqual(result.skipped, 2)  # missing title, missing id

    def test_missing_items_path_is_mapping_failed(self):
        with self.assertRaises(ReaderError) as ctx:
            map_items({"data": {}}, JSON_CONFIG)
        self.assertEqual(ctx.exception.code, "mapping_failed")

    def test_walk_and_dates(self):
        data = {"a": [{"b": 1}]}
        self.assertEqual(walk(data, "a.0.b"), 1)
        self.assertEqual(walk(data, ""), data)
        self.assertEqual(parse_published("2026-11-20T09:00:00+03:30"), datetime(2026, 11, 20, 5, 30, tzinfo=UTC))
        self.assertIsNone(parse_published("yesterday"))


@override_settings(SOCIALHUB_FETCH_ALLOW_HOSTS="")
class SyncServiceTests(TestCase):
    def setUp(self):
        self.account = make_account()
        self.source = make_source(self.account, url=FEED_URL)

    def sync(self, routes, source=None):
        with FeedServer(routes), frozen():
            return feeds.sync(source or self.source)

    def test_age_based_eligibility(self):  # AC 2
        body = (
            "<rss version='2.0'><channel><title>x</title>"
            "<item><guid>new</guid><title>Recent</title><pubDate>Thu, 19 Nov 2026 08:00:00 GMT</pubDate></item>"
            "<item><guid>old</guid><title>Old</title><pubDate>Tue, 13 Oct 2026 08:00:00 GMT</pubDate></item>"
            "</channel></rss>"
        ).encode()
        result = self.sync({FEED_URL: body})
        statuses = dict(FeedItem.objects.values_list("external_id", "status"))
        self.assertEqual(statuses, {"new": "eligible", "old": "new"})
        self.assertEqual(result["created"], 2)
        self.assertEqual(result["eligible"], 1)
        self.source.refresh_from_db()
        self.assertEqual(self.source.last_status, "ok")

    def test_auto_eligible_off(self):
        self.source.config = {"auto_eligible": False, "max_age_days": 14}
        self.source.save()
        self.sync({FEED_URL: fixture("atom.xml")})
        self.assertEqual(FeedItem.objects.get().status, "new")

    def test_resync_updates_text_but_never_status(self):  # AC 3
        self.sync({FEED_URL: fixture("atom.xml")})
        FeedItem.objects.update(status="ignored")
        changed = fixture("atom.xml").replace(b"New showroom opens", b"Showroom opens Friday")
        result = self.sync({FEED_URL: changed})
        item = FeedItem.objects.get()
        self.assertEqual((item.title, item.status), ("Showroom opens Friday", "ignored"))
        self.assertEqual(result["updated"], 1)
        unchanged = self.sync({FEED_URL: changed})
        self.assertEqual(unchanged["unchanged"], 1)

    def test_json_endpoint(self):  # AC 4
        source = make_source(self.account, kind="json_api", url=API_URL,
                             config=feeds.clean_config("json_api", {"items_path": "data.items",
                                                                    "fields": {"external_id": "id", "title": "name"}}))
        body = json.dumps({"data": {"items": [{"id": "p1", "name": "Lamp"}]}}).encode()
        self.sync({API_URL: body}, source)
        item = FeedItem.objects.get(source=source)
        self.assertEqual((item.external_id, item.title), ("p1", "Lamp"))

    def test_mapping_failure_keeps_items(self):  # AC 5
        source = make_source(self.account, kind="json_api", url=API_URL,
                             config=feeds.clean_config("json_api", JSON_CONFIG))
        make_feed_item(self.account, source=source, title="Existing")
        with self.assertRaises(ReaderError):
            self.sync({API_URL: b'{"other": []}'}, source)
        source.refresh_from_db()
        self.assertEqual(source.last_status, "error:mapping_failed")
        self.assertEqual(FeedItem.objects.get(source=source).title, "Existing")

    def test_loopback_is_blocked_without_request(self):  # AC 6
        server = FeedServer({FEED_URL: fixture("atom.xml")}, resolve={"example.com": ["127.0.0.1"]})
        with server, frozen(), self.assertRaises(ReaderError) as ctx:
            feeds.sync(self.source)
        self.assertEqual(ctx.exception.code, "blocked_url")
        self.assertEqual(server.requests, [])

    def test_redirect_to_private_host_is_blocked(self):
        routes = {
            FEED_URL: (302, b"", {"Location": "https://internal.example/feed"}),
            "https://internal.example/feed": fixture("atom.xml"),
        }
        server = FeedServer(routes, resolve={"internal.example": ["10.0.0.5"]})
        with server, frozen(), self.assertRaises(ReaderError) as ctx:
            feeds.sync(self.source)
        self.assertEqual(ctx.exception.code, "blocked_url")

    def test_link_local_and_private_are_blocked(self):
        for address in ("169.254.169.254", "192.168.1.10"):
            with self.subTest(address=address):
                server = FeedServer({FEED_URL: b""}, resolve={"example.com": [address]})
                with server, frozen(), self.assertRaises(ReaderError) as ctx:
                    feeds.sync(self.source)
                self.assertEqual(ctx.exception.code, "blocked_url")

    def test_too_large_body(self):
        big = b"<rss>" + b"x" * (6 * 1024 * 1024)
        with self.assertRaises(ReaderError) as ctx:
            self.sync({FEED_URL: big})
        self.assertEqual(ctx.exception.code, "too_large")

    def test_http_error_does_not_retry(self):
        server = FeedServer({FEED_URL: 401})
        with server, frozen(), self.assertRaises(ReaderError) as ctx:
            feeds.sync(self.source)
        self.assertEqual(ctx.exception.code, "http_401")
        self.assertEqual(len(server.requests), 1)

    def test_5xx_retries_twice(self):
        server = FeedServer({FEED_URL: 503})
        with server, frozen(), self.assertRaises(ReaderError):
            feeds.sync(self.source)
        self.assertEqual(len(server.requests), 3)

    def test_connection_error_is_fetch_failed(self):
        error = httpx.ConnectError("refused")
        with self.assertRaises(ReaderError) as ctx:
            self.sync({FEED_URL: error})
        self.assertEqual(ctx.exception.code, "fetch_failed")

    def test_200_item_cap_keeps_newest(self):
        entries = "".join(
            f"<item><guid>{i}</guid><title>Item {i}</title>"
            f"<pubDate>{(NOW - timedelta(hours=i)).strftime('%a, %d %b %Y %H:%M:%S GMT')}</pubDate></item>"
            for i in range(230)
        )
        body = f"<rss version='2.0'><channel><title>x</title>{entries}</channel></rss>".encode()
        self.sync({FEED_URL: body})
        self.assertEqual(FeedItem.objects.count(), 200)
        self.assertFalse(FeedItem.objects.filter(external_id="229").exists())

    def test_empty_feed(self):
        body = b"<rss version='2.0'><channel><title>x</title></channel></rss>"
        self.assertEqual(self.sync({FEED_URL: body})["status"], "empty")

    def test_auth_header_from_environment(self):
        config = feeds.clean_config("json_api", {**JSON_CONFIG, "auth_header_env": "SOCIALHUB_FEED_TEST_AUTH"})
        source = make_source(self.account, kind="json_api", url=API_URL, config=config)
        with mock.patch.dict("os.environ", {}, clear=False), self.assertRaises(ReaderError) as ctx:
            self.sync({API_URL: fixture("products.json")}, source)
        self.assertEqual(ctx.exception.code, "auth_header_missing")
        server = FeedServer({API_URL: fixture("products.json")})
        with mock.patch.dict("os.environ", {"SOCIALHUB_FEED_TEST_AUTH": "X-Api-Key: secret", "SOCIALHUB_FEED_TEST_AUTH_URL": API_URL}):
            with server, frozen():
                feeds.sync(source)
        self.assertEqual(server.requests[0].headers["x-api-key"], "secret")
        self.assertEqual(server.requests[0].headers["accept"], "application/json")


class ConfigTests(TestCase):
    def test_defaults_and_errors(self):
        self.assertEqual(feeds.clean_config("rss", {}), {"auto_eligible": True, "max_age_days": 14})
        cases = [
            ({"fields": {"title": "name"}}, "config.fields.external_id", "required"),
            ({"fields": {"external_id": "id"}}, "config.fields.title", "required"),
            ({"fields": {"external_id": "id", "title": "t"}, "auth_header_env": "HOME"},
             "config.auth_header_env", "invalid"),
            ({"fields": {"external_id": "id", "title": "t"}, "max_age_days": 400},
             "config.max_age_days", "max_value"),
        ]
        from apps.core.errors import _flatten_validation

        for config, path, code in cases:
            with self.subTest(path=path):
                with self.assertRaises(Exception) as ctx:
                    feeds.clean_config("json_api", config)
                fields = _flatten_validation(ctx.exception.detail)
                self.assertIn((path, code), [(f["path"], f["code"]) for f in fields])


class FeedSourceAPITests(APITestCase):
    def setUp(self):
        self.user = make_user()  # an operator: every action is available (AC 12)
        self.client.force_authenticate(self.user)
        self.account = make_account()
        enqueue = mock.patch("apps.core.jobs._enqueue")
        enqueue.start()
        self.addCleanup(enqueue.stop)

    def post(self, **body):
        body.setdefault("account", self.account.pk)
        body.setdefault("kind", "rss")
        body.setdefault("name", "Company blog")
        body.setdefault("url", "https://example.com/blog/rss.xml")
        return self.client.post("/api/v1/feeds/sources/", body, format="json")

    def field(self, response):
        return [(f["path"], f["code"]) for f in response.json()["error"]["fields"]]

    def test_create_and_list(self):  # AC 1 (creation)
        response = self.post()
        self.assertEqual(response.status_code, 201, response.json())
        self.assertEqual(response.json()["config"], {"auto_eligible": True, "max_age_days": 14})
        listed = self.client.get("/api/v1/feeds/sources/", {"account": self.account.pk}).json()
        self.assertEqual(listed["count"], 1)
        self.assertEqual(listed["results"][0]["item_counts"], {"new": 0, "eligible": 0, "ignored": 0, "used": 0})

    def test_validation_table(self):
        self.assertIn(("url", "required"), self.field(self.post(url="")))
        self.assertIn(("url", "invalid"), self.field(self.post(url="ftp://example.com/x")))
        self.assertIn(("config.fields.external_id", "required"),
                      self.field(self.post(kind="json_api", config={"fields": {"title": "name"}})))
        self.post()
        self.assertIn(("name", "unique"), self.field(self.post(name="COMPANY BLOG")))

    def test_limits(self):
        for i in range(20):
            make_source(self.account, name=f"S{i}")
        self.assertIn(("account", "limit_reached"), self.field(self.post(name="One more")))

    def test_second_manual_source_is_refused(self):
        feeds.manual_source_for(self.account)
        response = self.post(kind="manual", name="Other manual", url="")
        self.assertIn(("account", "limit_reached"), self.field(response))

    def test_patch_kind_is_immutable(self):
        source = make_source(self.account)
        url = f"/api/v1/feeds/sources/{source.pk}/"
        ok = self.client.patch(url, {"kind": "rss", "active": False}, format="json")
        self.assertEqual(ok.status_code, 200)
        self.assertFalse(ok.json()["active"])
        bad = self.client.patch(url, {"kind": "json_api"}, format="json")
        self.assertIn(("kind", "immutable"), self.field(bad))

    def test_auth_header_present_is_reported(self):
        config = {**JSON_CONFIG, "auth_header_env": "SOCIALHUB_FEED_CATALOGUE_AUTH"}
        with mock.patch.dict("os.environ", {"SOCIALHUB_FEED_CATALOGUE_AUTH": "X-Key: 1"}):
            response = self.post(kind="json_api", name="Catalogue", url=API_URL, config=config)
        self.assertTrue(response.json()["config"]["auth_header_present"])

    def test_delete_guard(self):  # AC 11
        source = make_source(self.account)
        item = make_feed_item(self.account, source=source)
        make_candidate(make_plan(self.account), record=item)
        response = self.client.delete(f"/api/v1/feeds/sources/{source.pk}/")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["details"]["candidates"], 1)
        self.assertTrue(FeedSource.objects.filter(pk=source.pk).exists())
        manual = feeds.manual_source_for(self.account)
        self.assertEqual(self.client.delete(f"/api/v1/feeds/sources/{manual.pk}/").status_code, 409)
        free = make_source(self.account)
        make_feed_item(self.account, source=free)
        self.assertEqual(self.client.delete(f"/api/v1/feeds/sources/{free.pk}/").status_code, 204)

    def test_sync_endpoint(self):
        source = make_source(self.account)
        url = f"/api/v1/feeds/sources/{source.pk}/sync/"
        response = self.client.post(url)
        self.assertEqual(response.status_code, 202)
        job = response.json()["job"]
        self.assertEqual((job["kind"], job["target_type"]), ("feeds.sync", "feed_source"))
        busy = self.client.post(url)
        self.assertEqual(busy.status_code, 409)
        self.assertEqual(busy.json()["error"]["code"], "job_in_progress")
        manual = feeds.manual_source_for(self.account)
        bad = self.client.post(f"/api/v1/feeds/sources/{manual.pk}/sync/")
        self.assertIn(("kind", "not_syncable"), self.field(bad))

    def test_sync_job_result_and_failure(self):
        source = make_source(self.account, url=FEED_URL)
        job = jobs.start_job("feeds.sync", target_id=source.pk, account=self.account)
        with FeedServer({FEED_URL: fixture("atom.xml")}), frozen():
            jobs._celery_task(jobs.get_kind(job.kind).task).apply(args=[str(job.pk)]).get()
        job.refresh_from_db()
        self.assertEqual(job.status, "succeeded")
        self.assertEqual(job.result["created"], 1)
        failing = jobs.start_job("feeds.sync", target_id=source.pk, account=self.account)
        with FeedServer({FEED_URL: 401}), frozen():
            tasks.sync_source.apply(args=[str(failing.pk)]).get()
        failing.refresh_from_db()
        self.assertEqual((failing.status, failing.error_code, failing.error_detail),
                         ("failed", "feed_sync_failed", "http_401"))


class FeedItemAPITests(APITestCase):
    def setUp(self):
        self.client.force_authenticate(make_user())
        self.account = make_account()

    def patch(self, item, **body):
        return self.client.patch(f"/api/v1/feeds/items/{item.pk}/", body, format="json")

    def test_ignore_hides_from_default_filter(self):  # AC 8
        item = make_feed_item(self.account)
        self.assertEqual(self.patch(item, status="ignored").json()["status"], "ignored")
        listed = self.client.get(
            "/api/v1/feeds/items/", {"account": self.account.pk, "status": "new,eligible"}
        ).json()
        self.assertEqual(listed["count"], 0)

    def test_transition_table(self):
        item = make_feed_item(self.account, status="eligible")
        response = self.patch(item, status="new")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["details"]["allowed_statuses"], ["ignored"])

    def test_used_item_in_use_cannot_be_made_eligible(self):  # AC 9
        item = make_feed_item(self.account, status="used")
        plan = make_plan(self.account)
        content = make_item("briefed", plan=plan, candidate=make_candidate(plan, record=item, status="selected"))
        response = self.patch(item, status="eligible")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["details"]["content_item"], {"id": content.pk, "status": "briefed"})
        listed = self.client.get("/api/v1/feeds/items/", {"account": self.account.pk}).json()
        self.assertEqual(listed["results"][0]["content_item"]["id"], content.pk)

    def test_manual_item_creates_manual_source(self):  # AC 10
        response = self.client.post(
            "/api/v1/feeds/items/",
            {"account": self.account.pk, "title": "New showroom opens on 5 December"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.json())
        data = response.json()
        self.assertEqual(data["status"], "eligible")
        self.assertEqual(data["source"]["name"], "Manual items")
        self.assertTrue(data["external_id"].startswith("manual-"))

    def test_synced_item_text_is_read_only(self):
        item = make_feed_item(self.account)
        response = self.patch(item, title="Changed title")
        self.assertIn("read_only", [f["code"] for f in response.json()["error"]["fields"]])
        manual = feeds.create_manual_item(self.account, title="Manual one")
        self.assertEqual(self.patch(manual, title="Manual two").json()["title"], "Manual two")

    def test_ordering_nulls_last(self):
        dated = make_feed_item(self.account, published_at=clock.now())
        undated = make_feed_item(self.account)
        ids = [r["id"] for r in self.client.get("/api/v1/feeds/items/", {"account": self.account.pk}).json()["results"]]
        self.assertEqual(ids, [dated.pk, undated.pk])


class HourlyTaskTests(TestCase):
    def setUp(self):
        enqueue = mock.patch("apps.core.jobs._enqueue")
        enqueue.start()
        self.addCleanup(enqueue.stop)

    def test_one_job_per_source_and_skips(self):  # AC 7
        account = make_account()
        active = make_source(account)
        make_source(account, name="Off").__class__.objects.filter(name="Off").update(active=False)
        feeds.manual_source_for(account)
        archived = make_account(status="archived")
        make_source(archived)
        self.assertEqual(tasks.sync_active_sources(), 1)
        self.assertEqual(tasks.sync_active_sources(), 0)
        self.assertEqual(
            JobRun.objects.filter(kind="feeds.sync").values_list("target_id", flat=True).get(),
            str(active.pk),
        )
