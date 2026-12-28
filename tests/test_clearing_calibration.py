import copy
import unittest

from clearing_calibration import (
    NAME, apply_clearing_calibration, validate_clearing_calibration, validate_public_clearing,
)
from scoring_calibration import in_level
from sss_scoring import _derived


def sample():
    def row(value, rank):
        metric = {**_derived(value, 23), "levelRank": rank, "ratedClearCount": 16,
                  "difficultyCi95Low": value - .1 if value else None,
                  "difficultyCi95High": value + .2 if value else None}
        return {"level": 23, "tierMetrics": {"clearing": metric}, "scoringVariants": {"general": {}}}
    return {"schemaVersion": 161, "summary": {"method": {"scoringCalibration": {}}},
            "singles": [row(23.3, 1), row(23.7, 2)],
            "doubles": [row(x, i) for i, x in enumerate(
                [21., 22.5, 22.5, 23.4, 23.5, 23.6, 24.5, 24.5, 26., None], 1)]}


def scored_sample():
    base = sample()
    for key, general, sssplus in (
        ("singles", [-.35, .35], [.45, -.45]),
        ("doubles", [-.8, -.5, -.4, -.1, 0., .1, .4, .5, .8],
         [.6, .4, .3, .1, 0., -.1, -.3, -.4, -.6]),
    ):
        for row, a, b in zip(base[key], general, sssplus):
            row["scoringVariants"] = {"general": _derived(23.5 + a, 23), "sssplus": _derived(23.5 + b, 23)}
    return base


class ClearingCalibrationTests(unittest.TestCase):
    def test_missing_scoring_reference_only_compresses_wide_folders(self):
        base = sample()
        saved = copy.deepcopy(base)
        result = apply_clearing_calibration(base)
        self.assertEqual(saved, base)
        self.assertEqual(base["singles"], result["singles"])
        self.assertEqual(base["doubles"][-1], result["doubles"][-1])
        validate_public_clearing(result)
        self.assertEqual(validate_clearing_calibration(result), base)
        values = []
        for old, row in zip(base["doubles"][:-1], result["doubles"][:-1]):
            a, b = old["tierMetrics"]["clearing"], row["tierMetrics"]["clearing"]
            values.append(b["estimatedDifficulty"])
            self.assertEqual(a["levelRank"], b["levelRank"])
            self.assertEqual(a["ratedClearCount"], b["ratedClearCount"])
            self.assertEqual(old["scoringVariants"], row["scoringVariants"])
            for field in ("estimatedDifficulty", "difficultyCi95Low", "difficultyCi95High"):
                self.assertAlmostEqual(b[field], 23.5 + (a[field] - 23.5) * (.5 - 1e-8))
        self.assertEqual(values, sorted(values))
        self.assertEqual(values[1], values[2])
        self.assertEqual(values[6], values[7])
        self.assertEqual(sum(in_level(v, 23) for v in values), 7)
        self.assertEqual(values[4], 23.5)
        with self.assertRaises(ValueError):
            apply_clearing_calibration(result)

    def test_aligns_both_narrow_and_wide_ranges_and_preserves_clearing_ranks(self):
        base = scored_sample()
        saved = copy.deepcopy(base)
        result = apply_clearing_calibration(base)
        self.assertEqual(saved, base)
        validate_public_clearing(result)
        self.assertEqual(validate_clearing_calibration(result), base)
        singles = [r["tierMetrics"]["clearing"] for r in result["singles"]]
        self.assertAlmostEqual(singles[0]["estimatedDifficulty"], 23.5 - (.2*.2 + .4*.35 + .4*.45))
        self.assertAlmostEqual(singles[1]["estimatedDifficulty"], 23.86)
        doubles = [r["tierMetrics"]["clearing"] for r in result["doubles"]]
        values = [m["estimatedDifficulty"] for m in doubles[:-1]]
        self.assertEqual(values, sorted(values))
        self.assertEqual(values[1], values[2])
        self.assertEqual(values[6], values[7])
        self.assertEqual(values[4], 23.5)
        self.assertEqual(sum(in_level(v, 23) for v in values), 7)
        self.assertIsNone(doubles[-1]["estimatedDifficulty"])
        self.assertAlmostEqual(values[-1], 23.5 + (.2*2.5 + .4*.8 + .4*.6))
        # The interval straddles the 70% boundary, so its two sides have different slopes.
        inner = .5 - 1e-8
        self.assertAlmostEqual(doubles[6]["difficultyCi95Low"], 23.5 + .9*inner)
        self.assertAlmostEqual(doubles[6]["difficultyCi95High"], 23.5 + inner + .2*(1.06-inner)/1.5)
        for old, new in zip(saved["doubles"], result["doubles"]):
            self.assertEqual(old["scoringVariants"], new["scoringVariants"])
            for field in ("levelRank", "ratedClearCount"):
                self.assertEqual(old["tierMetrics"]["clearing"][field], new["tierMetrics"]["clearing"][field])

    def test_reject_incorrect_interval_or_range(self):
        result = apply_clearing_calibration(scored_sample())
        result["doubles"][0]["tierMetrics"]["clearing"]["difficultyCi95High"] = 99
        with self.assertRaises(ValueError):
            validate_clearing_calibration(result)
        result["summary"]["method"][NAME]["folders"]["Double"]["23"]["knots"][-1][1] = 2
        with self.assertRaises(ValueError):
            validate_public_clearing(result)
