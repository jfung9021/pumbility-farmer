"""Publish the unrounded mean of the two calibrated tier-list metrics."""
from __future__ import annotations

from centered_maximum_pumbility import _copy
from pumbility_average import AVERAGE_CALCULATION, average_difficulties
from retained_tiers import GOALS
from scoring_calibration import grouped
from sss_scoring import _derived, payload_sha256

NAME = "finalAveragePumbility"
BASELINE = NAME + "Baseline"
INTERVAL = "conditional-scoring-fixed-clearing-average-v1"
POLICY = {"method": "final-average-pumbility-v1", "version": 1, "baseSchemaVersion": 161,
          "localOnly": False, "goals": list(GOALS), "aggregation": "average", "requiresBoth": True,
          "calculation": AVERAGE_CALCULATION, "intervalMethod": INTERVAL}
METRIC_POLICY = {"version": 8, "aggregation": "average", "requiresBoth": True,
                 "calculation": AVERAGE_CALCULATION}


def apply_final_average_pumbility(base):
    method = base["summary"]["method"]
    if (base.get("schemaVersion") != 161 or "clearingCalibration" not in method
            or BASELINE in base or NAME in method or "centeredMaximumPumbility" in method):
        raise ValueError("Pumbility averaging requires calibrated scoring and clearing.")
    result = _copy(base)
    result["schemaVersion"] = 162
    result[BASELINE] = method.get("tierMetrics", {}).get("pumbility")
    if result[BASELINE] is not None:
        result["summary"]["method"]["tierMetrics"]["pumbility"] = {**result[BASELINE], **METRIC_POLICY}
    result["summary"]["method"][NAME] = {**POLICY, "basePayloadSha256": payload_sha256(base)}
    for _, level, rows in grouped(result):
        for row in rows:
            row[BASELINE] = {"pumbility": row["tierMetrics"]["pumbility"],
                             "pumbilityVariants": row["pumbilityVariants"]}
            row["pumbilityVariants"] = {}
            clearing = row["tierMetrics"]["clearing"]["estimatedDifficulty"]
            for goal in GOALS:
                scoring = row["scoringVariants"][goal]
                point = average_difficulties(scoring["estimatedDifficulty"], clearing)
                metric = dict(row[BASELINE]["pumbilityVariants"][goal])
                metric.pop("finalFolderCentering", None)
                metric.update(_derived(point, level), aggregation="average", intervalMethod=INTERVAL,
                              levelRank=None, levelComparisonCharts=None)
                for side in ("Low", "High"):
                    field = f"difficultyCi95{side}"
                    value = None if point is None else average_difficulties(scoring.get(field), clearing)
                    metric[field] = value
                    metric[f"difficultyDeltaCi95{side}"] = None if value is None else value - level - .5
                row["pumbilityVariants"][goal] = metric
        for goal in GOALS:
            rated = [r for r in rows if r["pumbilityVariants"][goal]["estimatedDifficulty"] is not None]
            rated.sort(key=lambda r: (r["pumbilityVariants"][goal]["estimatedDifficulty"],
                                      r.get("songName") or "", str(r["chartId"])))
            for rank, row in enumerate(rated, 1):
                row["pumbilityVariants"][goal].update(levelRank=rank, levelComparisonCharts=len(rated))
        for row in rows:
            row["tierMetrics"]["pumbility"] = dict(row["pumbilityVariants"]["general"])
    return result


def validate_final_average_pumbility(payload):
    base = _copy(payload)
    base["schemaVersion"] = 161
    method = base["summary"]["method"]
    method.pop(NAME)
    old_policy = base.pop(BASELINE)
    if old_policy is not None:
        method["tierMetrics"]["pumbility"] = old_policy
    for _, _, rows in grouped(base):
        for row in rows:
            old = row.pop(BASELINE)
            row["tierMetrics"]["pumbility"] = old["pumbility"]
            row["pumbilityVariants"] = old["pumbilityVariants"]
    if apply_final_average_pumbility(base) != payload:
        raise ValueError("Final Pumbility differs from the calibrated component mean or saved evidence.")
    return base
