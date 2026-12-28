from __future__ import annotations

import json
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd

from analysis_runtime import MemoryBlobStore
from general_pumbility import GeneralPumbilityModel, METHOD as GENERAL_PUMBILITY_METHOD
from pumbility_peer_policy import pumbility_cents
from phoenix2_pumbility import (
    GRADE_BANDS,
    phoenix2_coop_rating,
    phoenix2_pumbility,
    skill_rating_for_pumbility,
)
from pumbility_contract import TIER_CONTRACT, TIER_MIX, PLAYER_REFRESH_STORAGE_SCHEMA_VERSION, MODEL_ARTIFACT_SCHEMA_VERSION
from piu_recommendations import (
    COMBINED_TIER_SCHEMA_VERSION,
    COOP_GOAL_GRADE_BY_DIFFICULTY,
    COOP_SCORE_PROJECTION_MODEL_NAME,
    PHOENIX2_MINIMUM_ANALYSIS_SCORES,
    RECOMMENDATION_SCHEMA_VERSION,
    _ability_weight_from_distance,
    _clearers_by_chart,
    _coop_continuous_estimated_difficulties,
    _effective_sample_size,
    _coop_estimated_difficulties,
    _observation_weight,
    _public_top_score_value,
    _rating_lookup,
    _recommendation_chart_rows,
    _retain_player_modes_with_minimum_scores,
    _chart_contributions,
    _top50_marginal_gain,
    _weighted_residual_statistics,
    _what_if_residual_shift,
    build_chart_what_if_estimates,
    build_combined_chart_results,
    build_combined_tier_payload,
    build_coop_chart_results,
    build_manual_recommendation_mode,
    build_player_recommendation,
    build_player_coop_mode,
    coop_master_goal_for_estimated_difficulty,
    build_recommendation_index,
    public_player_key,
    what_if_levels,
)
from recommendation_artifacts import (
    OVERALL_FILTER_REFS_FIELD,
    OVERALL_TOP_REFS_FIELD,
    PLAYER_CACHE_STORAGE_SCHEMA_FIELD,
    PLAYER_CACHE_STORAGE_SCHEMA_VERSION,
    RecommendationArtifactQueryError,
    compact_player_recommendation_cache,
    materialize_player_recommendation_cache,
    recommendation_official_level_range,
)
from recommendation_refresh import (
    _find_shard_player,
    _merged_player_state,
    build_recommendation_model_artifacts,
    cached_player_is_fresh,
    player_refresh_enabled,
    publish_recommendation_model_artifacts,
    recommendation_player_path,
    recommendation_player_state_path,
    refresh_player_recommendations,
    with_staleness,
)

try:
    from api.recommendations import (
        PLAYER_LIST_CACHE_CONTROL,
        get_player_recommendations,
        get_recommendation_players,
    )
except ModuleNotFoundError as exc:
    if exc.name != "fastapi":
        raise
    PLAYER_LIST_CACHE_CONTROL = ""
    get_player_recommendations = None
    get_recommendation_players = None


class CombinedEvidenceTests(unittest.TestCase):
    def test_current_tiers_keep_clearing_scores_and_private_inputs_separate(self) -> None:
        charts = [
            {
                "id": f"chart-{index:02d}",
                "songName": f"Chart {index:02d}",
                "type": "Single",
                "level": 16 + index % 10,
                "difficulty": f"S{16 + index % 10}",
                "noteCount": 500 + index,
            }
            for index in range(60)
        ]

        def snapshot(source: str) -> dict[str, object]:
            scores = []
            for player in range(6):
                for index, chart in enumerate(charts):
                    scores.append(
                        {
                            "playerId": f"{source}-player-{player}",
                            "chartId": chart["id"],
                            "pumbility": (
                                float(chart["level"]) * 100.0
                                + float(index % 7) * 3.0
                                + float(player)
                            ),
                            "score": 920_000 + index * 1_000 + player,
                            "plate": "RG",
                            "recordedAt": f"2026-01-{1 + index % 28:02d}T00:00:00Z",
                            "isBroken": False,
                        }
                    )
            return {
                "mix": source,
                "players": [],
                "charts": deepcopy(charts),
                "scores": scores,
            }

        phoenix2 = snapshot("Phoenix2")
        original = deepcopy(phoenix2)
        actual = build_combined_chart_results(phoenix2)
        self.assertEqual(phoenix2, original)
        self.assertTrue(all("tierMetrics" in chart for chart in actual[0]))
        payload = build_combined_tier_payload(actual[0], actual[2])
        self.assertEqual(payload["summary"]["method"]["tierMetrics"]["version"], 11)
        self.assertEqual(payload["summary"]["method"]["tierMetrics"]["clearing"]["percentile"], 0.1)
        for chart in payload["singles"]:
            metrics = chart["tierMetrics"]
            self.assertEqual(metrics["clearing"]["clearCount"], 6)
            for field in ("q10Skill",):
                self.assertIn(field, metrics["clearing"])
            self.assertNotIn("q30Skill", metrics["clearing"])
            self.assertNotIn("q25Skill", metrics["clearing"])
            if chart["estimatedDifficulty"] is not None and metrics["clearing"]["estimatedDifficulty"] is not None:
                self.assertAlmostEqual(metrics["pumbility"]["estimatedDifficulty"], max(chart["estimatedDifficulty"], metrics["clearing"]["estimatedDifficulty"]), places=5)
            self.assertNotIn("playerId", json.dumps(metrics))
            self.assertNotIn("tierMetrics", _recommendation_chart_rows([chart])[0])

    def test_clear_membership_is_unique_nonbroken_and_mode_compatible(self) -> None:
        def score(player: str, chart: str, *, broken: bool = False, points: float = 100) -> dict:
            return {"playerId": player, "chartId": chart, "isBroken": broken, "pumbility": points}
        phoenix2 = {
            "charts": [{"id": "same", "type": "Single", "level": 20}, {"id": "changed", "type": "Single", "level": 20}],
            "scores": [score("both", "same"), score("failed-later", "same", broken=True), score("zero", "same", points=0), score("invalid", "same", points=float("nan"))],
        }
        phoenix2["scores"].extend([score("both", "same"), score("removed", "removed")])
        self.assertEqual(_clearers_by_chart(phoenix2), {"same": {"both", "zero"}})

    def test_zero_point_clear_uses_below_sixteen_skill_and_no_scoring_minimum(self) -> None:
        charts = [{"id": f"c{index}", "songName": f"Chart {index}", "type": "Single", "level": 15 + index % 10, "difficulty": f"S{15 + index % 10}"} for index in range(150)]
        def score(player: str, chart: str, points: float, recorded: str = "2026-01-01T00:00:00Z") -> dict:
            return {"playerId": player, "chartId": chart, "pumbility": points, "score": 950_000, "plate": "FG", "isBroken": False, "recordedAt": recorded}
        history = [score("history", chart["id"], chart["level"] * 100 + index, f"2026-01-{1 + index % 28:02d}T00:00:00Z") for index, chart in enumerate(charts) if index != 5]
        low_charts = [{"id": f"low{index}", "songName": f"Low {index}", "type": "Single", "level": 15, "difficulty": "S15"} for index in range(48)]
        phoenix2 = {"charts": charts + low_charts, "scores": [entry for player in ("a", "b", "c") for entry in [score(player, "c0", 200), score(player, "c5", 0)] + [score(player, chart["id"], 0) for chart in low_charts]]}
        phoenix2["scores"].extend(history)
        records, _, _ = build_combined_chart_results(phoenix2)
        target = next(chart for chart in records if chart["chartId"] == "c5")
        clearing = target["tierMetrics"]["clearing"]
        self.assertEqual(target["nContributors"], 0)
        self.assertEqual(clearing["clearCount"], 3)
        self.assertEqual(clearing["ratedClearCount"], 3)
        self.assertNotIn("selectedCount", clearing)
        self.assertEqual(clearing["q10Skill"], 15.1)
        self.assertIsNotNone(clearing["estimatedDifficulty"])
        self.assertIsNone(target["tierMetrics"]["pumbility"]["estimatedDifficulty"])
        # Historical clears outside the source's top/recent windows remain counted.
        outside = [chart for chart in records if chart["chartId"].startswith("c") and chart["chartId"] not in {"c0", "c5"} and chart["nContributors"] == 0]
        self.assertTrue(outside)
        self.assertTrue(all(chart["tierMetrics"]["clearing"]["ratedClearCount"] == 1 for chart in outside))

    def test_general_known_zero_history_replaces_displayed_skill_metrics(self) -> None:
        charts = [{"id": f"{mode}-{index}", "songName": f"{mode} {index}", "type": mode,
                   "level": 22, "difficulty": f"{'S' if mode == 'Single' else 'D'}22"}
                  for mode, count in (("Single", 50), ("Double", 49)) for index in range(count)]
        snapshot = {"charts": charts, "scores": [{"playerId": "player", "chartId": chart["id"],
                    "pumbility": 0, "score": 0, "isBroken": False} for chart in charts]}
        result = build_player_recommendation("player", snapshot, [])
        self.assertTrue(result["modes"]["singles"]["eligible"])
        self.assertEqual(result["modes"]["singles"]["modePumbility"], 0)
        self.assertEqual(result["modes"]["doubles"]["validScoreCount"], 49)
        self.assertFalse(result["modes"]["doubles"]["eligible"])
        for mode in result["modes"].values():
            self.assertNotIn("clearingRating", mode)
            self.assertNotIn("clearingSkill", mode)
        empty = build_player_recommendation("player", {"charts": charts, "scores": []}, [])
        self.assertEqual(empty["modes"]["singles"]["validScoreCount"], 0)

    def test_conflicting_mix_is_rejected_before_scoring(self) -> None:
        snapshot = {
            "charts": [{"id": "same", "songName": "same", "type": "Single", "level": 20}],
            "scores": [{"playerId": "player", "chartId": "same", "isBroken": False, "pumbility": 100}],
        }
        for target in (snapshot, snapshot["charts"][0], snapshot["scores"][0]):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "Phoenix 2"):
                target["mix"] = "other"
                build_combined_chart_results(snapshot)
            target.pop("mix")

    def test_ability_weights_decay_smoothly_from_the_midpoint(self) -> None:
        np.testing.assert_allclose(
            _ability_weight_from_distance(
                np.asarray([0.0, -0.5, 0.5, -1.0, 1.0, 2.0, 3.0, np.nan])
            ),
            np.asarray([1.0, 0.8, 0.8, 0.5, 0.5, 0.2, 0.1, 1.0]),
        )
        self.assertEqual(_observation_weight(20.5, 20), 1.0)
        self.assertEqual(_observation_weight(20.0, 20), 0.8)
        self.assertEqual(_observation_weight(19.5, 20), 0.5)
        self.assertEqual(_observation_weight(18.5, 20), 0.2)
        self.assertEqual(_observation_weight(17.5, 20), 0.1)
        self.assertEqual(_observation_weight(None, 20), 1.0)

    def test_equal_weight_chart_statistics_keep_full_effective_support(self) -> None:
        statistics = _weighted_residual_statistics(
            np.asarray([0.0, 2.0]),
            np.asarray([
                _observation_weight(20.5, 20),
                _observation_weight(20.5, 20),
            ]),
        )

        self.assertAlmostEqual(statistics["mean"], 1.0)
        self.assertAlmostEqual(statistics["location"], 1.0)
        self.assertAlmostEqual(statistics["effectiveSupport"], 2.0)
        self.assertAlmostEqual(
            statistics["effectiveSupport"],
            _effective_sample_size(np.asarray([1.0, 1.0])),
        )

    def test_combined_tier_uses_only_fifty_score_phoenix2_player_modes(self) -> None:
        charts = pd.DataFrame(
            [
                {
                    "chartId": f"minimum-{index:02d}",
                    "type": "Single",
                    "level": 18 + index % 3,
                }
                for index in range(PHOENIX2_MINIMUM_ANALYSIS_SCORES)
            ]
        )
        scores = pd.DataFrame(
            [
                {
                    "playerId": player_id,
                    "chartId": row["chartId"],
                    "pumbility": 500.0 + 10.0 * row["level"] - index / 100,
                    "score": 950_000,
                    "recordedAt": "2026-08-17T00:00:00Z",
                }
                for player_id, count in (
                    ("at-threshold", 50),
                    ("below-threshold", 49),
                )
                for index, row in enumerate(charts.iloc[:count].to_dict("records"))
            ]
        )

        eligible_phoenix2 = _retain_player_modes_with_minimum_scores(
            charts,
            scores,
            PHOENIX2_MINIMUM_ANALYSIS_SCORES,
        )
        phoenix2, _ = _chart_contributions(charts, eligible_phoenix2)
        self.assertEqual(
            set(eligible_phoenix2["playerId"]),
            {"at-threshold"},
        )
        self.assertEqual(set(phoenix2["playerId"]), {"at-threshold"})

    def test_projection_rating_lookup_uses_ranks_eleven_to_thirty_and_promotes_rank_thirty_one(self) -> None:
        rows = pd.DataFrame(
            [
                {
                    "chartId": f"chart-{index:02d}",
                    "pumbility": 400 - index,
                    "score": 990_000 - index,
                }
                for index in range(31)
            ]
        )

        full, leave_one_out = _rating_lookup(rows, "Single")

        self.assertAlmostEqual(full, skill_rating_for_pumbility("Single", 380.5))
        self.assertAlmostEqual(
            leave_one_out["chart-00"],
            skill_rating_for_pumbility("Single", 379.5),
        )
        self.assertAlmostEqual(leave_one_out["chart-30"], full)

    def test_projection_rating_lookup_requires_rank_thirty_one_for_leave_one_out(self) -> None:
        rows = pd.DataFrame(
            [
                {
                    "chartId": f"chart-{index:02d}",
                    "pumbility": 400 - index,
                    "score": 990_000 - index,
                }
                for index in range(30)
            ]
        )

        full, leave_one_out = _rating_lookup(rows, "Single")

        self.assertIsNotNone(full)
        self.assertEqual(set(leave_one_out), set(rows["chartId"]))
        self.assertTrue(all(value is None for value in leave_one_out.values()))


class PlayerRecommendationTests(unittest.TestCase):
    def test_newer_daily_shard_preserves_discovered_chart_metadata(self) -> None:
        state = _merged_player_state(
            {"playerId": "player", "lastSyncedAtUtc": "2026-08-10T06:00:00Z", "scores": []},
            {
                "playerId": "player", "lastSyncedAtUtc": "2026-08-09T06:00:00Z", "scores": [],
                "catalog": [{"chartId": "new-chart", "bpmMin": 120, "bpmMax": 130}],
                "catalogSyncedAtUtc": "2026-08-09T06:00:00Z",
            },
        )
        self.assertEqual(state["lastSyncedAtUtc"], "2026-08-10T06:00:00Z")
        self.assertEqual(state["catalog"][0]["chartId"], "new-chart")
        self.assertEqual(state["catalogSyncedAtUtc"], "2026-08-09T06:00:00Z")

    def test_projected_gain_replaces_number_fifty_only_when_it_improves_top50(self) -> None:
        common = {
            "current_score_count": 50,
            "cutoff": 300.0,
        }
        self.assertEqual(
            _top50_marginal_gain(
                349.0,
                existing_pumbility=None,
                existing_in_top50=False,
                **common,
            ),
            49.0,
        )
        self.assertEqual(
            _top50_marginal_gain(
                299.0,
                existing_pumbility=None,
                existing_in_top50=False,
                **common,
            ),
            0.0,
        )
        self.assertEqual(
            _top50_marginal_gain(
                349.0,
                existing_pumbility=330.0,
                existing_in_top50=True,
                **common,
            ),
            19.0,
        )
        self.assertEqual(
            _top50_marginal_gain(
                349.0,
                existing_pumbility=290.0,
                existing_in_top50=False,
                **common,
            ),
            49.0,
        )
        self.assertEqual(
            _top50_marginal_gain(
                349.0,
                existing_pumbility=None,
                existing_in_top50=False,
                current_score_count=49,
                cutoff=None,
            ),
            349.0,
        )

    def setUp(self) -> None:
        charts = []
        scores = []
        combined = []
        for index in range(35):
            chart_id = f"chart-{index:02d}"
            if index == 32:
                level = 16
            elif index == 34:
                level = 15
            else:
                level = 20
            charts.append(
                {
                    "id": chart_id,
                    "songName": f"Chart {index}",
                    "type": "Single",
                    "level": level,
                    "difficulty": f"S{level}",
                    "imageUrl": None,
                    "noteCount": 1000,
                    "stepArtist": "Tester",
                    "bpmMin": 90,
                    "bpmMax": 180,
                }
            )
            estimate = 20.5
            if index == 30:
                estimate = 20.0
            elif index == 31:
                estimate = 21.0
            elif index == 32:
                estimate = 10.0
            elif index == 33:
                estimate = 21.0000000001
            elif index == 34:
                estimate = 15.1
            combined.append(
                {
                    "mode": "Singles",
                    "songName": f"Chart {index}",
                    "difficulty": f"S{level}",
                    "type": "Single",
                    "level": level,
                    "chartId": chart_id,
                    "imageUrl": None,
                    "noteCount": 1000,
                    "stepArtist": "Tester",
                    "bpmMin": 90,
                    "bpmMax": 180,
                    "estimatedDifficulty": estimate,
                    "difficultyDelta": estimate - 20.5,
                    "difficultyCi95Low": estimate - 0.1,
                    "difficultyCi95High": estimate + 0.1,
                    "nContributors": 20,
                    "evidenceStatus": "Published",
                }
            )
            if index < 30:
                scores.append(
                    {
                        "playerId": "player",
                        "chartId": chart_id,
                        "pumbility": 344.85,
                        "score": 990000 - index,
                        "recordedAt": "2026-08-08T00:00:00Z",
                        "isBroken": False,
                    }
                )
        self.snapshot = {
            "players": [{"playerId": "player", "username": "PLAYER"}],
            "charts": charts,
            "scores": scores,
        }
        self.combined = combined

    def test_sharded_index_keeps_full_players_out_of_the_dropdown_blob(self) -> None:
        players = [
            {"playerId": "player", "username": "PLAYER"},
            {"playerId": "second", "username": "SECOND"},
            {"playerId": "third", "username": "THIRD"},
        ]
        snapshot = {**self.snapshot, "players": players}
        shards: dict[int, dict] = {}
        index = build_recommendation_index(
            snapshot,
            combined_charts=self.combined,
            generation_key="test-generation",
            shard_writer=lambda number, payload: shards.__setitem__(
                number, dict(payload)
            ),
            shard_size=2,
        )

        self.assertEqual(index["storageSchemaVersion"], 2)
        self.assertEqual(index["schemaVersion"], RECOMMENDATION_SCHEMA_VERSION)
        self.assertEqual(index["shardCount"], 2)
        self.assertEqual(len(index["players"]), 3)
        self.assertNotIn("charts", index)
        self.assertNotIn("modes", index["players"][0])
        self.assertEqual(index["method"]["id"], GENERAL_PUMBILITY_METHOD)
        self.assertEqual(index["method"]["skillSource"], "piuscores-submitted")
        self.assertEqual(index["method"]["requiredScoreCount"], 50)
        self.assertNotIn("recommendationRatingRanks", index["method"])
        self.assertEqual([len(shards[number]["players"]) for number in shards], [2, 1])
        self.assertIn("modes", shards[0]["players"][0])

    def test_player_only_refresh_publishes_full_filter_pool_and_top_fifty(self) -> None:
        generated = "2026-08-09T06:00:00Z"
        index, model, score_model_bytes, phoenix2_shards = (
            build_recommendation_model_artifacts(
                self.snapshot,
                combined_charts=self.combined,
                generation_key="daily-generation",
                generated_at_utc=generated,
            )
        )
        self.assertEqual(index["method"]["id"], GENERAL_PUMBILITY_METHOD)
        self.assertEqual(model["method"]["id"], GENERAL_PUMBILITY_METHOD)
        self.assertTrue(index["players"][0]["eligibility"]["coop"])
        self.assertNotIn("coop", index["players"][0]["scoreProgress"])
        self.assertEqual(
            index["players"][0]["scoreProgress"],
            {
                "singles": {"validScoreCount": 30, "requiredScoreCount": 50},
                "doubles": {"validScoreCount": 0, "requiredScoreCount": 50},
            },
        )
        store = MemoryBlobStore()
        publish_recommendation_model_artifacts(
            store,
            index=index,
            model=model,
            score_model_bytes=score_model_bytes,
            phoenix2_shards=phoenix2_shards,
            index_path="analysis/recommendations/latest.json",
        )
        player_key = index["players"][0]["playerKey"]
        client = Mock()
        client.fetch_page_collection.return_value = [
            {
                **self.snapshot["scores"][0],
                "pumbility": 999.0,
                "recordedAt": "2026-08-09T06:00:01Z",
            }
        ]
        now = datetime(2026, 8, 9, 6, 0, 2, tzinfo=timezone.utc)

        response = refresh_player_recommendations(
            store,
            client,
            index_path="analysis/recommendations/latest.json",
            player_key=player_key,
            now=lambda: now,
        )

        client.fetch_page_collection.assert_called_once_with(
            "api/v2/players/player/scores",
            {"mix": "Phoenix2", "limit": 100},
        )
        self.assertEqual(response["modelGeneration"], "daily-generation")
        self.assertTrue(cached_player_is_fresh(response, index, now=now))
        refreshed_top_scores = response["player"]["modes"]["singles"]["topScores"]
        self.assertEqual(refreshed_top_scores[0]["chartId"], "chart-00")
        self.assertEqual(refreshed_top_scores[0]["pumbility"], 999.0)
        self.assertEqual(refreshed_top_scores[0]["score"], 990_000)
        self.assertNotIn("playerId", refreshed_top_scores[0])
        self.assertAlmostEqual(
            sum(row["pumbility"] for row in refreshed_top_scores),
            response["player"]["modes"]["singles"]["currentTop50Pumbility"],
        )
        incompatible = {**response, "schemaVersion": RECOMMENDATION_SCHEMA_VERSION - 1}
        self.assertFalse(cached_player_is_fresh(incompatible, index, now=now))
        self.assertTrue(with_staleness(incompatible, index)["stale"])
        for mode in response["player"]["modes"].values():
            self.assertIn("filterCandidates", mode)
            self.assertGreaterEqual(
                len(mode["filterCandidates"]), len(mode["topRecommendations"])
            )
            self.assertLessEqual(len(mode["topRecommendations"]), 50)
            self.assertTrue(
                all(
                    not any(str(key).startswith("_") for key in row)
                    for row in mode["filterCandidates"]
                )
            )
        stored = store.get_json(recommendation_player_path(player_key))
        self.assertIsNotNone(stored)
        self.assertEqual(
            stored[PLAYER_CACHE_STORAGE_SCHEMA_FIELD],
            PLAYER_CACHE_STORAGE_SCHEMA_VERSION,
        )
        stored_overall = stored["player"]["modes"]["overall"]
        self.assertNotIn("filterCandidates", stored_overall)
        self.assertNotIn("topRecommendations", stored_overall)
        self.assertEqual(
            len(stored_overall[OVERALL_FILTER_REFS_FIELD]),
            len(response["player"]["modes"]["overall"]["filterCandidates"]),
        )
        self.assertEqual(
            len(stored_overall[OVERALL_TOP_REFS_FIELD]),
            len(response["player"]["modes"]["overall"]["topRecommendations"]),
        )
        self.assertEqual(materialize_player_recommendation_cache(stored), response)

    def test_player_refresh_retains_new_chart_scores_without_changing_model(self) -> None:
        index, model, binary, p2 = build_recommendation_model_artifacts(
            self.snapshot, combined_charts=self.combined,
            generation_key="new-chart-refresh",
            generated_at_utc="2026-08-09T06:00:00Z",
        )
        original_model = deepcopy(model)
        store = MemoryBlobStore()
        publish_recommendation_model_artifacts(
            store, index=index, model=model, score_model_bytes=binary,
            phoenix2_shards=p2, index_path="test-index",
        )
        player_key = index["players"][0]["playerKey"]
        new_chart = {
            **self.snapshot["charts"][0], "id": "new-chart", "songName": "New song",
        }
        incoming = [
            {**self.snapshot["scores"][0], "chartId": chart_id, "pumbility": 999.0}
            for chart_id in ("new-chart", "not-in-catalog")
        ]
        client = Mock()
        client.fetch_page_collection.side_effect = lambda path, params: {
            "api/v2/players/player/scores": incoming,
            "api/v2/charts": [new_chart],
            "api/v2/songs": [{"name": "New song", "bpm": {"min": 120, "max": 170}}],
        }[path]
        response = refresh_player_recommendations(
            store, client, index_path="test-index", player_key=player_key,
        )
        state = store.get_json(recommendation_player_state_path(player_key))
        self.assertTrue({"new-chart", "not-in-catalog"}.issubset(
            {row["chartId"] for row in state["scores"]}
        ))
        self.assertEqual(state["pendingCatalogChartIds"], ["not-in-catalog"])
        self.assertEqual((state["catalog"][0]["bpmMin"], state["catalog"][0]["bpmMax"]), (120, 170))
        top_scores = response["player"]["modes"]["singles"]["topScores"]
        actual = next(row for row in top_scores if row["chartId"] == "new-chart")
        self.assertEqual(actual["songName"], "New song")
        self.assertEqual(actual["score"], incoming[0]["score"])
        self.assertIsNone(actual["estimatedDifficulty"])
        self.assertNotIn("not-in-catalog", {row["chartId"] for row in top_scores})
        self.assertNotIn("new-chart", {
            row["chartId"] for row in response["player"]["modes"]["singles"]["filterCandidates"]
        })
        self.assertEqual(model, original_model)

        # Metadata can arrive after the score. Resolve the retained row even
        # when the following score fetch does not repeat it.
        incoming.clear()
        client.fetch_page_collection.side_effect = lambda path, params: {
            "api/v2/players/player/scores": [],
            "api/v2/charts": [{**new_chart, "id": "not-in-catalog"}],
            "api/v2/songs": [{"name": "New song", "bpm": {"min": 120, "max": 170}}],
        }[path]
        response = refresh_player_recommendations(
            store, client, index_path="test-index", player_key=player_key,
        )
        state = store.get_json(recommendation_player_state_path(player_key))
        self.assertEqual(state["pendingCatalogChartIds"], [])
        self.assertTrue({"new-chart", "not-in-catalog"}.issubset({
            row["chartId"] for row in response["player"]["modes"]["singles"]["topScores"]
        }))

    def test_catalog_failure_keeps_unknown_score_private_and_known_results_usable(self) -> None:
        from piu_misgrade_analyzer import ApiError

        index, model, binary, p2 = build_recommendation_model_artifacts(
            self.snapshot, combined_charts=self.combined,
            generation_key="catalog-failure-refresh",
            generated_at_utc="2026-08-09T06:00:00Z",
        )
        store = MemoryBlobStore()
        publish_recommendation_model_artifacts(
            store, index=index, model=model, score_model_bytes=binary,
            phoenix2_shards=p2, index_path="test-index",
        )
        player_key = index["players"][0]["playerKey"]
        unknown = {**self.snapshot["scores"][0], "chartId": "new-chart"}
        client = Mock()
        client.fetch_page_collection.side_effect = [[unknown], ApiError("Unavailable")]
        response = refresh_player_recommendations(
            store, client, index_path="test-index", player_key=player_key,
        )
        state = store.get_json(recommendation_player_state_path(player_key))
        self.assertIn("new-chart", {row["chartId"] for row in state["scores"]})
        self.assertEqual(state["pendingCatalogChartIds"], ["new-chart"])
        self.assertTrue(state["catalogRefreshFailed"])
        self.assertNotIn("new-chart", {
            row["chartId"] for row in response["player"]["modes"]["singles"]["topScores"]
        })
        self.assertEqual(response["player"]["modes"]["singles"]["validScoreCount"], 30)

    def test_player_artifacts_match_daily_algorithm_with_zero_pumbility_plate_rows(self) -> None:
        phoenix2 = {
            **self.snapshot,
            "generatedAtUtc": "2026-08-09T06:00:00Z",
            "scores": [
                *self.snapshot["scores"],
                {
                    "playerId": "player",
                    "chartId": "chart-31",
                    "pumbility": 0,
                    "score": 980000,
                    "plate": "SG",
                    "recordedAt": "2026-08-08T00:00:00Z",
                    "isBroken": False,
                },
            ],
        }
        generation = "exact-parity-generation"
        artifacts = build_recommendation_model_artifacts(
            phoenix2,
            combined_charts=self.combined,
            generation_key=generation,
            generated_at_utc="2026-08-09T06:00:00Z",
        )
        index, model, score_bytes, p2_shards = artifacts
        store = MemoryBlobStore()
        publish_recommendation_model_artifacts(
            store,
            index=index,
            model=model,
            score_model_bytes=score_bytes,
            phoenix2_shards=p2_shards,
            index_path="analysis/recommendations/latest.json",
        )
        player_key = index["players"][0]["playerKey"]
        client = Mock()
        client.fetch_page_collection.return_value = []

        artifact_response = refresh_player_recommendations(
            store,
            client,
            index_path="analysis/recommendations/latest.json",
            player_key=player_key,
        )
        direct_score_model = GeneralPumbilityModel.from_snapshot(phoenix2)
        direct_snapshot = {**phoenix2, "lastSyncedAtUtc": artifact_response["playerSyncedAtUtc"]}
        direct = build_player_recommendation(
            "player",
            direct_snapshot,
            self.combined,
            direct_score_model,
            include_candidates=True,
        )

        self.assertEqual(
            artifact_response["player"]["modes"],
            direct["modes"],
        )
        self.assertEqual(
            artifact_response["method"]["coopScoreProjectionModel"],
            COOP_SCORE_PROJECTION_MODEL_NAME,
        )
        self.assertIn(
            "Fixed whole-number Co-op difficulty grade ladder",
            artifact_response["method"]["coopScoreProjection"],
        )
        self.assertEqual(
            artifact_response["method"]["coopGoalGradeByDifficulty"]["17"],
            "AAA",
        )
        stored = _find_shard_player(p2_shards[0], "player")
        self.assertIsNotNone(stored)
        self.assertNotIn("plateScores", stored)
        self.assertNotIn("scoreColumns", stored)
        self.assertNotIn("clearedChartIds", stored)
        self.assertTrue(
            any(
                row["chartId"] == "chart-31"
                for row in p2_shards[0]["players"][0]["scores"]
            )
        )

    def test_player_refresh_switches_all_inputs_when_daily_model_changes(self) -> None:
        first = build_recommendation_model_artifacts(
            self.snapshot,
            combined_charts=self.combined,
            generation_key="first-generation",
            generated_at_utc="2026-08-09T06:00:00Z",
        )
        latest_score = {
            **self.snapshot["scores"][0],
            "chartId": "chart-30",
            "pumbility": 350.0,
            "recordedAt": "2026-08-09T06:00:01Z",
        }
        latest_snapshot = {
            **self.snapshot,
            "scores": [*self.snapshot["scores"], latest_score],
        }
        latest = build_recommendation_model_artifacts(
            latest_snapshot,
            combined_charts=self.combined,
            generation_key="latest-generation",
            generated_at_utc="2026-08-09T06:01:00Z",
        )
        store = MemoryBlobStore()
        publish_recommendation_model_artifacts(
            store,
            index=first[0],
            model=first[1],
            score_model_bytes=first[2],
            phoenix2_shards=first[3],
            index_path="analysis/recommendations/latest.json",
        )
        player_key = first[0]["players"][0]["playerKey"]

        class GenerationChangingClient:
            def fetch_page_collection(self, path: str, params: dict) -> list[dict]:
                publish_recommendation_model_artifacts(
                    store,
                    index=latest[0],
                    model=latest[1],
                    score_model_bytes=latest[2],
                    phoenix2_shards=latest[3],
                    index_path="analysis/recommendations/latest.json",
                )
                return []

        response = refresh_player_recommendations(
            store,
            GenerationChangingClient(),
            index_path="analysis/recommendations/latest.json",
            player_key=player_key,
        )

        self.assertEqual(response["modelGeneration"], "latest-generation")
        state = store.get_json(recommendation_player_state_path(player_key))
        self.assertEqual(len(state["scores"]), 31)
        self.assertEqual(response["player"]["modes"]["singles"]["validScoreCount"], 31)

    def _ready_general_snapshot(self, peer_score: int = 992000) -> tuple[dict, list[dict]]:
        charts = [{"id": f"base-{index:02d}", "songName": f"Base {index}", "type": "Single",
                   "level": 10, "difficulty": "S10", "noteCount": 1000} for index in range(50)]
        targets = [dict(self.snapshot["charts"][index]) for index in range(30, 35)]
        charts.extend(targets)
        charts.append({**targets[0], "id": "far-target", "level": 28, "difficulty": "S28"})
        scores = [{"playerId": "player", "chartId": chart["id"], "pumbility": 100,
                   "score": 990000, "plate": "FG", "isBroken": False} for chart in charts[:50]]
        for index in range(10):
            pid = f"peer-{index:02d}"
            scores.extend({"playerId": pid, "chartId": chart["id"], "pumbility": 101,
                           "score": 990000, "plate": "FG", "isBroken": False} for chart in charts[:50])
            scores.extend({"playerId": pid, "chartId": chart["id"], "pumbility": 0,
                           "score": peer_score, "plate": "FG", "isBroken": False} for chart in charts[50:])
        return {"charts": charts, "scores": scores, "players": self.snapshot["players"]}, self.combined

    def test_general_mode_pumbility_preserves_annotations_without_skill_bounds(self) -> None:
        snapshot, annotations = self._ready_general_snapshot()
        result = build_player_recommendation("player", snapshot, annotations)["modes"]["singles"]
        self.assertTrue(result["eligible"])
        self.assertEqual(result["modePumbility"], 5000)
        self.assertEqual(result["scoreProjectionModel"], GENERAL_PUMBILITY_METHOD)
        ids = {row["chartId"] for row in result["filterCandidates"]}
        self.assertTrue({"chart-30", "chart-31", "chart-32", "chart-33", "far-target"}.issubset(ids))
        self.assertNotIn("chart-34", ids)
        self.assertNotIn("scoringRating", result)
        self.assertNotIn("candidateRange", result)
        target = next(row for row in result["filterCandidates"] if row["chartId"] == "chart-30")
        self.assertEqual(target["estimatedDifficulty"], 20)
        self.assertEqual(target["difficultyDelta"], -.5)
        self.assertEqual((target["bpmMin"], target["bpmMax"]), (90, 180))
        self.assertEqual(target["plateProjectionSource"], "piuscores-peer-median")
        self.assertEqual(target["expectedPumbility"], phoenix2_pumbility("Single", 20, "SSS", "FG"))
        self.assertEqual(target["projectedGain"], target["expectedPumbility"] - 100)


    def test_current_pumbility_uses_the_authoritative_phoenix2_value_in_cents(self) -> None:
        scores = [dict(row) for row in self.snapshot["scores"]]
        scores[-1]["pumbility"] = 123.456
        mode = build_player_recommendation("player", {**self.snapshot, "scores": scores}, self.combined)["modes"]["singles"]
        historical = next(row for row in mode["topScores"] if row["chartId"] == "chart-29")
        self.assertEqual(historical["pumbility"], 123.46)
        self.assertEqual(mode["currentTop50Pumbility"], sum(pumbility_cents(row["pumbility"]) for row in scores) / 100)
        self.assertFalse(mode["eligible"])


    def test_top_scores_are_ordered_allowlisted_and_optional_metadata_safe(self) -> None:
        scores = [dict(row) for row in self.snapshot["scores"]]
        scores[0]["plate"] = "TG"
        combined = [dict(row) for row in self.combined]
        combined[0].update(
            {
                "estimatedDifficulty": None,
                "difficultyDelta": None,
                "difficultyCi95Low": None,
                "difficultyCi95High": None,
                "nContributors": None,
                "evidenceStatus": None,
            }
        )

        mode = build_player_recommendation(
            "player",
            {**self.snapshot, "scores": scores},
            combined,
        )["modes"]["singles"]
        top_scores = mode["topScores"]

        self.assertEqual(
            [row["chartId"] for row in top_scores],
            [f"chart-{index:02d}" for index in range(30)],
        )
        self.assertAlmostEqual(
            sum(row["pumbility"] for row in top_scores),
            mode["currentTop50Pumbility"],
        )
        first = top_scores[0]
        self.assertEqual(
            set(first),
            {
                "mode",
                "songName",
                "difficulty",
                "type",
                "level",
                "chartId",
                "imageUrl",
                "noteCount",
                "stepArtist",
                "bpmMin",
                "bpmMax",
                "estimatedDifficulty",
                "difficultyDelta",
                "difficultyCi95Low",
                "difficultyCi95High",
                "nContributors",
                "evidenceStatus",
                "score",
                "pumbility",
                "grade",
                "plate",
                "plateCode",
            },
        )
        self.assertEqual(first["score"], 990_000)
        self.assertEqual(first["grade"], "SSS")
        self.assertEqual(first["plate"], "Talented Game")
        self.assertEqual(first["plateCode"], "TG")
        for field in (
            "estimatedDifficulty",
            "difficultyDelta",
            "difficultyCi95Low",
            "difficultyCi95High",
            "nContributors",
            "evidenceStatus",
        ):
            self.assertIsNone(first[field])
        for private_field in (
            "rawScore",
            "playerId",
            "recordedAt",
            "isBroken",
            "scores",
        ):
            self.assertNotIn(private_field, first)

    def test_public_top_score_value_requires_an_exact_bounded_integer(self) -> None:
        self.assertEqual(_public_top_score_value(0), 0)
        self.assertEqual(_public_top_score_value(1_000_000.0), 1_000_000)
        for value in (True, -1, 1_000_001, 999_999.5, None, np.nan, np.inf):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "integer from 0 to 1000000"):
                    _public_top_score_value(value)

    def test_current_catalog_focal_metadata_survives_top_scores_and_model_catalog(self) -> None:
        from recommendation_refresh import _model_catalog_records

        snapshot = deepcopy(self.snapshot)
        snapshot["charts"][0].update(bpmMin=100, bpmMax=225, bpmFocal=169, songType="Arcade")
        combined = [dict(row) for row in self.combined]
        combined[0].update(bpmMin=90, bpmMax=180, bpmFocal=100, songType="Shortcut")
        mode = build_player_recommendation(
            "player", snapshot, combined,
        )["modes"]["singles"]
        first = mode["topScores"][0]
        self.assertEqual(
            {field: first[field] for field in ("bpmMin", "bpmMax", "bpmFocal", "songType")},
            {"bpmMin": 100, "bpmMax": 225, "bpmFocal": 169, "songType": "Arcade"},
        )
        rows = _model_catalog_records(
            {"charts": [
                {"id": "coop-present", "type": "CoOp", "bpmFocal": 169, "songType": "Arcade"},
                {"id": "coop-absent", "type": "CoOp"},
            ]},
            pd.DataFrame([
                {"chartId": "present", "type": "Single", "bpmFocal": 169, "songType": "Arcade"},
                {"chartId": "absent", "type": "Double", "bpmFocal": np.nan, "songType": None},
            ]),
        )
        by_id = {row["chartId"]: row for row in rows}
        for chart_id in ("present", "coop-present"):
            self.assertEqual(by_id[chart_id]["bpmFocal"], 169)
            self.assertEqual(by_id[chart_id]["songType"], "Arcade")
        for chart_id in ("absent", "coop-absent"):
            self.assertNotIn("bpmFocal", by_id[chart_id])
            self.assertNotIn("songType", by_id[chart_id])

    def test_top_scores_cap_at_fifty_with_deterministic_tie_breaks(self) -> None:
        charts = []
        scores = []
        combined = []
        for index in reversed(range(55)):
            chart_id = f"tie-{index:02d}"
            chart = {
                "id": chart_id,
                "songName": f"Tie {index}",
                "type": "Single",
                "level": 20,
                "difficulty": "S20",
            }
            charts.append(chart)
            scores.append(
                {
                    "playerId": "player",
                    "chartId": chart_id,
                    "pumbility": 300.0,
                    "score": 990_000 - index // 2,
                    "plate": "FG",
                    "recordedAt": "2026-08-08T00:00:00Z",
                    "isBroken": False,
                }
            )
            combined.append(
                {
                    "mode": "Singles",
                    "songName": f"Tie {index}",
                    "difficulty": "S20",
                    "type": "Single",
                    "level": 20,
                    "chartId": chart_id,
                    "estimatedDifficulty": 20.5,
                    "difficultyDelta": 0.0,
                }
            )
        snapshot = {
            "players": [{"playerId": "player", "username": "PLAYER"}],
            "charts": charts,
            "scores": scores,
        }

        modes = build_player_recommendation(
            "player",
            snapshot,
            combined,
        )["modes"]
        expected = sorted(
            scores,
            key=lambda row: (
                -float(row["pumbility"]),
                -int(row["score"]),
                str(row["chartId"]),
            ),
        )[:50]

        self.assertEqual(len(modes["singles"]["topScores"]), 50)
        self.assertEqual(len(modes["overall"]["topScores"]), 50)
        self.assertEqual(
            [row["chartId"] for row in modes["singles"]["topScores"]],
            [row["chartId"] for row in expected],
        )
        self.assertEqual(
            [row["chartId"] for row in modes["overall"]["topScores"]],
            [row["chartId"] for row in expected],
        )
        self.assertEqual(modes["singles"]["currentTop50Pumbility"], 15_000.0)
        self.assertEqual(modes["overall"]["currentTop50Pumbility"], 15_000.0)

    def test_current_top_fifty_includes_scores_below_level_sixteen(self) -> None:
        low_level_score = {
            **self.snapshot["scores"][0],
            "chartId": "chart-34",
            "pumbility": 123.456,
        }
        unrated_score = {
            **self.snapshot["scores"][0],
            "chartId": "chart-33",
            "pumbility": 122.123,
        }
        combined = [dict(row) for row in self.combined]
        combined[33].update(
            {
                "estimatedDifficulty": None,
                "difficultyDelta": None,
                "difficultyCi95Low": None,
                "difficultyCi95High": None,
            }
        )
        modes = build_player_recommendation(
            "player",
            {
                **self.snapshot,
                "scores": [
                    *self.snapshot["scores"],
                    low_level_score,
                    unrated_score,
                ],
            },
            combined,
        )["modes"]

        expected = (30 * 34485 + pumbility_cents(123.456) + pumbility_cents(122.123)) / 100
        self.assertAlmostEqual(modes["singles"]["currentTop50Pumbility"], expected)
        self.assertAlmostEqual(modes["overall"]["currentTop50Pumbility"], expected)
        low_level_top_score = next(
            row
            for row in modes["singles"]["topScores"]
            if row["chartId"] == "chart-34"
        )
        self.assertEqual(low_level_top_score["level"], 15)
        unrated_top_score = next(
            row
            for row in modes["singles"]["topScores"]
            if row["chartId"] == "chart-33"
        )
        self.assertIsNone(unrated_top_score["estimatedDifficulty"])
        self.assertNotIn(
            "chart-34",
            {row["chartId"] for row in modes["singles"]["filterCandidates"]},
        )
        self.assertNotIn(
            "chart-34",
            {row["chartId"] for row in modes["singles"]["topRecommendations"]},
        )

    def test_overall_uses_shared_single_and_double_top_fifty(self) -> None:
        double_charts = []
        double_scores = []
        double_combined = []
        for index, chart in enumerate(self.snapshot["charts"]):
            chart_id = f"double-{index:02d}"
            double_charts.append(
                {
                    **chart,
                    "id": chart_id,
                    "songName": f"Double Chart {index}",
                    "type": "Double",
                    "difficulty": f"D{chart['level']}",
                }
            )
            source = self.combined[index]
            double_combined.append(
                {
                    **source,
                    "mode": "Doubles",
                    "songName": f"Double Chart {index}",
                    "difficulty": f"D{chart['level']}",
                    "type": "Double",
                    "chartId": chart_id,
                }
            )
            if index < 30:
                double_scores.append(
                    {
                        **self.snapshot["scores"][index],
                        "chartId": chart_id,
                        "pumbility": 500.0 - index,
                    }
                )
        snapshot = {
            **self.snapshot,
            "charts": [*self.snapshot["charts"], *double_charts],
            "scores": [*self.snapshot["scores"], *double_scores],
        }
        modes = build_player_recommendation(
            "player",
            snapshot,
            [*self.combined, *double_combined],
        )["modes"]
        overall = modes["overall"]

        expected_total = sum(500.0 - index for index in range(30)) + 20 * 344.85
        self.assertAlmostEqual(
            modes["singles"]["currentTop50Pumbility"], 30 * 344.85
        )
        self.assertAlmostEqual(
            modes["doubles"]["currentTop50Pumbility"],
            sum(500.0 - index for index in range(30)),
        )
        self.assertAlmostEqual(overall["currentTop50Pumbility"], expected_total)
        self.assertEqual(overall["currentTop50Count"], 50)
        self.assertEqual(overall["top50ModeCounts"], {"singles": 20, "doubles": 30})
        self.assertEqual(len(modes["singles"]["topScores"]), 30)
        self.assertEqual(len(modes["doubles"]["topScores"]), 30)
        self.assertEqual(len(overall["topScores"]), 50)
        self.assertEqual(
            [row["chartId"] for row in overall["topScores"][:30]],
            [f"double-{index:02d}" for index in range(30)],
        )
        self.assertEqual(
            {row["type"] for row in overall["topScores"]},
            {"Single", "Double"},
        )
        for mode in (modes["singles"], modes["doubles"], overall):
            self.assertAlmostEqual(
                sum(row["pumbility"] for row in mode["topScores"]),
                mode["currentTop50Pumbility"],
            )
        self.assertEqual(
            overall["sourceRecommendationCounts"],
            {
                "singles": len(modes["singles"]["topRecommendations"]),
                "doubles": len(modes["doubles"]["topRecommendations"]),
            },
        )
        self.assertNotIn("coop", overall["sourceModeEligibility"])
        filter_source_ids = {
            row["chartId"]
            for mode_key in ("singles", "doubles")
            for row in modes[mode_key]["filterCandidates"]
        }
        self.assertEqual(
            {row["chartId"] for row in overall["filterCandidates"]},
            filter_source_ids,
        )
        self.assertLessEqual(len(overall["topRecommendations"]), 50)
        self.assertTrue(
            {row["type"] for row in overall["topRecommendations"]}
            .issubset({"Single", "Double"})
        )
        # A combined 50 does not replace either mode's 50-result requirement.
        self.assertFalse(overall["eligible"])
        self.assertEqual(overall["sourceModeEligibility"], {"singles": False, "doubles": False})
        self.assertTrue(
            all(
                not any(str(key).startswith("_") for key in row)
                for mode in modes.values()
                for row in mode.get("filterCandidates", [])
            )
        )

    def test_overall_remains_available_when_only_one_mode_can_be_rated(self) -> None:
        snapshot, annotations = self._ready_general_snapshot()
        modes = build_player_recommendation("player", snapshot, annotations)["modes"]
        overall = modes["overall"]
        self.assertTrue(overall["eligible"])
        self.assertEqual(overall["sourceModeEligibility"], {"singles": True, "doubles": False})
        self.assertEqual(overall["sourceRecommendationCounts"]["doubles"], 0)
        self.assertEqual(overall["currentTop50Pumbility"], modes["singles"]["currentTop50Pumbility"])
        self.assertEqual([row["chartId"] for row in overall["topRecommendations"]],
                         [row["chartId"] for row in modes["singles"]["topRecommendations"]])


    def test_fifty_known_results_control_mode_readiness_without_difficulty_conversion(self) -> None:
        snapshot, annotations = self._ready_general_snapshot()
        for count in (1, 19, 20, 29, 30, 49, 50):
            with self.subTest(count=count):
                scores = [row for row in snapshot["scores"] if row["playerId"] != "player"]
                scores += [row for row in snapshot["scores"] if row["playerId"] == "player"][:count]
                mode = build_player_recommendation("player", {**snapshot, "scores": scores}, annotations)["modes"]["singles"]
                self.assertEqual(mode["validScoreCount"], count)
                self.assertEqual(mode["requiredScoreCount"], 50)
                self.assertEqual(mode["eligible"], count == 50)
                self.assertEqual(mode["modePumbility"], 5000 if count == 50 else None)
                self.assertEqual(mode["currentTop50Pumbility"], count * 100)
                self.assertNotIn("projectionRating", mode)


    def test_subject_raw_scores_do_not_change_mode_pumbility_or_peer_targets(self) -> None:
        snapshot, annotations = self._ready_general_snapshot()
        original = build_player_recommendation("player", snapshot, annotations)["modes"]["singles"]
        changed = deepcopy(snapshot)
        for row in changed["scores"]:
            if row["playerId"] == "player":
                row["score"] = 1000000
        altered = build_player_recommendation("player", changed, annotations)["modes"]["singles"]
        self.assertEqual(original["modePumbility"], altered["modePumbility"])
        self.assertEqual(original["topRecommendations"], altered["topRecommendations"])


    def test_projected_score_is_not_floored_at_the_existing_raw_score(self) -> None:
        snapshot, annotations = self._ready_general_snapshot(982000)
        snapshot["scores"].append({"playerId": "player", "chartId": "chart-30", "score": 1000000,
                                   "pumbility": 100, "plate": "PG", "isBroken": False})
        mode = build_player_recommendation("player", snapshot, annotations)["modes"]["singles"]
        target = next(row for row in mode["filterCandidates"] if row["chartId"] == "chart-30")
        self.assertEqual(target["projectedScore"], 980000)
        self.assertEqual(target["rawPercentileScore"], 982000)
        self.assertEqual(target["currentScore"], 1000000)


    def test_peer_median_goals_use_actual_plate_independently_of_score_thresholds(self) -> None:
        for raw, target, grade, plate in ((982000, 980000, "SS", "FG"), (992000, 990000, "SSS", "FG"),
                                           (995000, 995000, "SSS+", "FG"), (995001, 995000, "SSS+", "FG"),
                                           (1000000, 995000, "SSS+", "FG")):
            with self.subTest(raw=raw):
                snapshot, annotations = self._ready_general_snapshot(raw)
                mode = build_player_recommendation("player", snapshot, annotations)["modes"]["singles"]
                row = next(row for row in mode["filterCandidates"] if row["chartId"] == "chart-30")
                self.assertEqual((row["projectedScore"], row["projectedGrade"], row["projectedPlateCode"]), (target, grade, plate))


    def test_below_sixteen_results_inform_top_fifty_without_becoming_targets(self) -> None:
        snapshot, annotations = self._ready_general_snapshot()
        mode = build_player_recommendation("player", snapshot, annotations)["modes"]["singles"]
        self.assertTrue(mode["eligible"])
        self.assertEqual(len(mode["topScores"]), 50)
        self.assertTrue(all(row["level"] < 16 for row in mode["topScores"]))
        self.assertTrue(all(row["level"] >= 16 for row in mode["filterCandidates"]))


    def test_public_player_key_is_stable_and_does_not_contain_id(self) -> None:
        first = public_player_key("private-player-id")
        self.assertEqual(first, public_player_key("private-player-id"))
        self.assertNotIn("private-player-id", first)


    def test_incomplete_phoenix2_mode_results_remain_ineligible(self) -> None:
        snapshot, annotations = self._ready_general_snapshot()
        full_history = [row for row in snapshot["scores"] if row["playerId"] == "player"]
        for count in (0, 19, 20, 30, 49):
            with self.subTest(count=count):
                partial = {**snapshot, "scores": [row for row in snapshot["scores"] if row["playerId"] != "player"] + full_history[:count]}
                mode = build_player_recommendation("player", partial, annotations)["modes"]["singles"]
                self.assertFalse(mode["eligible"])
                self.assertEqual(mode["validScoreCount"], count)
                self.assertEqual(mode["filterCandidates"], [])


    def test_player_refresh_requires_the_current_pumbility_recommendation_schema(self) -> None:
        index = {
            "schemaVersion": RECOMMENDATION_SCHEMA_VERSION,
            "storageSchemaVersion": PLAYER_REFRESH_STORAGE_SCHEMA_VERSION,
            "modelArtifactSchemaVersion": MODEL_ARTIFACT_SCHEMA_VERSION,
            "method": {"mix": "Phoenix2"},
            "refreshSupported": True,
        }

        with patch.dict(
            "os.environ", {"PLAYER_RECOMMENDATION_REFRESH_ENABLED": "true"}
        ):
            self.assertTrue(player_refresh_enabled(index))
            self.assertFalse(
                player_refresh_enabled(
                    {**index, "schemaVersion": RECOMMENDATION_SCHEMA_VERSION - 1}
                )
            )


class WhatIfDifficultyTests(unittest.TestCase):
    def test_levels_include_one_each_side_and_stop_at_sixteen(self) -> None:
        self.assertEqual(what_if_levels(19), [18, 20])
        self.assertEqual(what_if_levels(16), [17])

    def test_phoenix2_shift_revalues_pumbility_across_formula_breakpoint(
        self,
    ) -> None:
        observation = {
            "chartType": "Single",
            "chartLevel": 23,
            "sourceSlope": 7.5,
            "score": 970_000,
            "plate": "Fair Game",
        }

        shift = _what_if_residual_shift(observation, 24)
        expected = (
            phoenix2_pumbility("Single", 24, "S", "Fair Game")
            - phoenix2_pumbility("Single", 23, "S", "Fair Game")
        ) / 7.5

        self.assertAlmostEqual(shift, expected)
        self.assertAlmostEqual(shift, 1.936)
        self.assertNotEqual(shift, 1.0)

    def test_missing_plate_uses_normalized_level_fallback(self) -> None:
        missing_plate = {
            "chartType": "Double",
            "chartLevel": 20,
            "sourceSlope": 12.0,
            "score": 970_000,
            "plate": None,
        }

        self.assertEqual(_what_if_residual_shift(missing_plate, 17), -3.0)
        self.assertEqual(_what_if_residual_shift(missing_plate, 23), 3.0)

    def test_estimate_uses_frozen_target_folder_model(self) -> None:
        result = pd.DataFrame(
            [
                {
                    "chartId": "subject",
                    "level": 19,
                    "levelReferenceResidualPb": -100.0,
                    "folderRangeCompression": 0.01,
                    "reliabilityWeight": 0.8,
                },
                {
                    "chartId": "target-folder-chart",
                    "level": 20,
                    "levelReferenceResidualPb": 0.5,
                    "folderRangeCompression": 0.75,
                    "reliabilityWeight": 1.0,
                },
            ]
        )
        observations = pd.DataFrame(
            [
                {
                    "chartId": "subject",
                    "normalizedResidual": -0.25,
                    "chartLevel": 19,
                }
            ]
        )

        estimates = build_chart_what_if_estimates(result, observations).iloc[0]
        target = next(item for item in estimates if item["level"] == 20)

        # The shifted chart residual is 0.75. The frozen D20 reference is 0.5,
        # its compression is 0.75, and the subject reliability remains 0.8.
        self.assertEqual(target["estimatedDifficulty"], 20.44)

    def test_estimate_reweights_ability_and_reliability_for_target_level(self) -> None:
        result = pd.DataFrame(
            [
                {
                    "chartId": "subject",
                    "level": 19,
                    "levelReferenceResidualPb": 0.0,
                    "folderRangeCompression": 1.0,
                    "reliabilityWeight": 0.9,
                    "shrinkageK": 2.0,
                },
                {
                    "chartId": "target-folder-chart",
                    "level": 20,
                    "levelReferenceResidualPb": 0.0,
                    "folderRangeCompression": 1.0,
                    "reliabilityWeight": 1.0,
                    "shrinkageK": 2.0,
                },
            ]
        )
        observations = pd.DataFrame(
            [
                {
                    "chartId": "subject",
                    "normalizedResidual": -1.0,
                    "chartLevel": 19,
                    "playerAbility": 20.5,
                },
                {
                    "chartId": "subject",
                    "normalizedResidual": 1.0,
                    "chartLevel": 19,
                    "playerAbility": 19.4,
                },
            ]
        )

        estimates = build_chart_what_if_estimates(result, observations).iloc[0]
        target = next(item for item in estimates if item["level"] == 20)

        # At D20 the first row is at the 20.5 midpoint. The second row is 1.1 levels
        # away, so the shifted residuals [0, 2] and reliability use the smooth
        # inverse-square weights [1, 1 / 2.21] against the hypothetical level.
        self.assertEqual(target["estimatedDifficulty"], 20.383655)

    def test_missing_target_model_and_no_observations_are_unavailable(self) -> None:
        result = pd.DataFrame(
            [
                {
                    "chartId": "observed",
                    "level": 19,
                    "levelReferenceResidualPb": 0.0,
                    "folderRangeCompression": 1.0,
                    "reliabilityWeight": 1.0,
                },
                {
                    "chartId": "unobserved",
                    "level": 20,
                    "levelReferenceResidualPb": 0.0,
                    "folderRangeCompression": 1.0,
                    "reliabilityWeight": 1.0,
                },
            ]
        )
        observations = pd.DataFrame(
            [
                {
                    "chartId": "observed",
                    "normalizedResidual": 0.0,
                    "chartLevel": 19,
                }
            ]
        )

        estimates = build_chart_what_if_estimates(result, observations)
        observed = estimates.iloc[0]
        unobserved = estimates.iloc[1]

        self.assertIsNone(
            next(item for item in observed if item["level"] == 18)[
                "estimatedDifficulty"
            ]
        )
        self.assertTrue(
            all(item["estimatedDifficulty"] is None for item in unobserved)
        )


class CoopRecommendationTests(unittest.TestCase):
    @staticmethod
    def _chart(chart_id: str, player_count: int) -> dict:
        return {
            "id": chart_id,
            "songName": f"Chart {chart_id}",
            "type": "CoOp",
            "level": player_count,
            "difficulty": f"CoOp{player_count}",
        }

    @staticmethod
    def _score(
        player_id: str,
        chart_id: str,
        score: int,
        plate: str = "Fair Game",
    ) -> dict:
        return {
            "playerId": player_id,
            "chartId": chart_id,
            "score": score,
            "plate": plate,
            "pumbility": 0,
            "isBroken": False,
        }

    def test_q75_precedence_all_sizes_and_integer_difficulty(self) -> None:
        catalog = [
            self._chart("easy", 2),
            self._chart("middle", 3),
            self._chart("hard", 4),
            self._chart("other", 5),
        ]
        desired = {
            "easy": [900_000, 950_000, 1_000_000, 1_000_000],
            "middle": [700_000, 800_000, 900_000, 950_000],
            "hard": [600_000, 700_000, 800_000, 900_000],
            "other": [650_000, 750_000, 850_000, 950_000],
        }
        current_scores = [
            self._score(f"p{index}", chart_id, score)
            for chart_id, scores in desired.items()
            for index, score in enumerate(scores, start=1)
        ]
        current_scores.append(self._score("p1", "middle", 700_001, "Perfect Game"))
        rows, _ = build_coop_chart_results({"charts": catalog, "scores": current_scores})
        by_id = {row["chartId"]: row for row in rows}

        self.assertEqual({row["difficulty"] for row in rows}, {"2x", "3x", "4x", "5x"})
        self.assertEqual(by_id["middle"]["percentileScore"], 900_000)
        self.assertEqual(by_id["middle"]["percentileGrade"], "A+")
        self.assertEqual(by_id["middle"]["percentilePlate"], "Fair Game")
        self.assertEqual(by_id["middle"]["percentileSupportCount"], 4)
        self.assertEqual(by_id["middle"]["nContributors"], 4)
        self.assertEqual(by_id["easy"]["estimatedDifficulty"], 10)
        self.assertEqual(by_id["hard"]["estimatedDifficulty"], 24)
        self.assertEqual(by_id["easy"]["difficultyModelContinuous"], 10.0)
        self.assertEqual(by_id["hard"]["difficultyModelContinuous"], 24.9)
        self.assertTrue(
            all(isinstance(row["estimatedDifficulty"], int) for row in rows)
        )

    def test_difficulty_calibration_anchors_median_and_truncates(self) -> None:
        signals = {
            "easy": 0.0,
            "easy_middle": 0.5,
            "middle": 1.0,
            "hard_middle": 1.5,
            "hard": 2.0,
        }
        self.assertEqual(
            _coop_continuous_estimated_difficulties(signals),
            {
                "easy": 10.0,
                "easy_middle": 13.0,
                "middle": 16.0,
                "hard_middle": 20.45,
                "hard": 24.9,
            },
        )
        self.assertEqual(
            _coop_estimated_difficulties(signals),
            {
                "easy": 10,
                "easy_middle": 13,
                "middle": 16,
                "hard_middle": 20,
                "hard": 24,
            },
        )

    def test_tier_signal_adjusts_for_player_cohort_but_keeps_raw_q75(self) -> None:
        players = [f"p{index}" for index in range(5)]
        singles = [
            {
                "id": f"s{chart_index}",
                "songName": f"Single {chart_index}",
                "type": "Single",
                "level": 20,
            }
            for chart_index in range(20)
        ]
        coop = [
            self._chart("anchor", 2),
            self._chart("easy-weak-cohort", 2),
            self._chart("hard-strong-cohort", 2),
        ]
        scores = [
            {
                **self._score(player_id, f"s{chart_index}", 950_000),
                "pumbility": 100.0 + player_index * 100.0 + chart_index,
            }
            for player_index, player_id in enumerate(players)
            for chart_index in range(20)
        ]

        def score_for_log_miss(log_miss: float) -> int:
            return 1_000_000 - round(float(np.expm1(log_miss)))

        scores.extend(
            self._score(
                player_id,
                "anchor",
                score_for_log_miss(9.0 - 2.0 * player_index / 4.0),
            )
            for player_index, player_id in enumerate(players)
        )
        scores.extend(
            [
                self._score(
                    players[0],
                    "easy-weak-cohort",
                    score_for_log_miss(8.5),
                ),
                self._score(
                    players[-1],
                    "hard-strong-cohort",
                    score_for_log_miss(8.0),
                ),
            ]
        )
        rows, metadata = build_coop_chart_results(
            {"charts": [*singles, *coop], "scores": scores},
        )
        by_id = {row["chartId"]: row for row in rows}

        self.assertLess(
            by_id["easy-weak-cohort"]["percentileScore"],
            by_id["hard-strong-cohort"]["percentileScore"],
        )
        self.assertLess(
            by_id["easy-weak-cohort"]["modeRank"],
            by_id["hard-strong-cohort"]["modeRank"],
        )
        self.assertEqual(metadata["difficultyResidualRefitIterations"], 0)
        self.assertEqual(metadata["abilityMedianFallbackObservations"], 0)
        self.assertEqual(
            metadata["difficultyModel"],
            "conditional-q75-player-adjusted-log-miss-v5",
        )

    def test_zero_history_is_eligible_and_current_rating_is_additive(self) -> None:
        catalog = [self._chart("two", 2), self._chart("three", 3)]
        analysis, _ = build_coop_chart_results(
            {
                "charts": catalog,
                "scores": [
                    self._score("population", "two", 995_000, "Perfect Game"),
                    self._score("population", "three", 900_000),
                ],
            },
        )
        for row in analysis:
            row["estimatedDifficulty"] = 17
            row["difficultyModelContinuous"] = (
                16.8 if row["chartId"] == "three" else 17.2
            )
        empty = build_player_coop_mode(
            "new-player", {"charts": catalog, "scores": []}, analysis
        )
        current = build_player_coop_mode(
            "player",
            {
                "charts": catalog,
                "scores": [
                    self._score("player", "two", 995_000, "Perfect Game"),
                    self._score("player", "three", 0, "Rough Game"),
                ],
            },
            analysis,
        )

        self.assertTrue(empty["eligible"])
        self.assertEqual(empty["currentCoopRating"], 0)
        self.assertEqual(empty["candidateCount"], 2)
        self.assertEqual(
            [row["chartId"] for row in empty["topRecommendations"]],
            ["three", "two"],
        )
        self.assertEqual(current["currentCoopRating"], 201.6)
        candidate = next(
            row
            for row in current["filterCandidates"]
            if row["chartId"] == "three"
        )
        self.assertEqual(candidate["existingCoopRating"], 80.0)
        self.assertEqual(candidate["estimatedDifficulty"], 17)
        self.assertEqual(candidate["expectedCoopRating"], 112.96)
        self.assertEqual(candidate["projectedGain"], 32.96)
        self.assertEqual(candidate["projectedScore"], 950_000)
        self.assertEqual(candidate["projectedGrade"], "AAA")
        self.assertEqual(candidate["projectedPlate"], "Fair Game")
        self.assertEqual(candidate["plateProjectionSource"], "fixed-fair-game")
        self.assertEqual(
            current["scoreProjectionModel"],
            "estimated-difficulty-master-grade-ladder-v6",
        )
        self.assertEqual(len(current["topScores"]), 2)
        self.assertEqual(
            [row["score"] for row in current["topScores"]],
            [995_000, 0],
        )
        self.assertTrue(all("pumbility" not in row for row in current["topScores"]))

    def test_coop_ladder_sets_the_goal_without_any_personal_scores(self) -> None:
        catalog = [self._chart("target", 3)]
        analysis = [
            {
                **catalog[0],
                "chartId": "target",
                "estimatedDifficulty": 17,
                "difficultyModelContinuous": 17.0,
            }
        ]
        mode = build_player_coop_mode(
            "player",
            {"charts": catalog, "scores": []},
            analysis,
        )
        target = mode["topRecommendations"][0]

        self.assertEqual(target["projectedScore"], 950_000)
        self.assertEqual(target["projectedGrade"], "AAA")
        self.assertEqual(target["scoreProjectionSource"], "estimated-difficulty-master-grade-ladder")
        self.assertIsNone(target["scoreProjectionSupportCount"])
        self.assertEqual(target["projectedPlate"], "Fair Game")
        self.assertEqual(
            target["expectedCoopRating"],
            phoenix2_coop_rating("AAA", "Fair Game"),
        )

    def test_coop_goal_ladder_is_monotonic_and_provides_master_leeway(self) -> None:
        expected_grades = {
            10: "SSS+", 11: "SSS+", 12: "SSS", 13: "SS", 14: "S",
            15: "S", 16: "S", 17: "AAA", 18: "AAA", 19: "AA+",
            20: "AA+", 21: "AA+", 22: "A", 23: "A", 24: "A",
        }
        self.assertEqual(COOP_GOAL_GRADE_BY_DIFFICULTY, expected_grades)
        distribution = {
            10: 3, 11: 6, 12: 11, 13: 9, 14: 12, 15: 28, 16: 27,
            17: 19, 18: 11, 19: 8, 20: 3, 21: 1, 22: 1, 24: 1,
        }
        total = 0.0
        for difficulty, count in distribution.items():
            goal = coop_master_goal_for_estimated_difficulty(difficulty)
            self.assertIsNotNone(goal)
            score, grade, plate = goal  # type: ignore[misc]
            self.assertEqual(grade, expected_grades[difficulty])
            self.assertEqual(
                score,
                next(
                    threshold
                    for threshold, candidate_grade, _ in GRADE_BANDS
                    if candidate_grade == grade
                ),
            )
            self.assertEqual(plate, "Fair Game")
            total += count * phoenix2_coop_rating(grade, plate)
        self.assertEqual(round(total, 2), 16_170.4)
        self.assertGreater(total, 16_000.0)

    def test_coop_folder_goals_do_not_rebalance_when_charts_are_added(self) -> None:
        original_goals = {
            difficulty: coop_master_goal_for_estimated_difficulty(difficulty)
            for difficulty in range(10, 25)
        }
        new_folder_seventeen_goals = [
            coop_master_goal_for_estimated_difficulty(17) for _ in range(20)
        ]

        self.assertTrue(
            all(goal == (950_000, "AAA", "Fair Game") for goal in new_folder_seventeen_goals)
        )
        self.assertEqual(
            {
                difficulty: coop_master_goal_for_estimated_difficulty(difficulty)
                for difficulty in range(10, 25)
            },
            original_goals,
        )
        self.assertIsNone(coop_master_goal_for_estimated_difficulty(9))
        self.assertIsNone(coop_master_goal_for_estimated_difficulty(25))


class CombinedTierPayloadTests(unittest.TestCase):
    def test_payload_uses_phoenix2_identity_and_filters_below_level_sixteen(self) -> None:
        chart = {
            "mode": "Singles",
            "modeRank": 1,
            "levelRank": 1,
            "levelPercentile": 0.5,
            "levelComparisonCharts": 1,
            "folder": "S16",
            "relativeGroupRank": 6,
            "relativeGroup": "50-60% percentile",
            "effectBandRank": 4,
            "effectBand": "Medium",
            "songName": "Current Chart",
            "difficulty": "S16",
            "type": "Single",
            "level": 16,
            "chartId": "current",
            "imageUrl": None,
            "noteCount": None,
            "stepArtist": None,
            "estimatedDifficulty": 16.5,
            "whatIfEstimates": [
                {"level": 17, "estimatedDifficulty": 17.123456}
            ],
            "averageDifficulty": 16.5,
            "difficultyDelta": 0.0,
            "folderMeasuredCharts": 2,
            "folderRangeCompression": 1.0,
            "difficultyDeltaCi95Low": -0.1,
            "difficultyDeltaCi95High": 0.1,
            "difficultyCi95Low": 16.4,
            "difficultyCi95High": 16.6,
            "pumbilityPerLevel": 1.0,
            "nContributors": 12,
            "nPlayersScored": 12,
            "evidenceStatus": "Published",
        }
        easier = {
            **chart,
            "chartId": "easier",
            "songName": "Easier Chart",
            "difficultyDelta": -0.5,
            "estimatedDifficulty": 16.0,
            "effectBandRank": 2,
            "effectBand": "Very Easy",
        }
        payload = build_combined_tier_payload(
            [
                chart,
                easier,
                {**chart, "chartId": "low", "level": 15, "folder": "S15"},
            ],
            {
                "sourceObservations": 12,
                "modes": {"singles": {"eligiblePlayers": 12}},
            },
            generated_at_utc="2026-08-08T00:00:00Z",
        )

        self.assertEqual(payload["mix"], TIER_MIX)
        self.assertEqual(payload["tierContract"], TIER_CONTRACT)
        self.assertEqual(payload["schemaVersion"], COMBINED_TIER_SCHEMA_VERSION)
        self.assertEqual(
            [row["chartId"] for row in payload["singles"]],
            ["easier", "current"],
        )
        self.assertEqual(
            payload["singles"][0]["whatIfEstimates"],
            [{"level": 17, "estimatedDifficulty": 17.123456}],
        )
        self.assertEqual(
            set(payload["singles"][0]["whatIfEstimates"][0]),
            {"level", "estimatedDifficulty"},
        )
        for private_field in (
            "normalizedResidual",
            "chartResidualPb",
            "levelReferenceResidualPb",
            "reliabilityWeight",
            "sourceSlope",
            "score",
            "plate",
        ):
            self.assertNotIn(private_field, payload["singles"][0])
        self.assertEqual(
            payload["summary"]["method"]["displayMinimumOfficialLevel"], 16
        )
        self.assertEqual(payload["summary"]["method"]["difficultyDeltaScale"], 0.4)
        self.assertEqual(
            payload["summary"]["method"]["minimumScoresPerPlayer"],
            PHOENIX2_MINIMUM_ANALYSIS_SCORES,
        )
        self.assertEqual(
            payload["summary"]["method"]["observationWeighting"],
            {
                "playerAbility": "per-mode S+FG-equivalent rating from Pumbility ranks 11-30, leave-one-chart-out",
                "curve": "inverse-square distance decay",
                "formula": "1 / (1 + (abs(playerAbility - midpoint) / halfWeightDistance)^2)",
                "halfWeightDistance": 1.0,
                "midpoint": "official chart level + 0.5",
                "missingAbilityWeight": 1,
            },
        )
        self.assertEqual(
            payload["summary"]["method"]["folderRangeNormalization"],
            {
                "method": "disabled for the nearby-ability weighted estimator",
                "referenceMeasuredCharts": None,
                "formula": "1.0",
                "expandsFolders": False,
            },
        )


class RecommendationArtifactBoundaryTests(unittest.TestCase):
    @staticmethod
    def _candidate(chart_id: str, chart_type: str, level: int) -> dict[str, object]:
        prefix = "S" if chart_type == "Single" else "D"
        return {
            "chartId": chart_id,
            "songName": chart_id,
            "mode": "Singles" if chart_type == "Single" else "Doubles",
            "difficulty": f"{prefix}{level}",
            "type": chart_type,
            "level": level,
            "estimatedDifficulty": float(level),
            "farmEdge": 0.5,
            "projectedGain": float(level),
        }

    @classmethod
    def _payload(cls) -> dict[str, object]:
        singles = [
            cls._candidate("s17", "Single", 17),
            cls._candidate("s18", "Single", 18),
            cls._candidate("s22", "Single", 22),
            cls._candidate("s23", "Single", 23),
        ]
        doubles = [
            cls._candidate("d15", "Double", 15),
            cls._candidate("d16", "Double", 16),
            cls._candidate("d20", "Double", 20),
            cls._candidate("d21", "Double", 21),
        ]
        all_candidates = singles + doubles
        overall_candidates = [
            {**candidate, "projectedGain": float(index) / 10.0}
            for index, candidate in enumerate(all_candidates)
        ]
        return {
            "schemaVersion": RECOMMENDATION_SCHEMA_VERSION,
            "generatedAtUtc": "2026-08-17T00:00:00Z",
            "modelGeneration": "bounded-test",
            "method": {},
            "player": {
                "playerKey": "bounded-player",
                "username": "PLAYER",
                "displayName": "PLAYER",
                "modes": {
                    "singles": {
                        "eligible": True,
                        "scoringRating": 20.999,
                        "candidateCount": len(singles),
                        "filterCandidateCount": len(singles),
                        "filterCandidates": singles,
                        "topScores": [],
                        "topRecommendations": singles,
                    },
                    "doubles": {
                        "eligible": True,
                        "scoringRating": 18.2,
                        "candidateCount": len(doubles),
                        "filterCandidateCount": len(doubles),
                        "filterCandidates": doubles,
                        "topScores": [],
                        "topRecommendations": doubles,
                    },
                    "overall": {
                        "eligible": True,
                        "candidateCount": len(all_candidates),
                        "filterCandidateCount": len(all_candidates),
                        "filterCandidates": overall_candidates,
                        "topScores": [],
                        "topRecommendations": overall_candidates,
                    },
                    "coop": {
                        "eligible": False,
                        "topScores": [],
                        "topRecommendations": [],
                    },
                },
            },
        }

    def test_overall_options_exclude_levels_with_only_mode_specific_gain(self) -> None:
        payload = self._payload()
        overall = payload["player"]["modes"]["overall"]
        for field in ("filterCandidates", "topRecommendations"):
            overall[field] = [r for r in overall[field] if r["chartId"] != "d16"]
        for cache in (payload, compact_player_recommendation_cache(payload)):
            response = materialize_player_recommendation_cache(cache, mode="overall")
            self.assertEqual(response["player"]["modes"]["overall"]["difficultyOptions"],
                             ["S18", "S22", "D20"])
            with self.assertRaises(RecommendationArtifactQueryError):
                materialize_player_recommendation_cache(cache, mode="overall", difficulty="D16")
            doubles = materialize_player_recommendation_cache(cache, mode="doubles")
            self.assertIn("d16", [row["chartId"] for row in
                                  doubles["player"]["modes"]["doubles"]["filterCandidates"]])

    def test_compact_v3_and_legacy_caches_clip_to_the_same_public_payload(self) -> None:
        payload = self._payload()
        expected = materialize_player_recommendation_cache(payload)
        compact = compact_player_recommendation_cache(payload)

        self.assertEqual(recommendation_official_level_range(20.999), (18, 22))
        self.assertEqual(recommendation_official_level_range(16.999), (16, 18))
        self.assertEqual(
            [row["chartId"] for row in expected["player"]["modes"]["singles"]["filterCandidates"]],
            ["s18", "s22"],
        )
        self.assertEqual(
            [row["chartId"] for row in expected["player"]["modes"]["doubles"]["filterCandidates"]],
            ["d16", "d20"],
        )
        stored_overall = compact["player"]["modes"]["overall"]
        self.assertNotIn("filterCandidates", stored_overall)
        self.assertNotIn("topRecommendations", stored_overall)
        self.assertEqual(
            [row["chartId"] for row in stored_overall[OVERALL_FILTER_REFS_FIELD]],
            ["s18", "s22", "d16", "d20"],
        )
        self.assertEqual(
            [row["chartId"] for row in stored_overall[OVERALL_TOP_REFS_FIELD]],
            ["s18", "s22", "d16", "d20"],
        )
        self.assertEqual(materialize_player_recommendation_cache(compact), expected)

        schema_two = deepcopy(compact)
        schema_two[PLAYER_CACHE_STORAGE_SCHEMA_FIELD] = 2
        schema_two_overall = schema_two["player"]["modes"]["overall"]
        schema_two_overall.pop(OVERALL_TOP_REFS_FIELD)
        schema_two_overall["topRecommendations"] = payload["player"]["modes"]["overall"]["topRecommendations"]
        self.assertEqual(materialize_player_recommendation_cache(schema_two), expected)

    def test_compact_cache_preserves_public_top_score_values(self) -> None:
        payload = self._payload()
        expected_scores = [{"chartId": "top-score", "score": 987_654}]
        for mode_key in ("overall", "singles", "doubles", "coop"):
            payload["player"]["modes"][mode_key]["topScores"] = deepcopy(
                expected_scores
            )

        compact = compact_player_recommendation_cache(payload)
        materialized = materialize_player_recommendation_cache(compact)

        for mode_key in ("overall", "singles", "doubles", "coop"):
            self.assertEqual(
                materialized["player"]["modes"][mode_key]["topScores"],
                expected_scores,
            )

    def test_mode_projection_is_bounded_and_overall_requires_an_available_slice(self) -> None:
        compact = compact_player_recommendation_cache(self._payload())
        singles = materialize_player_recommendation_cache(compact, mode="singles")
        self.assertEqual(set(singles["player"]["modes"]), {"singles"})
        self.assertEqual(
            [row["chartId"] for row in singles["player"]["modes"]["singles"]["filterCandidates"]],
            ["s18", "s22"],
        )

        overall = materialize_player_recommendation_cache(compact, mode="overall")
        self.assertEqual(
            overall["player"]["modes"]["overall"]["difficultyOptions"],
            ["S18", "S22", "D16", "D20"],
        )
        self.assertNotIn("filterCandidates", overall["player"]["modes"]["overall"])
        selected = materialize_player_recommendation_cache(
            compact,
            mode="overall",
            difficulty="s18",
        )
        self.assertEqual(
            [row["chartId"] for row in selected["player"]["modes"]["overall"]["filterCandidates"]],
            ["s18"],
        )
        with self.assertRaises(RecommendationArtifactQueryError):
            materialize_player_recommendation_cache(
                compact,
                mode="overall",
                difficulty="S17",
            )

    def test_overall_top_can_reference_a_source_filter_candidate_not_in_mode_top(self) -> None:
        payload = self._payload()
        modes = payload["player"]["modes"]
        modes["singles"]["topRecommendations"] = [
            candidate
            for candidate in modes["singles"]["topRecommendations"]
            if candidate["chartId"] == "s18"
        ]
        modes["overall"]["topRecommendations"] = [
            candidate
            for candidate in modes["overall"]["filterCandidates"]
            if candidate["chartId"] == "s22"
        ]
        modes["overall"]["candidateCount"] = 7

        materialized = materialize_player_recommendation_cache(
            compact_player_recommendation_cache(payload)
        )
        overall = materialized["player"]["modes"]["overall"]

        self.assertEqual(
            [candidate["chartId"] for candidate in overall["topRecommendations"]],
            ["s22"],
        )
        self.assertEqual(overall["candidateCount"], 7)


class RecommendationChartBoundaryTests(unittest.TestCase):
    def test_recommendation_chart_payload_keeps_all_official_levels(
        self,
    ) -> None:
        rows = _recommendation_chart_rows(
            [
                {"chartId": "sixteen", "type": "Single", "level": 16},
                {"chartId": "fifteen", "type": "Single", "level": 15},
            ]
        )

        self.assertEqual([row["chartId"] for row in rows], ["sixteen", "fifteen"])

    def test_manual_recommendations_keep_only_bounded_charts_for_filters(self) -> None:
        mode = build_manual_recommendation_mode(
            [
                {
                    "chartId": "sixteen",
                    "songName": "Sixteen",
                    "type": "Single",
                    "level": 16,
                    "estimatedDifficulty": 16.0,
                },
                {
                    "chartId": "fifteen",
                    "songName": "Fifteen",
                    "type": "Single",
                    "level": 15,
                    "estimatedDifficulty": 15.0,
                },
                {
                    "chartId": "rating-edge",
                    "songName": "Rating Edge",
                    "type": "Single",
                    "level": 16,
                    "estimatedDifficulty": 16.0,
                },
                {
                    "chartId": "above-rating",
                    "songName": "Above Rating",
                    "type": "Single",
                    "level": 16,
                    "estimatedDifficulty": 17.0,
                },
                {
                    "chartId": "above-upper-bound",
                    "songName": "Above Upper Bound",
                    "type": "Single",
                    "level": 16,
                    "estimatedDifficulty": 17.0000000001,
                },
            ],
            "Single",
            16.0,
        )

        self.assertEqual(
            [row["chartId"] for row in mode["filterCandidates"]],
            ["rating-edge", "sixteen", "above-rating", "above-upper-bound"],
        )
        self.assertEqual(
            [row["chartId"] for row in mode["topRecommendations"]],
            [
                "rating-edge",
                "sixteen",
                "above-rating",
            ],
        )
        self.assertEqual(mode["candidateRange"], [None, 17.0])
        self.assertTrue(
            all(row["expectedPumbility"] is None for row in mode["filterCandidates"])
        )
        self.assertTrue(all(row["projectedGain"] is None for row in mode["filterCandidates"]))


@unittest.skipIf(get_recommendation_players is None, "FastAPI is not installed")
class RecommendationPlayerListRouteTests(unittest.TestCase):
    def test_success_is_publicly_cacheable_for_five_minutes(self) -> None:
        payload = {
            "generatedAtUtc": "2026-08-08T00:00:00Z",
            "method": {"displayMinimumOfficialLevel": 16},
            "players": [
                {
                    "playerKey": "public-key",
                    "username": "PLAYER",
                    "displayName": "PLAYER",
                    "modes": {
                        "singles": {
                            "eligible": True,
                            "validScoreCount": 30,
                            "skillMethod": GENERAL_PUMBILITY_METHOD,
                            "requiredScoreCount": 50,
                        },
                        "doubles": {
                            "eligible": False,
                            "validScoreCount": 10,
                            "skillMethod": GENERAL_PUMBILITY_METHOD,
                            "requiredScoreCount": 50,
                        },
                    },
                }
            ],
        }

        with patch("api.recommendations._read_index", return_value=payload):
            response = get_recommendation_players()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], PLAYER_LIST_CACHE_CONTROL)
        content = json.loads(response.body)
        self.assertEqual(content["players"][0]["playerKey"], "public-key")
        self.assertEqual(
            content["players"][0]["scoreProgress"],
            {
                "singles": {"validScoreCount": 30, "requiredScoreCount": 50},
                "doubles": {"validScoreCount": 10, "requiredScoreCount": 50},
            },
        )

    def test_errors_are_not_cacheable(self) -> None:
        with patch("api.recommendations._read_index", return_value=None):
            missing = get_recommendation_players()
        with patch(
            "api.recommendations._read_index",
            side_effect=RuntimeError("blob unavailable"),
        ):
            unavailable = get_recommendation_players()

        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.headers["cache-control"], "no-store")
        self.assertEqual(unavailable.status_code, 503)
        self.assertEqual(unavailable.headers["cache-control"], "no-store")

    def test_player_mode_routes_apply_bounds_and_overall_difficulty_slices(self) -> None:
        cached = compact_player_recommendation_cache(
            RecommendationArtifactBoundaryTests._payload()
        )
        index = {
            "schemaVersion": cached["schemaVersion"],
            "storageSchemaVersion": PLAYER_REFRESH_STORAGE_SCHEMA_VERSION,
            "modelArtifactSchemaVersion": MODEL_ARTIFACT_SCHEMA_VERSION,
            "method": {"mix": "Phoenix2"},
            "generationKey": "bounded-test",
            "generatedAtUtc": "2026-08-17T00:00:00Z",
            "players": [{"playerKey": "bounded-player"}],
        }
        store = Mock()
        store.get_json.return_value = cached
        with (
            patch("api.recommendations._read_index", return_value=index),
            patch("api.recommendations.PrivateBlobStore", return_value=store),
        ):
            singles = get_player_recommendations(
                player_key="bounded-player",
                mode="singles",
                difficulty="",
            )
            overall = get_player_recommendations(
                player_key="bounded-player",
                mode="overall",
                difficulty="",
            )
            selected = get_player_recommendations(
                player_key="bounded-player",
                mode="overall",
                difficulty="S18",
            )
            unsupported = get_player_recommendations(
                player_key="bounded-player",
                mode="overall",
                difficulty="S17",
            )

        self.assertEqual(singles.status_code, 200)
        singles_body = json.loads(singles.body)
        self.assertEqual(set(singles_body["player"]["modes"]), {"singles"})
        self.assertEqual(
            [row["chartId"] for row in singles_body["player"]["modes"]["singles"]["filterCandidates"]],
            ["s18", "s22"],
        )
        overall_body = json.loads(overall.body)
        self.assertNotIn(
            "filterCandidates",
            overall_body["player"]["modes"]["overall"],
        )
        self.assertEqual(
            overall_body["player"]["modes"]["overall"]["difficultyOptions"],
            ["S18", "S22", "D16", "D20"],
        )
        selected_body = json.loads(selected.body)
        self.assertEqual(
            [row["chartId"] for row in selected_body["player"]["modes"]["overall"]["filterCandidates"]],
            ["s18"],
        )
        self.assertEqual(unsupported.status_code, 400)


if __name__ == "__main__":
    unittest.main()
