"""Read back a published Phoenix 2 list and its lazy chart evidence."""
from __future__ import annotations

import argparse
import math
import statistics
import time

import requests
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pumbility_contract import require_current_tiers


def verify(base_url: str) -> dict:
    started = time.perf_counter()
    response = requests.get(base_url.rstrip("/") + "/api/tier-list", params={"fresh": 1}, timeout=120)
    response.raise_for_status()
    payload = response.json()
    require_current_tiers(payload)
    assert payload["schemaVersion"] == 162, "Expected current average Pumbility ratings"
    assert len(response.content) <= 12_000_000, "Expanded list exceeds 12 MB"
    method = payload["summary"]["method"]
    publication = method["productionTierPublication"]
    from approved_tier_ratings import validate_public_approved_ratings
    from clearing_calibration import map_clearing
    from production_tiers import APPROVED_VERSION
    from tier_overflow import POLICY, expand_rating, public_pumbility
    assert publication["method"] == APPROVED_VERSION
    assert method["tierOverflow"] == POLICY
    validate_public_approved_ratings(payload)
    assert publication["scoreFetches"] == publication["recommendationFits"] == 0
    assert method["submittedSssplusCalibration"]["localOnly"] is False
    assert method["submittedSssplusCalibration"]["version"] == 2
    folders = {}
    examples = []
    assert method["finalAveragePumbility"]["aggregation"] == "average"
    assert method["scopedTierWidth"]["factor"] == .75
    for key in ("singles", "doubles"):
        for level in sorted({row["level"] for row in payload[key]}):
            rows = [row for row in payload[key] if row["level"] == level]
            for goal in ("general", "sssplus"):
                rated = [r["scoringVariants"][goal]["estimatedDifficulty"] for r in rows
                         if r["scoringVariants"][goal]["estimatedDifficulty"] is not None]
                if rated:
                    assert math.isclose(statistics.median(rated), level + .5, abs_tol=1e-8)
                for row in rows:
                    scoring = row["scoringVariants"][goal]["estimatedDifficulty"]
                    clearing = row["tierMetrics"]["clearing"]["estimatedDifficulty"]
                    expected = public_pumbility(scoring, clearing, level)
                    assert row["pumbilityVariants"][goal]["estimatedDifficulty"] == expected, (row["chartId"], goal)
                folders[f"{key}-{level}-{goal}"] = len(rated)
            examples.append(max(rows, key=lambda r: sum(
                v is not None and abs(v - level - .5) > .5 for v in (
                    r["scoringVariants"]["general"]["estimatedDifficulty"],
                    r["scoringVariants"]["sssplus"]["estimatedDifficulty"],
                    r["tierMetrics"]["clearing"]["estimatedDifficulty"]))))
    intervals = 0
    for row in examples:
        detail = requests.get(base_url.rstrip("/") + "/api/tier-list/chart",
                              params={"chartId": row["chartId"], "generatedAtUtc": payload["generatedAtUtc"]},
                              timeout=60)
        detail.raise_for_status()
        evidence = detail.json()
        require_current_tiers(evidence)
        assert evidence["generatedAtUtc"] == payload["generatedAtUtc"]
        chart = evidence["chart"]
        clearing = chart["tierMetrics"]["clearing"]
        assert clearing["estimatedDifficulty"] == row["tierMetrics"]["clearing"]["estimatedDifficulty"]
        folder = method["clearingCalibration"]["folders"][row["type"]][str(row["level"])]
        if clearing["estimatedDifficulty"] is not None and any(x != y for x, y in folder["knots"]):
            adjustment = clearing["clearingCalibration"]
            assert adjustment["usesScoring"] == folder["usesScoring"]
            calibrated = map_clearing(adjustment["before"], row["level"], folder["knots"])
            assert math.isclose(expand_rating(calibrated, row["level"]),
                                clearing["estimatedDifficulty"], rel_tol=0, abs_tol=1e-8)
        for goal in ("general", "sssplus"):
            metric = chart["scoringVariants"][goal]
            listed = row["scoringVariants"][goal]
            assert metric["estimatedDifficulty"] == listed["estimatedDifficulty"]
            assert (chart["pumbilityVariants"][goal]["estimatedDifficulty"]
                    == row["pumbilityVariants"][goal]["estimatedDifficulty"])
            if metric["estimatedDifficulty"] is not None:
                adjustment = metric["scoringCalibration"]
                moved = adjustment["before"] + adjustment["debutAdjustment"] + adjustment["folderOffset"]
                midpoint = row["level"] + .5
                calibrated = midpoint + (moved - midpoint) * adjustment["scale"]
                assert math.isclose(expand_rating(calibrated, row["level"]),
                                    metric["estimatedDifficulty"], rel_tol=0, abs_tol=1e-8)
            # The browser list projects points. Optional intervals live in chart details.
            low, high = metric.get("difficultyCi95Low"), metric.get("difficultyCi95High")
            if low is not None or high is not None:
                assert low is not None and high is not None
                assert math.isfinite(low) and math.isfinite(high) and low <= high
                intervals += 1
            for field in ("difficultyCi95Low", "difficultyCi95High"):
                if field in listed:
                    assert metric.get(field) == listed[field]
                expected = None if metric["estimatedDifficulty"] is None else public_pumbility(
                    metric.get(field), clearing["estimatedDifficulty"], row["level"])
                assert chart["pumbilityVariants"][goal].get(field) == expected, (row["chartId"], goal, field)
        assert chart["chartId"] == row["chartId"]
    assert intervals > 0, "No chart confidence intervals returned"
    return {"intervalsVerified": intervals, "schemaVersion": 162, "generatedAtUtc": payload["generatedAtUtc"],
            "responseBytes": len(response.content), "seconds": round(time.perf_counter()-started, 2),
            "folders": folders, "averagePumbilityVerified": True, "chartDetailsVerified": len(examples),
            "publication": publication}


if __name__ == "__main__":
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="https://pumbility-farmer.vercel.app")
    args = parser.parse_args()
    print(json.dumps(verify(args.base_url)), flush=True)
