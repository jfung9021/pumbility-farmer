from __future__ import annotations

import copy
import unittest
from unittest.mock import patch

from analysis_runtime import MemoryBlobStore
from general_pumbility import GeneralPumbilityModel
from recommendation_component_cache import (
    PREFIX, canonical_digest, general_mode_input_identity, load_mode, save_mode,
)
from recommendation_refresh import build_recommendation_model_artifacts, build_recommendation_score_mode_artifact
from tests import test_recommendations as recommendation_tests


class RecommendationComponentCacheTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryBlobStore()
        self.snapshot = {
            "mix": "Phoenix2",
            "charts": [
                {"id": "s0", "type": "Single", "level": 18},
                {"id": "d0", "type": "Double", "level": 20},
            ],
            "scores": [
                {"playerId": "player", "chartId": chart, "pumbility": 420,
                 "score": 985000, "plate": "Fair Game"} for chart in ("s0", "d0")
            ],
        }

    def identity(self, snapshot=None, mode="Single"):
        return general_mode_input_identity(snapshot or self.snapshot, mode)

    def model(self):
        model = GeneralPumbilityModel.from_snapshot(self.snapshot, mode_types=("Single",))
        return model, model.metadata

    def test_persisted_mode_is_exact_across_new_process_and_partial_upload(self):
        model, metadata = self.model()
        payload = model.to_npz_bytes()
        identity = self.identity()
        self.assertIsNone(load_mode(self.store, identity))
        # A binary without the final manifest is not a committed computation.
        key = canonical_digest(identity)
        self.store.put_bytes(PREFIX + "modes/" + key + ".npz", payload, content_type="application/x-npz")
        self.assertIsNone(load_mode(self.store, identity))
        save_mode(self.store, identity, payload, metadata)
        restored_store = MemoryBlobStore()
        restored_store.values = copy.deepcopy(self.store.values)
        restored_store.binary_values = dict(self.store.binary_values)
        actual, actual_metadata = load_mode(restored_store, identity)
        self.assertEqual(actual, payload)
        self.assertEqual(actual_metadata, metadata)
        self.assertEqual(GeneralPumbilityModel.from_npz_bytes(actual).to_npz_bytes(), payload)

    def test_mode_invalidation_covers_the_shared_score_support_index(self):
        first = self.identity()
        snapshot = copy.deepcopy(self.snapshot)
        snapshot["scores"][1]["score"] += 1
        self.assertNotEqual(self.identity(snapshot), first)
        self.assertNotEqual(self.identity(snapshot, "Double"), self.identity(mode="Double"))
        for change in ("score", "pumbility", "plate", "removed-player", "catalog", "code"):
            with self.subTest(change=change):
                snapshot = copy.deepcopy(self.snapshot)
                if change in ("score", "pumbility"):
                    snapshot["scores"][0][change] += 0.0000000001
                elif change == "plate":
                    snapshot["scores"][0]["plate"] = "Perfect Game"
                elif change == "removed-player":
                    snapshot["scores"] = []
                elif change == "catalog":
                    snapshot["charts"][0]["level"] += 1
                if change == "code":
                    with patch("recommendation_component_cache.computation_code_identity", return_value="new-code"):
                        self.assertNotEqual(self.identity(snapshot), first)
                else:
                    self.assertNotEqual(self.identity(snapshot), first)

    def test_corrupt_npz_metadata_and_wrong_policy_are_rejected(self):
        model, metadata = self.model()
        identity, payload = self.identity(), model.to_npz_bytes()
        save_mode(self.store, identity, payload, metadata)
        marker_path = PREFIX + "modes/" + canonical_digest(identity) + ".json"
        marker = self.store.get_json(marker_path)
        self.store.put_bytes(marker["path"], payload + b"corrupt", content_type="application/x-npz")
        with self.assertRaisesRegex(ValueError, "artifact"):
            load_mode(self.store, identity)
        save_mode(self.store, identity, payload, metadata)
        changed = self.store.get_json(marker_path)
        changed["metadata"]["minimumPeers"] = 99
        self.store.put_json(marker_path, changed)
        with self.assertRaisesRegex(ValueError, "identity"):
            load_mode(self.store, identity)
        changed["metadataSha256"] = canonical_digest(changed["metadata"])
        self.store.put_json(marker_path, changed)
        with self.assertRaisesRegex(ValueError, "metadata"):
            load_mode(self.store, identity)

    def test_builder_reuses_modes_despite_new_sync_times_and_preserves_numerical_bytes(self):
        fixture = recommendation_tests.PlayerRecommendationTests()
        fixture.setUp()
        first = copy.deepcopy(fixture.snapshot)
        kwargs = {"combined_charts": fixture.combined, "chart_type": "Single", "component_store": self.store}
        expected = build_recommendation_score_mode_artifact(first, **kwargs)
        first["generatedAtUtc"] = "2026-10-20T00:00:00Z"
        for player in first["players"]:
            player["lastSyncedAtUtc"] = first["generatedAtUtc"]
            player["username"] = "changed-label"
        with patch("recommendation_refresh.GeneralPumbilityModel.from_snapshot",
                   side_effect=AssertionError("unchanged mode was fitted again")):
            actual = build_recommendation_score_mode_artifact(first, **kwargs)
        self.assertEqual(actual, expected)

    def test_optional_corrupt_cache_rebuilds_but_storage_errors_propagate(self):
        fixture = recommendation_tests.PlayerRecommendationTests()
        fixture.setUp()
        def build():
            return build_recommendation_score_mode_artifact(
                copy.deepcopy(fixture.snapshot), combined_charts=fixture.combined,
                chart_type="Single", component_store=self.store)
        expected = build()
        marker_path = next(path for path in self.store.values
                           if path.startswith(PREFIX + "modes/") and path.endswith(".json"))
        marker = self.store.get_json(marker_path)
        self.store.binary_values.pop(marker["path"])
        with patch("recommendation_refresh.GeneralPumbilityModel.from_snapshot",
                   wraps=GeneralPumbilityModel.from_snapshot) as fitted:
            self.assertEqual(build(), expected)
        fitted.assert_called_once()
        with patch.object(self.store, "get_bytes", side_effect=TimeoutError("storage unavailable")), \
             patch("recommendation_refresh.GeneralPumbilityModel.from_snapshot") as fitted:
            with self.assertRaisesRegex(TimeoutError, "storage unavailable"):
                build()
        fitted.assert_not_called()

    def test_backend_optional_artifact_integrity_errors_are_misses(self):
        from pumbility_store import PumbilityArtifactIntegrityError
        model, metadata = self.model()
        identity = self.identity()
        save_mode(self.store, identity, model.to_npz_bytes(), metadata)
        with patch.object(self.store, "get_json", side_effect=PumbilityArtifactIntegrityError(
                digest_matches=False, byte_size_matches=True)):
            self.assertIsNone(load_mode(self.store, identity))
        path = PREFIX + "modes/" + canonical_digest(identity) + ".npz"
        for message in (f"Pumbility binary artifact {path!r} is missing from Storage.",
                        f"Pumbility binary artifact {path!r} failed checksum validation."):
            with patch.object(self.store, "get_bytes", side_effect=ValueError(message)):
                with self.assertRaisesRegex(ValueError, "artifact"):
                    load_mode(self.store, identity)
        with patch.object(self.store, "get_bytes", side_effect=ValueError("invalid database target")):
            with self.assertRaisesRegex(ValueError, "invalid database target"):
                load_mode(self.store, identity)

    def test_full_serving_identity_and_player_inputs_are_separate_from_run_envelope(self):
        fixture = recommendation_tests.PlayerRecommendationTests()
        fixture.setUp()
        def build(snapshot, generation, at, **extra):
            return build_recommendation_model_artifacts(
                snapshot, combined_charts=fixture.combined,
                generation_key=generation, generated_at_utc=at, component_store=self.store, **extra)
        first = build(fixture.snapshot, "first", "2026-10-19T00:00:00Z")
        snapshot = copy.deepcopy(fixture.snapshot)
        snapshot["generatedAtUtc"] = "2026-10-20T00:00:00Z"
        for player in snapshot["players"]:
            player["lastSyncedAtUtc"] = snapshot["generatedAtUtc"]
        second = build(snapshot, "second", snapshot["generatedAtUtc"])
        self.assertEqual(first[2], second[2])
        self.assertEqual(first[0]["numericalModelIdentity"], second[0]["numericalModelIdentity"])
        self.assertEqual(first[0]["modelComputedAtUtc"], second[0]["modelComputedAtUtc"])
        self.assertNotEqual(first[0]["sourceCheckedAtUtc"], second[0]["sourceCheckedAtUtc"])
        self.assertEqual(first[0]["players"][0]["playerInputIdentity"], second[0]["players"][0]["playerInputIdentity"])
        snapshot["players"][0]["username"] = "new-name"
        renamed = build(snapshot, "renamed", snapshot["generatedAtUtc"])
        self.assertEqual(first[0]["numericalModelIdentity"], renamed[0]["numericalModelIdentity"])
        self.assertNotEqual(first[0]["players"][0]["playerInputIdentity"], renamed[0]["players"][0]["playerInputIdentity"])
        snapshot["scores"][0]["score"] -= 1
        changed = build(snapshot, "changed", snapshot["generatedAtUtc"])
        self.assertNotEqual(first[0]["players"][0]["playerInputIdentity"], changed[0]["players"][0]["playerInputIdentity"])
        # A serving dependency can change without changing the numeric NPZ.
        with patch("recommendation_refresh.general_recommendation_method", return_value={"changed-policy": True}):
            changed_policy = build(fixture.snapshot, "policy", snapshot["generatedAtUtc"])
        self.assertEqual(first[2], changed_policy[2])
        self.assertNotEqual(first[0]["numericalModelIdentity"], changed_policy[0]["numericalModelIdentity"])


if __name__ == "__main__":
    unittest.main()
