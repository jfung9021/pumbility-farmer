"""Final Scoring scale for Phoenix 2, before maximum Pumbility.

The private replay stores only chart-level sufficient statistics. Submitted
identities never leave matched_evidence and never join official identities.
"""
from __future__ import annotations

import json
import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from pathlib import Path
from statistics import median

from sss_scoring import MODES, RANK_FIELDS, _derived, payload_sha256
from tier_postprocessing import FIT_FIELDS, _rank_scoring

NAME = "scoringCalibration"
BASELINE = "scoringCalibrationBaseline"
GOALS = ("general", "sssplus")
CATALOG = Path(__file__).parent / "config/phoenix2-debut-charts.json"
POLICY = {
    "version": 1, "method": "matched-debut-and-folder-concentration-v1",
    "targetFraction": .70, "goals": list(GOALS), "compressionOnly": True,
    "minimumOtherCharts": 4, "minimumMatched": 10, "minimumReferenceMatched": 5,
    "minimumReferences": 20, "pointLimit": 40000, "maxAdjustment": .5,
    "fullReachRatio": 3, "fullSupport": 20, "sssplusMinimumLevel": 20,
    "intervals": "conditional-fixed-chart-shift-and-folder-scale",
}


def inherited_ids():
    return set(json.loads(CATALOG.read_bytes())["inheritedChartIds"])


def matched_evidence(rows, boards, inherited):
    """Compare a player only to other inherited clears from the same folder."""
    totals = defaultdict(lambda: [0, 0, 0])
    for row in rows:
        cid = row["chartId"]
        if cid in inherited:
            for player, score in boards.get(cid, {}).items():
                t = totals[player]
                t[0] += 1
                t[1] += score
                t[2] += score >= 995000
    evidence = {}
    for row in rows:
        cid = row["chartId"]
        board = boards.get(cid, {})
        gaps, hits = [], []
        for player, score in board.items():
            n, total, achieved = totals.get(player, (0, 0, 0))
            others = n - int(cid in inherited)
            if others < POLICY["minimumOtherCharts"]:
                continue
            # Subtracting n copies cancels the focal score in its own reference set.
            gap = (total - n * score) / others
            limit = POLICY["pointLimit"]
            gaps.append(min(limit, max(-limit, gap)))
            hits.append((achieved - n * (score >= 995000)) / others)
        evidence[cid] = {"reach": len(board), "matched": len(gaps),
                         "general": math.fsum(gaps) / len(gaps) if gaps else None,
                         "sssplus": math.fsum(hits) / len(hits) if hits else None}
    return evidence


def grouped(payload):
    for mode, key in MODES:
        folders = defaultdict(list)
        for row in payload[key]:
            folders[row["level"]].append(row)
        for level, rows in sorted(folders.items()):
            yield mode, level, rows


def reference_values(scores, evidence, inherited, goal):
    older = [i for i in scores if i in inherited]
    reach = median(evidence[i]["reach"] for i in older) if older else 0
    refs = [i for i in older if scores[i] is not None
            and evidence[i]["matched"] >= POLICY["minimumReferenceMatched"]]
    return reach, sorted(evidence[i][goal] for i in refs), sorted(scores[i] for i in refs)


def debut_shift(item, goal, point, reference):
    reach, gaps, points = reference
    if (point is None or item["matched"] < POLICY["minimumMatched"] or reach <= 0
            or item["reach"] <= reach or len(gaps) < POLICY["minimumReferences"]
            or gaps[0] == gaps[-1]):
        return 0.
    gap = item[goal]
    percentile = (bisect_left(gaps, gap) + bisect_right(gaps, gap)) / (2 * len(gaps))
    index = percentile * (len(points) - 1)
    low = int(index)
    implied = points[low] + (index - low) * (points[math.ceil(index)] - points[low])
    strength = min(1., (item["reach"] / reach - 1) / (POLICY["fullReachRatio"] - 1))
    support = min(1., item["matched"] / POLICY["fullSupport"])
    return min(POLICY["maxAdjustment"], max(0., (implied - point) / 2)) * strength * support


def in_level(point, level):
    # Same truncation tolerance as formatEstimatedDifficulty in the browser.
    return math.trunc(point * 10 + 1e-9) // 10 == level


def width(values, level):
    needed = (7 * len(values) + 9) // 10
    count = sum(in_level(v, level) for v in values)
    if count >= needed:
        return 1., count
    radius = sorted(abs(v - level - .5) for v in values)[needed - 1]
    # x+1 is outside the folder even after display truncation. Keep ties intact.
    return min(1., (.5 - 1e-8) / radius), count


def _transform(metric, level, shift, offset, scale):
    def adjust(v):
        if v is None:
            return None
        moved = v + shift + offset
        return moved if scale == 1 else level + .5 + (moved - level - .5) * scale

    point = metric["estimatedDifficulty"]
    if point is None:
        return
    metric[NAME] = {"before": point, "debutAdjustment": shift, "folderOffset": offset, "scale": scale}
    metric.update(_derived(adjust(point), level))
    for side in ("Low", "High"):
        key = f"difficultyCi95{side}"
        if key in metric:
            v = metric[key] = adjust(metric[key])
            metric[f"difficultyDeltaCi95{side}"] = None if v is None else v - level - .5


def _folder(rows, level, goal, evidence, inherited):
    scores = {r["chartId"]: r["scoringVariants"][goal]["estimatedDifficulty"] for r in rows}
    refs = reference_values(scores, evidence, inherited, goal)
    eligible = goal == "general" or level >= POLICY["sssplusMinimumLevel"]
    shifts = {i: debut_shift(evidence[i], goal, v, refs) if eligible and i not in inherited else 0.
              for i, v in scores.items()}
    moved = [v + shifts[i] for i, v in scores.items() if v is not None]
    offset = level + .5 - median(moved) if any(shifts.values()) else 0.
    scale, before = width([v + offset for v in moved], level)
    for row in rows:
        shift = shifts[row["chartId"]]
        _transform(row["scoringVariants"][goal], level, shift, offset, scale)
        if goal == "general":
            _transform(row, level, shift, offset, scale)
    final = [r["scoringVariants"][goal]["estimatedDifficulty"] for r in rows]
    after = sum(in_level(v, level) for v in final if v is not None)
    return {"rated": len(moved), "beforeCompression": before, "inLevel": after, "scale": scale,
            "folderOffset": offset, "adjustedDebuts": sum(x > 0 for x in shifts.values())}


def _state(metric):
    return {k: metric[k] for k in FIT_FIELDS if k in metric}


def _copy(payload):
    result = {**payload, "summary": {**payload["summary"], "method": dict(payload["summary"]["method"])}}
    for _, key in MODES:
        result[key] = [{**r, "scoringVariants": {g: dict(m) for g, m in r["scoringVariants"].items()}}
                       for r in payload[key]]
    return result


def _calculate(base, evidence, inherited):
    result = _copy(base)
    folders = {}
    for mode, level, rows in grouped(result):
        for row in rows:
            row[BASELINE] = {"chart": _state(row), **{g: _state(row["scoringVariants"][g]) for g in GOALS}}
        folders.setdefault(mode, {})[str(level)] = {
            g: _folder(rows, level, g, evidence, inherited) for g in GOALS}
    for _, key in MODES:
        for goal in GOALS:
            proxies = [{**r, **r["scoringVariants"][goal]} for r in result[key]]
            _rank_scoring(proxies)
            for row, proxy in zip(result[key], proxies):
                ranks = {k: proxy[k] for k in RANK_FIELDS}
                row["scoringVariants"][goal].update(ranks)
                if goal == "general":
                    row.update(ranks)
    result[BASELINE] = evidence
    result["summary"]["method"][NAME] = {**POLICY, "folders": folders,
        "evidenceSha256": payload_sha256(evidence), "catalogSha256": payload_sha256(sorted(inherited))}
    return result


def apply_scoring_calibration(base, boards):
    if base.get("schemaVersion") != 161 or NAME in base["summary"]["method"] or BASELINE in base:
        raise ValueError("Scoring calibration requires unadjusted centered production tiers.")
    inherited = inherited_ids()
    evidence = {}
    for _, _, rows in grouped(base):
        evidence.update(matched_evidence(rows, boards, inherited))
    return _calculate(base, evidence, inherited)


def validate_scoring_calibration(payload):
    base = _copy(payload)
    evidence = base.pop(BASELINE)
    base["summary"]["method"].pop(NAME)
    for _, key in MODES:
        for row in base[key]:
            old = row.pop(BASELINE)
            for name, metric in (("chart", row), *row["scoringVariants"].items()):
                for field in (*FIT_FIELDS, NAME):
                    metric.pop(field, None)
                metric.update(old[name])
    if _calculate(base, evidence, inherited_ids()) != payload:
        raise ValueError("Final scoring calibration differs from its saved evidence.")
    return base


def validate_public_calibration(payload):
    policy = payload["summary"]["method"][NAME]
    if any(policy.get(k) != v for k, v in POLICY.items()):
        raise ValueError("Scoring calibration policy differs.")
    for mode, level, rows in grouped(payload):
        for goal in GOALS:
            stats = policy["folders"][mode][str(level)][goal]
            points = [r["scoringVariants"][goal]["estimatedDifficulty"] for r in rows]
            n = sum(v is not None for v in points)
            count = sum(in_level(v, level) for v in points if v is not None)
            before, scale = stats["beforeCompression"], stats["scale"]
            if (n != stats["rated"] or count != stats["inLevel"] or 10 * count < 7 * n
                    or not 0 < scale <= 1 or not 0 <= before <= count
                    or (scale == 1) != (10 * before >= 7 * n)
                    or scale == 1 and before != count):
                raise ValueError("Final scoring concentration differs from the folder policy.")
