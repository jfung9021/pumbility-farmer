import copy
import unittest

from approved_tier_ratings import approved_publication_version, validate_public_approved_ratings
from centered_maximum_pumbility import apply_centered_maximum_pumbility
from final_average_pumbility import NAME, apply_final_average_pumbility, validate_final_average_pumbility
from production_tiers import APPROVED_VERSION, RETAINED_FINISH_STAGES, _finish_stage, _public_copy
from tests.test_approved_tier_ratings import fixture
from tier_overflow import apply_tier_overflow, expand_rating, validate_tier_overflow
from tier_public import compact_tier_payload, tier_browser_payload


class FinalAverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, stages = fixture()
        base = stages[-2]
        base["summary"]["method"]["tierMetrics"] = {"pumbility": {"aggregation": "centered-average"}}
        context = ({}, {}, {"manifestSha256": "fixture"}, {"submitted": {"boards": {}}})
        cls.result = _finish_stage(RETAINED_FINISH_STAGES[-1], base, context, {}, [], base["generatedAtUtc"])

    def test_final_stage_averages_calibrated_values_and_preserves_evidence(self):
        result = self.result
        base = validate_final_average_pumbility(validate_tier_overflow(result))
        self.assertEqual(approved_publication_version(result), APPROVED_VERSION)
        self.assertEqual(result["coop"], base["coop"])
        self.assertNotIn("centeredMaximumPumbility", result["summary"]["method"])
        with self.assertRaises(ValueError):
            apply_final_average_pumbility(result)
        checked = set()
        for key in ("singles", "doubles"):
            for old, row in zip(base[key], result[key]):
                level = row["level"]
                self.assertEqual(row["tierMetrics"]["pumbility"], row["pumbilityVariants"]["general"])
                clearing = old["tierMetrics"]["clearing"]["estimatedDifficulty"]
                self.assertEqual(row["tierMetrics"]["clearing"]["estimatedDifficulty"], expand_rating(clearing, level))
                for goal in ("general", "sssplus"):
                    scoring = old["scoringVariants"][goal]
                    point = scoring["estimatedDifficulty"]
                    self.assertEqual(row["scoringVariants"][goal]["estimatedDifficulty"], expand_rating(point, level))
                    metric = row["pumbilityVariants"][goal]
                    self.assertEqual(metric["aggregation"], "average")
                    self.assertNotIn("finalFolderCentering", metric)
                    for field in ("evidenceStatus", "scoringSupportCount", "clearingSupportCount", "initialFit"):
                        self.assertEqual(metric.get(field), old["pumbilityVariants"][goal].get(field))
                    if clearing is None or point is None:
                        self.assertIsNone(metric["estimatedDifficulty"])
                        self.assertIsNone(metric["levelRank"])
                        checked.add("missing")
                        continue
                    self.assertEqual(metric["estimatedDifficulty"], expand_rating((point + clearing) / 2, level))
                    if point != clearing:
                        checked.add(goal)
                    for field in ("difficultyCi95Low", "difficultyCi95High"):
                        bound = scoring.get(field)
                        self.assertEqual(metric[field], None if bound is None else expand_rating((bound + clearing) / 2, level))
            for level in {r["level"] for r in result[key]}:
                for goal in ("general", "sssplus"):
                    rated = sorted((r["pumbilityVariants"][goal]["estimatedDifficulty"], r["songName"],
                                    str(r["chartId"]), r["pumbilityVariants"][goal]["levelRank"])
                                   for r in result[key] if r["level"] == level
                                   and r["pumbilityVariants"][goal]["estimatedDifficulty"] is not None)
                    self.assertEqual([r[-1] for r in rated], list(range(1, len(rated) + 1)))
        self.assertEqual(checked, {"general", "sssplus", "missing"})

    def test_public_projections_validate_means_and_keep_previous_generation_readable(self):
        result = self.result
        calibrated = validate_final_average_pumbility(validate_tier_overflow(result))
        legacy = apply_final_average_pumbility(apply_tier_overflow(calibrated, legacy=True))
        self.assertEqual(approved_publication_version(legacy), "6.32.0-tier-overflow")
        validate_public_approved_ratings(tier_browser_payload(compact_tier_payload(_public_copy(legacy))))
        self.assertEqual(validate_tier_overflow(validate_final_average_pumbility(legacy)), calibrated)
        average = apply_final_average_pumbility(calibrated)
        self.assertEqual(approved_publication_version(average), "6.31.0-average-pumbility")
        validate_public_approved_ratings(average)
        previous, _ = apply_centered_maximum_pumbility(calibrated)
        self.assertEqual(approved_publication_version(previous), "6.30.0-clearing-range")
        validate_public_approved_ratings(previous)
        compact = compact_tier_payload(_public_copy(result))
        validate_public_approved_ratings(compact)
        browser = tier_browser_payload(compact)
        validate_public_approved_ratings(browser)
        for mutate in (
            lambda p: p["summary"]["method"]["tierOverflow"].update(factor=3),
            lambda p: p["summary"]["method"][NAME].update(aggregation="maximum"),
            lambda p: p["summary"]["method"].update(centeredMaximumPumbility={}),
            lambda p: p["singles"][0]["tierMetrics"]["pumbility"].update(estimatedDifficulty=99),
            lambda p: p["doubles"][0]["pumbilityVariants"]["sssplus"].update(estimatedDifficulty=99),
        ):
            altered = copy.deepcopy(browser)
            mutate(altered)
            with self.assertRaises(ValueError):
                validate_public_approved_ratings(altered)
        altered = copy.deepcopy(result)
        altered["singles"][0]["pumbilityVariants"]["sssplus"]["difficultyCi95Low"] = 1
        with self.assertRaises(ValueError):
            validate_final_average_pumbility(validate_tier_overflow(altered))
