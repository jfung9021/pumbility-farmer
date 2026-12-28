"""Acceptance checks for highest-level five-SSS+ cohorts and 100-score accounts."""

from __future__ import annotations

import copy
import csv
import gzip
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from grade_transition_analysis import analyze_transitions
from grade_transition_report import combined_median
from grade_transitions import highest_qualifying_level, index_evidence, qualify_cohort
from tests.test_grade_transition_cli import PRIVATE_IDS, inputs, run_cli
from tests.test_grade_transitions import Fixture, cell


def analyze_highest(fixture, **kwargs):
    options = {"minimum_scores": 100, "score_target": 995000,
               "cohort_rule": "highest-five", "bootstrap_samples": 0}
    options.update(kwargs)
    return analyze_transitions(fixture.prepare(), **options)


def cohort(index, mode="Single", level=16, **kwargs):
    options = {"minimum_scores": 100, "score_target": 995000,
               "cohort_rule": "highest-five"}
    options.update(kwargs)
    return qualify_cohort(index, mode, level, **options)


class HighestFiveCohortTests(unittest.TestCase):
    def test_99_100_gate_deduplicates_attempts_and_counts_both_modes_below_16(self):
        f = Fixture()
        for player, total in (("99", 99), ("100", 100)):
            f.folder(player, 16, [995000] * 4 + [994999])
            f.fill_total(player, total, "Double")
        for row in f.rows:
            if row["chartId"] == "Single-16-004":
                row["score"] = 1000000
        f.rows.extend(copy.deepcopy(f.rows))
        index = index_evidence(f.prepare())
        self.assertEqual(index["99"]["submittedScoreCount"], 99)
        self.assertEqual(index["100"]["submittedScoreCount"], 100)
        self.assertEqual(index["100"]["sameModeScoreCounts"], {"Single": 5, "Double": 95})
        self.assertEqual(index["100"]["sssplusCounts"][("Single", 16)], 5)
        self.assertEqual(cohort(index), ["100"])
        self.assertEqual(cohort(index, same_mode_gate=True), [])

    def test_five_four_and_inclusive_995000_boundaries_include_perfect_scores(self):
        f = Fixture()
        for player, values in (("four", [995000] * 4 + [994999]),
                               ("five", [995000] * 4 + [1000000]),
                               ("perfect", [1000000] * 5),
                               ("sss-only", [994999] * 15)):
            f.folder(player, 16, values).fill_total(player, 100)
        index = index_evidence(f.prepare())
        self.assertEqual(cohort(index), ["five", "perfect"])
        self.assertIsNone(highest_qualifying_level(index["four"], "Single"))
        self.assertIsNone(highest_qualifying_level(index["sss-only"], "Single"))

    def test_highest_assignment_crosses_gaps_and_never_clamps_to_displayed_range(self):
        f = Fixture()
        f.folder("gap", 16, [995000] * 5).folder("gap", 17, [995000] * 4)
        f.folder("gap", 18, [995000] * 5).fill_total("gap", 100)
        f.folder("above", 16, [995000] * 5).folder("above", 24, [995000] * 5)
        f.fill_total("above", 100)
        f.folder("below", 15, [995000] * 5).fill_total("below", 100)
        index = index_evidence(f.prepare())
        self.assertEqual(cohort(index, level=16), [])
        self.assertEqual(cohort(index, level=18), ["gap"])
        self.assertEqual(cohort(index, level=24), ["above"])
        result = analyze_highest(f)
        self.assertEqual(result["summary"]["classificationCounts"]["Single"],
                         {"24": 1, "15": 1, "18": 1})
        self.assertEqual(sum(result["summary"]["cohortCounts"]["Single"].values()), 1)
        self.assertEqual(cell(result, baseline=18)["cohortPlayers"], 1)

    def test_single_and_double_assignments_are_independent_and_unique_per_mode(self):
        f = Fixture()
        f.folder("mixed", 16, [995000] * 5).folder("mixed", 18, [995000] * 5)
        f.folder("mixed", 20, [995000] * 4)
        f.folder("mixed", 17, [995000] * 5, "Double")
        f.folder("mixed", 21, [995000] * 5, "Double")
        f.folder("mixed", 23, [995000] * 4, "Double").fill_total("mixed", 100)
        result = analyze_highest(f)
        expected = {"Single": 18, "Double": 21}
        for mode, level in expected.items():
            memberships = [c for c in result["_private"]["cohorts"]
                           if c["mode"] == mode and "mixed" in c["playerIds"]]
            self.assertEqual([c["baselineLevel"] for c in memberships], [level])
        self.assertEqual({c["mode"]: c["highestQualifyingLevel"]
                          for c in result["_private"]["classifications"]}, expected)

    def test_baseline_five_does_not_change_target_tenth_rank_or_nine_clear_fallback(self):
        f = Fixture()
        f.folder("nine", 16, [995000] * 5).folder("nine", 17, [970000] * 9)
        f.folder("ten", 16, [995000] * 5)
        f.folder("ten", 17, [995000] * 4 + [990000] * 5 + [850000])
        f.fill_total("nine", 100).fill_total("ten", 100)
        result = analyze_highest(f)
        c = cell(result)
        self.assertEqual((c["cohortPlayers"], c["gradeResultPlayers"], c["clearCountResultPlayers"]),
                         (2, 1, 1))
        self.assertEqual(c["gradeCounts"]["A"], 1)
        self.assertEqual(c["clearCountHistogram"]["9"], 1)
        self.assertEqual(c["rankPosition"], 10)
        self.assertEqual(combined_median(c)["label"], "9 clears")

    def test_whole_cohort_lower_median_is_zero_when_half_have_no_clears(self):
        f = Fixture()
        for player, values in (("zero1", []), ("zero2", []),
                               ("grade1", [970000] * 10), ("grade2", [970000] * 10)):
            f.folder(player, 16, [995000] * 5).folder(player, 17, values)
            f.fill_total(player, 100)
        c = cell(analyze_highest(f))
        self.assertEqual(c["descriptiveMedianGrade"], "S")
        self.assertEqual(combined_median(c)["label"], "No clears")

    def test_bootstrap_cannot_turn_four_distinct_achievements_into_five(self):
        f = Fixture()
        f.folder("four", 16, [995000] * 4).folder("four", 17, [970000] * 10)
        f.folder("five", 16, [995000] * 5)
        f.fill_total("four", 100).fill_total("five", 100)
        fixed = analyze_highest(f)
        bootstrapped = analyze_highest(f, bootstrap_samples=64, seed=17)
        self.assertEqual(bootstrapped["summary"]["eligibleAccounts"], 2)
        self.assertEqual(bootstrapped["summary"]["classificationCounts"]["Single"],
                         {"unassigned": 1, "16": 1})
        self.assertEqual(fixed["_private"]["cohorts"], bootstrapped["_private"]["cohorts"])
        self.assertEqual(cell(bootstrapped)["cohortPlayers"], 1)
        self.assertEqual(cell(bootstrapped)["clearCountHistogram"]["0"], 1)


class HighestFiveCliTests(unittest.TestCase):
    def test_cli_all_runs_use_100_scores_and_five_sssplus_and_export_80_combined_medians(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = inputs(root)
            source = root / "phoenix2"
            with gzip.open(source / "scores.jsonl.gz", "rt", encoding="utf-8") as stream:
                rows = [json.loads(line) for line in stream]
            retained = []
            for player in PRIVATE_IDS:
                player_rows = [row for row in rows if row["playerId"] == player][:100]
                for row in player_rows:
                    if row["chartId"].startswith("Single-16-"):
                        row["score"] = 995000 if int(row["chartId"].rsplit("-", 1)[1]) < 5 else 990000
                retained.extend(player_rows)
            with gzip.open(source / "scores.jsonl.gz", "wt", encoding="utf-8") as stream:
                for row in retained:
                    stream.write(json.dumps(row) + "\n")
            manifest_path = source / "snapshot_manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["scoreRows"] = len(retained)
            manifest["checksums"]["scores.jsonl.gz"] = hashlib.sha256(
                (source / "scores.jsonl.gz").read_bytes()).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            completed = run_cli([*args, "--baseline", "sssplus", "--minimum-scores", "100"])
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            output = root / "public"
            payload = json.loads((output / "results.json").read_text(encoding="utf-8"))
            config = payload["configuration"]
            self.assertEqual(config["minimumSubmittedScores"], 100)
            self.assertEqual(config["minimumReferenceSssCharts"], 5)
            self.assertEqual(config["cohortRule"], "highest-five")
            self.assertEqual(config["sssThreshold"], 995000)
            for run in [payload["primary"], *payload["sensitivities"].values()]:
                self.assertEqual(run["summary"]["minimumSubmittedScores"], 100)
                self.assertEqual(run["summary"]["cohortRule"], "highest-five")
                self.assertEqual(len(run["cells"]), 80)
                for c in run["cells"]:
                    self.assertEqual(c["minimumSubmittedScores"], 100)
                    self.assertEqual(c["cohortDefinition"]["baselineSssMinimum"], 5)
                    self.assertEqual(c["cohortDefinition"]["baselineScoreThreshold"], 995000)
            primary = payload["primary"]
            self.assertEqual(primary["summary"]["eligibleAccounts"], 2)
            self.assertEqual(cell(primary)["cohortPlayers"], 2)
            self.assertEqual(combined_median(cell(primary))["label"], "No clears")
            self.assertEqual(cell(payload["sensitivities"]["next_level_coverage"])["cohortPlayers"], 1)
            same_mode_key = next(key for key in payload["sensitivities"] if key.startswith("same_mode_"))
            self.assertEqual(cell(payload["sensitivities"][same_mode_key])["cohortPlayers"], 0)
            with (output / "median-tables.csv").open(encoding="utf-8", newline="") as stream:
                medians = list(csv.DictReader(stream))
            self.assertEqual(len(medians), 80)
            self.assertEqual(medians[0]["medianLabel"], "No clears")
            self.assertEqual(set(row["baselineGrade"] for row in medians), {"SSS+"})
            markdown = (output / "median-tables.md").read_text(encoding="utf-8")
            self.assertIn("100", markdown)
            self.assertIn("995,000", markdown)
            self.assertIn("highest", markdown.lower())


if __name__ == "__main__":
    unittest.main()
