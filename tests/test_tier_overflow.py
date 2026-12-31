import copy
import unittest

from final_average_pumbility import apply_final_average_pumbility
from production_tiers import _public_copy
from sss_scoring import _derived
from tier_overflow import (BASELINE, apply_tier_overflow, calibration_points,
                           expand_rating, validate_tier_overflow)


def sample():
    general = {**_derived(21.9, 22), "difficultyCi95Low": 21.7, "difficultyCi95High": 22.1,
               "levelRank": 1, "initialFit": {"estimatedDifficulty": 21.4}}
    sssplus = {**_derived(22.9, 22), "difficultyCi95Low": None, "difficultyCi95High": 23.2}
    clearing = {**_derived(23.1, 22), "defaultedAtCap": True, "capDefaultDifficulty": 23.1}
    row = {**general, "level": 22, "chartId": "D22", "type": "Double",
           "scoringVariants": {"general": general, "sssplus": sssplus},
           "tierMetrics": {"clearing": clearing, "pumbility": {}},
           "pumbilityVariants": {"general": {}, "sssplus": {}}}
    return {"schemaVersion": 161, "summary": {"method": {"clearingCalibration": {}}},
            "singles": [], "doubles": [row], "coop": [{"estimatedDifficulty": 21.9}]}


class TierOverflowTests(unittest.TestCase):
    def test_only_doubles_excess_in_both_directions(self):
        for point in (22., 22.1, 22.5, 22.99, 23., None):
            self.assertEqual(expand_rating(point, 22), point)
        for point, expected in ((21.9, 21.8), (23.1, 23.2), (20.25, 18.5), (24.75, 26.5),
                                (21.99999, 21.99998), (23.00001, 23.00002)):
            self.assertAlmostEqual(expand_rating(point, 22), expected)

    def test_intervals_recovery_and_component_mean(self):
        base = sample()
        saved = copy.deepcopy(base)
        adjusted = apply_tier_overflow(base)
        self.assertEqual(base, saved)
        self.assertEqual(validate_tier_overflow(adjusted), saved)
        self.assertEqual(adjusted["coop"], saved["coop"])
        with self.assertRaises(ValueError):
            apply_tier_overflow(adjusted)
        row = adjusted["doubles"][0]
        for metric in (row, row["scoringVariants"]["general"]):
            self.assertAlmostEqual(metric["estimatedDifficulty"], 21.8)
            self.assertAlmostEqual(metric["difficultyDelta"], -.7)
            self.assertEqual(metric["effectBand"], "Overrated")
            self.assertAlmostEqual(metric["difficultyCi95Low"], 21.4)
            self.assertAlmostEqual(metric["difficultyDeltaCi95Low"], -1.1)
            self.assertEqual(metric["difficultyCi95High"], 22.1)
            self.assertEqual(metric["initialFit"], saved["doubles"][0]["initialFit"])
            self.assertEqual(metric["levelRank"], 1)
        sssplus = row["scoringVariants"]["sssplus"]
        self.assertIsNone(sssplus["difficultyCi95Low"])
        self.assertAlmostEqual(sssplus["difficultyCi95High"], 23.4)
        self.assertEqual(sssplus["estimatedDifficulty"], 22.9)
        self.assertAlmostEqual(row["tierMetrics"]["clearing"]["capDefaultDifficulty"], 23.2)
        final = apply_final_average_pumbility(adjusted)
        means = final["doubles"][0]["pumbilityVariants"]
        self.assertAlmostEqual(means["general"]["estimatedDifficulty"], 22.5)
        self.assertAlmostEqual(means["sssplus"]["estimatedDifficulty"], 23.05)
        self.assertAlmostEqual(means["sssplus"]["difficultyCi95High"], 23.3)
        public = _public_copy(final)
        self.assertNotIn(BASELINE, public["doubles"][0])
        original = calibration_points(public)["doubles"][0]
        self.assertAlmostEqual(original["estimatedDifficulty"], 21.9)
        self.assertAlmostEqual(original["tierMetrics"]["clearing"]["estimatedDifficulty"], 23.1)
        sssplus["difficultyCi95High"] = 23.2
        with self.assertRaises(ValueError):
            validate_tier_overflow(adjusted)
