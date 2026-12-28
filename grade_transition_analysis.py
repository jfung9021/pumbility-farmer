"""Equal-player summaries and complete-account bootstrap for grade transitions.

The evidence module owns score validation, chart identity and qualification.
This module consumes that evidence without fitting a model or imputing missing
scores. Public results are aggregates; all account identities remain in _private.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from phoenix2_pumbility import GRADE_BANDS


SCHEMA_VERSION = 1
METHOD_VERSION = "1.3.0-target-classification-ranked-grade"
GRADE_ORDER = tuple(grade for _, grade, _ in reversed(GRADE_BANDS))
GRADE_INDEX = {grade: index for index, grade in enumerate(GRADE_ORDER)}
THRESHOLD_GRADES = ("AAA", "S", "SS", "SSS")
MODES = ("Single", "Double")


def inverse_cdf_quantile(values: Iterable[Any], quantile: float) -> Any | None:
    """Return an observed value at the lower empirical inverse-CDF crossing."""
    if not 0 < quantile <= 1:
        raise ValueError("quantile must be greater than zero and at most one")
    ordered = sorted(values)
    if not ordered:
        return None
    return ordered[max(0, math.ceil(quantile * len(ordered)) - 1)]


def evidence_status(count: int) -> str:
    if count >= 30:
        return "supported"
    if count >= 10:
        return "provisional"
    return "insufficient-evidence"


def _grade_summary(grades: Sequence[str]) -> dict[str, Any]:
    counts = Counter(grades)
    size = len(grades)
    ordered = sorted(GRADE_INDEX[grade] for grade in grades)
    modes = (
        [grade for grade in GRADE_ORDER if counts[grade] == max(counts.values())]
        if size
        else None
    )
    median_index = inverse_cdf_quantile(ordered, 0.5)
    median = GRADE_ORDER[median_index] if median_index is not None else None
    central = (
        [
            GRADE_ORDER[inverse_cdf_quantile(ordered, 0.1)],
            GRADE_ORDER[inverse_cdf_quantile(ordered, 0.9)],
        ]
        if size
        else None
    )
    modal_probability = max(counts.values()) / size if size else None
    return {
        "players": size,
        "evidenceStatus": evidence_status(size),
        "modalGrades": modes if size >= 10 else None,
        "modalProbability": modal_probability if size >= 10 else None,
        "medianGrade": median if size >= 10 else None,
        "central80GradeRange": central if size >= 10 else None,
        "descriptiveModalGrades": modes,
        "descriptiveModalProbability": modal_probability,
        "descriptiveMedianGrade": median,
        "descriptiveCentral80GradeRange": central,
        "gradeCounts": {grade: counts[grade] for grade in GRADE_ORDER},
        "gradeProbabilities": {
            grade: counts[grade] / size if size else None for grade in GRADE_ORDER
        },
        "thresholdProbabilities": {
            threshold: (
                sum(counts[grade] for grade in GRADE_ORDER[GRADE_INDEX[threshold] :])
                / size
                if size
                else None
            )
            for threshold in THRESHOLD_GRADES
        },
    }


def _numeric_summary(values: Sequence[float | int]) -> dict[str, Any]:
    return {
        "minimum": min(values) if values else None,
        "median": inverse_cdf_quantile(values, 0.5),
        "maximum": max(values) if values else None,
        "central80Range": (
            [inverse_cdf_quantile(values, 0.1), inverse_cdf_quantile(values, 0.9)]
            if values
            else None
        ),
    }


def _bootstrap_intervals(
    multiplicities: np.ndarray,
    player_positions: Sequence[int],
    outcomes: Sequence[Mapping[str, Any]],
    rank_position: int = 10,
) -> tuple[dict[str, Any], dict[str, list[int]]]:
    """Weight precomputed account outcomes; never duplicate chart achievements."""
    samples = multiplicities.shape[0]
    weights = multiplicities[:, list(player_positions)]
    grade_labels = np.zeros((len(outcomes), len(GRADE_ORDER)), dtype=np.int64)
    count_labels = np.zeros((len(outcomes), rank_position), dtype=np.int64)
    for position, outcome in enumerate(outcomes):
        if outcome["resultKind"] == "grade":
            grade_labels[position, GRADE_INDEX[outcome["rankGrade"]]] = 1
        else:
            count_labels[position, int(outcome["recordedClearCount"])] = 1
    grade_counts = weights @ grade_labels
    clear_counts = weights @ count_labels
    grade_denominators = grade_counts.sum(axis=1)
    clear_denominators = clear_counts.sum(axis=1)
    grade_usable = grade_denominators > 0
    clear_usable = clear_denominators > 0
    usable_grade_count = int(grade_usable.sum())
    usable_clear_count = int(clear_usable.sum())
    grade_can_report = samples > 0 and usable_grade_count >= 0.95 * samples
    clear_can_report = samples > 0 and usable_clear_count >= 0.95 * samples

    def interval(values: np.ndarray, usable: np.ndarray, report: bool) -> list[float] | None:
        if not report:
            return None
        limits = np.quantile(values[usable], [0.025, 0.975])
        return [float(limits[0]), float(limits[1])]

    safe_grade_denominator = np.maximum(1, grade_denominators)
    safe_clear_denominator = np.maximum(1, clear_denominators)
    grade_probabilities = grade_counts / safe_grade_denominator[:, None]
    clear_probabilities = clear_counts / safe_clear_denominator[:, None]
    grade_probability_ci = {
        grade: interval(grade_probabilities[:, index], grade_usable, grade_can_report)
        for index, grade in enumerate(GRADE_ORDER)
    }
    threshold_ci = {
        grade: interval(
            grade_counts[:, GRADE_INDEX[grade] :].sum(axis=1) / safe_grade_denominator,
            grade_usable,
            grade_can_report,
        )
        for grade in THRESHOLD_GRADES
    }
    clear_probability_ci = {
        str(count): interval(clear_probabilities[:, count], clear_usable, clear_can_report)
        for count in range(rank_position)
    }
    # A weighted inverse-CDF median is still an observed integer count. Each
    # duplicated account increases weight, rather than changing its folder rank.
    median_positions = (clear_counts.cumsum(axis=1) >= ((clear_denominators + 1) // 2)[:, None]).argmax(axis=1)
    median_ci = interval(median_positions, clear_usable, clear_can_report)
    if usable_grade_count:
        maxima = grade_counts.max(axis=1)
        winning = (grade_counts == maxima[:, None]) & grade_usable[:, None]
        modal_stability = {
            grade: (
                float(winning[:, index].sum() / usable_grade_count)
                if grade_can_report
                else None
            )
            for index, grade in enumerate(GRADE_ORDER)
        }
    else:
        modal_stability = {grade: None for grade in GRADE_ORDER}
    return (
        {
            "bootstrapRequested": samples,
            "bootstrapUsable": {"grade": usable_grade_count, "clearCount": usable_clear_count},
            "bootstrapEmpty": {
                "grade": samples - usable_grade_count,
                "clearCount": samples - usable_clear_count,
            },
            "probabilityCi95": {"grade": grade_probability_ci, "threshold": threshold_ci},
            "clearCountCi95": {"probabilities": clear_probability_ci, "median": median_ci},
            "modalStability": modal_stability,
            "modalStabilityDefinition": "Fraction of usable draws in which each grade is a modal winner; ties credit every winner.",
        },
        {
            "grade": grade_denominators.tolist(),
            "clearCount": clear_denominators.tolist(),
        },
    )


def analyze_transitions(
    prepared: Mapping[str, Any],
    *,
    minimum_scores: int = 200,
    same_mode_gate: bool = False,
    require_next_level_coverage: bool = False,
    bootstrap_samples: int = 2000,
    seed: int = 20261022,
    baseline_levels: Iterable[int] = range(16, 24),
    offsets: Iterable[int] = range(1, 6),
    score_target: int = 990000,
    cohort_rule: str = "reference-next",
    rank_position: int = 10,
) -> dict[str, Any]:
    """Summarize fixed SSS-count cohorts in both modes, without public identities."""
    from grade_transitions import folder_result, highest_qualifying_level, index_evidence, qualify_cohort

    if isinstance(bootstrap_samples, bool) or not isinstance(bootstrap_samples, int) or bootstrap_samples < 0:
        raise ValueError("bootstrap_samples must be a nonnegative integer")
    if isinstance(minimum_scores, bool) or not isinstance(minimum_scores, int) or minimum_scores < 0:
        raise ValueError("minimum_scores must be a nonnegative integer")
    if type(score_target) is not int or score_target not in (990000, 995000):
        raise ValueError("score_target must be 990000 (SSS) or 995000 (SSS+)")
    if cohort_rule not in ("reference-next", "highest-five"):
        raise ValueError("cohort_rule must be reference-next or highest-five")
    if type(rank_position) is not int or rank_position not in (5, 10):
        raise ValueError("rank_position must be 5 or 10")
    rank_word = "five" if rank_position == 5 else "ten"
    baseline_grade = "SSS+" if score_target == 995000 else "SSS"
    levels = tuple(baseline_levels)
    target_offsets = tuple(offsets)
    index = index_evidence(prepared)
    if same_mode_gate:
        eligible_ids = sorted(
            player_id
            for player_id, profile in index.items()
            if any(profile["sameModeScoreCounts"].get(mode, 0) >= minimum_scores for mode in MODES)
        )
    else:
        eligible_ids = sorted(
            player_id
            for player_id, profile in index.items()
            if profile["submittedScoreCount"] >= minimum_scores
        )
    account_positions = {player_id: position for position, player_id in enumerate(eligible_ids)}
    eligible_count = len(eligible_ids)
    rng = np.random.default_rng(seed)
    multiplicities = (
        rng.multinomial(eligible_count, np.full(eligible_count, 1 / eligible_count), size=bootstrap_samples)
        if eligible_count
        else np.zeros((bootstrap_samples, 0), dtype=np.int64)
    )
    # Hash a fixed byte order, together with the generator/version metadata below.
    multiplicity_hash = hashlib.sha256(multiplicities.astype("<i8", copy=False).tobytes()).hexdigest()
    account_order_hash = hashlib.sha256(
        json.dumps(eligible_ids, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    catalog = prepared["catalog"]
    catalog_counts: Counter[tuple[str, int]] = Counter()
    for chart in catalog.values():
        mode = chart.get("mode", chart.get("type"))
        if mode in MODES:
            catalog_counts[(mode, int(chart["level"]))] += 1
    observed_charts: dict[tuple[str, int], set[str]] = defaultdict(set)
    for (player_id, chart_id), record in prepared["records"].items():
        mode = record.get("mode", record.get("type"))
        if mode in MODES:
            observed_charts[(mode, int(record["level"]))].add(chart_id)

    merge_policy = "maximum eligible Phoenix 2 score per account and current chart"
    count_scope = "same-mode" if same_mode_gate else "account-wide Singles+Double"
    cohort_definition = {
        "baselineSssMinimum": 5 if cohort_rule == "highest-five" else 10,
        "nextLevelSssMaximum": 4,
        "sssScoreThreshold": score_target,
        "baselineGrade": baseline_grade,
        "baselineScoreThreshold": score_target,
        "requireTenNextLevelRecords": require_next_level_coverage and rank_position == 10,
        "minimumNextLevelRecords": rank_position if require_next_level_coverage else 0,
        "cohortRule": cohort_rule,
        "assignmentScope": "all-current-same-mode-levels" if cohort_rule == "highest-five" else "reference-and-next-level",
    }
    classifications = []
    classification_counts = {mode: Counter() for mode in MODES}
    if cohort_rule == "highest-five":
        for player_id in eligible_ids:
            for mode in MODES:
                activity_eligible = not same_mode_gate or index[player_id]["sameModeScoreCounts"].get(mode, 0) >= minimum_scores
                assigned = highest_qualifying_level(index[player_id], mode, score_target=score_target) if activity_eligible else None
                classifications.append({"playerId": player_id, "mode": mode,
                                        "activityEligible": activity_eligible, "highestQualifyingLevel": assigned})
                label = "activity-ineligible" if not activity_eligible else "unassigned" if assigned is None else str(assigned)
                classification_counts[mode][label] += 1
    cells: list[dict[str, Any]] = []
    private_cohorts: list[dict[str, Any]] = []
    private_outcomes: list[dict[str, Any]] = []
    private_denominators: list[dict[str, Any]] = []
    cohort_counts: dict[str, dict[str, int]] = {mode: {} for mode in MODES}
    outcome_cache: dict[tuple[str, str, int], dict[str, Any]] = {}

    for mode in MODES:
        for baseline in levels:
            cohort = qualify_cohort(
                index,
                mode,
                baseline,
                minimum_scores=minimum_scores,
                same_mode_gate=same_mode_gate,
                require_next_level_coverage=require_next_level_coverage,
                score_target=score_target,
                cohort_rule=cohort_rule,
                rank_position=rank_position,
            )
            cohort_counts[mode][str(baseline)] = len(cohort)
            private_cohorts.append({"mode": mode, "baselineLevel": baseline, "playerIds": cohort})
            next_coverage = {"0": 0, f"1-{rank_position - 1}": 0, f"{rank_position}+": 0}
            for player_id in cohort:
                records = index[player_id]["folders"].get((mode, baseline + 1), ())
                key = "0" if not records else f"1-{rank_position - 1}" if len(records) < rank_position else f"{rank_position}+"
                next_coverage[key] += 1
            for offset in target_offsets:
                target = baseline + offset
                outcomes = []
                for player_id in cohort:
                    cache_key = (player_id, mode, target)
                    if cache_key not in outcome_cache:
                        outcome_cache[cache_key] = folder_result(index[player_id]["folders"].get((mode, target), ()),
                                                                rank_position=rank_position)
                    outcome = outcome_cache[cache_key]
                    outcomes.append(outcome)
                    private_outcomes.append(
                        {"playerId": player_id, "mode": mode, "baselineLevel": baseline,
                         "offset": offset, "targetLevel": target, **outcome}
                    )
                grade_outcomes = [outcome for outcome in outcomes if outcome["resultKind"] == "grade"]
                count_outcomes = [outcome for outcome in outcomes if outcome["resultKind"] == "clear-count"]
                grade_summary = _grade_summary([outcome["rankGrade"] for outcome in grade_outcomes])
                clear_values = [outcome["recordedClearCount"] for outcome in count_outcomes]
                clear_histogram = Counter(clear_values)
                grade_count = len(grade_outcomes)
                count_count = len(count_outcomes)
                reasons = []
                catalog_target_count = catalog_counts[(mode, target)]
                observed_target_count = len(observed_charts[(mode, target)])
                if not cohort:
                    reasons.append("no-qualifying-players")
                if not catalog_target_count:
                    reasons.append("no-charts-at-target-level")
                elif catalog_target_count < rank_position:
                    reasons.append(f"fewer-than-{rank_word}-catalog-charts")
                elif observed_target_count < rank_position:
                    reasons.append(f"fewer-than-{rank_word}-population-observed-target-charts")
                if count_count:
                    reasons.append(f"players-with-fewer-than-{rank_word}-target-records")
                if grade_count < 10:
                    reasons.append("insufficient-grade-result-players")
                elif grade_count < 30:
                    reasons.append("provisional-grade-result-players")
                if 0 < count_count < 10:
                    reasons.append("insufficient-clear-count-result-players")
                elif 10 <= count_count < 30:
                    reasons.append("provisional-clear-count-result-players")
                status = (
                    "empty-cohort" if not cohort else
                    "clear-count-only" if not grade_count else
                    evidence_status(grade_count)
                )
                target_counts = [outcome["recordedClearCount"] for outcome in outcomes]
                strata = {}
                strata_bands = [("10-19", 10, 19), ("20-49", 20, 49), ("50+", 50, math.inf)]
                if rank_position == 5:
                    strata_bands.insert(0, ("5-9", 5, 9))
                for label, minimum, maximum in strata_bands:
                    strata[label] = _grade_summary([
                        outcome["rankGrade"] for outcome in grade_outcomes
                        if minimum <= outcome["recordedClearCount"] <= maximum
                    ])
                boot, denominators = _bootstrap_intervals(
                    multiplicities, [account_positions[player_id] for player_id in cohort], outcomes, rank_position
                )
                private_denominators.append({"mode": mode, "baselineLevel": baseline, "offset": offset, **denominators})
                if bootstrap_samples:
                    if grade_count and boot["bootstrapUsable"]["grade"] < 0.95 * bootstrap_samples:
                        reasons.append("fewer-than-95-percent-usable-grade-bootstrap-draws")
                    if count_count and boot["bootstrapUsable"]["clearCount"] < 0.95 * bootstrap_samples:
                        reasons.append("fewer-than-95-percent-usable-clear-count-bootstrap-draws")
                cell = {
                    "mode": mode,
                    "baselineLevel": baseline,
                    "offset": offset,
                    "targetLevel": target,
                    "methodVersion": METHOD_VERSION,
                    "cohortDefinition": dict(cohort_definition),
                    "minimumSubmittedScores": minimum_scores,
                    "submittedCountScope": count_scope,
                    "mergePolicy": merge_policy,
                    "mix": "Phoenix2",
                    "rankPosition": rank_position,
                    "cohortPlayers": len(cohort),
                    "gradeResultPlayers": grade_count,
                    "clearCountResultPlayers": count_count,
                    "gradeResultCoverage": grade_count / len(cohort) if cohort else None,
                    "nextLevelCoverageCounts": dict(next_coverage),
                    "targetHistoryCountSummary": {**_numeric_summary(target_counts), "strata": strata},
                    "catalogTargetCharts": catalog_target_count,
                    "populationObservedTargetCharts": observed_target_count,
                    **{key: value for key, value in grade_summary.items() if key not in ("players", "evidenceStatus")},
                    "rankScoreSummary": _numeric_summary([outcome["rankScore"] for outcome in grade_outcomes]),
                    **({"tenthScoreSummary": _numeric_summary([outcome["rankScore"] for outcome in grade_outcomes])}
                       if rank_position == 10 else {}),
                    "clearCountHistogram": {str(count): clear_histogram[count] for count in range(rank_position)},
                    "clearCountProbabilities": {str(count): clear_histogram[count] / count_count if count_count else None for count in range(rank_position)},
                    "medianClearCount": inverse_cdf_quantile(clear_values, 0.5),
                    "central80ClearCountRange": (
                        [inverse_cdf_quantile(clear_values, 0.1), inverse_cdf_quantile(clear_values, 0.9)]
                        if clear_values else None
                    ),
                    **boot,
                    "status": status,
                    "evidenceStatus": {"grade": evidence_status(grade_count), "clearCount": evidence_status(count_count)},
                    "reasons": reasons,
                    "sensitivitySummary": {},
                    "provenance": {"performanceSource": "PIUScores submitted", "chartMetadataSource": "current Phoenix 2 catalog"},
                }
                cells.append(cell)

    return {
        "schemaVersion": SCHEMA_VERSION,
        "methodVersion": METHOD_VERSION,
        "summary": {
            "validAccounts": len(index),
            "baselineGrade": baseline_grade,
            "baselineScoreThreshold": score_target,
            "cohortRule": cohort_rule,
            "rankPosition": rank_position,
            "classificationCounts": {mode: dict(counts) for mode, counts in classification_counts.items()},
            "eligibleAccounts": eligible_count,
            "cohortCounts": cohort_counts,
            "requestedCells": len(MODES) * len(levels) * len(target_offsets),
            "minimumSubmittedScores": minimum_scores,
            "submittedCountScope": count_scope,
            "requireNextLevelCoverage": require_next_level_coverage,
            "bootstrapSamples": bootstrap_samples,
            "bootstrapSeed": seed,
            "gradeOrder": list(GRADE_ORDER),
            "gradeHeadlineMinimumPlayers": 10,
            "gradeSupportedMinimumPlayers": 30,
            "probabilityInterval": "95% percentile complete-account bootstrap; at least 95% usable draws per subgroup",
            "modalStabilityDefinition": "Tie-inclusive modal winner rate among usable grade draws; rates can sum above one.",
            "populationObservedTargetChartsDefinition": f"Distinct target charts with any retained submitted evidence, across all valid accounts before the {minimum_scores}-score filter.",
        },
        "cells": cells,
        "_private": {
            "eligibleAccountIds": eligible_ids,
            "classifications": classifications,
            "cohorts": private_cohorts,
            "outcomes": private_outcomes,
            "playerCounts": [
                {"playerId": player_id, "submittedScoreCount": profile["submittedScoreCount"],
                 "sameModeScoreCounts": profile["sameModeScoreCounts"]}
                for player_id, profile in sorted(index.items())
            ],
            "bootstrap": {
                "seed": seed,
                "samples": bootstrap_samples,
                "eligibleAccountCount": eligible_count,
                "eligibleAccountOrder": eligible_ids,
                "accountOrderSha256": account_order_hash,
                "multiplicitySha256": multiplicity_hash,
                "generator": "numpy.random.Generator.multinomial / PCG64",
                "numpyVersion": np.__version__,
                "sampleSize": eligible_count,
                "resamplingUnit": "complete eligible account history, shared across both modes and all cells",
                "cellDenominators": private_denominators,
            },
        },
    }
