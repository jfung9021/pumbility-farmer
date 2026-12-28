import copy
import unittest
from statistics import median

from approved_tier_ratings import approved_publication_version, validate_public_approved_ratings
from centered_maximum_pumbility import apply_centered_maximum_pumbility
from production_tiers import APPROVED_VERSION, _public_copy
from scoring_calibration import (
    NAME, GOALS, apply_scoring_calibration, debut_shift, in_level, matched_evidence,
    validate_public_calibration, validate_scoring_calibration, width,
)
from tests.test_approved_tier_ratings import fixture
from tier_public import compact_tier_payload, tier_browser_payload


class CalibrationTests(unittest.TestCase):
    def test_compression_only_and_truncated_tenths(self):
        self.assertTrue(in_level(20., 20))
        self.assertTrue(in_level(20.9999, 20))
        self.assertFalse(in_level(21., 20))
        self.assertEqual(width([], 20), (1., 0))
        self.assertEqual(width([20.] * 7 + [21.] * 3, 20), (1., 7))
        self.assertEqual(width([20.4, 20.5, 20.6], 20), (1., 3))
        points = [17., 19.5, 19.5, 20., 20.5, 20.5, 21., 21.5, 21.5, 24.]
        scale, before = width(points, 20)
        final = [20.5 + (p - 20.5) * scale for p in points]
        self.assertLess(scale, 1)
        self.assertEqual(before, 3)
        self.assertEqual(sum(in_level(p, 20) for p in final), 8)
        self.assertEqual(len(set(final)), len(set(points)))
        self.assertEqual(sorted(final), final)
        self.assertEqual(median(final), 20.5)

    def test_same_player_other_charts_and_no_missing_failures(self):
        rows = [{"chartId": i} for i in "abcden"]
        boards = {i: {"A": 995000, "B": 990000} for i in "abcd"}
        boards.update(e={"A": 990000}, n={"A": 900000, "B": 995000, "C": 995000})
        evidence = matched_evidence(rows, boards, set("abcde"))
        self.assertEqual(evidence["e"], {"matched": 1, "reach": 1, "general": 5000, "sssplus": 1.})
        self.assertEqual(evidence["a"]["matched"], 1)
        self.assertEqual(evidence["n"]["matched"], 2)
        self.assertEqual(evidence["n"]["general"], 17500)
        self.assertAlmostEqual(evidence["n"]["sssplus"], -.1)

    def test_popularity_alone_never_raises_a_chart(self):
        ref = (20, list(range(20)), [20. + i / 10 for i in range(20)])
        def shift(point=20., gap=30., matched=20, reach=60):
            item = {"general": gap, "matched": matched, "reach": reach}
            return debut_shift(item, "general", point, ref)
        self.assertEqual(shift(reach=10000, gap=-10), 0)
        self.assertEqual(shift(reach=20), 0)
        self.assertEqual(shift(matched=9), 0)
        self.assertEqual(shift(point=None), 0)
        self.assertEqual(shift(), .5)
        self.assertEqual(shift(reach=40), .25)
        self.assertEqual(shift(matched=10), .25)

    def test_independent_goals_no_double_application_and_exact_recovery(self):
        _, stages = fixture()
        base = stages[-2]
        original = copy.deepcopy(base)
        calibrated = apply_scoring_calibration(base, {})
        self.assertEqual(validate_scoring_calibration(calibrated), original)
        self.assertEqual(base, original)
        with self.assertRaises(ValueError):
            apply_scoring_calibration(calibrated, {})
        for key in ("singles", "doubles"):
            for a, b in zip(base[key], calibrated[key]):
                self.assertEqual(a["tierMetrics"]["clearing"], b["tierMetrics"]["clearing"])
                self.assertEqual(b["estimatedDifficulty"], b["scoringVariants"]["general"]["estimatedDifficulty"])
                for goal in GOALS:
                    prev, now = a["scoringVariants"][goal], b["scoringVariants"][goal]
                    self.assertEqual(prev.get("initialFit"), now.get("initialFit"))
                    self.assertEqual(prev["evidenceStatus"], now["evidenceStatus"])
                    for field in ("estimatedDifficulty", "difficultyCi95Low", "difficultyCi95High"):
                        if prev.get(field) is None:
                            self.assertIsNone(now.get(field))
                        else:
                            mid = b["level"] + .5
                            self.assertAlmostEqual(now[field], mid + (prev[field] - mid) * now[NAME]["scale"])
        result, _ = apply_centered_maximum_pumbility(calibrated)
        self.assertEqual(approved_publication_version(result), APPROVED_VERSION)
        compact = compact_tier_payload(_public_copy(result))
        validate_public_approved_ratings(compact)
        browser = tier_browser_payload(compact)
        validate_public_approved_ratings(browser)
        browser["summary"]["method"][NAME]["folders"]["Single"][str(browser["singles"][0]["level"])]["general"]["scale"] = 2
        with self.assertRaises(ValueError):
            validate_public_calibration(browser)
        calibrated["singles"][0]["estimatedDifficulty"] = 0
        with self.assertRaises(ValueError):
            validate_scoring_calibration(calibrated)
