"""Offline artifact and input-integrity checks using tiny submitted snapshots."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.test_grade_transitions import Fixture


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "analyze_grade_transitions.py"
PRIVATE_IDS = ("private-cli-account-with-grade", "private-cli-account-with-zero-clears")


def write_snapshot(directory, snapshot, mix):
    directory.mkdir(parents=True)
    players = [{"userId": player} for player in PRIVATE_IDS]
    (directory / "players.json").write_text(json.dumps(players), encoding="utf-8")
    (directory / "charts.json").write_text(json.dumps(snapshot["charts"]), encoding="utf-8")
    with gzip.open(directory / "scores.jsonl.gz", "wt", encoding="utf-8") as handle:
        for row in snapshot["scores"]:
            handle.write(json.dumps({"pumbility": 0, **row}) + "\n")
    manifest = {
        "mix": mix, "players": len(players), "charts": len(snapshot["charts"]),
        "scoreRows": len(snapshot["scores"]), "credentialStored": False,
        "captureStartedAtUtc": "2026-10-22T00:00:00Z",
        "captureCompletedAtUtc": "2026-10-22T00:00:01Z",
        "checksums": {name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
                      for name in ("players.json", "charts.json", "scores.jsonl.gz")},
    }
    (directory / "snapshot_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def inputs(root):
    f = Fixture()
    f.folder(PRIVATE_IDS[0], 16, [990000] * 10).folder(PRIVATE_IDS[0], 17, [970000] * 10)
    f.fill_total(PRIVATE_IDS[0], 200, "Double")
    f.folder(PRIVATE_IDS[1], 16, [990000] * 10).fill_total(PRIVATE_IDS[1], 200, "Double")
    write_snapshot(root / "phoenix2", f.snapshot(), "Phoenix2")
    (root / "catalog.json").write_text(json.dumps(list(f.catalog.values())), encoding="utf-8")
    return ["--offline",
            "--phoenix2-dir", str(root / "phoenix2"), "--catalog", str(root / "catalog.json"),
            "--private-dir", str(root / "private"),
            "--output-dir", str(root / "public"), "--bootstrap-samples", "8", "--seed", "20261022",
            "--minimum-scores", "200", "--rank-position", "10"]


def run_cli(arguments, stage="all"):
    return subprocess.run([sys.executable, str(SCRIPT), *arguments, "--stage", stage],
                          cwd=ROOT, capture_output=True, text=True, timeout=60)


def s16_next(run):
    return next(c for c in run["cells"] if
                (c["mode"], c["baselineLevel"], c["offset"]) == ("Single", 16, 1))


class GradeTransitionCliTests(unittest.TestCase):
    def test_offline_outputs_all_cells_and_sensitivities_without_private_identities(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            arguments = inputs(root)
            completed = run_cli(arguments)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            output = root / "public"
            result = json.loads((output / "results.json").read_text(encoding="utf-8"))
            primary = result["primary"]
            self.assertEqual(len(primary["cells"]), 80)
            self.assertEqual(primary["summary"]["eligibleAccounts"], 2)
            c = s16_next(primary)
            self.assertEqual((c["cohortPlayers"], c["gradeResultPlayers"], c["clearCountResultPlayers"]), (2, 1, 1))
            self.assertEqual(c["gradeCounts"]["S"], 1)
            self.assertEqual(c["clearCountHistogram"]["0"], 1)
            sensitivities = result["sensitivities"]
            self.assertEqual(set(sensitivities), {"same_mode_200", "next_level_coverage"})
            self.assertEqual(s16_next(sensitivities["same_mode_200"])["cohortPlayers"], 0)
            self.assertEqual(s16_next(sensitivities["next_level_coverage"])["cohortPlayers"], 1)
            # Sensitivity construction must preserve the independent primary result.
            self.assertEqual(s16_next(result["primary"])["cohortPlayers"], 2)
            self.assertEqual(set(c["sensitivitySummary"]), set(sensitivities))
            with (output / "results.csv").open(encoding="utf-8-sig", newline="") as handle:
                self.assertEqual(len(list(csv.DictReader(handle))), 80)
            self.assertTrue((output / "sensitivities.csv").is_file())
            report = (output / "report.md").read_text(encoding="utf-8")
            self.assertIn("Singles", report)
            self.assertIn("Doubles", report)
            self.assertIn("200", report)
            self.assertIn("990", report)
            for path in output.iterdir():
                if path.is_file():
                    text = path.read_text(encoding="utf-8-sig")
                    for private_id in PRIVATE_IDS:
                        self.assertNotIn(private_id, text, path.name)
                    self.assertNotIn('"_private"', text, path.name)
                    self.assertNotIn('"playerId"', text, path.name)
            self.assertTrue(any((root / "private").iterdir()))

            # The report stage can consume its cached analysis with identical inputs.
            rendered = run_cli(arguments, stage="report")
            self.assertEqual(rendered.returncode, 0, rendered.stdout + rendered.stderr)
            again = json.loads((output / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(again["primary"], primary)

    def test_manifest_checksum_mismatch_is_rejected_before_artifact_export(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            arguments = inputs(root)
            path = root / "phoenix2" / "players.json"
            path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
            completed = run_cli(arguments)
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("checksum", (completed.stdout + completed.stderr).lower())
            self.assertFalse((root / "public" / "results.json").exists())


if __name__ == "__main__":
    unittest.main()
