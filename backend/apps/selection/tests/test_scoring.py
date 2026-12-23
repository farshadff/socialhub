from datetime import UTC, datetime, timedelta
from decimal import Decimal

from django.test import SimpleTestCase, override_settings

from apps.selection import checks, conf
from apps.selection.services import scoring
from apps.selection.text import normalize_title

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)


class EvidenceTests(SimpleTestCase):
    def test_feed_item_bonuses(self):
        long = "x" * 250
        cases = [
            ({"url": "", "summary": "", "title": "Plain"}, 60),
            ({"url": "https://e.com", "summary": "", "title": "Plain"}, 75),
            ({"url": "", "summary": long, "title": "Plain"}, 70),
            ({"url": "", "summary": "", "title": "Desk setup ideas"}, 75),
            ({"url": "https://e.com", "summary": long, "title": "Desk setup ideas"}, 100),  # AC 5
        ]
        for fields, expected in cases:
            with self.subTest(**fields):
                self.assertEqual(scoring.feed_item_evidence(**fields, trend_keywords=["desk"]), expected)

    def test_keywords_match_whole_words_after_normalization(self):
        self.assertTrue(scoring.matches_any_keyword("DESK reset", ["desk"]))
        self.assertFalse(scoring.matches_any_keyword("desktop reset", ["desk"]))
        # Persian with a zero-width non-joiner inside the keyword
        self.assertTrue(scoring.matches_any_keyword("نکات میزکار خانگی", ["میز‌کار"]))

    def test_repurpose_ratio(self):
        cases = [(None, 60), (0.5, 50), (1.0, 50), (1.5, 63), (2.0, 75), (3.0, 100), (10, 100)]
        for ratio, expected in cases:
            with self.subTest(ratio=ratio):
                self.assertEqual(scoring.repurpose_evidence(ratio), expected)  # AC 7 for 2.0

    def test_trend_evidence_is_the_topic_score(self):
        self.assertEqual(scoring.trend_evidence(72), 72)


class FreshnessTests(SimpleTestCase):
    def test_half_life(self):
        cases = [(0, 100), (5, 50), (10, 25), (365, 0), (-1, 100)]
        for days, expected in cases:
            with self.subTest(days=days):
                self.assertEqual(
                    scoring.freshness(NOW - timedelta(days=days), NOW, 5), expected
                )  # AC 6: five days → 50


class TotalTests(SimpleTestCase):
    def test_worked_example(self):  # AC 8 and the story's worked example
        self.assertEqual(scoring.total(72, 85, 76, duplicate=False), Decimal("77.80"))
        self.assertEqual(scoring.total(85, 60, 93, duplicate=False), Decimal("76.20"))
        self.assertEqual(scoring.total(78, 70, 91, duplicate=False), Decimal("76.75"))

    def test_duplicate_penalty(self):
        self.assertEqual(scoring.total(72, 85, 76, duplicate=True), Decimal("38.90"))

    @override_settings(SOCIALHUB_SELECTION_WEIGHTS={"evidence": 0.5, "goal_fit": 0.4, "freshness": 0.2})
    def test_weights_not_summing_to_one_fail_the_check(self):
        errors = checks.check_selection_settings(None)
        self.assertEqual(errors[0].id, "selection.E001")
        self.assertIn("sum to 1.0", errors[0].msg)

    def test_default_settings_pass(self):
        self.assertEqual(checks.check_selection_settings(None), [])
        self.assertIsNone(conf.weights_problem(conf.DEFAULT_WEIGHTS))


class TitleNormalizationTests(SimpleTestCase):
    def test_english_and_persian(self):
        self.assertEqual(normalize_title("Warehouse numbers, at a glance!"),
                         normalize_title("warehouse numbers at a glance"))
        self.assertEqual(normalize_title("میز‌کار مرتب"), normalize_title("میزکار، مرتب"))
        self.assertNotEqual(normalize_title("Desk reset"), normalize_title("Desk set"))
