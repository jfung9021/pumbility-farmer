"""Validation of the approved final ratings, distinct from historical schema IDs."""
from __future__ import annotations

import math
from collections import defaultdict
from statistics import median

GOALS = ("general", "sssplus")
SCHEMA_VERSION = 162
WIDTH_PUBLICATION_VERSIONS = {
    (1, "scoped-final-component-width-v1", 1.): "6.26.0-centered-maximum",
    (2, "scoped-final-component-width-v2", .75): "6.27.0-uniform-width",
}


def approved_publication_version(payload):
    method = payload["summary"]["method"]
    marker = method.get("scopedTierWidth", {})
    version = WIDTH_PUBLICATION_VERSIONS.get((marker.get("version"), marker.get("method"), marker.get("factor")))
    if version is None:
        raise ValueError("Approved width policy differs.")
    if "tierOverflow" in method:
        from tier_overflow import LEGACY_POLICY, POLICY as overflow_policy
        if method["tierOverflow"] not in (LEGACY_POLICY, overflow_policy) or "finalAveragePumbility" not in method:
            raise ValueError("Approved tier overflow policy differs.")
    if "finalAveragePumbility" in method:
        from final_average_pumbility import METRIC_POLICY, POLICY
        from production_tiers import APPROVED_VERSION
        average = method["finalAveragePumbility"]
        declared = method.get("tierMetrics", {}).get("pumbility")
        if (version != "6.27.0-uniform-width" or "centeredMaximumPumbility" in method
                or "scoringCalibration" not in method or "clearingCalibration" not in method
                or any(average.get(k) != v for k, v in POLICY.items())
                or declared is not None and any(declared.get(k) != v for k, v in METRIC_POLICY.items())):
            raise ValueError("Approved final average Pumbility policy differs.")
        if "tierOverflow" not in method:
            return "6.31.0-average-pumbility"
        return "6.32.0-tier-overflow" if method["tierOverflow"] == LEGACY_POLICY else APPROVED_VERSION
    maximum = method.get("centeredMaximumPumbility", {})
    if maximum.get("version") == 2:
        if (version != "6.27.0-uniform-width"
                or maximum.get("method") != "folder-centered-maximum-pumbility-v2"
                or maximum.get("downwardAdjustmentScale") != .5
                or maximum.get("upwardAdjustmentScale") != 1):
            raise ValueError("Approved half-downward Pumbility policy differs.")
        if "clearingCalibration" in method:
            if "scoringCalibration" not in method:
                raise ValueError("Clearing calibration requires calibrated Scoring.")
            return "6.30.0-clearing-range"
        if "scoringCalibration" in method:
            return "6.29.0-scoring-concentration"
        return "6.28.0-half-downward-pumbility"
    if (maximum.get("version") != 1
            or maximum.get("method") != "folder-centered-maximum-pumbility-v1"):
        raise ValueError("Approved maximum Pumbility policy differs.")
    return version


def validate_approved_rating_chain(payload):
    from centered_maximum_pumbility import validate_centered_maximum_pumbility
    from final_folder_centering import validate_final_folder_centering
    from scoped_tier_width import validate_scoped_tier_width
    from observed_capped_clearing import validate_observed_capped_clearing
    from extended_official_clearing import validate_extended_official_clearing
    from level20_scoring_width import validate_level20_scoring_width
    if payload.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("Approved ratings require schema 162.")
    if "finalAveragePumbility" in payload["summary"]["method"]:
        from final_average_pumbility import validate_final_average_pumbility
        from tier_overflow import POLICY, validate_tier_overflow
        overflow = payload["summary"]["method"].get("tierOverflow")
        base = validate_tier_overflow(payload) if overflow == POLICY else payload
        base = validate_final_average_pumbility(base)
        if "tierOverflow" in base["summary"]["method"]:
            base = validate_tier_overflow(base)
    else:
        base = validate_centered_maximum_pumbility(payload)
    if "clearingCalibration" in base["summary"]["method"]:
        from clearing_calibration import validate_clearing_calibration
        base = validate_clearing_calibration(base)
    if "scoringCalibration" in base["summary"]["method"]:
        from scoring_calibration import validate_scoring_calibration
        base = validate_scoring_calibration(base)
    for validate in (validate_final_folder_centering,
                     validate_scoped_tier_width, validate_observed_capped_clearing,
                     validate_extended_official_clearing):
        base = validate(base)
    validate_level20_scoring_width(base)
    validate_public_approved_ratings(payload)
    return base


def validate_public_approved_ratings(payload):
    from tier_overflow import POLICY, calibration_points, public_pumbility
    method = payload["summary"]["method"]
    approved_publication_version(payload)
    calibrated = calibration_points(payload)
    if "clearingCalibration" in method:
        from clearing_calibration import validate_public_clearing
        validate_public_clearing(calibrated)
    if "scoringCalibration" in method:
        from scoring_calibration import validate_public_calibration
        validate_public_calibration(calibrated)
    average = "finalAveragePumbility" in method
    average_first = method.get("tierOverflow") == POLICY
    maximum = method.get("centeredMaximumPumbility", {})
    half_downward = maximum.get("version") == 2
    expected = {"extendedOfficialClearing": (61, "official-clearer-ability-phoenix2-v1"),
        "observedCappedClearing": (158, "official-clearer-ability-observed-capped-v1"),
        "scopedTierWidth": (159, method["scopedTierWidth"]["method"]),
        "finalFolderCentering": (160, "final-all-rated-folder-median-centering-v1")}
    if not average:
        expected["centeredMaximumPumbility"] = (161, "folder-centered-maximum-pumbility-v2" if half_downward
                                               else "folder-centered-maximum-pumbility-v1")
    for name, (schema, identity) in expected.items():
        marker = method.get(name, {})
        expected_version = 2 if (name == "scopedTierWidth" and identity == "scoped-final-component-width-v2"
                                 or name == "centeredMaximumPumbility" and half_downward) else 1
        if (marker.get("version") != expected_version or marker.get("method") != identity
                or marker.get("localOnly") is not False or marker.get("baseSchemaVersion") != schema):
            raise ValueError("Approved production rating policy differs: " + name)
    if not average and (maximum.get("aggregation") != "centered-maximum" or maximum.get("goals") != list(GOALS)):
        raise ValueError("Approved width or maximum policy differs.")
    groups = defaultdict(list)
    for key in ("singles", "doubles"):
        for row in payload[key]:
            groups[(row["type"], row["level"])].append(row)
            if set(row["scoringVariants"]) != set(GOALS) or set(row["pumbilityVariants"]) != set(GOALS):
                raise ValueError("Approved ratings must retain only current scoring goals.")
    for (mode, level), rows in groups.items():
        midpoint = level+.5
        def centered(values, expected_median=midpoint):
            values = [v for v in values if v is not None]
            if values and (not all(math.isfinite(v) for v in values)
                           or not math.isclose(median(values), expected_median, rel_tol=0, abs_tol=1e-8)):
                raise ValueError("An approved final folder median differs from its declared adjustment.")
        centered([r["tierMetrics"]["clearing"]["estimatedDifficulty"] for r in rows])
        for goal in GOALS:
            centered([r["scoringVariants"][goal]["estimatedDifficulty"] for r in rows])
            if average:
                for row in rows:
                    scoring = row["scoringVariants"][goal]["estimatedDifficulty"]
                    clearing = row["tierMetrics"]["clearing"]["estimatedDifficulty"]
                    if average_first:
                        mean = public_pumbility(scoring, clearing, level)
                    else:
                        mean = None if scoring is None or clearing is None else (scoring + clearing) / 2
                    variant = row["pumbilityVariants"][goal]
                    metric = row["tierMetrics"]["pumbility"] if goal == "general" else variant
                    if (metric.get("aggregation") != "average" or metric["estimatedDifficulty"] != mean
                            or variant["estimatedDifficulty"] != mean):
                        raise ValueError("Approved Pumbility differs from its component mean.")
                continue
            raw = [max(r["scoringVariants"][goal]["estimatedDifficulty"],r["tierMetrics"]["clearing"]["estimatedDifficulty"])
                for r in rows if r["scoringVariants"][goal]["estimatedDifficulty"] is not None
                and r["tierMetrics"]["clearing"]["estimatedDifficulty"] is not None]
            full_offset = midpoint-median(raw) if raw else 0.
            offset = full_offset*.5 if half_downward and full_offset < 0 else full_offset
            centered([r["pumbilityVariants"][goal]["estimatedDifficulty"] for r in rows],
                     median(raw)+offset if raw else midpoint)
            marker = method["centeredMaximumPumbility"]["folders"][mode][str(level)][goal]
            if (marker["ratedCharts"] != len(raw)
                    or not math.isclose(marker["offset"],offset,rel_tol=0,abs_tol=1e-8)
                    or half_downward and not math.isclose(marker.get("fullOffset", math.nan),full_offset,rel_tol=0,abs_tol=1e-8)):
                raise ValueError("The maximum centering population differs.")
            for row in rows:
                scoring, clearing = row["scoringVariants"][goal]["estimatedDifficulty"],row["tierMetrics"]["clearing"]["estimatedDifficulty"]
                expected = None if scoring is None or clearing is None else max(scoring,clearing)+offset
                actual = row["pumbilityVariants"][goal]["estimatedDifficulty"]
                if expected is None and actual is not None or expected is not None and (actual is None or abs(actual-expected)>1e-8):
                    raise ValueError("Approved Pumbility differs from its centered maximum.")
