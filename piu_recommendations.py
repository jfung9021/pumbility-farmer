"""Phoenix 2 chart estimates and player-specific recommendations."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import pandas as pd

from pumbility_contract import (
    COMBINED_TIER_SCHEMA_VERSION,
    PHOENIX2_MINIMUM_ANALYSIS_SCORES,
    RECOMMENDATION_SCHEMA_VERSION,
    combined_tier_blob_path,
    TIER_CONTRACT,
    TIER_MIX,
    recommendation_blob_path,
    recommendation_generation_key,
    scoring_method_identity,
)

from piu_misgrade_analyzer import (
    AnalysisConfig,
    DIFFICULTY_DELTA_SCALE,
    EFFECT_BANDS,
    MIN_TARGET_LEVEL,
    MODE_LABELS,
    MODE_TYPES,
    RELATIVE_GROUPS,
    SCRIPT_VERSION,
    _fit_level_calibration,
    apply_within_level_difficulty,
)
from phoenix2_pumbility import (
    GRADE_BANDS,
    PLATE_CODES,
    grade_for_score,
    normalize_plate,
    phoenix2_coop_rating,
    phoenix2_pumbility,
    skill_rating_for_pumbility,
)
from general_pumbility import GeneralPumbilityModel
from recommendation_ranking import RANKING_METHOD, rank_recommendations
from tier_difficulty import build_tier_metrics, tier_metric_method
from player_skill_ratings import (
    cleared_chart_ids_by_player, clearing_ratings_by_player_mode,
)


RECOMMENDATION_STORAGE_SCHEMA_VERSION = 2
RECOMMENDATION_SHARD_SIZE = 10
RECOMMENDATION_RADIUS = 1.0
WHAT_IF_LEVEL_RADIUS = 1
CANDIDATE_OFFICIAL_LEVEL_RADIUS = 2
BASELINE_START_RANK = 11
BASELINE_END_RANK = 30
PROJECTION_RATING_START_RANK = BASELINE_START_RANK
PROJECTION_RATING_END_RANK = BASELINE_END_RANK
PROJECTION_RATING_SCORE_THRESHOLD = PROJECTION_RATING_END_RANK
TOP_PUMBILITY_COUNT = 50
TOP_RECOMMENDATION_COUNT = 50
MAX_RAW_SCORE = 1_000_000
COOP_SCORE_PROJECTION_MODEL_NAME = "estimated-difficulty-master-grade-ladder-v6"
COOP_SCORE_QUANTILE = 0.75
COOP_DIFFICULTY_MODEL_NAME = "conditional-q75-player-adjusted-log-miss-v5"
COOP_DIFFICULTY_REFERENCE_PERCENTILE = 0.50
COOP_ABILITY_SCORE_COUNT = 20
COOP_DIFFICULTY_EASIEST = 10
COOP_DIFFICULTY_MEDIAN = 16
COOP_DIFFICULTY_HARDEST = 24.9
COOP_MASTER_TITLE_RATING = 16_000.0
COOP_GOAL_PLATE = "Fair Game"
# This table is intentionally catalog-invariant. Adding or removing charts must
# never rebalance goal grades for an existing whole-number difficulty folder.
COOP_GOAL_GRADE_BY_DIFFICULTY = {
    10: "SSS+",
    11: "SSS+",
    12: "SSS",
    13: "SS",
    14: "S",
    15: "S",
    16: "S",
    17: "AAA",
    18: "AAA",
    19: "AA+",
    20: "AA+",
    21: "AA+",
    22: "A",
    23: "A",
    24: "A",
}
# Retained as a compact representation for existing analysis metadata.
COOP_GOAL_GRADE_BANDS = (
    (11, "SSS+"),
    (12, "SSS"),
    (13, "SS"),
    (16, "S"),
    (18, "AAA"),
    (21, "AA+"),
    (24, "A"),
)
COOP_GOAL_SCORE_BY_GRADE = {
    grade: int(score) for score, grade, _ in GRADE_BANDS
}
PLAYER_KEY_NAMESPACE = "pumbility-farmer-recommendations-v1"
ABILITY_HALF_WEIGHT_DISTANCE = 1.0
RECOMMENDATION_CHART_FIELDS = (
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
    "bpmFocal",
    "songType",
    "estimatedDifficulty",
    "difficultyModelContinuous",
    "difficultyModelSignal",
    "difficultyDelta",
    "difficultyCi95Low",
    "difficultyCi95High",
    "nContributors",
    "evidenceStatus",
    "percentileScore",
    "percentileGrade",
    "percentilePlate",
    "percentilePlateCode",
    "percentileSupportCount",
)
TOP_SCORE_CHART_FIELDS = tuple(
    field
    for field in RECOMMENDATION_CHART_FIELDS
    if field
    not in {
        "difficultyModelContinuous",
        "difficultyModelSignal",
        "percentileScore",
        "percentileGrade",
        "percentilePlate",
        "percentilePlateCode",
        "percentileSupportCount",
    }
)


def _weighted_quantile(
    values: np.ndarray,
    weights: np.ndarray,
    quantile: float,
) -> float:
    """Return the lowest value whose positive cumulative weight reaches q."""
    values = np.asarray(values, dtype=float)
    weights = np.asarray(weights, dtype=float)
    valid = np.isfinite(values) & np.isfinite(weights) & (weights > 0)
    values = values[valid]
    weights = weights[valid]
    if not len(values):
        return math.nan
    order = np.argsort(values, kind="mergesort")
    values = values[order]
    weights = weights[order]
    threshold = min(1.0, max(0.0, float(quantile))) * float(weights.sum())
    index = int(np.searchsorted(np.cumsum(weights), threshold, side="left"))
    return float(values[min(index, len(values) - 1)])


def _weighted_robust_location(values: np.ndarray, weights: np.ndarray) -> float:
    """Return the existing Huber-style location with weighted pooling."""
    values = np.asarray(values, dtype=float)
    weights = np.asarray(weights, dtype=float)
    valid = np.isfinite(values) & np.isfinite(weights) & (weights > 0)
    values = values[valid]
    weights = weights[valid]
    if not len(values):
        return math.nan
    if len(values) < 3:
        return float(np.average(values, weights=weights))
    median = _weighted_quantile(values, weights, 0.5)
    mad = _weighted_quantile(np.abs(values - median), weights, 0.5)
    if not math.isfinite(mad) or mad <= 0:
        return float(np.average(values, weights=weights))
    limit = 2.5 * 1.4826 * mad
    return float(np.average(np.clip(values, median - limit, median + limit), weights=weights))


def _effective_sample_size(weights: np.ndarray) -> float:
    weights = np.asarray(weights, dtype=float)
    weights = weights[np.isfinite(weights) & (weights > 0)]
    if not len(weights):
        return 0.0
    weight_sum = float(weights.sum())
    square_sum = float(np.dot(weights, weights))
    return weight_sum * weight_sum / square_sum if square_sum > 0 else 0.0


def _ability_weight_from_distance(distance: object) -> float | np.ndarray:
    """Return inverse-square ability weights with a one-level half-weight point."""
    distances = np.asarray(distance, dtype=float)
    scaled = np.abs(distances) / ABILITY_HALF_WEIGHT_DISTANCE
    weights = np.where(
        np.isfinite(scaled),
        1.0 / (1.0 + scaled * scaled),
        1.0,
    )
    return float(weights) if weights.ndim == 0 else weights


def _observation_weight(player_ability: object, level: int) -> float:
    try:
        ability = float(player_ability)
    except (TypeError, ValueError):
        ability = math.nan
    ability_weight = float(
        _ability_weight_from_distance(ability - (float(level) + 0.5))
    )
    return ability_weight

def public_player_key(player_id: object) -> str:
    value = f"{PLAYER_KEY_NAMESPACE}:{player_id}".encode("utf-8")
    return hashlib.sha256(value).hexdigest()[:20]


def _mode_key(chart_type: str) -> str:
    return "singles" if chart_type == "Single" else "doubles"


def _folder(chart_type: str, level: int) -> str:
    return f"{'S' if chart_type == 'Single' else 'D'}{level}"


def _clean_snapshot_dataframes(
    charts: pd.DataFrame,
    scores: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    required_charts = {"id", "songName", "type", "level"}
    required_scores = {"playerId", "chartId", "pumbility", "isBroken"}
    if charts.empty or not required_charts.issubset(charts.columns):
        raise ValueError("A recommendation snapshot has an invalid chart catalog.")
    if not required_scores.issubset(scores.columns):
        raise ValueError("A recommendation snapshot has no usable score rows.")

    if any("mix" in frame and frame["mix"].dropna().ne("Phoenix2").any() for frame in (charts, scores)):
        raise ValueError("Conflicting mix in Phoenix 2 recommendation data.")
    charts = charts.copy().rename(columns={"id": "chartId"})
    charts["chartId"] = charts["chartId"].astype(str)
    charts["level"] = pd.to_numeric(charts["level"], errors="coerce")
    charts = charts[
        charts["type"].isin(MODE_TYPES)
        & charts["level"].notna()
        & (charts["level"] > 0)
    ].copy()
    charts["level"] = charts["level"].astype(int)
    charts = charts.sort_values("chartId", kind="mergesort").drop_duplicates(
        "chartId", keep="last"
    )

    scores = scores.copy()
    scores["playerId"] = scores["playerId"].astype(str)
    scores["chartId"] = scores["chartId"].astype(str)
    scores["pumbility"] = pd.to_numeric(scores["pumbility"], errors="coerce")
    if "score" not in scores.columns:
        scores["score"] = np.nan
    scores["score"] = pd.to_numeric(scores["score"], errors="coerce")
    if "recordedAt" not in scores.columns:
        scores["recordedAt"] = ""
    scores["isBroken"] = scores["isBroken"].fillna(False).astype(bool)
    scores = scores[
        scores["pumbility"].notna()
        & (scores["pumbility"] > 0)
        & (~scores["isBroken"])
    ].copy()
    scores = scores.sort_values(
        ["playerId", "chartId", "pumbility", "score", "recordedAt"],
        ascending=[True, True, False, False, False],
        kind="mergesort",
    ).drop_duplicates(["playerId", "chartId"], keep="first")
    return charts, scores


def _clean_snapshot_frames(
    snapshot: Mapping[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    if snapshot.get("mix", "Phoenix2") != "Phoenix2":
        raise ValueError("Expected a Phoenix 2 recommendation snapshot.")
    raw_scores = snapshot.get("scores")
    scores = (
        pd.DataFrame(columns=["playerId", "chartId", "pumbility", "isBroken"])
        if raw_scores == []
        else pd.DataFrame(raw_scores or [])
    )
    return _clean_snapshot_dataframes(pd.DataFrame(snapshot.get("charts", [])), scores)


def _retain_player_modes_with_minimum_scores(
    charts: pd.DataFrame,
    scores: pd.DataFrame,
    minimum_score_count: int,
) -> pd.DataFrame:
    """Keep S/D score rows only for player modes meeting an evidence minimum."""
    if scores.empty:
        return scores.copy()
    chart_types = dict(zip(charts["chartId"].astype(str), charts["type"]))
    eligible = scores.copy()
    eligible["_analysisMode"] = eligible["chartId"].astype(str).map(chart_types)
    eligible = eligible[eligible["_analysisMode"].isin(MODE_TYPES)].copy()
    counts = eligible.groupby(
        ["playerId", "_analysisMode"], sort=False
    )["chartId"].transform("size")
    return eligible.loc[counts >= int(minimum_score_count)].drop(
        columns="_analysisMode"
    )


def _chart_contributions(
    charts: pd.DataFrame,
    scores: pd.DataFrame,
    *,
    contribution_fraction: float = 0.20,
) -> tuple[pd.DataFrame, dict[str, float]]:
    """Compute independent mode residuals from the current catalog."""
    minimum_score_count = PHOENIX2_MINIMUM_ANALYSIS_SCORES
    if charts.empty or scores.empty:
        columns = [
            "playerId",
            "chartId",
            "mode",
            "normalizedResidual",
            "chartType",
            "chartLevel",
            "sourceSlope",
            "score",
            "plate",
        ]
        return pd.DataFrame(columns=columns), {}
    merged = scores.merge(
        charts[["chartId", "type", "level"]],
        on="chartId",
        how="inner",
        validate="many_to_one",
    )
    frames: list[pd.DataFrame] = []
    slopes: dict[str, float] = {}
    for chart_type in MODE_TYPES:
        mode = merged[merged["type"] == chart_type].copy()
        if mode.empty:
            continue
        counts = mode.groupby("playerId", sort=False).size()
        eligible_ids = counts[counts >= int(minimum_score_count)].index
        mode = mode[mode["playerId"].isin(eligible_ids)].copy()
        if mode.empty:
            continue
        mode = mode.sort_values(
            ["playerId", "pumbility", "score", "chartId"],
            ascending=[True, False, False, True],
            kind="mergesort",
        )
        mode["playerRank"] = mode.groupby("playerId", sort=False).cumcount() + 1
        counts = mode.groupby("playerId", sort=False).size()
        baseline_rows = mode[
            mode["playerRank"].between(BASELINE_START_RANK, BASELINE_END_RANK)
        ]
        baselines = baseline_rows.groupby("playerId", sort=False)["pumbility"].agg(
            baselinePumbility="mean", baselineCount="count"
        )
        baselines["validScoreCount"] = baselines.index.map(counts)
        baselines = baselines[
            (baselines["baselineCount"] == BASELINE_END_RANK - BASELINE_START_RANK + 1)
            & (baselines["validScoreCount"] >= int(minimum_score_count))
            & (baselines["baselinePumbility"] > 0)
        ]
        if baselines.empty:
            continue

        try:
            slope, _ = _fit_level_calibration(mode)
        except ValueError:
            continue
        slopes[_mode_key(chart_type)] = slope

        eligible = mode[mode["playerId"].isin(baselines.index)].copy()
        eligible["validScoreCount"] = eligible["playerId"].map(counts).astype(int)
        eligible["rankLimit"] = np.ceil(
            eligible["validScoreCount"] * contribution_fraction
        ).astype(int)
        eligible["recordedAtTimestamp"] = pd.to_datetime(
            eligible["recordedAt"], errors="coerce", utc=True
        )
        eligible["recencyRank"] = pd.Series(pd.NA, index=eligible.index, dtype="Int64")
        dated = eligible[eligible["recordedAtTimestamp"].notna()].sort_values(
            ["playerId", "recordedAtTimestamp", "pumbility", "score", "chartId"],
            ascending=[True, False, False, False, True],
            kind="mergesort",
        )
        eligible.loc[dated.index, "recencyRank"] = pd.array(
            dated.groupby("playerId", sort=False).cumcount() + 1, dtype="Int64"
        )
        window = (
            (eligible["playerRank"] <= eligible["rankLimit"])
            | (
                eligible["recencyRank"].notna()
                & (eligible["recencyRank"] <= eligible["rankLimit"])
            )
        )
        union_count = window.groupby(eligible["playerId"], sort=False).transform("sum")
        selected = np.where(
            union_count < 100,
            eligible["playerRank"] <= 100,
            window,
        )
        contribution = eligible[selected].copy()
        contribution["baselinePumbility"] = contribution["playerId"].map(
            baselines["baselinePumbility"]
        )
        contribution["normalizedResidual"] = (
            contribution["pumbility"] - contribution["baselinePumbility"]
        ) / slope
        contribution["mode"] = MODE_LABELS[chart_type]
        contribution["chartType"] = chart_type
        contribution["chartLevel"] = contribution["level"].astype(int)
        contribution["sourceSlope"] = slope
        if "plate" not in contribution.columns:
            contribution["plate"] = None
        frames.append(
            contribution[
                [
                    "playerId",
                    "chartId",
                    "mode",
                    "normalizedResidual",
                    "chartType",
                    "chartLevel",
                    "sourceSlope",
                    "score",
                    "plate",
                ]
            ]
        )
    columns = [
        "playerId",
        "chartId",
        "mode",
        "normalizedResidual",
        "chartType",
        "chartLevel",
        "sourceSlope",
        "score",
        "plate",
    ]
    return (
        pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=columns),
        slopes,
    )


def _attach_contribution_weights(
    contributions: pd.DataFrame,
    phoenix2_scores: pd.DataFrame,
    phoenix2_catalog: pd.DataFrame,
) -> pd.DataFrame:
    """Weight observations using the leave-one-chart-out mode rating."""
    weighted = contributions.copy()
    if weighted.empty:
        weighted["playerAbility"] = pd.Series(dtype=float)
        weighted["abilityWeight"] = pd.Series(dtype=float)
        weighted["observationWeight"] = pd.Series(dtype=float)
        return weighted

    frame = phoenix2_scores.merge(
        phoenix2_catalog[["chartId", "type"]],
        on="chartId",
        how="inner",
        validate="many_to_one",
    )
    lookups = {
        (str(player_id), str(chart_type)): _rating_lookup(group, str(chart_type))
        for (player_id, chart_type), group in frame.groupby(["playerId", "type"], sort=False)
    }

    abilities: list[float | None] = []
    for row in weighted[
        ["playerId", "chartType", "chartId"]
    ].itertuples(index=False):
        full, leave_one_out = lookups.get(
            (str(row.playerId), str(row.chartType)),
            (None, {}),
        )
        abilities.append(leave_one_out.get(str(row.chartId), full))
    weighted["playerAbility"] = pd.to_numeric(
        pd.Series(abilities, index=weighted.index), errors="coerce"
    )
    weighted["abilityWeight"] = _ability_weight_from_distance(
        weighted["playerAbility"].to_numpy(dtype=float)
        - (weighted["chartLevel"].to_numpy(dtype=float) + 0.5)
    )
    weighted["observationWeight"] = weighted["abilityWeight"]
    return weighted


def _weighted_residual_statistics(
    values: np.ndarray,
    weights: np.ndarray,
) -> dict[str, float]:
    values = np.asarray(values, dtype=float)
    weights = np.asarray(weights, dtype=float)
    valid = np.isfinite(values) & np.isfinite(weights) & (weights > 0)
    values = values[valid]
    weights = weights[valid]
    if not len(values):
        return {
            "mean": math.nan,
            "location": math.nan,
            "median": math.nan,
            "std": math.nan,
            "ciLow": math.nan,
            "ciHigh": math.nan,
            "effectiveSupport": 0.0,
        }
    mean = float(np.average(values, weights=weights))
    location = _weighted_robust_location(values, weights)
    effective_support = _effective_sample_size(weights)
    weight_sum = float(weights.sum())
    variance_denominator = weight_sum - float(np.dot(weights, weights)) / weight_sum
    variance = (
        float(np.dot(weights, (values - mean) ** 2) / variance_denominator)
        if variance_denominator > 0
        else 0.0
    )
    std = math.sqrt(max(0.0, variance))
    margin = (
        1.96 * std / math.sqrt(effective_support)
        if effective_support > 1.0
        else 0.0
    )
    return {
        "mean": mean,
        "location": location,
        "median": _weighted_quantile(values, weights, 0.5),
        "std": std,
        "ciLow": location - margin,
        "ciHigh": location + margin,
        "effectiveSupport": effective_support,
    }


def what_if_levels(level: int) -> list[int]:
    """Return the bounded alternative official levels shown for one chart."""
    current = int(level)
    return [
        candidate
        for candidate in range(
            max(MIN_TARGET_LEVEL, current - WHAT_IF_LEVEL_RADIUS),
            current + WHAT_IF_LEVEL_RADIUS + 1,
        )
        if candidate != current
    ]


def _what_if_residual_shift(
    observation: Mapping[str, Any],
    target_level: int,
) -> float:
    """Revalue one selected contribution while leaving its baseline frozen."""
    current_level = int(observation["chartLevel"])
    level_delta = float(target_level - current_level)
    grade = grade_for_score(observation.get("score"))
    plate = normalize_plate(observation.get("plate"))
    slope = float(observation.get("sourceSlope") or math.nan)
    chart_type = str(observation.get("chartType") or "")
    if (
        grade is None
        or plate is None
        or chart_type not in MODE_TYPES
        or not math.isfinite(slope)
        or slope <= 0
    ):
        # The contribution is already normalized into level units. Retaining the
        # empirical one-level shift keeps the selected evidence set intact when
        # a historical Phoenix 2 row lacks its plate.
        return level_delta

    current_pumbility = phoenix2_pumbility(
        chart_type,
        current_level,
        grade,
        plate,
    )
    target_pumbility = phoenix2_pumbility(
        chart_type,
        target_level,
        grade,
        plate,
    )
    return (target_pumbility - current_pumbility) / slope


def build_chart_what_if_estimates(
    result: pd.DataFrame,
    observations: pd.DataFrame,
) -> pd.Series:
    """Calculate chart-only estimates against frozen target-folder references."""
    folder_models: dict[int, tuple[float, float]] = {}
    for level, group in result.groupby("level", sort=False):
        reference = pd.to_numeric(
            group["levelReferenceResidualPb"], errors="coerce"
        ).dropna()
        compression = pd.to_numeric(
            group["folderRangeCompression"], errors="coerce"
        ).dropna()
        if reference.empty or compression.empty:
            continue
        reference_value = float(reference.iloc[0])
        compression_value = float(compression.iloc[0])
        if math.isfinite(reference_value) and math.isfinite(compression_value):
            folder_models[int(level)] = (reference_value, compression_value)

    observations_by_chart = {
        str(chart_id): group.to_dict(orient="records")
        for chart_id, group in observations.groupby("chartId", sort=False)
    }
    estimates: list[list[dict[str, Any]]] = []
    for row in result.to_dict(orient="records"):
        current_level = int(row["level"])
        chart_observations = observations_by_chart.get(str(row["chartId"]), [])
        frozen_reliability = float(row.get("reliabilityWeight") or math.nan)
        shrinkage_k = float(row.get("shrinkageK") or math.nan)
        chart_estimates: list[dict[str, Any]] = []
        for target_level in what_if_levels(current_level):
            estimated_difficulty: float | None = None
            folder_model = folder_models.get(target_level)
            if chart_observations and folder_model:
                hypothetical_residuals = np.asarray(
                    [
                        float(observation["normalizedResidual"])
                        + _what_if_residual_shift(observation, target_level)
                        for observation in chart_observations
                    ],
                    dtype=float,
                )
                hypothetical_weights = np.asarray(
                    [
                        _observation_weight(
                            observation.get("playerAbility"),
                            target_level,
                        )
                        for observation in chart_observations
                    ],
                    dtype=float,
                )
                chart_location = _weighted_robust_location(
                    hypothetical_residuals, hypothetical_weights
                )
                effective_support = _effective_sample_size(hypothetical_weights)
                reliability = (
                    effective_support / (effective_support + shrinkage_k)
                    if math.isfinite(shrinkage_k) and shrinkage_k > 0
                    else frozen_reliability
                )
                reference, compression = folder_model
                estimate = (
                    target_level
                    + 0.5
                    - DIFFICULTY_DELTA_SCALE
                    * reliability
                    * (chart_location - reference)
                    * compression
                )
                if math.isfinite(estimate):
                    estimated_difficulty = round(float(estimate), 6)
            chart_estimates.append(
                {
                    "level": target_level,
                    "estimatedDifficulty": estimated_difficulty,
                }
            )
        estimates.append(chart_estimates)
    return pd.Series(estimates, index=result.index, dtype=object)


def _round_half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _truncate_estimated_difficulty(value: float) -> int:
    """Truncate a non-negative continuous estimate without floating-point drift."""
    return math.trunc(float(value) + 1e-9)


def coop_master_goal_for_estimated_difficulty(
    estimated_difficulty: object,
) -> tuple[int, str, str] | None:
    """Return the catalog-invariant fixed-plate goal for a Co-op folder."""
    if isinstance(estimated_difficulty, bool):
        return None
    try:
        value = float(estimated_difficulty)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value):
        return None
    difficulty = _round_half_up(Decimal(str(value)))
    grade = COOP_GOAL_GRADE_BY_DIFFICULTY.get(difficulty)
    if grade is None:
        return None
    return COOP_GOAL_SCORE_BY_GRADE[grade], grade, COOP_GOAL_PLATE


def _coop_catalog_rows(
    phoenix2_snapshot: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Return the authoritative 2x-5x Phoenix 2 Co-op catalog."""
    by_id: dict[str, dict[str, Any]] = {}
    for raw in phoenix2_snapshot.get("charts", []):
        if not isinstance(raw, Mapping) or raw.get("mix", "Phoenix2") != "Phoenix2" or str(raw.get("type")) != "CoOp":
            continue
        chart_id = str(raw.get("id") or "").strip()
        try:
            player_count = int(raw.get("level"))
        except (TypeError, ValueError, OverflowError):
            continue
        if not chart_id or player_count not in {2, 3, 4, 5}:
            continue
        row = dict(raw)
        row.update(
            {
                "chartId": chart_id,
                "type": "CoOp",
                "level": player_count,
                "difficulty": f"{player_count}x",
            }
        )
        row.pop("id", None)
        by_id[chart_id] = row
    return [by_id[chart_id] for chart_id in sorted(by_id)]


def _coop_snapshot_observations(
    snapshot: Mapping[str, Any],
    allowed_chart_ids: set[str],
) -> list[dict[str, Any]]:
    """Clean raw Co-op scores without requiring a positive Pumbility value."""
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for raw in snapshot.get("scores", []):
        if not isinstance(raw, Mapping) or raw.get("mix", "Phoenix2") != "Phoenix2" or bool(raw.get("isBroken", False)):
            continue
        player_id = str(raw.get("playerId") or "").strip()
        chart_id = str(raw.get("chartId") or "").strip()
        if not player_id or chart_id not in allowed_chart_ids:
            continue
        raw_score = raw.get("score")
        if isinstance(raw_score, bool):
            continue
        try:
            score = int(float(raw_score))
        except (TypeError, ValueError, OverflowError):
            continue
        plate = normalize_plate(raw.get("plate"))
        grade = grade_for_score(score)
        if score < 0 or grade is None or plate is None:
            continue
        score = min(score, MAX_RAW_SCORE)
        row = {
            "playerId": player_id,
            "chartId": chart_id,
            "score": score,
            "grade": grade,
            "plate": plate,
            "recordedAt": str(raw.get("recordedAt") or ""),
        }
        key = (player_id, chart_id)
        current = by_key.get(key)
        priority = (
            score,
            phoenix2_coop_rating(grade, plate),
            row["recordedAt"],
        )
        current_priority = (
            (
                int(current["score"]),
                phoenix2_coop_rating(
                    str(current["grade"]), str(current["plate"])
                ),
                str(current["recordedAt"]),
            )
            if current is not None
            else None
        )
        if current_priority is None or priority > current_priority:
            by_key[key] = row
    return [by_key[key] for key in sorted(by_key)]


def build_coop_observations(
    phoenix2_snapshot: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return current Co-op charts and one best score per player and chart."""
    if phoenix2_snapshot.get("mix", "Phoenix2") != "Phoenix2":
        raise ValueError("Expected a Phoenix 2 Co-op snapshot.")
    catalog = _coop_catalog_rows(phoenix2_snapshot)
    chart_ids = {str(row["chartId"]) for row in catalog}
    return catalog, _coop_snapshot_observations(phoenix2_snapshot, chart_ids)


def _coop_player_ability_percentiles(
    snapshot: Mapping[str, Any] | None,
) -> dict[str, float]:
    """Return source-local 0..1 ability percentiles from top-20 S/D PBs."""
    if not snapshot:
        return {}
    try:
        charts, scores = _clean_snapshot_frames(snapshot)
    except ValueError:
        return {}
    return _coop_player_ability_percentiles_from_frames(
        charts,
        scores,
    )


def _coop_player_ability_percentiles_from_frames(
    charts: pd.DataFrame,
    scores: pd.DataFrame,
) -> dict[str, float]:
    """Return co-op ability percentiles from already-cleaned source frames."""
    scored = scores.merge(
        charts[["chartId", "type"]],
        on="chartId",
        how="inner",
        validate="many_to_one",
    )
    if scored.empty:
        return {}
    scored = scored.sort_values(
        ["playerId", "pumbility", "score", "chartId"],
        ascending=[True, False, False, True],
        kind="mergesort",
    )
    scored["abilityRank"] = scored.groupby("playerId", sort=False).cumcount() + 1
    top = scored[scored["abilityRank"] <= COOP_ABILITY_SCORE_COUNT]
    counts = top.groupby("playerId", sort=False).size()
    complete_players = counts[counts == COOP_ABILITY_SCORE_COUNT].index
    means = (
        top[top["playerId"].isin(complete_players)]
        .groupby("playerId", sort=False)["pumbility"]
        .mean()
    )
    if means.empty:
        return {}
    if len(means) == 1:
        return {str(means.index[0]): COOP_DIFFICULTY_REFERENCE_PERCENTILE}
    average_ranks = means.rank(method="average", ascending=True)
    denominator = float(len(means) - 1)
    return {
        str(player_id): float((average_ranks.loc[player_id] - 1.0) / denominator)
        for player_id in sorted(means.index.astype(str))
    }


def _coop_adjusted_difficulty_signals(
    observations: Sequence[Mapping[str, Any]],
    phoenix2_snapshot: Mapping[str, Any],
    *,
    ability_percentiles: Mapping[str, float] | None = None,
) -> tuple[dict[str, float], dict[str, int], dict[str, Any]]:
    """Estimate conditional chart q75s at median ability in Phoenix 2.

    The response is log miss-points so scores near the one-million ceiling retain
    useful separation.  Player ability effects are estimated after
    removing chart means.  The final chart signal is q25 adjusted log-miss,
    which supplies outlier resistance after adjustment and corresponds to q75
    score because the transformation reverses score ordering.  Raw chart scores
    are never trimmed.
    """
    chart_ids = sorted({str(row["chartId"]) for row in observations})
    if not chart_ids:
        return {}, {}, {
            "abilityCoverageObservations": 0,
            "abilityMedianFallbackObservations": 0,
            "difficultyFitObservations": 0,
            "difficultyResidualRefitIterations": 0,
            "abilityCoefficients": [0.0, 0.0, 0.0],
        }

    abilities = (_coop_player_ability_percentiles(phoenix2_snapshot)
                 if ability_percentiles is None else ability_percentiles)
    chart_index = {chart_id: index for index, chart_id in enumerate(chart_ids)}
    response: list[float] = []
    covariates: list[list[float]] = []
    groups: list[int] = []
    coverage_count = 0
    for row in observations:
        ability = abilities.get(str(row["playerId"]))
        has_ability = ability is not None and math.isfinite(float(ability))
        coverage_count += int(has_ability)
        centered = (
            float(ability) - COOP_DIFFICULTY_REFERENCE_PERCENTILE
            if has_ability
            else 0.0
        )
        score = min(MAX_RAW_SCORE, max(0, int(row["score"])))
        response.append(math.log1p(MAX_RAW_SCORE - score))
        covariates.append(
            [
                centered,
                centered * centered,
                centered * centered * centered,
            ]
        )
        groups.append(chart_index[str(row["chartId"])])

    y = np.asarray(response, dtype=float)
    x = np.asarray(covariates, dtype=float)
    group_index = np.asarray(groups, dtype=int)
    def fit_within_chart() -> np.ndarray:
        centered_x: list[np.ndarray] = []
        centered_y: list[np.ndarray] = []
        for group in range(len(chart_ids)):
            selected = group_index == group
            if not np.any(selected):
                continue
            group_x = x[selected]
            group_y = y[selected]
            centered_x.append(group_x - group_x.mean(axis=0))
            centered_y.append(group_y - group_y.mean())
        if not centered_x:
            return np.zeros(x.shape[1], dtype=float)
        design = np.concatenate(centered_x, axis=0)
        target = np.concatenate(centered_y, axis=0)
        if not np.any(np.abs(design) > 0):
            return np.zeros(x.shape[1], dtype=float)
        coefficients, *_ = np.linalg.lstsq(design, target, rcond=None)
        return np.asarray(coefficients, dtype=float)

    coefficients = fit_within_chart()

    # Ability is centered on the median, so its reference contribution is zero.
    adjusted_log_miss = y - x @ coefficients
    signals: dict[str, float] = {}
    model_support: dict[str, int] = {}
    for chart_id, group in chart_index.items():
        selected = group_index == group
        signals[chart_id] = float(
            np.quantile(adjusted_log_miss[selected], 0.25, method="linear")
        )
        model_support[chart_id] = int(np.count_nonzero(selected))

    return signals, model_support, {
        "abilityCoverageObservations": coverage_count,
        "abilityMedianFallbackObservations": int(len(y)) - coverage_count,
        "difficultyFitObservations": int(len(y)),
        "difficultyResidualRefitIterations": 0,
        "abilityCoefficients": [round(float(value), 9) for value in coefficients[:3]],
    }


def _coop_continuous_estimated_difficulties(
    difficulty_signals: Mapping[str, float],
) -> dict[str, float]:
    """Piecewise-scale adjusted signals continuously through 10/16/24.9.

    The two middle observations form a median anchor for even-sized catalogs.
    The rest of the empirical distribution is not quantile-normalized.
    """
    finite_signals = {
        str(chart_id): float(signal)
        for chart_id, signal in difficulty_signals.items()
        if isinstance(signal, (int, float)) and math.isfinite(float(signal))
    }
    if not finite_signals:
        return {}
    ordered = sorted(finite_signals.values())
    easiest_signal = ordered[0]
    hardest_signal = ordered[-1]
    if easiest_signal == hardest_signal:
        return {
            chart_id: float(COOP_DIFFICULTY_MEDIAN)
            for chart_id in finite_signals
        }

    lower_median = ordered[(len(ordered) - 1) // 2]
    upper_median = ordered[len(ordered) // 2]

    def calibrated(signal: float) -> float:
        if signal <= lower_median:
            denominator = lower_median - easiest_signal
            continuous = (
                float(COOP_DIFFICULTY_MEDIAN)
                if denominator <= 0
                else COOP_DIFFICULTY_EASIEST
                + (COOP_DIFFICULTY_MEDIAN - COOP_DIFFICULTY_EASIEST)
                * (signal - easiest_signal)
                / denominator
            )
        elif signal <= upper_median:
            continuous = float(COOP_DIFFICULTY_MEDIAN)
        else:
            denominator = hardest_signal - upper_median
            continuous = (
                float(COOP_DIFFICULTY_MEDIAN)
                if denominator <= 0
                else COOP_DIFFICULTY_MEDIAN
                + (COOP_DIFFICULTY_HARDEST - COOP_DIFFICULTY_MEDIAN)
                * (signal - upper_median)
                / denominator
            )
        return float(
            max(
                COOP_DIFFICULTY_EASIEST,
                min(COOP_DIFFICULTY_HARDEST, continuous),
            )
        )

    return {
        chart_id: calibrated(signal)
        for chart_id, signal in finite_signals.items()
    }


def _coop_estimated_difficulties(
    difficulty_signals: Mapping[str, float],
) -> dict[str, int]:
    """Truncate continuous 10/16/24.9 calibration to whole tier buckets."""
    return {
        chart_id: _truncate_estimated_difficulty(continuous)
        for chart_id, continuous in _coop_continuous_estimated_difficulties(
            difficulty_signals
        ).items()
    }


def build_coop_chart_results(
    phoenix2_snapshot: Mapping[str, Any],
    *,
    ability_percentiles: Mapping[str, float] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build raw q75 projections and independently adjusted tier estimates."""
    catalog, observations = build_coop_observations(phoenix2_snapshot)
    observations_by_chart: dict[str, list[dict[str, Any]]] = {}
    for observation in observations:
        observations_by_chart.setdefault(str(observation["chartId"]), []).append(
            observation
        )

    percentile_rows: dict[str, dict[str, Any]] = {}
    for chart_id, rows in observations_by_chart.items():
        ordered = sorted(
            rows,
            key=lambda row: (
                int(row["score"]),
                phoenix2_coop_rating(str(row["grade"]), str(row["plate"])),
                str(row["playerId"]),
            ),
        )
        index = max(0, math.ceil(COOP_SCORE_QUANTILE * len(ordered)) - 1)
        percentile_rows[chart_id] = ordered[index]
    difficulty_signals, model_support, difficulty_metadata = (
        _coop_adjusted_difficulty_signals(
            observations,
            phoenix2_snapshot,
            ability_percentiles=ability_percentiles,
        )
    )
    continuous_difficulties = _coop_continuous_estimated_difficulties(
        difficulty_signals
    )
    difficulties = {
        chart_id: _truncate_estimated_difficulty(continuous)
        for chart_id, continuous in continuous_difficulties.items()
    }

    ranked_chart_ids = sorted(
        difficulties,
        key=lambda chart_id: (
            continuous_difficulties[chart_id],
            difficulty_signals[chart_id],
            -int(percentile_rows[chart_id]["score"]),
            chart_id,
        ),
    )
    rank_by_id = {
        chart_id: rank for rank, chart_id in enumerate(ranked_chart_ids, start=1)
    }
    output: list[dict[str, Any]] = []
    for chart in catalog:
        chart_id = str(chart["chartId"])
        rows = observations_by_chart.get(chart_id, [])
        percentile = percentile_rows.get(chart_id)
        support = len(rows)
        estimated = difficulties.get(chart_id)
        evidence_status = (
            "Published"
            if support >= 10
            else "Provisional"
            if support >= 5
            else "Insufficient"
            if support > 0
            else "Unrated"
        )
        output.append(
            {
                "mode": "Co-op",
                "modeRank": rank_by_id.get(chart_id),
                "levelRank": rank_by_id.get(chart_id),
                "levelPercentile": (
                    round((rank_by_id[chart_id] - 0.5) / len(ranked_chart_ids), 6)
                    if chart_id in rank_by_id and ranked_chart_ids
                    else None
                ),
                "levelComparisonCharts": len(ranked_chart_ids),
                "folder": chart["difficulty"],
                "relativeGroupRank": None,
                "relativeGroup": None,
                "effectBandRank": None,
                "effectBand": None,
                "songName": chart.get("songName"),
                "difficulty": chart["difficulty"],
                "type": "CoOp",
                "level": int(chart["level"]),
                "chartId": chart_id,
                "imageUrl": chart.get("imageUrl"),
                "noteCount": chart.get("noteCount"),
                "stepArtist": chart.get("stepArtist"),
                "bpmMin": chart.get("bpmMin"),
                "bpmMax": chart.get("bpmMax"),
                **_omit_unavailable_bpm_fields({
                    "bpmFocal": chart.get("bpmFocal"),
                    "songType": chart.get("songType"),
                }),
                **({"originalMix": chart["originalMix"]} if "originalMix" in chart else {}),
                "estimatedDifficulty": estimated,
                "difficultyModelContinuous": (
                    round(float(continuous_difficulties[chart_id]), 6)
                    if chart_id in continuous_difficulties
                    else None
                ),
                "difficultyModelSignal": (
                    round(float(difficulty_signals[chart_id]), 9)
                    if chart_id in difficulty_signals
                    else None
                ),
                "difficultyModelSupportCount": int(
                    model_support.get(chart_id, 0)
                ),
                "whatIfEstimates": None,
                "averageDifficulty": None,
                "difficultyDelta": None,
                "folderMeasuredCharts": None,
                "folderRangeCompression": None,
                "difficultyDeltaCi95Low": None,
                "difficultyDeltaCi95High": None,
                "difficultyCi95Low": None,
                "difficultyCi95High": None,
                "pumbilityPerLevel": None,
                "nContributors": support,
                "nPlayersScored": support,
                "evidenceStatus": evidence_status,
                "percentileScore": (
                    int(percentile["score"]) if percentile is not None else None
                ),
                "percentileGrade": (
                    str(percentile["grade"]) if percentile is not None else None
                ),
                "percentilePlate": (
                    str(percentile["plate"]) if percentile is not None else None
                ),
                "percentilePlateCode": (
                    PLATE_CODES[str(percentile["plate"])]
                    if percentile is not None
                    else None
                ),
                "percentileSupportCount": support,
            }
        )
    output.sort(
        key=lambda chart: (
            chart.get("estimatedDifficulty") is None,
            int(chart.get("estimatedDifficulty") or 0),
            str(chart.get("songName") or "").casefold(),
            str(chart["chartId"]),
        )
    )
    metadata = {
        "eligiblePlayers": len({str(row["playerId"]) for row in observations}),
        "sourceObservations": len(observations),
        "catalogCharts": len(catalog),
        "measuredCharts": len(percentile_rows),
        "difficultyModel": COOP_DIFFICULTY_MODEL_NAME,
        "difficultyTransform": "log1p(1,000,000 - score)",
        "difficultyConditionalQuantile": COOP_SCORE_QUANTILE,
        "difficultyReferenceAbilityPercentile": COOP_DIFFICULTY_REFERENCE_PERCENTILE,
        "difficultyCalibrationAnchors": {
            "easiest": COOP_DIFFICULTY_EASIEST,
            "median": COOP_DIFFICULTY_MEDIAN,
            "hardest": COOP_DIFFICULTY_HARDEST,
        },
        **difficulty_metadata,
    }
    return output, metadata


def _clearers_by_chart(snapshot: Mapping[str, Any]) -> dict[str, set[str]]:
    """Count unique successful players before applying scoring filters."""
    clearers: dict[str, set[str]] = {}
    for player, chart_ids in cleared_chart_ids_by_player(snapshot).items():
        for chart_id in chart_ids:
            clearers.setdefault(chart_id, set()).add(player)
    return clearers


def build_combined_chart_results(
    phoenix2_snapshot: Mapping[str, Any],
    *,
    bootstrap_samples: int = 0,
) -> tuple[list[dict[str, Any]], dict[str, float], dict[str, Any]]:
    """Build Singles, Doubles and Co-op estimates from the Phoenix 2 snapshot."""
    del bootstrap_samples  # Normal-approximation intervals keep full refreshes bounded.
    catalog, scores = _clean_snapshot_frames(phoenix2_snapshot)
    clearers = _clearers_by_chart(phoenix2_snapshot)
    player_mode_clearing_skills = clearing_ratings_by_player_mode(
        clearers, phoenix2_snapshot.get("charts", []),
    )
    coop_records, coop_metadata = build_coop_chart_results(
        phoenix2_snapshot,
        ability_percentiles=_coop_player_ability_percentiles_from_frames(catalog, scores),
    )
    eligible = _retain_player_modes_with_minimum_scores(
        catalog, scores, PHOENIX2_MINIMUM_ANALYSIS_SCORES,
    )
    combined, phoenix2_slopes = _chart_contributions(catalog, eligible)
    combined = _attach_contribution_weights(combined, eligible, catalog)
    rows: list[pd.DataFrame] = []
    config = AnalysisConfig(
        mix="phoenix2",
        min_contributors=5,
        published_contributors=10,
        bootstrap_samples=0,
    )
    mode_metadata = {}
    for chart_type in MODE_TYPES:
        observed = combined[combined["mode"] == MODE_LABELS[chart_type]]
        mode_metadata[_mode_key(chart_type)] = {
            "eligiblePlayers": int(observed["playerId"].nunique()),
            "sourceObservations": len(observed),
        }
    for chart_type in MODE_TYPES:
        mode_name = MODE_LABELS[chart_type]
        mode_key = _mode_key(chart_type)
        mode_catalog = catalog[catalog["type"] == chart_type].copy()
        mode_observations = combined[combined["mode"] == mode_name]
        if mode_catalog.empty:
            continue
        mode_catalog["folder"] = [_folder(chart_type, int(level)) for level in mode_catalog["level"]]
        stat_rows: list[dict[str, Any]] = []
        for chart_id, group in mode_observations.groupby("chartId", sort=False):
            values = group["normalizedResidual"].to_numpy(dtype=float)
            weights = group["observationWeight"].to_numpy(dtype=float)
            statistics = _weighted_residual_statistics(values, weights)
            stat_rows.append(
                {
                    "chartId": str(chart_id),
                    "nContributors": int(group["playerId"].nunique()),
                    "nPlayersScored": int(group["playerId"].nunique()),
                    "effectiveContributors": statistics["effectiveSupport"],
                    "meanResidualPb": statistics["mean"],
                    "chartResidualPb": statistics["location"],
                    "medianResidualPb": statistics["median"],
                    "residualStdPb": statistics["std"],
                    "residualCi95LowPb": statistics["ciLow"],
                    "residualCi95HighPb": statistics["ciHigh"],
                    "meanContributorBaselinePb": 0.0,
                }
            )
        stats = pd.DataFrame(stat_rows)
        if stats.empty:
            stats = pd.DataFrame(
                columns=[
                    "chartId",
                    "nContributors",
                    "nPlayersScored",
                    "effectiveContributors",
                    "meanResidualPb",
                    "chartResidualPb",
                    "medianResidualPb",
                    "residualStdPb",
                    "residualCi95LowPb",
                    "residualCi95HighPb",
                    "meanContributorBaselinePb",
                ]
            )
        result = mode_catalog.merge(stats, on="chartId", how="left")
        result["mode"] = mode_name
        result["effectiveContributors"] = result["effectiveContributors"].fillna(0.0)
        for column in (
            "nContributors",
            "nPlayersScored",
        ):
            result[column] = result[column].fillna(0).astype(int)
        result["contributionAppearanceRate"] = np.where(
            result["nPlayersScored"] > 0,
            result["nContributors"] / result["nPlayersScored"],
            np.nan,
        )
        result["evidenceStatus"] = np.select(
            [
                result["nContributors"] >= config.published_contributors,
                result["nContributors"] >= config.min_contributors,
                result["nContributors"] > 0,
            ],
            ["Published", "Provisional", "Insufficient"],
            default="Unrated",
        )
        result = apply_within_level_difficulty(
            result,
            1.0,
            config,
            compress_large_folders=False,
        )
        result["whatIfEstimates"] = build_chart_what_if_estimates(
            result,
            mode_observations,
        )
        rows.append(result)

    if not rows:
        raise ValueError("The Phoenix 2 recommendation catalog had no Single or Double charts.")
    output = pd.concat(rows, ignore_index=True)
    output["tierMetrics"], folder_references = build_tier_metrics(
        output.to_dict(orient="records"), clearers, player_mode_clearing_skills
    )
    del clearers, player_mode_clearing_skills
    keep = [
        "mode",
        "modeRank",
        "levelRank",
        "levelPercentile",
        "levelComparisonCharts",
        "folder",
        "relativeGroupRank",
        "relativeGroup",
        "effectBandRank",
        "effectBand",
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
    "bpmFocal",
    "songType",
        "estimatedDifficulty",
        "whatIfEstimates",
        "tierMetrics",
        "averageDifficulty",
        "difficultyDelta",
        "folderMeasuredCharts",
        "folderRangeCompression",
        "difficultyDeltaCi95Low",
        "difficultyDeltaCi95High",
        "difficultyCi95Low",
        "difficultyCi95High",
        "pumbilityPerLevel",
        "nContributors",
        "nPlayersScored",
        "evidenceStatus",
    ]
    if "originalMix" in output.columns:
        keep.append("originalMix")
    for column in keep:
        if column not in output.columns:
            output[column] = pd.NA
    records = json.loads(output[keep].to_json(orient="records", double_precision=6))
    for row in records:
        if row.get("originalMix") is None:
            row.pop("originalMix", None)
    records.extend(coop_records)
    metadata = {
        "tierMetrics": tier_metric_method(folder_references),
        "modes": {**mode_metadata, "coop": coop_metadata},
        "sourceObservations": int(len(combined)),
        "coopSourceObservations": coop_metadata["sourceObservations"],
    }
    metadata["scoring"] = scoring_method_identity()
    return records, phoenix2_slopes, metadata


def build_scoring_tier_results(
    phoenix2_snapshot: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Use the same scoring estimator for tiers and recommendations."""
    records, _, metadata = build_combined_chart_results(phoenix2_snapshot)
    return records, metadata


def build_combined_tier_payload(
    combined_charts: Sequence[Mapping[str, Any]],
    metadata: Mapping[str, Any],
    *,
    generated_at_utc: str | None = None,
) -> dict[str, Any]:
    """Build the public scoring, clearing, and Pumbility tier-list payload."""
    generated_at = generated_at_utc or datetime.now(timezone.utc).isoformat().replace(
        "+00:00", "Z"
    )
    records = [
        dict(chart)
        for chart in combined_charts
        if chart.get("type") == "CoOp"
        or int(chart.get("level") or 0) >= MIN_TARGET_LEVEL
    ]
    records.sort(
        key=lambda chart: (
            {"Single": 0, "Double": 1, "CoOp": 2}.get(
                str(chart.get("type")), 3
            ),
            (
                float(chart["estimatedDifficulty"])
                if chart.get("type") == "CoOp"
                and isinstance(chart.get("estimatedDifficulty"), (int, float))
                and math.isfinite(float(chart["estimatedDifficulty"]))
                else float(chart["difficultyDelta"])
                if isinstance(chart.get("difficultyDelta"), (int, float))
                and math.isfinite(float(chart["difficultyDelta"]))
                else math.inf
            ),
            str(chart.get("songName") or "").casefold(),
            str(chart.get("chartId") or ""),
        )
    )
    chart_frame = pd.DataFrame(records)
    modes: dict[str, Any] = {}
    metadata_modes = metadata.get("modes", {})
    for chart_type in MODE_TYPES:
        mode_key = _mode_key(chart_type)
        subset = chart_frame[chart_frame["type"] == chart_type].copy()
        measured = subset[subset["difficultyDelta"].notna()]
        folders: dict[str, Any] = {}
        for folder in sorted(
            subset["folder"].dropna().unique(), key=lambda value: int(str(value)[1:])
        ):
            folder_subset = subset[subset["folder"] == folder]
            contributors = folder_subset.loc[
                folder_subset["nContributors"] > 0, "nContributors"
            ]
            folders[str(folder)] = {
                "catalogCharts": int(len(folder_subset)),
                "measuredCharts": int(folder_subset["difficultyDelta"].notna().sum()),
                "publishedCharts": int(
                    (folder_subset["evidenceStatus"] == "Published").sum()
                ),
                "medianContributors": (
                    float(contributors.median()) if not contributors.empty else None
                ),
                "rangeCompression": float(
                    folder_subset["folderRangeCompression"].iloc[0]
                ),
                "overratedCharts": int(
                    (folder_subset["effectBandRank"] == 1).sum()
                ),
                "underratedCharts": int(
                    (folder_subset["effectBandRank"] == 7).sum()
                ),
            }
        mode_meta = metadata_modes.get(mode_key, {})
        modes[mode_key] = {
            "eligiblePlayers": int(mode_meta.get("eligiblePlayers", 0)),
            "catalogCharts": int(len(subset)),
            "measuredCharts": int(len(measured)),
            "publishedCharts": int((subset["evidenceStatus"] == "Published").sum()),
            "pumbilityPerLevel": 1.0 if not measured.empty else None,
            "calibration": {
                "method": "mode-normalized residuals in level units",
                "slope": 1.0,
            },
            "shrinkage": {
                "method": "mode-wide empirical Bayes variance ratio",
            },
            "sourceObservations": int(mode_meta.get("sourceObservations", 0)),
            "folders": folders,
        }

    coop_subset = chart_frame[chart_frame["type"] == "CoOp"].copy()
    coop_measured = coop_subset[coop_subset["estimatedDifficulty"].notna()]
    coop_meta = metadata_modes.get("coop", {})
    coop_folders: dict[str, Any] = {}
    for folder in ("2x", "3x", "4x", "5x"):
        folder_subset = coop_subset[coop_subset["difficulty"] == folder]
        if folder_subset.empty:
            continue
        contributors = folder_subset.loc[
            folder_subset["nContributors"] > 0, "nContributors"
        ]
        coop_folders[folder] = {
            "catalogCharts": int(len(folder_subset)),
            "measuredCharts": int(folder_subset["estimatedDifficulty"].notna().sum()),
            "publishedCharts": int(
                (folder_subset["evidenceStatus"] == "Published").sum()
            ),
            "medianContributors": (
                float(contributors.median()) if not contributors.empty else None
            ),
        }
    modes["coop"] = {
        "eligiblePlayers": int(coop_meta.get("eligiblePlayers", 0)),
        "catalogCharts": int(len(coop_subset)),
        "measuredCharts": int(len(coop_measured)),
        "publishedCharts": int(
            (coop_subset["evidenceStatus"] == "Published").sum()
        ),
        "calibration": {
            "method": "conditional q75 score difficulty from player-adjusted log miss points, piecewise-scaled through 10/16/24.9 continuous anchors before integer truncation",
            "quantile": COOP_SCORE_QUANTILE,
            "medianDifficulty": COOP_DIFFICULTY_MEDIAN,
            "rounding": "truncate to a whole-number difficulty bucket",
        },
        "difficultyModel": {
            key: coop_meta.get(key)
            for key in (
                "difficultyModel",
                "difficultyTransform",
                "difficultyConditionalQuantile",
                "difficultyReferenceAbilityPercentile",
                "difficultyCalibrationAnchors",
                "abilityCoverageObservations",
                "abilityMedianFallbackObservations",
                "difficultyFitObservations",
                "difficultyResidualRefitIterations",
                "abilityCoefficients",
            )
        },
        "sourceObservations": int(coop_meta.get("sourceObservations", 0)),
        "folders": coop_folders,
    }

    measured_count = sum(
        1
        for chart in records
        if (
            chart.get("type") == "CoOp"
            and chart.get("estimatedDifficulty") is not None
        )
        or (
            chart.get("type") != "CoOp"
            and chart.get("difficultyDelta") is not None
        )
    )
    summary = {
        "scriptVersion": f"{SCRIPT_VERSION}+phoenix2-tier-v{COMBINED_TIER_SCHEMA_VERSION}",
        "generatedAtUtc": generated_at,
        "mix": dict(TIER_MIX),
        "method": {
            "tierMetrics": dict(metadata.get("tierMetrics") or tier_metric_method({})),
            "scoring": dict(metadata.get("scoring") or scoring_method_identity()),
            "catalog": "Phoenix 2 authoritative catalog",
            "minimumScoresPerPlayer": PHOENIX2_MINIMUM_ANALYSIS_SCORES,
            "observationWeighting": {
                "playerAbility": "per-mode S+FG-equivalent rating from Pumbility ranks 11-30, leave-one-chart-out",
                "curve": "inverse-square distance decay",
                "formula": "1 / (1 + (abs(playerAbility - midpoint) / halfWeightDistance)^2)",
                "halfWeightDistance": ABILITY_HALF_WEIGHT_DISTANCE,
                "midpoint": "official chart level + 0.5",
                "missingAbilityWeight": 1,
            },
            "levelReference": "median measured chart residual within the exact mode and Phoenix 2 official level",
            "modeSeparation": "Singles and Doubles keep independent residual models; Co-op recommendation goals use the independent whole-number tier difficulty",
            "coop": {
                "scoreProjectionModel": COOP_SCORE_PROJECTION_MODEL_NAME,
                "goalTitle": "[CO-OP] Master",
                "goalTotalRating": COOP_MASTER_TITLE_RATING,
                "goalPlate": COOP_GOAL_PLATE,
                "goalGradeBands": [
                    {"maximumDifficulty": maximum, "grade": grade}
                    for maximum, grade in COOP_GOAL_GRADE_BANDS
                ],
                "goalGradeByDifficulty": {
                    str(difficulty): grade
                    for difficulty, grade in COOP_GOAL_GRADE_BY_DIFFICULTY.items()
                },
                "goalGradePolicy": "fixed by whole-number difficulty; catalog additions do not rebalance folder goals",
                "rawEvidenceQuantile": COOP_SCORE_QUANTILE,
                "rawEvidenceSelection": "nearest-rank observed score-and-plate pair retained for analysis provenance",
                "difficultyModel": COOP_DIFFICULTY_MODEL_NAME,
                "difficultyResponse": "log1p(1,000,000 - score)",
                "playerAbility": "percentile of the player's mean top-20 Single and Double Pumbility",
                "robustFit": "the conditional quantile supplies post-adjustment outlier resistance; residual refit iterations are disabled and raw scores are not trimmed",
                "difficultyStatistic": "25th percentile adjusted log miss at median player ability, equivalent to conditional 75th-percentile score",
                "difficultyRange": [10, 24],
                "difficultyContinuousRange": [
                    COOP_DIFFICULTY_EASIEST,
                    COOP_DIFFICULTY_HARDEST,
                ],
                "difficultyMedian": COOP_DIFFICULTY_MEDIAN,
                "difficultyCalibration": "piecewise linear on each side of the empirical median; no target histogram",
                "difficultyRounding": "truncate to a whole-number difficulty bucket",
                "chartPool": "all current Phoenix 2 2x, 3x, 4x, and 5x Co-op charts",
                "rating": "120 - 0.8 * grade penalty + 0.16 * plate units",
                "aggregation": "sum every unique Co-op chart rating; no top-50 limit",
            },
            "difficultyDeltaScale": DIFFICULTY_DELTA_SCALE,
            "effectBands": "seven fixed absolute bands with Overrated and Underrated beyond +/-0.5",
            "folderRangeNormalization": {
                "method": "disabled for the nearby-ability weighted estimator",
                "referenceMeasuredCharts": None,
                "formula": "1.0",
                "expandsFolders": False,
            },
            "displayMinimumOfficialLevel": MIN_TARGET_LEVEL,
            "whatIfEstimates": {
                "calculation": "chart-only weighted contribution revaluation against frozen target-folder models",
                "levelRadius": WHAT_IF_LEVEL_RADIUS,
                "minimumOfficialLevel": MIN_TARGET_LEVEL,
                "frozen": [
                    "player baselines",
                    "contribution selection",
                    "target-folder reference and unit range scale",
                    "ranks and tier membership",
                ],
                "recalculated": [
                    "ability distance weights against the hypothetical midpoint",
                    "weighted robust location",
                    "effective support and reliability shrinkage",
                ],
                "missingTargetReference": "unavailable",
            },
        },
        "coverage": {
            "sourceObservations": int(metadata.get("sourceObservations", 0)),
            "targetCatalogCharts": len(records),
            "targetChartsMeasured": measured_count,
            "targetChartsPublished": sum(
                1 for chart in records if chart.get("evidenceStatus") == "Published"
            ),
        },
        "modes": modes,
    }
    return {
        "schemaVersion": COMBINED_TIER_SCHEMA_VERSION,
        "tierContract": TIER_CONTRACT,
        "generatedAtUtc": generated_at,
        "mix": dict(TIER_MIX),
        "summary": summary,
        "singles": [chart for chart in records if chart.get("type") == "Single"],
        "doubles": [chart for chart in records if chart.get("type") == "Double"],
        "coop": [chart for chart in records if chart.get("type") == "CoOp"],
        "relativeGroups": [
            {"rank": rank, "name": name}
            for rank, name in enumerate(RELATIVE_GROUPS, start=1)
        ],
        "effectBands": [
            {"rank": rank, "name": name, "low": low, "high": high}
            for rank, name, low, high in EFFECT_BANDS
        ],
    }


def _top50_marginal_gain(
    candidate_pumbility: float,
    *,
    existing_pumbility: float | None,
    existing_in_top50: bool,
    current_score_count: int,
    cutoff: float | None,
) -> float:
    """Return the exact top-50 total change for one candidate outcome."""
    retained = max(existing_pumbility or 0.0, candidate_pumbility)
    if existing_in_top50:
        return max(0.0, retained - float(existing_pumbility or 0.0))
    if current_score_count < TOP_PUMBILITY_COUNT:
        return retained
    return max(0.0, retained - float(cutoff or 0.0))


def _recommendation_chart_rows(
    combined_charts: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for chart in combined_charts:
        fields = (
            RECOMMENDATION_CHART_FIELDS
            if chart.get("type") == "CoOp"
            else TOP_SCORE_CHART_FIELDS
        )
        rows.append(_omit_unavailable_bpm_fields({key: chart.get(key) for key in fields}))
    return rows


def recommendation_model_chart_rows(
    combined_charts: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Return the compact chart input shared by model fitting and inference."""
    return _recommendation_chart_rows(combined_charts)


def _json_safe_scalar(value: Any) -> Any:
    """Return one public payload scalar with missing pandas values normalized."""
    if value is None:
        return None
    try:
        if bool(pd.isna(value)):
            return None
    except (TypeError, ValueError):
        pass
    return value.item() if isinstance(value, np.generic) else value


def _omit_unavailable_bpm_fields(row: Mapping[str, Any]) -> dict[str, Any]:
    """Keep additive BPM metadata optional for historical and unknown rows."""
    return {
        key: value
        for key, value in row.items()
        if key not in {"bpmFocal", "songType"} or _json_safe_scalar(value) is not None
    }


def _public_top_score_value(value: Any) -> int:
    """Return one exact, bounded score that is safe for a public Top 50 row."""
    if isinstance(value, (bool, np.bool_)):
        raise ValueError("A public Top 50 score must be an integer from 0 to 1000000.")
    try:
        numeric = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(
            "A public Top 50 score must be an integer from 0 to 1000000."
        ) from exc
    if (
        not math.isfinite(numeric)
        or not numeric.is_integer()
        or numeric < 0
        or numeric > MAX_RAW_SCORE
    ):
        raise ValueError("A public Top 50 score must be an integer from 0 to 1000000.")
    return int(numeric)


def build_manual_recommendation_mode(
    charts: Sequence[Mapping[str, Any]],
    chart_type: str,
    scoring_rating: float,
) -> dict[str, Any]:
    """Rank anonymous recommendations without inferring personal score gains."""
    official_level_center = math.floor(scoring_rating)
    official_level_low = max(
        MIN_TARGET_LEVEL,
        official_level_center - CANDIDATE_OFFICIAL_LEVEL_RADIUS,
    )
    official_level_high = official_level_center + CANDIDATE_OFFICIAL_LEVEL_RADIUS
    filter_candidates: list[dict[str, Any]] = []
    for chart in charts:
        if chart.get("type") != chart_type:
            continue
        level = float(chart.get("level", 0))
        if level < official_level_low or level > official_level_high:
            continue
        estimate = float(chart.get("estimatedDifficulty", 0))
        if not math.isfinite(estimate):
            continue
        filter_candidates.append(
            {
                **dict(chart),
                "distanceFromRating": round(estimate - scoring_rating, 6),
                "farmEdge": round(level + 0.5 - estimate, 6),
                "existingPumbility": None,
                "expectedPumbility": None,
                "projectedGain": None,
                "projectedScore": None,
                "scoreProjectionSource": None,
                "scoreProjectionSupportCount": None,
                "scoreProjectionConfidence": "unavailable",
                "projectedGrade": None,
                "projectedPlate": None,
                "projectedPlateCode": None,
                "projectedPlateProbability": None,
                "plateProjectionSource": None,
                "played": False,
            }
        )
    ranked_candidates = sorted(
        filter_candidates,
        key=lambda row: (
            -float(row["farmEdge"]),
            float(row["estimatedDifficulty"]),
            str(row.get("songName", "")).casefold(),
            str(row.get("chartId", "")),
        ),
    )
    default_candidates = [
        row
        for row in ranked_candidates
        if int(row.get("level") or 0) >= MIN_TARGET_LEVEL
        and float(row["estimatedDifficulty"])
        <= scoring_rating + RECOMMENDATION_RADIUS
    ]
    top_recommendations = default_candidates[:TOP_RECOMMENDATION_COUNT]
    return {
        "eligible": True,
        "manual": True,
        "validScoreCount": 0,
        "scoringRating": round(scoring_rating, 3),
        "candidateRange": [
            None,
            round(scoring_rating + RECOMMENDATION_RADIUS, 3),
        ],
        "candidateCount": len(default_candidates),
        "filterCandidateCount": len(ranked_candidates),
        "projectionAvailable": False,
        "scoreProjectionModel": None,
        "topScores": [],
        "filterCandidates": ranked_candidates,
        "topRecommendations": top_recommendations,
    }


def _rating_lookup(
    rows: pd.DataFrame,
    chart_type: str,
) -> tuple[float | None, dict[str, float | None]]:
    """Return full and leave-one-out ranks 11-30 Pumbility ratings in O(n)."""
    if len(rows) < PROJECTION_RATING_SCORE_THRESHOLD:
        return None, {}
    ordered = rows.sort_values(
        ["pumbility", "score", "chartId"],
        ascending=[False, False, True],
        kind="mergesort",
    ).reset_index(drop=True)
    values = ordered["pumbility"].astype(float).to_numpy()
    prefix = np.concatenate(([0.0], np.cumsum(values)))
    start = PROJECTION_RATING_START_RANK - 1
    stop = PROJECTION_RATING_END_RANK

    def window_rating(count: int, removed: int | None = None) -> float | None:
        end = min(stop, count)
        expected_window_size = (
            PROJECTION_RATING_END_RANK - PROJECTION_RATING_START_RANK + 1
        )
        if end - start != expected_window_size:
            return None
        if removed is None:
            total = prefix[end] - prefix[start]
        else:
            if removed < start:
                total = prefix[end + 1] - prefix[start + 1]
            elif removed >= end:
                total = prefix[end] - prefix[start]
            else:
                total = prefix[end + 1] - prefix[start] - values[removed]
        return skill_rating_for_pumbility(
            chart_type, float(total / (end - start))
        )

    full = window_rating(len(ordered))
    leave_one_out = {
        str(chart_id): window_rating(len(ordered) - 1, index)
        for index, chart_id in enumerate(ordered["chartId"])
    }
    return full, leave_one_out


def build_player_coop_mode(
    player_id: str,
    phoenix2_snapshot: Mapping[str, Any],
    combined_charts: Sequence[Mapping[str, Any]],
    *,
    include_candidates: bool = True,
    pumbility_model: GeneralPumbilityModel | None = None,
) -> dict[str, Any]:
    """Keep Co-op goals, ranking gains with observed submitted-score support."""
    peer_model = pumbility_model or GeneralPumbilityModel.from_snapshot(phoenix2_snapshot)
    catalog, phoenix2_observations = build_coop_observations(phoenix2_snapshot)
    catalog_by_id = {str(row["chartId"]): row for row in catalog}
    player_scores = [
        row
        for row in phoenix2_observations
        if str(row["playerId"]) == str(player_id)
    ]
    existing_by_chart = {
        str(row["chartId"]): phoenix2_coop_rating(
            str(row["grade"]), str(row["plate"])
        )
        for row in player_scores
    }
    current_rating = sum(existing_by_chart.values())
    analysis_by_id = {
        str(row["chartId"]): dict(row)
        for row in combined_charts
        if row.get("type") == "CoOp" and row.get("chartId") is not None
    }

    sortable_top_scores: list[tuple[int, dict[str, Any]]] = []
    for score in player_scores:
        chart_id = str(score["chartId"])
        chart = analysis_by_id.get(chart_id, catalog_by_id.get(chart_id, {}))
        plate = str(score["plate"])
        public_score = _public_top_score_value(score.get("score"))
        sortable_top_scores.append(
            (
                public_score,
                {
                    **_omit_unavailable_bpm_fields({
                        field: _json_safe_scalar(chart.get(field))
                        for field in TOP_SCORE_CHART_FIELDS
                    }),
                    "mode": "Co-op",
                    "songName": chart.get("songName") or "Unknown chart",
                    "difficulty": chart.get("difficulty")
                    or f"{int(chart.get('level') or 0)}x",
                    "type": "CoOp",
                    "level": int(chart.get("level") or 0),
                    "chartId": chart_id,
                    "score": public_score,
                    "grade": str(score["grade"]),
                    "plate": plate,
                    "plateCode": PLATE_CODES[plate],
                    "coopRating": round(existing_by_chart[chart_id], 2),
                },
            )
        )
    sortable_top_scores.sort(
        key=lambda item: (
            -float(item[1]["coopRating"]),
            -item[0],
            str(item[1].get("songName") or "").casefold(),
            str(item[1]["chartId"]),
        )
    )
    top_scores = [row for _, row in sortable_top_scores]

    candidates: list[dict[str, Any]] = []
    for chart_id, chart in analysis_by_id.items():
        estimate = chart.get("estimatedDifficulty")
        ladder_goal = coop_master_goal_for_estimated_difficulty(estimate)
        if ladder_goal is None:
            continue
        score, grade, _ = ladder_goal
        plate = COOP_GOAL_PLATE
        expected = phoenix2_coop_rating(str(grade), plate)
        existing = existing_by_chart.get(chart_id)
        gain = max(0.0, expected - float(existing or 0.0))
        candidates.append(
            {
                **dict(chart),
                "distanceFromRating": 0.0,
                "farmEdge": round(COOP_DIFFICULTY_HARDEST - float(estimate), 6),
                "existingPumbility": None,
                "expectedPumbility": None,
                "existingCoopRating": (
                    round(existing, 2) if existing is not None else None
                ),
                "expectedCoopRating": round(expected, 2),
                "projectedGain": round(gain, 2),
                "scoreAtOrAboveTargetCount": peer_model.count_scores_at_least(player_id, chart_id, score),
                "projectedScore": score,
                "scoreProjectionSource": "estimated-difficulty-master-grade-ladder",
                "scoreProjectionSupportCount": None,
                "scoreProjectionConfidence": "high",
                "projectedGrade": str(grade),
                "projectedPlate": plate,
                "projectedPlateCode": PLATE_CODES[plate],
                "projectedPlateProbability": None,
                "plateProjectionSource": "fixed-fair-game",
                "played": existing is not None,
            }
        )
    candidates = rank_recommendations(candidates)
    top_recommendations = candidates[:TOP_RECOMMENDATION_COUNT]
    return {
        "eligible": True,
        "rankingMethod": RANKING_METHOD,
        "validScoreCount": len(player_scores),
        "requiredScoreCount": 0,
        "projectionAvailable": bool(candidates),
        "scoreProjectionModel": COOP_SCORE_PROJECTION_MODEL_NAME,
        "currentCoopRating": round(current_rating, 2),
        "candidateRange": [10, 24],
        "candidateCount": len(candidates),
        "filterCandidateCount": len(candidates),
        "topScores": top_scores,
        **({"filterCandidates": candidates} if include_candidates else {}),
        "topRecommendations": top_recommendations,
    }


def general_recommendation_method(peer_model: GeneralPumbilityModel) -> dict[str, Any]:
    """Public source and policy identity, shared by bulk builds and refreshes."""
    return {
        **peer_model.method_metadata(),
        "catalog": "Phoenix 2 current PIUScores catalog",
        "currentStateSource": "Phoenix 2 submitted PIUScores only",
        "actualPumbilitySource": "upstream",
        "displayMinimumOfficialLevel": MIN_TARGET_LEVEL,
        "topPumbilityCount": TOP_PUMBILITY_COUNT,
        "coopScoreProjectionModel": COOP_SCORE_PROJECTION_MODEL_NAME,
        "coopScoreProjection": "Fixed whole-number Co-op difficulty grade ladder with a Fair Game plate",
        "coopGoalGradeByDifficulty": {str(key): value for key, value in COOP_GOAL_GRADE_BY_DIFFICULTY.items()},
        "coopRating": "sum of unique current Phoenix 2 Co-op chart ratings",
    }


def build_player_recommendation(
    player_id: str,
    phoenix2_snapshot: Mapping[str, Any],
    combined_charts: Sequence[Mapping[str, Any]],
    pumbility_model: GeneralPumbilityModel | None = None,
    *,
    include_candidates: bool = True,
) -> dict[str, Any]:
    """Use submitted Phoenix 2 mode Pumbility; keep Co-op's independent policy."""
    peer_model = pumbility_model or GeneralPumbilityModel.from_snapshot(phoenix2_snapshot)
    result = peer_model.build_player(
        str(player_id),
        scores=phoenix2_snapshot.get("scores", []),
        chart_annotations=combined_charts,
        chart_catalog=phoenix2_snapshot.get("charts", []),
        include_candidates=include_candidates,
        player_synced_at_utc=phoenix2_snapshot.get("lastSyncedAtUtc"),
    )
    result["playerKey"] = public_player_key(player_id)
    result["modes"]["coop"] = build_player_coop_mode(
        str(player_id), phoenix2_snapshot, combined_charts,
        include_candidates=include_candidates,
        pumbility_model=peer_model,
    )
    return result


def build_recommendation_index(
    phoenix2_snapshot: Mapping[str, Any],
    *,
    generated_at_utc: str | None = None,
    combined_charts: Sequence[Mapping[str, Any]] | None = None,
    generation_key: str | None = None,
    shard_writer: Callable[[int, Mapping[str, Any]], None] | None = None,
    shard_size: int = RECOMMENDATION_SHARD_SIZE,
    pumbility_model: GeneralPumbilityModel | None = None,
) -> dict[str, Any]:
    if (generation_key is None) != (shard_writer is None):
        raise ValueError("Recommendation sharding requires a generation key and writer.")
    if shard_size <= 0:
        raise ValueError("Recommendation shard size must be positive.")
    if combined_charts is None:
        combined_charts, _, _ = build_combined_chart_results(phoenix2_snapshot)
    charts_for_players = _recommendation_chart_rows(combined_charts)
    peer_model = pumbility_model or GeneralPumbilityModel.from_snapshot(phoenix2_snapshot)
    scores_by_player: dict[str, list[Mapping[str, Any]]] = {}
    for score in phoenix2_snapshot.get("scores", []):
        if isinstance(score, Mapping):
            scores_by_player.setdefault(str(score.get("playerId") or ""), []).append(score)
    players = phoenix2_snapshot.get("players", [])
    named_players = [
        row
        for row in players
        if isinstance(row, Mapping)
        and str(row.get("playerId") or row.get("userId") or "").strip()
        and str(row.get("username") or "").strip()
    ]
    named_players.sort(
        key=lambda row: (
            str(row.get("username") or "").strip().casefold(),
            public_player_key(row.get("playerId") or row.get("userId")),
        )
    )
    username_counts = Counter(str(row["username"]).strip().casefold() for row in named_players)
    output_players: list[dict[str, Any]] = []
    shard_players: list[dict[str, Any]] = []
    shard_number = 0
    generated_at = generated_at_utc or datetime.now(timezone.utc).isoformat().replace(
        "+00:00", "Z"
    )
    for row in named_players:
        player_id = str(row.get("playerId") or row.get("userId"))
        username = str(row["username"]).strip()
        recommendation = build_player_recommendation(
            player_id,
            {**phoenix2_snapshot, "scores": scores_by_player.get(player_id, []), "lastSyncedAtUtc": row.get("lastSyncedAtUtc")},
            charts_for_players,
            peer_model,
            include_candidates=True,
        )
        suffix = recommendation["playerKey"][-4:]
        recommendation.update(
            {
                "username": username,
                "displayName": (
                    f"{username} · {suffix}"
                    if username_counts[username.casefold()] > 1
                    else username
                ),
            }
        )
        if shard_writer is None:
            output_players.append(recommendation)
            continue
        output_players.append(
            {
                "playerKey": recommendation["playerKey"],
                "username": recommendation["username"],
                "displayName": recommendation["displayName"],
                "eligibility": {
                    mode: bool(details.get("eligible"))
                    for mode, details in recommendation.get("modes", {}).items()
                    if mode in {"singles", "doubles", "coop"}
                },
                "scoreProgress": {
                    mode: {"validScoreCount": peer_model.player_counts(player_id).get(mode, 0), "requiredScoreCount": 50}
                    for mode in ("singles", "doubles")
                },
                "shard": shard_number,
            }
        )
        shard_players.append(recommendation)
        if len(shard_players) >= shard_size:
            shard_writer(
                shard_number,
                {
                    "storageSchemaVersion": RECOMMENDATION_STORAGE_SCHEMA_VERSION,
                    "generationKey": generation_key,
                    "generatedAtUtc": generated_at,
                    "players": shard_players,
                },
            )
            shard_players = []
            shard_number += 1
    if shard_writer is not None and shard_players:
        shard_writer(
            shard_number,
            {
                "storageSchemaVersion": RECOMMENDATION_STORAGE_SCHEMA_VERSION,
                "generationKey": generation_key,
                "generatedAtUtc": generated_at,
                "players": shard_players,
            },
        )
        shard_number += 1
    payload = {
        "schemaVersion": RECOMMENDATION_SCHEMA_VERSION,
        "generatedAtUtc": generated_at,
        "method": general_recommendation_method(peer_model),
        "players": output_players,
    }
    if shard_writer is not None:
        payload.update(
            {
                "storageSchemaVersion": RECOMMENDATION_STORAGE_SCHEMA_VERSION,
                "generationKey": generation_key,
                "shardCount": shard_number,
                "shardSize": shard_size,
            }
        )
        return payload
    payload["charts"] = [
        chart
        for chart in charts_for_players
        if isinstance(chart.get("estimatedDifficulty"), (int, float))
        and math.isfinite(float(chart["estimatedDifficulty"]))
    ]
    return payload
