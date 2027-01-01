"""Expand only the part of a calibrated rating outside its official level."""
from __future__ import annotations

from final_folder_centering import _copy, _restore, _state
from scoring_calibration import grouped
from sss_scoring import _derived

NAME = "tierOverflow"
BASELINE = NAME + "Baseline"
LEGACY_POLICY = {"version": 1, "method": "double-outside-official-level-v1",
                 "threshold": .5, "factor": 2, "components": ["scoring", "clearing"],
                 "stage": "after-calibration-before-pumbility"}
POLICY = {"version": 2, "method": "double-outside-official-level-v2",
          "threshold": .5, "factor": 2, "components": ["scoring", "clearing", "pumbility"],
          "stage": "after-pumbility-average"}


def expand_rating(value, level, *, factor=POLICY["factor"]):
    if value is None or level <= value <= level + 1:
        return value
    boundary = level if value < level else level + 1
    return boundary + factor * (value - boundary)


def _components(payload, *, include_pumbility):
    for _, level, rows in grouped(payload):
        for row in rows:
            # The chart itself is the compatibility copy of General Scoring.
            for metric in (row, *row["scoringVariants"].values(), row["tierMetrics"]["clearing"]):
                yield level, metric
            if include_pumbility:
                for metric in (*row["pumbilityVariants"].values(), row["tierMetrics"]["pumbility"]):
                    yield level, metric


def apply_tier_overflow(base, *, legacy=False):
    method = base["summary"]["method"]
    if (base.get("schemaVersion") != (161 if legacy else 162) or "clearingCalibration" not in method
            or ("finalAveragePumbility" in method) == legacy or NAME in method):
        raise ValueError("Tier overflow requires the calibrated ratings for its declared calculation order.")
    result = _copy(base)
    result["summary"]["method"][NAME] = dict(LEGACY_POLICY if legacy else POLICY)
    for level, metric in _components(result, include_pumbility=not legacy):
        changes = {}
        point = expand_rating(metric["estimatedDifficulty"], level)
        if point != metric["estimatedDifficulty"]:
            changes.update(_derived(point, level))
            if metric.get("defaultedAtCap"):
                changes["capDefaultDifficulty"] = point
        for side in ("Low", "High"):
            field = f"difficultyCi95{side}"
            bound = expand_rating(metric.get(field), level)
            if bound != metric.get(field):
                changes[field] = bound
                changes[f"difficultyDeltaCi95{side}"] = bound - level - .5
        if changes:
            metric[BASELINE] = _state(metric)
            metric.update(changes)
    return result


def validate_tier_overflow(payload):
    base = _copy(payload)
    legacy = base["summary"]["method"].pop(NAME) == LEGACY_POLICY
    for _, metric in _components(base, include_pumbility=not legacy):
        if BASELINE in metric:
            _restore(metric, metric.pop(BASELINE))
    if apply_tier_overflow(base, legacy=legacy) != payload:
        raise ValueError("Tier overflow differs from the calibrated points or intervals.")
    return base


def calibration_points(payload):
    """Public lists omit private baselines. Undo the expansion for the folder checks."""
    if NAME not in payload["summary"]["method"]:
        return payload
    result = _copy(payload)
    for level, metric in _components(result, include_pumbility=False):
        metric["estimatedDifficulty"] = expand_rating(metric["estimatedDifficulty"], level,
                                                     factor=1 / POLICY["factor"])
    return result


def public_pumbility(scoring, clearing, level):
    """Check a published point or bound using only the two displayed full-precision values."""
    if scoring is None or clearing is None:
        return None
    s = expand_rating(scoring, level, factor=.5)
    c = expand_rating(clearing, level, factor=.5)
    return expand_rating((s + c) / 2, level)
