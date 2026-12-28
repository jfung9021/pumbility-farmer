"""Align folder spreads with Scoring without reordering Clearing charts."""
from __future__ import annotations

import math

from extended_official_clearing import _same
from final_folder_centering import _restore, _state
from scoring_calibration import GOALS, grouped, in_level, width
from sss_scoring import MODES, _derived

NAME = "clearingCalibration"
BASELINE = NAME + "Baseline"
POLICY = {"method": "clearing-scoring-range-v1", "version": 1, "targetFraction": .70,
          "scoringWeight": .8, "goals": list(GOALS), "reference": "official-level-plus-0.5",
          "radii": ["minimum-70-percent", "p90", "maximum"]}


def _copy(payload):
    result = {**payload, "summary": {**payload["summary"], "method": dict(payload["summary"]["method"])}}
    for _, key in MODES:
        result[key] = [{**r, "tierMetrics": dict(r["tierMetrics"])} for r in payload[key]]
    return result


def _points(rows):
    return [v for r in rows if (v := r["tierMetrics"]["clearing"]["estimatedDifficulty"]) is not None]


def _radii(values, level):
    distances = sorted(abs(v - (level + .5)) for v in values)
    inner = distances[(7 * len(distances) + 9) // 10 - 1]
    index = .9 * (len(distances) - 1)
    low = int(index)
    p90 = distances[low] + (index - low) * (distances[math.ceil(index)] - distances[low])
    # With two or three charts the 70% requirement already includes every chart.
    return inner, max(inner, p90), distances[-1]


def _curve(values, rows, level):
    scores = [[v for row in rows if (v := row["scoringVariants"].get(goal, {}).get("estimatedDifficulty"))
               is not None] for goal in GOALS]
    knots = [[0., 0.]]
    if min(len(values), *map(len, scores)) < 2:
        scale, _ = width(values, level)
        return knots + [[1., scale]], False

    # Blend distances, never a chart's own Scoring and Clearing ratings. One
    # symmetric curve keeps the centered median, including even-sized folders.
    clearing = _radii(values, level)
    general, sssplus = (_radii(s, level) for s in scores)
    for i, (source, a, b) in enumerate(zip(clearing, general, sssplus)):
        if source <= knots[-1][0] + 1e-10:
            continue  # One rating cannot be split across multiple targets.
        target = source + POLICY["scoringWeight"] * ((a + b) / 2 - source)
        if i == 0:
            target = min(.5 - 1e-8, target)
        knots.append([source, target])
    return knots, True


def map_clearing(value, level, knots):
    if value is None or len(knots) == 1:
        return value
    midpoint = level + .5
    distance = abs(value - midpoint)
    for (x0, y0), (x1, y1) in zip(knots, knots[1:]):
        if distance <= x1:
            mapped = y0 + (distance - x0) * (y1 - y0) / (x1 - x0)
            return midpoint + math.copysign(mapped, value - midpoint)
    # Extend the overall scale beyond the observed range for interval endpoints.
    x, y = knots[-1]
    return midpoint + (value - midpoint) * (y / x)


def _adjust(source, level, knots, uses_scoring):
    point = source["estimatedDifficulty"]
    metric = {**source, BASELINE: _state(source), NAME: {"before": point, "usesScoring": uses_scoring}}
    metric.update(_derived(map_clearing(point, level, knots), level))
    for side in ("Low", "High"):
        field = f"difficultyCi95{side}"
        if field in metric:
            value = metric[field] = map_clearing(source[field], level, knots)
            metric[f"difficultyDeltaCi95{side}"] = None if value is None else value - level - .5
    if metric.get("defaultedAtCap"):
        metric["capDefaultDifficulty"] = metric["estimatedDifficulty"]
    return metric


def apply_clearing_calibration(base):
    method = base["summary"]["method"]
    if base.get("schemaVersion") != 161 or "scoringCalibration" not in method or NAME in method:
        raise ValueError("Clearing width requires the centered, scoring-calibrated generation.")
    result = _copy(base)
    folders = {}
    for mode, level, rows in grouped(result):
        values = _points(rows)
        knots, uses_scoring = _curve(values, rows, level)
        if any(x != y for x, y in knots):
            for row in rows:
                source = row["tierMetrics"]["clearing"]
                if source["estimatedDifficulty"] is not None:
                    row["tierMetrics"]["clearing"] = _adjust(source, level, knots, uses_scoring)
        folders.setdefault(mode, {})[str(level)] = {
            "rated": len(values), "beforeInLevel": sum(in_level(v, level) for v in values),
            "knots": knots, "usesScoring": uses_scoring,
            "inLevel": sum(in_level(v, level) for v in _points(rows))}
    result["summary"]["method"][NAME] = {**POLICY, "folders": folders}
    return result


def validate_clearing_calibration(payload):
    base = _copy(payload)
    base["summary"]["method"].pop(NAME)
    for _, _, rows in grouped(base):
        for row in rows:
            current = row["tierMetrics"]["clearing"]
            if BASELINE in current:
                metric = dict(current)
                previous = metric.pop(BASELINE)
                metric.pop(NAME)
                _restore(metric, previous)
                row["tierMetrics"]["clearing"] = metric
    if apply_clearing_calibration(base) != payload:
        raise ValueError("Clearing calibration differs from the saved points or intervals.")
    return base


def validate_public_clearing(payload):
    policy = payload["summary"]["method"][NAME]
    if any(policy.get(k) != v for k, v in POLICY.items()):
        raise ValueError("Clearing calibration policy differs.")
    for mode, level, rows in grouped(payload):
        stats = policy["folders"][mode][str(level)]
        final = _points(rows)
        knots = stats["knots"]
        if (not knots or knots[0] != [0., 0.] or
                any(x1 <= x0 or y1 <= y0 for (x0, y0), (x1, y1) in zip(knots, knots[1:]))):
            raise ValueError("Clearing calibration must preserve order and midpoint.")
        inverse = [[y, x] for x, y in knots]
        original = [map_clearing(v, level, inverse) for v in final]
        expected, uses_scoring = _curve(original, rows, level)
        before = sum(in_level(v, level) for v in original)
        after = sum(in_level(v, level) for v in final)
        if (stats["rated"] != len(final) or stats["inLevel"] != after or stats["beforeInLevel"] != before
                or stats["usesScoring"] != uses_scoring or not _same(knots, expected)
                or 10 * after < 7 * len(final)):
            raise ValueError("Clearing spread differs from the centered folder policy.")
