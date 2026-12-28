"""Shared ranking and recomposition after a tier component changes."""
from __future__ import annotations

import copy
from collections import defaultdict

from pumbility_average import average_difficulties
from sss_scoring import _derived
from tier_difficulty import EVIDENCE_ORDER


def _rank_pumbility(rows: list[dict], goal: str) -> None:
    groups = defaultdict(list)
    for row in rows:
        metric = row["pumbilityVariants"][goal]
        if metric["estimatedDifficulty"] is not None:
            groups[row["level"]].append(row)
    for group in groups.values():
        group.sort(key=lambda row: (row["pumbilityVariants"][goal]["estimatedDifficulty"],
            row["pumbilityVariants"][goal]["initialFit"]["estimatedDifficulty"],
            row.get("songName") or "", str(row["chartId"])))
        for rank, row in enumerate(group, 1):
            metric = row["pumbilityVariants"][goal]
            metric.update(levelRank=rank, levelComparisonCharts=len(group))
            metric["initialFit"].update(levelRank=rank, levelComparisonCharts=len(group))


def _refresh_general(row: dict) -> None:
    metric = copy.deepcopy(row["tierMetrics"]["pumbility"])
    scoring = row["scoringVariants"]["general"]
    clearing = row["tierMetrics"]["clearing"]
    value = average_difficulties(scoring["estimatedDifficulty"], clearing["estimatedDifficulty"])
    raw = average_difficulties(scoring["initialFit"]["estimatedDifficulty"], clearing["initialFit"]["estimatedDifficulty"])
    metric.update(_derived(value, row["level"]), aggregation="average", levelRank=None, levelComparisonCharts=None,
        scoringSupportCount=int(scoring.get("nContributors") or row.get("nContributors") or 0),
        clearingSupportCount=int(clearing.get("ratedClearCount") or 0),
        evidenceStatus="Unrated" if value is None else EVIDENCE_ORDER[min(
            EVIDENCE_ORDER.index(scoring["evidenceStatus"]), EVIDENCE_ORDER.index(clearing["evidenceStatus"]))])
    metric.setdefault("initialFit", {}).update(_derived(raw, row["level"]), levelRank=None, levelComparisonCharts=None)
    row["tierMetrics"]["pumbility"] = metric
    row["pumbilityVariants"]["general"] = copy.deepcopy(metric)
