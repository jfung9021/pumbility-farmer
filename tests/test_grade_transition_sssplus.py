"""SSS+ cohort boundaries and the table's whole-cohort median presentation."""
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
from grade_transitions import index_evidence, qualify_cohort
from tests.test_grade_transitions import Fixture, analyze, cell
from tests.test_grade_transition_cli import inputs, run_cli


class SssplusCohortTests(unittest.TestCase):
    @staticmethod
    def fixture():
        f = Fixture()
        f.folder("qualifies", 16, [995000] * 10)
        f.folder("qualifies", 17, [995000] * 4 + [990000] * 6)
        f.folder("qualifies", 18, [1000000] * 10)
        f.folder("sss-only", 16, [994999] * 10)
        f.folder("baseline-nine", 16, [995000] * 9 + [994999])
        f.folder("next-five", 16, [1000000] * 10)
        f.folder("next-five", 17, [995000] * 5 + [985000] * 5)
        return f

    def test_inclusive_995000_baseline_ten_and_next_four_five_are_independent_of_sss(self):
        index = index_evidence(self.fixture().prepare())
        self.assertEqual(index["qualifies"]["sssplusCounts"][("Single", 16)], 10)
        self.assertEqual(index["qualifies"]["sssplusCounts"][("Single", 17)], 4)
        self.assertEqual(qualify_cohort(index, "Single", 16, minimum_scores=0, score_target=995000), ["qualifies"])
        self.assertEqual(qualify_cohort(index, "Single", 16, minimum_scores=0), ["baseline-nine", "sss-only"])

    def test_sssplus_analysis_keeps_sss_target_grades_and_allows_higher_level_successes(self):
        result = analyze(self.fixture(), score_target=995000)
        next_cell = cell(result)
        self.assertEqual(next_cell["cohortPlayers"], 1)
        self.assertEqual(next_cell["gradeCounts"]["SSS"], 1)
        self.assertEqual(next_cell["cohortDefinition"]["baselineScoreThreshold"], 995000)
        self.assertEqual(next_cell["cohortDefinition"]["baselineGrade"], "SSS+")
        self.assertEqual(cell(result, offset=2)["gradeCounts"]["SSS+"], 1)
        self.assertEqual(result["summary"]["baselineGrade"], "SSS+")

    def test_combined_median_includes_clear_counts_before_grades(self):
        f = Fixture()
        for p, scores in [("zero", []), ("nine", [960000] * 9),
                          ("a", [850000] * 10), ("aaa1", [950000] * 10), ("aaa2", [950000] * 10)]:
            f.folder(p, 16, [990000] * 10).folder(p, 17, scores)
        c = cell(analyze(f))
        self.assertEqual(c["descriptiveMedianGrade"], "AAA")
        self.assertEqual(combined_median(c)["label"], "A")
        f2 = Fixture()
        for p, scores in [("zero1", []), ("zero2", []), ("s1", [970000] * 10), ("s2", [970000] * 10)]:
            f2.folder(p, 16, [990000] * 10).folder(p, 17, scores)
        self.assertEqual(combined_median(cell(analyze(f2)))["label"], "No clears")

    def test_combined_median_distinguishes_empty_cohort_absent_folder_and_one_clear(self):
        empty = Fixture().folder("insufficient", 16, [990000] * 9)
        self.assertEqual(combined_median(cell(analyze(empty)))["label"], "No qualifying players")
        absent = Fixture().folder("eligible", 16, [990000] * 10)
        self.assertEqual(combined_median(cell(analyze(absent)))["label"], "No charts")
        one = Fixture().folder("eligible", 16, [990000] * 10).folder("eligible", 17, [950000])
        self.assertEqual(combined_median(cell(analyze(one)))["label"], "1 clear")

    def test_cli_sssplus_applies_target_to_all_sensitivities_and_exports_same_median_tables(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = inputs(root)
            directory = root / "phoenix2"
            with gzip.open(directory / "scores.jsonl.gz", "rt", encoding="utf-8") as stream:
                rows = [json.loads(line) for line in stream]
            for row in rows:
                if row["chartId"].startswith("Single-16-"):
                    row["score"] = 995000
            with gzip.open(directory / "scores.jsonl.gz", "wt", encoding="utf-8") as stream:
                for row in rows:
                    stream.write(json.dumps(row) + "\n")
            manifest_path = directory / "snapshot_manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["checksums"]["scores.jsonl.gz"] = hashlib.sha256((directory / "scores.jsonl.gz").read_bytes()).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            completed = run_cli([*args, "--baseline", "sssplus"])
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            payload = json.loads((root / "public/results.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["configuration"]["baselineGrade"], "SSS+")
            self.assertEqual(payload["configuration"]["sssThreshold"], 995000)
            for run in [payload["primary"], *payload["sensitivities"].values()]:
                self.assertEqual(len(run["cells"]), 80)
                self.assertTrue(all(c["cohortDefinition"]["baselineScoreThreshold"] == 995000 for c in run["cells"]))
            self.assertEqual(cell(payload["primary"])["cohortPlayers"], 2)
            with (root / "public/median-tables.csv").open(encoding="utf-8", newline="") as stream:
                medians = list(csv.DictReader(stream))
            self.assertEqual(len(medians), 80)
            self.assertEqual(medians[0]["medianLabel"], "No clears")
            report = (root / "public/report.md").read_text(encoding="utf-8")
            self.assertIn("SSS+", report)
            self.assertIn("995,000", report)


if __name__ == "__main__":
    unittest.main()
