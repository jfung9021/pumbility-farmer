"""Synthetic acceptance checks for submitted-score grade transitions."""

from __future__ import annotations

import copy
import json
import math
import unittest

from grade_transitions import (
    folder_result,
    index_evidence,
    prepare_evidence,
    qualify_cohort,
)
from grade_transition_analysis import analyze_transitions


def chart(cid, level=16, mode="Single", notes=1000):
    return {"id": cid, "songName": cid, "type": mode, "level": level,
            "difficulty": f'{"S" if mode == "Single" else "D"}{level}',
            "noteCount": notes}


def score(player, cid, value, **extra):
    return {"playerId": player, "chartId": cid, "score": value,
            "isBroken": False, **extra}


class Fixture:
    """Phoenix 2 catalog and separate player accounts."""

    def __init__(self):
        self.catalog = {}
        self.rows = []
        self.source_overrides = {}

    def add_chart(self, cid, level=16, mode="Single", notes=1000):
        self.catalog[cid] = chart(cid, level, mode, notes)
        return cid

    def folder(self, player, level, values, mode="Single"):
        for i, value in enumerate(values):
            cid = f"{mode}-{level}-{i:03}"
            self.add_chart(cid, level, mode)
            self.rows.append(score(player, cid, value))
        return self

    def fill_total(self, player, total, mode="Single"):
        distinct = {r["chartId"] for r in self.rows if r.get("playerId") == player}
        for i in range(total - len(distinct)):
            cid = self.add_chart(f"fill-{mode}-{i:03}", 10, mode)
            self.rows.append(score(player, cid, 850000, pumbility=0))
        return self

    def snapshot(self):
        charts = [copy.deepcopy(self.source_overrides.get(cid, row)) for cid, row in self.catalog.items()]
        return {"mix": "Phoenix2", "charts": charts, "scores": self.rows}

    def prepare(self):
        return prepare_evidence(self.snapshot(), list(self.catalog.values()))


def cell(result, mode="Single", baseline=16, offset=1):
    return next(c for c in result["cells"] if
                (c["mode"], c["baselineLevel"], c["offset"]) ==
                (mode, baseline, offset))


def analyze(fixture, **kwargs):
    options = {"minimum_scores": 0, "bootstrap_samples": 0,
               "baseline_levels": [16], "offsets": [1, 2]}
    options.update(kwargs)
    return analyze_transitions(fixture.prepare(), **options)


class GradeTransitionEvidenceTests(unittest.TestCase):
    def test_199_200_gate_deduplicates_scores_and_counts_lower_levels(self):
        f = Fixture()
        f.folder("199", 16, [990000] * 10).fill_total("199", 199)
        f.folder("200", 16, [990000] * 10).fill_total("200", 200)
        # Duplicate attempts add no distinct charts.
        f.rows.extend(copy.deepcopy(f.rows[:10]))
        index = index_evidence(f.prepare())
        self.assertEqual(index["199"]["submittedScoreCount"], 199)
        self.assertEqual(index["200"]["submittedScoreCount"], 200)
        self.assertEqual(qualify_cohort(index, "Single", 16), ["200"])

    def test_account_wide_gate_combines_modes_and_excludes_coop(self):
        f = Fixture()
        f.folder("mixed", 16, [990000] * 10).fill_total("mixed", 200, "Double")
        f.folder("coop-only", 16, [990000] * 10)
        for i in range(190):
            cid = f.add_chart(f"coop-{i}", 10, "CoOp")
            f.rows.append(score("coop-only", cid, 999000))
        index = index_evidence(f.prepare())
        self.assertEqual(index["mixed"]["sameModeScoreCounts"], {"Single": 10, "Double": 190})
        self.assertEqual(index["coop-only"]["submittedScoreCount"], 10)
        self.assertEqual(qualify_cohort(index, "Single", 16), ["mixed"])
        self.assertEqual(qualify_cohort(index, "Single", 16, same_mode_gate=True), [])

    def test_best_score_per_account_and_chart_preserves_identity(self):
        f = Fixture()
        f.add_chart("shared")
        f.rows.extend([score("Player", "shared", 990000), score("Player", "shared", 970000),
                       score("player", "shared", 995000)])
        records = f.prepare()["records"]
        self.assertEqual(records[("Player", "shared")]["score"], 990000)
        self.assertEqual(records[("player", "shared")]["score"], 995000)

    def test_conflicting_mix_cannot_contribute(self):
        f = Fixture()
        f.add_chart("shared")
        f.rows.extend([score("p", "shared", 970000), score("p", "shared", 995000, mix="other")])
        self.assertEqual(f.prepare()["records"][("p", "shared")]["score"], 970000)
        with self.assertRaisesRegex(ValueError, "Phoenix 2"):
            prepare_evidence({**f.snapshot(), "mix": "other"}, list(f.catalog.values()))

    def test_invalid_rows_are_discarded_but_zero_pumbility_is_valid(self):
        f = Fixture()
        f.add_chart("valid")
        f.add_chart("wrong-source-mode")
        f.add_chart("invalid-level", True)
        f.source_overrides["wrong-source-mode"] = chart("wrong-source-mode", 16, "Double")
        f.rows = [score("zero", "valid", 0, pumbility=0)]
        for i, value in enumerate((True, False, None, "no", math.nan, math.inf, -math.inf, -1, 1000001)):
            f.rows.append(score(f"bad-{i}", "valid", value))
        f.rows += [score("broken", "valid", 995000, isBroken=True),
                               score("absent", "removed", 995000), score("", "valid", 995000),
                               {"playerId": "missing-chart", "score": 995000},
                               score("bad-level", "invalid-level", 995000),
                               score("bad-mode", "wrong-source-mode", 995000)]
        records = f.prepare()["records"]
        self.assertEqual(set(records), {("zero", "valid")})
        self.assertEqual(records[("zero", "valid")]["grade"], "F")

    def test_sss_counts_boundaries_modes_next_level_and_higher_offsets(self):
        f = Fixture()
        f.folder("nine", 16, [990000] * 9 + [989999])
        f.folder("ten", 16, [990000] * 8 + [995000, 1000000])
        f.folder("ten", 17, [990000] * 4 + [989999] * 6)
        f.folder("ten", 18, [1000000] * 10)
        f.folder("five-next", 16, [990000] * 10).folder("five-next", 17, [990000] * 5)
        f.folder("double-only", 16, [990000] * 10, "Double")
        index = index_evidence(f.prepare())
        self.assertEqual(qualify_cohort(index, "Single", 16, minimum_scores=0), ["ten"])
        self.assertEqual(qualify_cohort(index, "Double", 16, minimum_scores=0), ["double-only"])
        self.assertEqual(index["ten"]["sssCounts"][("Single", 16)], 10)
        self.assertEqual(index["ten"]["sssCounts"][("Single", 17)], 4)
        self.assertGreaterEqual(folder_result(index["ten"]["folders"][("Single", 16)])["tenthScore"], 990000)
        self.assertLess(folder_result(index["ten"]["folders"][("Single", 17)])["tenthScore"], 990000)
        self.assertEqual(folder_result(index["ten"]["folders"][("Single", 18)])["tenthGrade"], "SSS+")

    def test_incomplete_next_level_histories_remain_in_primary_cohort(self):
        f = Fixture()
        for player, next_count in (("zero", 0), ("nine", 9), ("ten", 10)):
            f.folder(player, 16, [990000] * 10).folder(player, 17, [970000] * next_count)
            f.folder(player, 18, [995000] * 10)
        index = index_evidence(f.prepare())
        self.assertEqual(qualify_cohort(index, "Single", 16, minimum_scores=0), ["nine", "ten", "zero"])
        self.assertEqual(qualify_cohort(index, "Single", 16, minimum_scores=0,
                                       require_next_level_coverage=True), ["ten"])
        result = analyze(f)
        self.assertEqual(cell(result)["nextLevelCoverageCounts"], {"0": 1, "1-9": 1, "10+": 1})
        self.assertEqual(cell(result, offset=2)["gradeResultPlayers"], 3)

    def test_clear_count_fallback_zero_through_nine_at_any_difficulty(self):
        f = Fixture()
        for n in range(10):
            f.folder(f"p{n}", 5, [960000] * n)
        index = index_evidence(f.prepare())
        for n in range(10):
            with self.subTest(n=n):
                records = index.get(f"p{n}", {}).get("folders", {}).get(("Single", 5), [])
                result = folder_result(records)
                self.assertEqual(result["resultKind"], "clear-count")
                self.assertEqual(result["recordedClearCount"], n)
                self.assertIsNone(result["tenthScore"])
                self.assertIsNone(result["tenthGrade"])

    def test_tenth_score_not_mean_for_nine_ten_eleven_and_ties(self):
        f = Fixture()
        f.folder("nine", 30, [999999] * 9)
        f.folder("ten", 30, [999999] * 9 + [950000.75])
        f.folder("eleven", 30, [999999] * 9 + [950000.75, 500000])
        f.folder("tied", 30, [970000] * 11)
        index = index_evidence(f.prepare())
        self.assertEqual(folder_result(index["nine"]["folders"][("Single", 30)])["resultKind"], "clear-count")
        for player in ("ten", "eleven"):
            result = folder_result(index[player]["folders"][("Single", 30)])
            self.assertEqual(result["resultKind"], "grade")
            self.assertEqual(result["tenthScore"], 950000.75)
            self.assertEqual(result["tenthGrade"], "AAA")
        tied = index["tied"]["folders"][("Single", 30)]
        self.assertEqual([r["chartId"] for r in tied], sorted(r["chartId"] for r in tied))
        self.assertEqual(folder_result(tied)["tenthGrade"], "S")


class GradeTransitionAnalysisTests(unittest.TestCase):
    @staticmethod
    def mixed_fixture():
        f = Fixture()
        for i in range(20):
            player = f"private-player-{i:02}"
            f.folder(player, 16, [990000] * 10)
            values = ([950000] * 10 if i < 5 else [970000] * 50 if i < 10
                      else [] if i < 15 else [960000] * 9)
            f.folder(player, 17, values)
        return f

    def test_mixed_results_equal_player_votes_tied_modes_and_lower_quantiles(self):
        result = analyze(self.mixed_fixture())
        c = cell(result)
        self.assertEqual((c["cohortPlayers"], c["gradeResultPlayers"], c["clearCountResultPlayers"]), (20, 10, 10))
        self.assertEqual(c["gradeCounts"]["AAA"], 5)
        self.assertEqual(c["gradeCounts"]["S"], 5)
        self.assertEqual(c["gradeProbabilities"]["AAA"], 0.5)
        self.assertEqual(c["gradeProbabilities"]["S"], 0.5)
        self.assertEqual(set(c["modalGrades"]), {"AAA", "S"})
        self.assertEqual(c["modalProbability"], 0.5)
        self.assertEqual(c["medianGrade"], "AAA")
        self.assertEqual(c["central80GradeRange"], ["AAA", "S"])
        self.assertEqual(c["thresholdProbabilities"], {"AAA": 1.0, "S": 0.5, "SS": 0.0, "SSS": 0.0})
        self.assertEqual(c["clearCountHistogram"]["0"], 5)
        self.assertEqual(c["clearCountHistogram"]["9"], 5)
        self.assertEqual(sum(c["clearCountHistogram"].values()), 10)
        self.assertEqual(c["medianClearCount"], 0)
        self.assertEqual(c["central80ClearCountRange"], [0, 9])
        self.assertEqual(c["evidenceStatus"], {"grade": "provisional", "clearCount": "provisional"})

    def test_insufficient_grade_evidence_has_no_headline_but_keeps_frequencies(self):
        f = Fixture()
        for i in range(9):
            f.folder(f"p{i}", 16, [990000] * 10).folder(f"p{i}", 17, [970000] * 10)
        c = cell(analyze(f))
        for key in ("modalGrades", "modalProbability", "medianGrade", "central80GradeRange"):
            self.assertIsNone(c[key], key)
        self.assertEqual(c["gradeCounts"]["S"], 9)
        self.assertEqual(c["gradeProbabilities"]["S"], 1.0)
        self.assertEqual(c["descriptiveModalGrades"], ["S"])
        self.assertEqual(c["descriptiveMedianGrade"], "S")

    def test_empty_cohort_does_not_become_a_population_zero_clear(self):
        f = Fixture().folder("nine-sss", 16, [990000] * 9)
        c = cell(analyze(f))
        self.assertEqual(c["cohortPlayers"], 0)
        self.assertEqual(c["gradeResultPlayers"], 0)
        self.assertEqual(c["clearCountResultPlayers"], 0)
        self.assertEqual(sum(c["clearCountHistogram"].values()), 0)
        self.assertIsNone(c["medianClearCount"])
        self.assertIsNone(c["central80ClearCountRange"])
        self.assertIsNone(c["medianGrade"])
        self.assertTrue(c["reasons"])

    def test_complete_80_cells_and_seven_structural_fallbacks(self):
        f = Fixture()
        for mode in ("Single", "Double"):
            for level in range(16, 29):
                count = (2 if mode == "Single" and level == 26 else
                         0 if mode == "Single" and level >= 27 else
                         4 if mode == "Double" and level == 28 else
                         12 if mode == "Double" and level == 27 else 10)
                for i in range(count):
                    f.add_chart(f"{mode}-{level}-{i:03}", level, mode)
            for baseline in range(16, 24):
                player = f"{mode}-{baseline}-player"
                f.folder(player, baseline, [990000] * 10, mode)
                for target in range(baseline + 1, baseline + 6):
                    size = (2 if mode == "Single" and target == 26 else
                            0 if mode == "Single" and target >= 27 else
                            4 if mode == "Double" and target == 28 else
                            9 if mode == "Double" and target == 27 else 10)
                    f.folder(player, target, [970000] * size, mode)
        result = analyze(f, baseline_levels=range(16, 24), offsets=range(1, 6))
        self.assertEqual(len(result["cells"]), 80)
        self.assertEqual(len({(c["mode"], c["baselineLevel"], c["offset"]) for c in result["cells"]}), 80)
        structural = [c for c in result["cells"] if c["catalogTargetCharts"] < 10]
        self.assertEqual(len(structural), 7)
        for c in structural:
            self.assertEqual(c["gradeResultPlayers"], 0)
            self.assertEqual(c["clearCountResultPlayers"], c["cohortPlayers"])
        for c in result["cells"]:
            self.assertEqual(c["gradeResultPlayers"] + c["clearCountResultPlayers"], c["cohortPlayers"])
            self.assertEqual(c["rankPosition"], 10)
            self.assertEqual(c["targetLevel"], c["baselineLevel"] + c["offset"])
        d27 = [c for c in result["cells"] if c["mode"] == "Double" and c["targetLevel"] == 27]
        self.assertEqual(len(d27), 2)
        for c in d27:
            self.assertEqual(c["catalogTargetCharts"], 12)
            self.assertEqual(c["populationObservedTargetCharts"], 9)
            self.assertEqual(c["gradeResultPlayers"], 0)

    def test_bootstrap_complete_account_weights_preserve_modes_and_do_not_add_achievements(self):
        f = Fixture()
        for mode in ("Single", "Double"):
            f.folder("qualifies", 16, [990000] * 10, mode).folder("qualifies", 17, [970000] * 9, mode)
            f.folder("nine-does-not-qualify", 16, [990000] * 9, mode)
        options = {"bootstrap_samples": 128, "seed": 20261022, "offsets": [1]}
        first = analyze(f, **options)
        second = analyze(f, **options)
        self.assertEqual(first, second)
        single, double = cell(first), cell(first, mode="Double")
        self.assertEqual(single["bootstrapUsable"], double["bootstrapUsable"])
        self.assertEqual(single["bootstrapUsable"]["grade"], 0)
        self.assertGreater(single["bootstrapUsable"]["clearCount"], 0)
        self.assertLess(single["bootstrapUsable"]["clearCount"], math.ceil(128 * .95))
        self.assertTrue(all(value is None for value in single["clearCountCi95"]["probabilities"].values()))
        self.assertIsNone(single["clearCountCi95"]["median"])
        denominators = first["_private"]["bootstrap"]["cellDenominators"]
        sden = next(d for d in denominators if d["mode"] == "Single")
        dden = next(d for d in denominators if d["mode"] == "Double")
        self.assertEqual(sden["clearCount"], dden["clearCount"])
        self.assertEqual(set(sden["clearCount"]), {0, 1, 2})
        self.assertEqual(sden["grade"], [0] * 128)
        # Repeated accounts contribute weight; nine charts never become ten charts.
        self.assertEqual(single["gradeResultPlayers"], 0)
        self.assertEqual(single["clearCountHistogram"]["9"], 1)

    def test_public_payload_has_no_account_identity_or_per_player_records(self):
        result = analyze(self.mixed_fixture(), bootstrap_samples=8)
        self.assertIn("_private", result)
        private = json.dumps(result["_private"], allow_nan=False)
        self.assertIn("private-player-", private)
        public = {key: value for key, value in result.items() if key != "_private"}
        serialized = json.dumps(public, allow_nan=False)
        self.assertNotIn("private-player-", serialized)

        def inspect(value):
            if isinstance(value, dict):
                self.assertFalse({"playerId", "username", "outcomes", "records"}.intersection(value))
                for nested in value.values():
                    inspect(nested)
            elif isinstance(value, list):
                for nested in value:
                    inspect(nested)

        inspect(public)


if __name__ == "__main__":
    unittest.main()
