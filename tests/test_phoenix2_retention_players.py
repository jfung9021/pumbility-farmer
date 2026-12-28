"""Player artifact retention uses only published manifests and a path inventory."""
from __future__ import annotations

import copy
import os
import unittest
from unittest.mock import patch

import official_player_comparison as comparison
import pro_pumbility_runtime as pro
from mix_registry import PHOENIX2
from phoenix2_retention_players import (
    comparison_retirements, player_retirements, pro_retirements,
)
from pumbility_contract import (
    MODEL_ARTIFACT_SCHEMA_VERSION, PLAYER_REFRESH_STORAGE_SCHEMA_VERSION,
    RECOMMENDATION_SCHEMA_VERSION, recommendation_blob_path,
    recommendation_index_path, recommendation_model_path, recommendation_phoenix2_shard_path,
    recommendation_player_path, recommendation_player_state_path, recommendation_score_model_path,
)

GEN = "a" * 20
MODEL = "b" * 64
PLAYER = "c" * 20
OLD = "d" * 20
PROFILE = "op_" + "e" * 64
PRO = pro.DEFAULT_PREFIX
DEFAULT = comparison.DEFAULT_BLOB_PREFIX
FOCAL = DEFAULT + "/focal-v1"
LATEST = "analysis/phoenix2/latest.json"
RUN = "analysis/phoenix2/runs/20261228T011500000000Z-new.json"
STAGING = "analysis/phoenix2/staging/job.json"
PRIVATE = "analysis/private/"
HANDOFF = PRIVATE + "captured-run-handoffs/" + MODEL + ".json"
BUNDLE = PRIVATE + "captured-run-recovery/bundles/" + MODEL + ".json"


class PlayerRetentionTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"PRO_RECOMMENDATIONS_BLOB_PREFIX": PRO,
                                      "OFFICIAL_COMPARISON_BLOB_PREFIX": DEFAULT})
        env.start()
        self.addCleanup(env.stop)
        self.index = {
            "generationKey": GEN, "schemaVersion": RECOMMENDATION_SCHEMA_VERSION,
            "storageSchemaVersion": PLAYER_REFRESH_STORAGE_SCHEMA_VERSION,
            "modelArtifactSchemaVersion": MODEL_ARTIFACT_SCHEMA_VERSION,
            "numericalModelIdentity": MODEL, "modelPath": recommendation_model_path(GEN),
            "method": {"mix": "Phoenix2"}, "inputShardCount": 1, "inputShardSize": 10,
            "players": [{"playerKey": PLAYER, "inputShard": 0}],
        }
        self.model = {
            "generationKey": GEN, "method": {"mix": "Phoenix2"}, "numericalModelIdentity": MODEL,
            "artifactSchemaVersion": MODEL_ARTIFACT_SCHEMA_VERSION,
            "recommendationSchemaVersion": RECOMMENDATION_SCHEMA_VERSION,
            "pumbilityPeerModelPath": recommendation_score_model_path(GEN),
        }
        self.values = {
            LATEST: {"generatedAtUtc": "2026-12-28T01:15:00Z", "mix": PHOENIX2.as_payload(),
                     "singles": [{}], "doubles": [{}]},
            recommendation_blob_path(): self.index,
            recommendation_index_path(GEN): copy.deepcopy(self.index),
            recommendation_model_path(GEN): self.model,
        }
        self.keys = {*self.values, recommendation_score_model_path(GEN),
                     recommendation_phoenix2_shard_path(GEN, 0)}

    def read(self, path):
        self.assertNotIn("/players/", path)
        self.assertNotIn("/recommendation-inputs/", path)
        self.assertNotIn("/recommendation-player-state/", path)
        self.assertIn(path, self.values)
        return self.values[path]

    def add_profiles(self, root):
        index = {"generation": MODEL, "players": [{"playerKey": PROFILE, "recordedScoreCount": 90}]}
        if root == PRO:
            index.update(schemaVersion=2, mix="Phoenix2", scope="mode-consolidated", method=pro.METHOD)
            immutable = f"{root}/generations/{MODEL}/index.json"
            self.values[immutable] = copy.deepcopy(index)
            self.keys.add(immutable)
        else:
            index.update(schemaVersion=comparison.SCHEMA_VERSION, sourceDates={"Phoenix2": "2026-12-28"})
            if root == FOCAL:
                index.update(schemaVersion=comparison.FOCAL_SCHEMA_VERSION, bpmPolicy="focal-v1",
                             bpmMetadataVersion=1, bpmMetadataRevision=MODEL)
        self.values[root + "/index.json"] = index
        profile = f"{root}/generations/{MODEL}/players/{PROFILE}.json"
        self.keys.update((profile, root + "/index.json"))
        return profile

    def test_keep_current_generation_state_cache_and_only_matching_analysis_run(self):
        self.values[RUN] = self.values[LATEST]
        keep = {
            RUN, recommendation_player_path(PLAYER), recommendation_player_state_path(PLAYER),
            PRIVATE + "phoenix2-current.json", PRIVATE + f"recommendation-computations/serving/{MODEL}.json",
            "analysis/tiers/phoenix2/latest.json", PRIVATE + "official/phoenix2.json", "unrelated.json",
        }
        stale = {
            recommendation_index_path(OLD), recommendation_model_path(OLD),
            recommendation_score_model_path(OLD), recommendation_phoenix2_shard_path(OLD, 0),
            recommendation_phoenix2_shard_path(GEN, 1),
            recommendation_player_path(OLD), recommendation_player_state_path(OLD),
            "analysis/phoenix2/runs/20251228T011500000000Z-old.json",
            STAGING, STAGING + ".players/" + MODEL + ".json",
            PRIVATE + "runtime-checkpoints/phoenix2/job.json",
            PRIVATE + "runtime-checkpoint-shards/phoenix2/job/model-singles.npz",
            PRIVATE + "runtime-checkpoint-shards/phoenix2/job/chartResults/000001.json",
            PRIVATE + "recommendation-model-refreshes/job.json",
            PRIVATE + "recommendation-computations/modes/old.npz",
            PRIVATE + "recommendation-computations/modes/old.json",
            PRIVATE + "recommendation-computations/serving/old.json",
        }
        self.assertEqual(player_retirements(self.keys | stale | keep, self.read), stale)
        self.assertFalse(player_retirements(self.keys | keep, self.read))

    def test_missing_required_inputs_stop_retirement(self):
        for path in self.keys:
            with self.subTest(path=path), self.assertRaises(ValueError):
                player_retirements(self.keys - {path} | {STAGING}, self.read)

    def test_invalid_pointers_and_model_links_stop_retirement(self):
        for path, changes in (
            (LATEST, {"mix": {}}), (LATEST, {"singles": []}),
            (recommendation_blob_path(), {"generationKey": "other"}),
            (recommendation_index_path(GEN), {"players": []}),
            (recommendation_model_path(GEN), {"numericalModelIdentity": "other"}),
            (recommendation_model_path(GEN), {"pumbilityPeerModelPath": recommendation_score_model_path(OLD)}),
        ):
            broken = {**self.values, path: {**self.values[path], **changes}}
            with self.subTest(path=path), self.assertRaises(ValueError):
                player_retirements(self.keys | {STAGING}, broken.get)

    def test_invalid_shards_or_duplicate_players_stop_retirement(self):
        for rows in ([], [{"playerKey": PLAYER, "inputShard": 1}], self.index["players"] * 2):
            index = {**self.index, "players": rows}
            broken = {**self.values, recommendation_blob_path(): index, recommendation_index_path(GEN): index}
            with self.subTest(count=len(rows)), self.assertRaises(ValueError):
                player_retirements(self.keys | {recommendation_player_path(OLD)}, broken.get)

    def test_profile_policies_are_independent_and_use_stored_membership(self):
        old = {root: f"{root}/generations/old/players/{PROFILE}.json" for root in (PRO, DEFAULT, FOCAL)}
        self.keys.update(old.values())
        self.assertFalse(player_retirements(self.keys, self.read))
        for root in old:
            self.add_profiles(root)
        self.assertEqual(pro_retirements(self.keys, self.read), {old[PRO]})
        self.assertEqual(comparison_retirements(self.keys, self.read), {old[DEFAULT]})
        self.assertEqual(comparison_retirements(self.keys, self.read, bpm_policy="focal-v1"), {old[FOCAL]})
        self.assertEqual(player_retirements(self.keys, self.read), set(old.values()))

    def test_incomplete_active_profiles_and_mismatched_indexes_stop_retirement(self):
        for root in (PRO, DEFAULT, FOCAL):
            profile = self.add_profiles(root)
            with self.subTest(root=root), self.assertRaises(ValueError):
                player_retirements(self.keys - {profile}, self.read)
        with self.assertRaises(ValueError):
            pro_retirements(self.keys - {f"{PRO}/generations/{MODEL}/index.json"}, self.read)
        self.values[FOCAL + "/index.json"]["bpmPolicy"] = "wrong"
        with self.assertRaises(ValueError):
            comparison_retirements(self.keys, self.read, bpm_policy="focal-v1")

    def test_unresolved_recovery_preserves_shared_inputs_and_checkpoints(self):
        capture = {STAGING, HANDOFF, BUNDLE, PRIVATE + "captured-run-recovery/objects/" + MODEL + ".bin",
                   PRIVATE + "captured-run-recovery/adoptions/" + MODEL + ".json"}
        for state in ("prepared", "draining", "blocked", "unknown"):
            self.values[HANDOFF] = {"state": state}
            self.assertFalse(player_retirements(self.keys | capture, self.read))
        for state in ("aborted", "admitted"):
            self.values[HANDOFF] = {"state": state}
            self.assertEqual(player_retirements(self.keys | capture, self.read), capture)
