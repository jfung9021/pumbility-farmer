from __future__ import annotations

import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from official_scoring_sources import (
    MIXES, canonical_scoring_manifest_sha256, capture_official_scoring_sources,
    hydrate_official_scoring_manifest, import_research_scoring_sources, load_official_scoring_manifest,
    refresh_hosted_official_scoring_sources,
)
from official_score_merge import project_official_scores

A = "00000000-0000-0000-0000-000000000020"
B = "00000000-0000-0000-0000-000000000021"
C = "00000000-0000-0000-0000-000000000019"
OLD = "2026-09-06T00:00:00.1234567+00:00"
NEW = "2026-10-11T00:00:00Z"
LATER = "2026-10-18T00:00:00Z"
NOW = datetime(2026, 10, 17, tzinfo=timezone.utc)


def row(pid=1, tag="PLAYER#1234", score=990000, place=1, supplemented=False):
    return {"playerId": pid, "gameTag": tag, "score": score, "place": place, "isSupplemented": supplemented}


def chart(cid=A, mode="Single", level=20, notes=1000):
    return {"id": cid, "type": mode, "level": level, "noteCount": notes}


def api_board(rows, date):
    return {"asOf": date, "data": [{"score": r["score"], "place": r["place"], "player": r} for r in rows]}


def research(root, rows=None, catalog=None):
    folder = root / "Phoenix2"
    folder.mkdir(parents=True, exist_ok=True)
    (root / "Phoenix2-catalog.json").write_text(json.dumps(catalog or [chart()]), encoding="utf-8")
    for cid, entries in (rows or {A: [row(99, score=991000)]}).items():
        saved = {"chartId": cid, "mix": "Phoenix2"}
        if entries is None:
            saved["unavailable"] = "not-mirrored"
        else:
            saved.update(asOf=NEW, entries=entries)
        (folder / f"{cid}.json").write_text(json.dumps(saved), encoding="utf-8")


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.paths = []

    def _get_json(self, path):
        self.paths.append(path)
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class OfficialScoringSourcesTests(unittest.TestCase):
    def test_hosted_batches_resume_across_requests_and_publish_only_when_complete(self):
        from analysis_runtime import MemoryBlobStore
        from pumbility_contract import official_scoring_manifest_path
        store = MemoryBlobStore()
        class Client(FakeClient):
            def fetch_page_collection(self, path):
                return [chart(), chart(B, level=21)]
        first = Client([api_board([row()], NEW)])
        result = refresh_hosted_official_scoring_sources(first, store, max_boards=1)
        self.assertEqual(result["outcome"], "official-sources-progress")
        self.assertIsNone(store.get_json(official_scoring_manifest_path()))
        second = Client([api_board([row()], NEW), api_board([row(99)], NEW)])
        result = refresh_hosted_official_scoring_sources(second, store, max_boards=2)
        self.assertEqual(result["sourceDates"], {"Phoenix2": NEW})
        self.assertIsNotNone(store.get_json(official_scoring_manifest_path()))
        pending_key = official_scoring_manifest_path().rsplit("/", 1)[0] + "/refresh-pending.json"
        self.assertEqual(store.get_json(pending_key), {})

    def test_hosted_refresh_publishes_only_complete_phoenix2_captures(self):
        from analysis_runtime import MemoryBlobStore
        from pumbility_contract import official_scoring_manifest_path
        store = MemoryBlobStore()
        class Client(FakeClient):
            def fetch_page_collection(self, path):
                return [chart(), chart(B, level=21)]
        first = Client([api_board([row(99)], NEW), api_board([row(99)], NEW)])
        result = refresh_hosted_official_scoring_sources(first, store)
        self.assertEqual(result["boardCounts"], {"Phoenix2": 2})
        self.assertNotIn("PLAYER#1234", json.dumps(result))
        second = Client([api_board([row(99)], LATER), api_board([row(99)], LATER)])
        result = refresh_hosted_official_scoring_sources(second, store)
        self.assertEqual(len(second.paths), 2)
        self.assertEqual(result["sourceDates"]["Phoenix2"], LATER)
        manifest = store.get_json(official_scoring_manifest_path())
        self.assertEqual(canonical_scoring_manifest_sha256(manifest), result["manifestSha256"])
        before = copy.deepcopy(store.values)
        failed = Client([api_board([row()], OLD), RuntimeError("upstream unavailable")])
        with self.assertRaisesRegex(RuntimeError, "upstream unavailable"):
            refresh_hosted_official_scoring_sources(failed, store)
        self.assertEqual(before, store.values)

    def test_hosted_storage_failure_does_not_advance_manifest(self):
        from analysis_runtime import MemoryBlobStore
        from pumbility_contract import official_scoring_manifest_path
        from unittest.mock import patch
        store = MemoryBlobStore()
        class Client(FakeClient):
            def fetch_page_collection(self, path):
                return [chart()]
        client = Client([api_board([row(99)], NEW)])
        with patch.object(store, "put_json", side_effect=RuntimeError("storage unavailable")):
            with self.assertRaisesRegex(RuntimeError, "storage unavailable"):
                refresh_hosted_official_scoring_sources(client, store)
        self.assertIsNone(store.get_json(official_scoring_manifest_path()))

    def test_research_import_raw_max_by_id_and_private_tags(self):
        with tempfile.TemporaryDirectory() as temp:
            root, output = Path(temp) / "research", Path(temp) / "private/manifest.json"
            research(root, rows={A: [row(score=995000), row(score=994000, place=2)]})
            loaded = import_research_scoring_sources(root, output)
            result = project_official_scores(loaded)
            self.assertEqual(result["sourceDates"], {"Phoenix2": NEW})
            self.assertEqual(list(result["boards"][A].values()), [995000])
            self.assertNotIn("PLAYER#1234", json.dumps(result))
            self.assertEqual(result["manifestSha256"], canonical_scoring_manifest_sha256(loaded))
            persisted = json.loads(output.read_text())
            hydrated = hydrate_official_scoring_manifest(persisted, lambda p: json.loads((output.parent / p).read_text()))
            self.assertEqual(project_official_scores(hydrated)["boards"], result["boards"])
            stale = {**persisted, "schemaVersion": 1}
            with self.assertRaises(ValueError):
                hydrate_official_scoring_manifest(stale, self.fail)
            persisted["captures"]["unsupported"] = persisted["captures"]["Phoenix2"]
            with self.assertRaises(ValueError):
                hydrate_official_scoring_manifest(persisted, self.fail)

    def test_duplicate_missing_and_renamed_tags_preserve_account_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            root, output = Path(temp) / "research", Path(temp) / "private/manifest.json"
            research(root, rows={A: [row(1, "DUP#1"), row(2, None), row(3, "DUP#1")],
                                  B: [row(1, "CHANGED#1"), row(2, "DUP#1"), row(3, None)]},
                     catalog=[chart(), chart(B)])
            boards = project_official_scores(import_research_scoring_sources(root, output))["boards"]
            self.assertEqual(len(boards[A]), 3)
            self.assertEqual(set(boards[A]), set(boards[B]))

    def test_empty_and_missing_boards_and_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            root, output = Path(temp) / "research", Path(temp) / "private/manifest.json"
            research(root, rows={A: [], B: None, C: [row(score=1)]},
                     catalog=[chart(), chart(B, level=21), chart(C, level=19)])
            result = project_official_scores(import_research_scoring_sources(root, output))
            self.assertEqual(set(result["charts"]), {A, B})
            self.assertEqual(result["charts"][A]["sourceStates"]["Phoenix2"]["status"], "empty")
            self.assertEqual(result["charts"][B]["sourceStates"]["Phoenix2"]["status"], "not-mirrored")
            self.assertNotIn(B, result["boards"])

    def test_current_note_counts_and_300_rank_cap(self):
        for notes, eligible, rank in [(1000, True, 299), (None, False, 300)]:
            with self.subTest(notes=notes), tempfile.TemporaryDirectory() as temp:
                root, output = Path(temp) / "research", Path(temp) / "private/manifest.json"
                research(root, rows={A: [row(place=rank)]}, catalog=[chart(notes=notes)])
                result = project_official_scores(import_research_scoring_sources(root, output))
                self.assertEqual(result["charts"][A]["anchorEligible"], eligible)
                self.assertEqual(result["charts"][A]["sourceStates"]["Phoenix2"]["possiblyTruncated"], rank >= 300)

    def test_invalid_import_never_replaces_manifest_and_hashes_are_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            root, output = Path(temp) / "research", Path(temp) / "private/manifest.json"
            research(root)
            import_research_scoring_sources(root, output)
            before = output.read_bytes()
            board = root / "Phoenix2" / f"{A}.json"
            saved = json.loads(board.read_text())
            for value in [True, -1, 1_000_001, 1.5]:
                saved["entries"][0]["score"] = value
                board.write_text(json.dumps(saved), encoding="utf-8")
                with self.assertRaises(ValueError):
                    import_research_scoring_sources(root, output)
                self.assertEqual(output.read_bytes(), before)
            loaded = load_official_scoring_manifest(output)
            loaded["_captures"]["Phoenix2"]["boards"][A]["entries"][0]["score"] -= 1
            with self.assertRaises(ValueError):
                project_official_scores(loaded)
            ref = json.loads(output.read_text())["captures"]["Phoenix2"]["path"]
            with (output.parent / ref).open("a") as handle:
                handle.write(" ")
            with self.assertRaisesRegex(ValueError, "hash"):
                load_official_scoring_manifest(output)

    def test_capture_refresh_cache_resume_and_failure_preserve_current(self):
        catalogs = {m: [chart(), chart(B, level=21)] for m in MIXES}
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "manifest.json"
            first = FakeClient([api_board([row(99)], NEW), api_board([row(99)], NEW)])
            capture_official_scoring_sources(first, catalogs, output, now=lambda: NOW)
            self.assertTrue(all("supplemented=false" in p and "mix=Phoenix2" in p for p in first.paths))
            before = output.read_bytes()
            interrupted = FakeClient([api_board([row(99)], LATER), RuntimeError("transport")])
            with self.assertRaisesRegex(RuntimeError, "transport"):
                capture_official_scoring_sources(interrupted, catalogs, output, now=lambda: NOW)
            self.assertEqual(output.read_bytes(), before)
            resumed = FakeClient([api_board([row(99)], LATER), api_board([row(99)], LATER)])
            loaded = capture_official_scoring_sources(resumed, catalogs, output, now=lambda: NOW)
            self.assertEqual(len(resumed.paths), 2)
            self.assertEqual(loaded["_captures"]["Phoenix2"]["asOf"], LATER)

    def test_intra_mix_date_change_supplemented_and_catalog_drift_rejected(self):
        catalogs = {m: [chart(), chart(B, level=21)] for m in MIXES}
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "manifest.json"
            client = FakeClient([api_board([row()], OLD), api_board([row()], NEW)])
            with self.assertRaisesRegex(ValueError, "source dates"):
                capture_official_scoring_sources(client, catalogs, output, now=lambda: NOW)
            self.assertFalse(output.exists())
            with self.assertRaisesRegex(ValueError, "supplemented"):
                capture_official_scoring_sources(FakeClient([api_board([row(supplemented=True)], OLD)]), catalogs, output, restart=True)
            root = Path(temp) / "research"
            research(root)
            import_research_scoring_sources(root, output)
            load_official_scoring_manifest(output, [chart()])
            with self.assertRaisesRegex(ValueError, "current chart catalog"):
                load_official_scoring_manifest(output, [chart(level=21)])
            with self.assertRaisesRegex(ValueError, "current chart catalog"):
                load_official_scoring_manifest(output, [chart(level=19)])


if __name__ == "__main__":
    unittest.main()
