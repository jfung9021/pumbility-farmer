from __future__ import annotations

import json
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import Mock

from analysis_runtime import MemoryBlobStore
from general_pumbility import GeneralPumbilityModel, METHOD
from piu_recommendations import build_player_recommendation
from pumbility_contract import (
    recommendation_model_path,
    recommendation_phoenix2_shard_path,
    recommendation_player_path,
)
from recommendation_artifacts import materialize_player_recommendation_cache
from recommendation_refresh import (
    _MODEL_CACHE,
    _load_model,
    build_recommendation_model_artifacts,
    publish_recommendation_model_artifacts,
    refresh_player_recommendations,
)


class ClearingSkillRefreshTests(unittest.TestCase):
    def setUp(self) -> None:
        _MODEL_CACHE.clear()
        charts = []
        for prefix, chart_type, count in (("s", "Single", 54), ("d", "Double", 49)):
            for number in range(count):
                level = (28 if number < 10 else 22 if number < 20 else 21 if number < 30 else 10)
                if prefix == "d":
                    level = 23
                charts.append({
                    "id": f"{prefix}{number:02d}",
                    "songName": f"Chart {prefix}{number}",
                    "type": chart_type,
                    "level": level,
                    "difficulty": f"{prefix.upper()}{level}",
                    "noteCount": 1000,
                })
        players = [{"playerId": "player", "username": "PLAYER"}]
        self.phoenix2 = {
            "charts": charts,
            "players": players,
            "scores": [self._score(f"s{i:02d}") for i in range(40, 50)]
            + [self._score("s01"), {**self._score("s00"), "isBroken": True}],
        }
        self.generation = self.id()
        self.index_path = "analysis/recommendations/latest.json"

    @staticmethod
    def _score(chart_id: str) -> dict:
        return {
            "playerId": "player",
            "chartId": chart_id,
            "pumbility": 0,
            "score": 985000,
            "plate": "Fair Game",
            "recordedAt": "2026-09-25T00:00:00Z",
            "isBroken": False,
        }

    def _artifacts(self) -> tuple:
        return build_recommendation_model_artifacts(
            self.phoenix2,
            combined_charts=[],
            generation_key=self.generation,
            generated_at_utc="2026-09-26T00:00:00Z",
        )

    def _published(self) -> tuple:
        artifacts = self._artifacts()
        index, model, score_bytes, p2_shards = artifacts
        store = MemoryBlobStore()
        publish_recommendation_model_artifacts(
            store,
            index=index,
            model=model,
            score_model_bytes=score_bytes,
            phoenix2_shards=p2_shards,
            index_path=self.index_path,
        )
        return store, artifacts

    def test_single_shard_contains_current_nonbroken_history(self) -> None:
        index, model, _, shards = self._artifacts()
        self.assertEqual(index["inputShardCount"], len(shards))
        self.assertEqual(index["method"]["mix"], "Phoenix2")
        player = shards[0]["players"][0]
        self.assertEqual(len(player["scores"]), 11)
        self.assertNotIn("clearedChartIds", player)
        self.assertNotIn("plateScores", player)
        self.assertEqual(model["method"]["id"], METHOD)

    def test_refresh_matches_phoenix2_only_history_and_mode_projection(self) -> None:
        store, artifacts = self._published()
        index, _, score_bytes, _ = artifacts
        client = Mock()
        client.fetch_page_collection.return_value = []
        response = refresh_player_recommendations(
            store,
            client,
            index_path=self.index_path,
            player_key=index["players"][0]["playerKey"],
            now=lambda: datetime(2026, 9, 26, tzinfo=timezone.utc),
        )
        direct = build_player_recommendation(
            "player",
            self.phoenix2,
            [],
            GeneralPumbilityModel.from_npz_bytes(score_bytes),
            include_candidates=True,
        )
        for mode in ("singles", "doubles"):
            for field in ("modePumbility", "currentTop50Pumbility", "currentTop50Count", "validScoreCount", "eligible", "topScores"):
                self.assertEqual(response["player"]["modes"][mode][field], direct["modes"][mode][field])
            self.assertNotIn("clearingRating", response["player"]["modes"][mode])
            self.assertNotIn("clearingSkill", response["player"]["modes"][mode])
        singles = response["player"]["modes"]["singles"]
        doubles = response["player"]["modes"]["doubles"]
        self.assertEqual(singles["validScoreCount"], 11)
        self.assertEqual(singles["currentTop50Count"], 11)
        self.assertEqual(singles["requiredScoreCount"], 50)
        self.assertFalse(singles["eligible"])
        self.assertEqual(doubles["validScoreCount"], 0)
        self.assertFalse(doubles["eligible"])
        cached = store.get_json(recommendation_player_path(index["players"][0]["playerKey"]))
        projected = materialize_player_recommendation_cache(cached, mode="singles")
        self.assertEqual(projected["player"]["modes"]["singles"], singles)
        self.assertNotIn("clearedChartIds", json.dumps(projected))

    def test_mismatched_generation_is_rejected_before_upstream_refresh(self) -> None:
        store, artifacts = self._published()
        index, _, _, shards = artifacts
        shard = {**shards[0], "generationKey": "stale"}
        store.put_json(recommendation_phoenix2_shard_path(self.generation, 0), shard)
        client = Mock()
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            refresh_player_recommendations(
                store,
                client,
                index_path=self.index_path,
                player_key=index["players"][0]["playerKey"],
            )
        client.fetch_page_collection.assert_not_called()

    def test_old_model_cannot_be_loaded_as_current_skill_method(self) -> None:
        store, artifacts = self._published()
        model = deepcopy(artifacts[1])
        model["artifactSchemaVersion"] -= 1
        store.put_json(recommendation_model_path(self.generation), model)
        with self.assertRaisesRegex(RuntimeError, "rebuilt from stored snapshots"):
            _load_model(store, self.generation)


if __name__ == "__main__":
    unittest.main()
