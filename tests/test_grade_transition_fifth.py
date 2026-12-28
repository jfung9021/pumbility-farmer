"""Acceptance checks for fifth-best target grades in highest-five SSS+ cohorts."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from grade_transition_analysis import analyze_transitions
from grade_transition_report import combined_median
from grade_transitions import folder_result, index_evidence
from tests.test_grade_transition_cli import PRIVATE_IDS, inputs, run_cli
from tests.test_grade_transitions import Fixture, cell


def analyze_fifth(fixture, **kwargs):
    options = {"minimum_scores": 100, "score_target": 995000,
               "cohort_rule": "highest-five", "rank_position": 5,
               "bootstrap_samples": 0}
    options.update(kwargs)
    return analyze_transitions(fixture.prepare(), **options)


class FifthRankTransitionTests(unittest.TestCase):
    def test_four_target_scores_use_clear_count_but_five_use_fifth_grade(self):
        f = Fixture()
        for player, count in (("four", 4), ("five", 5)):
            f.folder(player, 16, [995000] * 5).folder(player, 17, [970000] * count)
            f.fill_total(player, 100)
        result = analyze_fifth(f)
        c = cell(result)
        self.assertEqual((c["cohortPlayers"], c["gradeResultPlayers"], c["clearCountResultPlayers"]),
                         (2, 1, 1))
        self.assertEqual(c["rankPosition"], 5)
        self.assertEqual(c["gradeCounts"]["S"], 1)
        self.assertEqual(c["clearCountHistogram"]["4"], 1)
        self.assertEqual(c["nextLevelCoverageCounts"], {"0": 0, "1-4": 1, "5+": 1})
        outcomes = {o["playerId"]: o for o in result["_private"]["outcomes"]
                    if (o["mode"], o["baselineLevel"], o["offset"]) == ("Single", 16, 1)}
        self.assertEqual(outcomes["four"]["resultKind"], "clear-count")
        self.assertIsNone(outcomes["four"]["rankGrade"])
        self.assertEqual(outcomes["five"]["rankGrade"], "S")
        self.assertEqual(outcomes["five"]["rankScore"], 970000)
        self.assertEqual(outcomes["five"]["rankPosition"], 5)
        self.assertNotIn("tenthScore", outcomes["five"])
        self.assertNotIn("tenthGrade", outcomes["five"])

    def test_fifth_grade_can_differ_from_legacy_tenth_grade(self):
        f = Fixture().folder("p", 17, [995000] * 4 + [985000] + [850000] * 5)
        index = index_evidence(f.prepare())
        rows = index["p"]["folders"][("Single", 17)]
        fifth = folder_result(rows, rank_position=5)
        tenth = folder_result(rows, rank_position=10)
        self.assertEqual(fifth["rankGrade"], "SS+")
        self.assertEqual(fifth["rankScore"], 985000)
        self.assertEqual(tenth["rankGrade"], "A")
        self.assertEqual(tenth["tenthGrade"], "A")
        self.assertEqual(tenth["rankScore"], tenth["tenthScore"])

    def test_whole_cohort_lower_median_includes_four_clear_and_fifth_grade_players(self):
        f = Fixture()
        for player, values in (("four", [970000] * 4), ("five", [970000] * 5)):
            f.folder(player, 16, [995000] * 5).folder(player, 17, values)
            f.fill_total(player, 100)
        c = cell(analyze_fifth(f))
        self.assertEqual(c["descriptiveMedianGrade"], "S")
        self.assertEqual(combined_median(c)["label"], "4 clears")
        f.folder("zero", 16, [995000] * 5).fill_total("zero", 100)
        f.folder("zero2", 16, [995000] * 5).fill_total("zero2", 100)
        self.assertEqual(combined_median(cell(analyze_fifth(f)))["label"], "No clears")

    def test_changing_target_rank_preserves_100_score_highest_five_cohorts(self):
        f = Fixture()
        for player, total in (("99", 99), ("100", 100)):
            f.folder(player, 16, [995000] * 5).folder(player, 17, [970000] * 5)
            f.fill_total(player, total)
        f.folder("higher", 16, [995000] * 5).folder("higher", 18, [995000] * 5)
        f.fill_total("higher", 100)
        fifth = analyze_fifth(f)
        tenth = analyze_fifth(f, rank_position=10)
        self.assertEqual(fifth["_private"]["cohorts"], tenth["_private"]["cohorts"])
        self.assertEqual(fifth["summary"]["classificationCounts"], tenth["summary"]["classificationCounts"])
        self.assertEqual(fifth["summary"]["eligibleAccounts"], 2)
        self.assertEqual(cell(fifth)["cohortPlayers"], 1)
        self.assertEqual(cell(fifth)["gradeResultPlayers"], 1)
        self.assertEqual(cell(tenth)["gradeResultPlayers"], 0)
        self.assertEqual(cell(tenth)["clearCountHistogram"]["5"], 1)

    def test_bootstrap_clear_count_histograms_probabilities_and_intervals_use_zero_through_four(self):
        f = Fixture()
        for count in range(6):
            player = f"p{count}"
            f.folder(player, 16, [995000] * 5).folder(player, 17, [970000] * count)
            f.fill_total(player, 100)
        result = analyze_fifth(f, bootstrap_samples=64, seed=51)
        c = cell(result)
        expected_bins = {str(n) for n in range(5)}
        self.assertEqual(set(c["clearCountHistogram"]), expected_bins)
        self.assertEqual(set(c["clearCountProbabilities"]), expected_bins)
        self.assertEqual(set(c["clearCountCi95"]["probabilities"]), expected_bins)
        self.assertEqual(c["gradeResultPlayers"], 1)
        self.assertEqual(c["clearCountResultPlayers"], 5)
        self.assertEqual(c["gradeCounts"]["S"], 1)
        self.assertTrue(all(c["clearCountHistogram"][key] == 1 for key in expected_bins))
        self.assertEqual(c["bootstrapRequested"], 64)
        self.assertTrue(all(0 <= edge <= 4 for edge in c["clearCountCi95"]["median"]))


class FifthRankCliTests(unittest.TestCase):
    def test_cli_fifth_rank_all_runs_and_coverage_five_export_80_medians(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = inputs(root)
            source = root / "phoenix2"
            with gzip.open(source / "scores.jsonl.gz", "rt", encoding="utf-8") as stream:
                rows = [json.loads(line) for line in stream]
            retained = []
            for player in PRIVATE_IDS:
                player_rows = []
                for row in rows:
                    if row["playerId"] != player:
                        continue
                    chart_id = row["chartId"]
                    if chart_id.startswith("Single-17-") and int(chart_id.rsplit("-", 1)[1]) >= 5:
                        continue
                    if chart_id.startswith("Single-16-"):
                        row["score"] = 995000 if int(chart_id.rsplit("-", 1)[1]) < 5 else 990000
                    player_rows.append(row)
                    if len(player_rows) == 100:
                        break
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
            completed = run_cli([*args, "--baseline", "sssplus", "--minimum-scores", "100",
                                 "--rank-position", "5"])
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            output = root / "public"
            payload = json.loads((output / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["configuration"]["rankPosition"], 5)
            self.assertEqual(payload["configuration"]["minimumSubmittedScores"], 100)
            self.assertEqual(payload["configuration"]["cohortRule"], "highest-five")
            for run in [payload["primary"], *payload["sensitivities"].values()]:
                self.assertEqual(len(run["cells"]), 80)
                self.assertTrue(all(c["rankPosition"] == 5 for c in run["cells"]))
                self.assertTrue(all(c["cohortDefinition"]["baselineSssMinimum"] == 5
                                    for c in run["cells"]))
                self.assertTrue(all(set(c["clearCountHistogram"]) == {"0", "1", "2", "3", "4"}
                                    for c in run["cells"]))
            primary_cell = cell(payload["primary"])
            self.assertEqual(primary_cell["cohortPlayers"], 2)
            self.assertEqual(primary_cell["gradeResultPlayers"], 1)
            coverage = cell(payload["sensitivities"]["next_level_coverage"])
            self.assertEqual(coverage["cohortPlayers"], 1)
            self.assertEqual(coverage["cohortDefinition"]["minimumNextLevelRecords"], 5)
            with (output / "median-tables.csv").open(encoding="utf-8", newline="") as stream:
                medians = list(csv.DictReader(stream))
            self.assertEqual(len(medians), 80)
            self.assertEqual(medians[0]["medianLabel"], "No clears")
            markdown = (output / "median-tables.md").read_text(encoding="utf-8")
            self.assertIn("fifth", markdown.lower())


if __name__ == "__main__":
    unittest.main()
