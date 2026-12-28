"""Compare debut adjustments with independent halves of the submitted cohort.

Use a pre-calibration compact release and its matching private Phoenix 2 snapshot.
No player or chart identifiers are written. Splits evaluate the adjustment only,
not an independently trained baseline or the causal effect of practice.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scoring_calibration import (GOALS, POLICY, debut_shift, grouped, inherited_ids,
                                 matched_evidence, reference_values)
from scoring_percentile import collect_percentile_scores


def percentile(value, reference):
    return sum((x < value) + .5 * (x == value) for x in reference) / len(reference)


def compare(rows, scores, goal, inherited, train, held):
    ref = reference_values(scores, train, inherited, goal)
    _, gaps, points = reference_values(scores, held, inherited, goal)
    if min(len(gaps), len(ref[1])) < POLICY["minimumReferences"]:
        return
    for row in rows:
        cid = row["chartId"]
        v, a, b = scores[cid], train[cid], held[cid]
        if (cid in inherited or v is None
                or min(a["matched"], b["matched"]) < POLICY["minimumMatched"]):
            continue
        target = percentile(b[goal], gaps)
        adjustment = debut_shift(a, goal, v, ref)
        matched_only = debut_shift({**a, "reach": POLICY["fullReachRatio"]}, goal, v, (1, *ref[1:]))
        errors = {method: abs(percentile(v + delta, points) - target)
                  for method, delta in (("original", 0.), ("flat", .25),
                                        ("matchedOnly", matched_only), ("participation", adjustment))}
        yield cid, target <= .2, errors


def report(payload, snapshot):
    if "scoringCalibration" in payload["summary"]["method"]:
        raise ValueError("Use the pre-calibration publication for the comparison.")
    boards = defaultdict(dict)
    for (player, cid), score in collect_percentile_scores(snapshot).items():
        boards[cid][player] = score
    splits = {p: hashlib.sha256(p.encode()).digest() for board in boards.values() for p in board}
    inherited = inherited_ids()
    observations = defaultdict(list)
    for _, level, rows in grouped(payload):
        subset = {r["chartId"]: boards[r["chartId"]] for r in rows}
        for split in range(4):
            halves = []
            for side in (0, 1):
                sample = {i: {p: v for p, v in board.items() if splits[p][split] % 2 == side}
                          for i, board in subset.items()}
                evidence = matched_evidence(rows, sample, inherited)
                # Hold participation fixed. Only the outcomes used to estimate
                # matched gaps and the outcomes used to check them are split.
                for cid, item in evidence.items():
                    item["reach"] = len(subset[cid])
                halves.append(evidence)
            for goal in GOALS:
                scores = {r["chartId"]: r["scoringVariants"][goal]["estimatedDifficulty"] for r in rows}
                for train, held in (halves, halves[::-1]):
                    for cid, easy, errors in compare(rows, scores, goal, inherited, train, held):
                        tag = goal + ("-16-19" if level < 20 else "-20+")
                        observations[tag].append((cid, errors))
                        if easy:
                            observations[tag + "-easiest-fifth"].append((cid, errors))
    return {tag: {"charts": len({i for i, _ in values}), "comparisons": len(values),
                  "meanAbsolutePercentilePoints": {
                      k: round(mean(e[k] for _, e in values) * 100, 2) for k in values[0][1]}}
            for tag, values in sorted(observations.items())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tiers", type=Path)
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    print(json.dumps(report(json.loads(args.tiers.read_bytes()), json.loads(args.snapshot.read_bytes())), indent=2))
