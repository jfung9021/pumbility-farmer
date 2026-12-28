import math
import json
from pathlib import Path
from statistics import median
import tempfile
import unittest
import uuid
from unittest.mock import Mock, patch

from phoenix2_event_scoring import (build_event_payload, fit_event_charts, normalize_song_name,
                                    prepare_observations, resolve_event_charts, validate_event_payload)
from scripts.build_phoenix2_event_scoring import require_current_roster, file_hash, publish_directory
from phoenix2_event_scoring import sha256


DATE = "2026-12-13T01:00:00+00:00"


def fixture():
    charts, songs, scores = [], [], []
    levels = [10] * 3 + [11] * 4 + [12] * 5 + [13]
    for index, level in enumerate(levels):
        cid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"event-test-{index}"))
        name = f"Event song {index}"
        chart = {"id": cid, "mix": "Phoenix2", "type": "Single", "level": level,
                 "songName": name, "songType": "Arcade", "imageUrl": None,
                 "bpmMin": 150, "bpmMax": 150, "bpmFocal": 150}
        charts.append(chart)
        songs.append({"songName": name, "songType": "Arcade", "decision": "include",
                      "scopedChartIds": [cid], "officialVideoUrl": "https://www.youtube.com/watch?v=abcdefghijk",
                      "riseStatus": "absent-verified", "premiumStatus": "non-premium-verified", "reasons": []})
        # Preserve a tie in the first folder; other folders have measurable spread.
        cost = 1000 * level + (0 if index < 2 else 250 * index)
        for player in range(14):
            scores.append({"playerId": f"player-{player}", "chartId": cid,
                           "score": 990000 - 1000 * player - cost, "isBroken": False})
    eligibility = {"schemaVersion": 2, "eventId": "test-event", "previewOnly": False,
                   "cutoffJapanDate": "2026-12-13", "songs": songs, "premiumBlocklist": []}
    submitted = {"mix": "Phoenix2", "charts": charts, "scores": scores, "captureCompletedAtUtc": DATE}
    official = {"schemaVersion": 1, "source": "piuscores-official", "mix": "Phoenix2",
                "asOf": DATE, "fetchedAtUtc": DATE, "boards": []}
    return eligibility, charts, submitted, official


def build(data=None, **kwargs):
    eligibility, charts, submitted, official = data or fixture()
    return build_event_payload(eligibility, charts, submitted, official,
                              generation_id="test-event-generation", generated_at_utc=DATE, **kwargs)


class Phoenix2EventTests(unittest.TestCase):
    def test_preview_gate_and_premium_alias_family_and_rise(self):
        data = fixture()
        data[0]["songs"][0]["decision"] = "provisional-include"
        with self.assertRaisesRegex(ValueError, "provisional"):
            build(data)
        self.assertEqual(build(data, allow_provisional_preview=True)["eligibility"]["status"], "provisional")
        data = fixture()
        data[0]["premiumBlocklist"] = ["EVENT SONG 0"]
        with self.assertRaisesRegex(ValueError, "blocklist"):
            build(data)
        self.assertEqual(normalize_song_name("::POINT_NEMO:: - Full Song"), "pointnemo")
        data = fixture()
        with self.assertRaisesRegex(ValueError, "RISE"):
            build(data, rise_catalog=[{"songName": "EVENT SONG 0"}])

    def test_video_optional_only_for_provisional_songs(self):
        data = fixture()
        song = data[0]["songs"][0]
        del song["officialVideoUrl"]
        with self.assertRaisesRegex(ValueError, "official evidence URL"):
            build(data, allow_provisional_preview=True)
        song["decision"] = "provisional-include"
        payload = build(data, allow_provisional_preview=True)
        evidence = next(row["eligibility"] for row in payload["charts"] if row["songName"] == song["songName"])
        self.assertIsNone(evidence["officialVideoUrl"])
        self.assertIn("preview roster", evidence["descriptionEvidence"])
        evidence["decision"] = "included"
        with self.assertRaisesRegex(ValueError, "official evidence URL"):
            validate_event_payload(payload)
        song["officialVideoUrl"] = "https://www.youtube.com/watch?v=invalid"
        with self.assertRaisesRegex(ValueError, "official evidence URL"):
            build(data, allow_provisional_preview=True)

    def test_preview_filters_new_rise_matches_without_changing_the_roster(self):
        data = fixture()
        rise = [{"songName": "Alias - Full Song"}]
        song = data[0]["songs"][0]
        song["aliases"] = ["Alias"]
        with self.assertRaisesRegex(ValueError, "RISE"):
            build(data, allow_provisional_preview=True, rise_catalog=rise)
        song["decision"] = "provisional-include"
        before = sha256(data[0])
        result = build(data, allow_provisional_preview=True, rise_catalog=rise)
        self.assertEqual(before, sha256(data[0]))
        self.assertEqual(result["eligibility"]["riseExcludedSongs"], [song["songName"]])
        self.assertEqual(result["eligibility"]["excludedSongCount"], 1)
        self.assertEqual(len(result["charts"]), len(data[1]) - 1)
        self.assertNotIn(song["songName"], {chart["songName"] for chart in result["charts"]})

    def test_exact_uuid_variant_and_range_and_source_mix(self):
        data = fixture()
        data[1][0]["songType"] = "FullSong"
        with self.assertRaisesRegex(ValueError, "variant"):
            build(data)
        for mode, level in (("Single", 9), ("Single", 25), ("Double", 27)):
            data = fixture()
            data[1][0].update(type=mode, level=level)
            with self.assertRaisesRegex(ValueError, "out-of-scope"):
                build(data)
        data = fixture()
        data[2]["mix"] = "Phoenix"
        with self.assertRaisesRegex(ValueError, "Phoenix2"):
            build(data)

    def test_odd_even_tied_singleton_empty_medians_and_frozen_determinism(self):
        payload = build()
        self.assertEqual(payload, build())
        for folder in payload["folders"]:
            points = [row["estimatedDifficulty"] for row in payload["charts"]
                      if row["mode"] == folder["mode"] and row["level"] == folder["level"]
                      and row["estimatedDifficulty"] is not None]
            if points:
                self.assertAlmostEqual(median(points), folder["level"] + .5, places=10)
            else:
                self.assertIsNone(folder["median"])
        tied = [row for row in payload["charts"] if row["songName"] in ("Event song 0", "Event song 1")]
        self.assertEqual(tied[0]["estimatedDifficulty"], tied[1]["estimatedDifficulty"])
        singleton = next(row for row in payload["charts"] if row["level"] == 13)
        self.assertEqual(singleton["estimatedDifficulty"], 13.5)
        self.assertEqual(singleton["evidenceStatus"], "Provisional")
        self.assertEqual(len(payload["folders"]), 32)
        self.assertEqual(payload["method"]["intervalMethod"], "unavailable")
        self.assertNotIn("playerId", str(payload))

    def test_broken_invalid_duplicates_and_excluded_histories_cannot_change_fit(self):
        data = fixture()
        baseline = build(data)
        original = data[2]["scores"][0]
        for value in (None, True, math.nan, math.inf, -1, 1000001, 900000.5):
            data[2]["scores"].append({**original, "score": value})
        data[2]["scores"].extend([{**original, "score": 1000000, "isBroken": True},
                                    {**original, "score": original["score"] - 1},
                                    {**original, "chartId": "excluded-song", "score": 1000000}])
        self.assertEqual(build(data), baseline)
        data[2]["scores"][0]["mix"] = "Phoenix"
        with self.assertRaisesRegex(ValueError, "mix provenance"):
            build(data)

    def test_missing_and_supplemented_official_are_not_submitted_fallback(self):
        data = fixture()
        chart = {**data[1][0], "id": str(uuid.uuid4()), "level": 20, "songName": "High chart"}
        song = {**data[0]["songs"][0], "songName": "High chart", "scopedChartIds": [chart["id"]]}
        data[0]["songs"].append(song)
        data[1].append(chart)
        data[2]["scores"].append({"playerId": "player-0", "chartId": chart["id"], "score": 1000000})
        with self.assertRaisesRegex(ValueError, "incomplete"):
            build(data)
        board = {"chartId": chart["id"], "asOf": DATE, "rawRowCount": 0, "maxRank": 0,
                 "cutoffScore": None, "possiblyTruncated": False, "entries": []}
        data[3]["boards"].append(board)
        result = next(row for row in build(data)["charts"] if row["chartId"] == chart["id"])
        self.assertEqual(result["source"], "official")
        self.assertEqual(result["rawScoreCount"], 0)
        self.assertIsNone(result["estimatedDifficulty"])
        board["supplemented"] = True
        with self.assertRaisesRegex(ValueError, "Supplemented"):
            build(data)

    def test_four_chart_minimum_disconnection_flat_scale_and_tampering(self):
        data = fixture()
        boards = {chart["id"]: {} for chart in data[1]}
        for chart in data[1][:3]:
            boards[chart["id"]] = {"only-three": 950000}
        diagnostics = {cid: {"possiblyTruncated": False} for cid in boards}
        fit = fit_event_charts(data[1], boards, diagnostics)
        self.assertTrue(all(row["rating"] is None for row in fit["charts"].values()))
        data = fixture()
        for row in data[2]["scores"]:
            row["score"] = 950000
        self.assertTrue(all(row["estimatedDifficulty"] is None for row in build(data)["charts"]))
        payload = build()
        payload["charts"][0]["estimatedDifficulty"] += 1
        with self.assertRaises(ValueError):
            validate_event_payload(payload)

    def test_official_upper_width_and_both_high_range_endpoints(self):
        data = fixture()
        for chart in data[1]:
            chart.update(type="Double", level=chart["level"] + 13)
        by_id = {chart["id"]: chart for chart in data[1]}
        for chart in data[1]:
            entries = [{"playerId": f"official:{int(row['playerId'].split('-')[1]) + 1}",
                        "score": row["score"], "place": index + 1}
                       for index, row in enumerate(row for row in data[2]["scores"] if row["chartId"] == chart["id"])]
            data[3]["boards"].append({"chartId": chart["id"], "asOf": DATE,
                                     "rawRowCount": len(entries), "maxRank": len(entries),
                                     "cutoffScore": min(row["score"] for row in entries),
                                     "possiblyTruncated": False, "entries": entries})
        payload = build(data)
        block = next(row for row in payload["blocks"] if row["mode"] == "Double" and row["source"] == "official")
        for level in (23, 24, 25, 26):
            group = [row for row in payload["charts"] if row["level"] == level]
            center = median(row["chartCost"] for row in group)
            factor = 1 if level >= 25 else .75
            for row in group:
                self.assertAlmostEqual(row["estimatedDifficulty"], level + .5 + .8 * factor
                                       * (row["chartCost"] - center) / block["scaleQ90"], places=10)
        self.assertEqual(next(row for row in payload["charts"] if row["level"] == 26)["estimatedDifficulty"], 26.5)

    def test_selection_preserves_exact_uuid_subset_and_phoenix2_source(self):
        data = fixture()
        # An older chart of the same song is not admitted by song membership.
        older = {**data[1][0], "id": str(uuid.uuid4()), "originalMix": "XX"}
        data[1].append(older)
        data[2]["scores"].append({"playerId": "player-0", "chartId": older["id"], "score": 1000000})
        payload = build(data)
        self.assertNotIn(older["id"], {row["chartId"] for row in payload["charts"]})
        first = next(row for row in payload["charts"] if row["chartId"] == data[1][0]["id"])
        self.assertEqual(first["source"], "submitted")
        self.assertEqual(payload["sources"]["submitted"]["mix"], "Phoenix2")
        self.assertEqual(payload["method"]["version"], "event-general-shared-player-q90-v2")

    def test_selection_does_not_bypass_premium_rise_or_score_mix(self):
        for forbidden in ("premium", "rise", "score-mix"):
            data = fixture()
            options = {}
            if forbidden == "premium":
                data[0]["premiumBlocklist"] = ["Event song 0"]
            elif forbidden == "rise":
                options["rise_catalog"] = [{"songName": "Event song 0"}]
            else:
                data[2]["scores"][0]["mix"] = "Phoenix"
            with self.assertRaises(ValueError):
                build(data, **options)

    def test_changed_roster_requires_explicit_new_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pack = root / "pack"
            pack.mkdir()
            frozen = pack / "eligibility.json"
            frozen.write_text('{"roster": "old"}', encoding="utf-8")
            hashes = {"eligibility.json": file_hash(frozen)}
            (pack / "input-manifest.json").write_text(json.dumps({
                "schemaVersion": 2, "inputId": "inputs-" + sha256(hashes)[:24], "hashes": hashes}), encoding="utf-8")
            current = root / "current.json"
            current.write_bytes(frozen.read_bytes())
            require_current_roster(current, pack)
            current.write_text('{"roster": "expanded"}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "--stage capture"):
                require_current_roster(current, pack)

    def test_added_phoenix_song_recomputes_pooled_scale_and_folder_medians(self):
        data = fixture()
        baseline = build(data)
        chart = {**data[1][0], "id": str(uuid.uuid4()), "songName": "Newly eligible song",
                 "level": 11}
        data[1].append(chart)
        data[0]["songs"].append({**data[0]["songs"][0], "songName": chart["songName"],
                                "scopedChartIds": [chart["id"]]})
        for player in range(14):
            data[2]["scores"].append({"playerId": f"player-{player}", "chartId": chart["id"],
                                       "score": 940000 - 1000 * player, "isBroken": False})
        expanded = build(data)
        before = next(block for block in baseline["blocks"] if block["mode"] == "Single" and block["source"] == "submitted")
        after = next(block for block in expanded["blocks"] if block["mode"] == "Single" and block["source"] == "submitted")
        self.assertEqual(after["eligibleCharts"], before["eligibleCharts"] + 1)
        self.assertEqual(after["referenceCharts"], before["referenceCharts"] + 1)
        self.assertNotEqual(after["scaleQ90"], before["scaleQ90"])
        self.assertEqual(next(folder for folder in expanded["folders"] if folder["mode"] == "Single" and folder["level"] == 11)["median"], 11.5)

    def test_directory_publication_retries_transient_windows_lock_with_bound(self):
        staging, destination = Mock(), Path("destination")
        staging.rename.side_effect = [PermissionError("locked"), None]
        with patch("scripts.build_phoenix2_event_scoring.time.sleep") as sleep:
            publish_directory(staging, destination)
        self.assertEqual(staging.rename.call_count, 2)
        sleep.assert_called_once_with(.1)
        staging = Mock()
        staging.rename.side_effect = PermissionError("still locked")
        with patch("scripts.build_phoenix2_event_scoring.time.sleep"), self.assertRaises(PermissionError):
            publish_directory(staging, destination)
        self.assertEqual(staging.rename.call_count, 7)


if __name__ == "__main__":
    unittest.main()
