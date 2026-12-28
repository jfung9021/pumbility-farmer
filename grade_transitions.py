"""Private submitted-score evidence for empirical grade transition analysis.

This module deliberately does not use official performance rows.  Current chart
metadata supplies the chart identity, mode and level.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any, Mapping, Sequence

from phoenix2_pumbility import grade_for_score


MODES = ("Single", "Double")
SSS_THRESHOLD = 990_000
SSSPLUS_THRESHOLD = 995_000
RANK_POSITION = 10


def _finite_score(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and 0 <= number <= 1_000_000 else None


def _positive_integer(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number <= 0 or not number.is_integer():
        return None
    return int(number)


def _identifier(value: object) -> str:
    return str(value or "").strip()


def _chart_id(row: Mapping[str, Any]) -> str:
    return _identifier(row.get("id") or row.get("chartId"))


def prepare_evidence(
    phoenix2: Mapping[str, Any],
    current_charts: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Retain each account's highest submitted Phoenix 2 score per current chart."""
    if phoenix2.get("mix", "Phoenix2") != "Phoenix2":
        raise ValueError("Grade transitions require a Phoenix 2 snapshot.")
    catalog: dict[str, dict[str, Any]] = {}
    invalid_catalog = 0
    for raw_chart in current_charts:
        if not isinstance(raw_chart, Mapping) or raw_chart.get("mix", "Phoenix2") != "Phoenix2":
            invalid_catalog += 1
            continue
        cid = _chart_id(raw_chart)
        mode, level = raw_chart.get("type"), _positive_integer(raw_chart.get("level"))
        if not cid or mode not in MODES or level is None:
            invalid_catalog += 1
            continue
        catalog[cid] = {**raw_chart, "id": cid, "type": mode, "mode": mode, "level": level}

    source_charts = {
        _chart_id(chart): chart for chart in phoenix2.get("charts", [])
        if isinstance(chart, Mapping) and chart.get("mix", "Phoenix2") == "Phoenix2" and _chart_id(chart)
    }
    records: dict[tuple[str, str], dict[str, Any]] = {}
    rejected: Counter[str] = Counter()
    input_rows = accepted_rows = 0
    for row in phoenix2.get("scores", []):
        input_rows += 1
        if not isinstance(row, Mapping):
            rejected["invalid-row"] += 1
            continue
        player, cid = _identifier(row.get("playerId")), _identifier(row.get("chartId"))
        if row.get("mix", "Phoenix2") != "Phoenix2":
            rejected["wrong-mix"] += 1
            continue
        if not player or not cid:
            rejected["missing-identity"] += 1
            continue
        chart = catalog.get(cid)
        if chart is None:
            rejected["outside-current-catalog"] += 1
            continue
        if bool(row.get("isBroken", False)):
            rejected["broken-record"] += 1
            continue
        source_chart = source_charts.get(cid)
        if source_chart is None or source_chart.get("type") != chart["type"]:
            rejected["incompatible-source-mode"] += 1
            continue
        raw_score = _finite_score(row.get("score"))
        if raw_score is None:
            rejected["invalid-score"] += 1
            continue
        score = raw_score
        accepted_rows += 1
        key = player, cid
        previous = records.get(key)
        if previous is not None and score <= previous["score"]:
            continue
        records[key] = {
            "playerId": player,
            "chartId": cid,
            "mode": chart["type"],
            "type": chart["type"],
            "level": chart["level"],
            "score": float(score),
            "rawScore": raw_score,
            "grade": grade_for_score(score),
            "recordedAt": row.get("recordedAt") if isinstance(row.get("recordedAt"), str) else None,
        }
    return {
        "catalog": catalog,
        "records": records,
        "diagnostics": {
            "currentCatalogCharts": len(catalog),
            "invalidOrUnsupportedCatalogRows": invalid_catalog,
            "inputRows": input_rows,
            "eligibleRows": accepted_rows,
            "rejectedRows": input_rows - accepted_rows,
            "rejectionCounts": dict(sorted(rejected.items())),
            "distinctRecords": len(records),
            "observedAccounts": len({player for player, _ in records}),
        },
    }


def _rank_distinct(records: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Deduplicate chart identities before assigning deterministic rank positions."""
    distinct: dict[str, Mapping[str, Any]] = {}
    for record in records:
        cid = _identifier(record.get("chartId"))
        score = _finite_score(record.get("score"))
        if not cid or score is None:
            continue
        previous = distinct.get(cid)
        if previous is None or score > float(previous["score"]):
            distinct[cid] = record
    return sorted(distinct.values(), key=lambda row: (-float(row["score"]), str(row["chartId"])))


def index_evidence(prepared: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Index complete account histories without restricting output difficulty."""
    histories: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for record in prepared["records"].values():
        histories[record["playerId"]].append(record)
    profiles: dict[str, dict[str, Any]] = {}
    for player, history in sorted(histories.items()):
        folders: dict[tuple[str, int], list[Mapping[str, Any]]] = defaultdict(list)
        for record in history:
            folders[(record["mode"], record["level"])].append(record)
        ordered_folders = {key: _rank_distinct(rows) for key, rows in sorted(folders.items())}
        same_mode = {mode: sum(len(rows) for (folder_mode, _), rows in ordered_folders.items()
                               if folder_mode == mode) for mode in MODES}
        profiles[player] = {
            "submittedScoreCount": sum(same_mode.values()),
            "sameModeScoreCounts": same_mode,
            "folders": ordered_folders,
            "sssCounts": {key: sum(float(row["score"]) >= SSS_THRESHOLD for row in rows)
                          for key, rows in ordered_folders.items()},
            "sssplusCounts": {key: sum(float(row["score"]) >= SSSPLUS_THRESHOLD for row in rows)
                              for key, rows in ordered_folders.items()},
        }
    return profiles


def folder_result(
    records: Sequence[Mapping[str, Any]], *, rank_position: int = RANK_POSITION,
) -> dict[str, Any]:
    """Return the requested ranked grade, or distinct clears below that rank."""
    if type(rank_position) is not int or rank_position not in (5, 10):
        raise ValueError("rank_position must be 5 or 10")
    ranked = _rank_distinct(records)
    has_grade = len(ranked) >= rank_position
    score = float(ranked[rank_position - 1]["score"]) if has_grade else None
    result = {
        "resultKind": "grade" if has_grade else "clear-count",
        "recordedClearCount": len(ranked),
        "rankPosition": rank_position,
        "rankScore": score,
        "rankGrade": grade_for_score(score) if has_grade else None,
    }
    if rank_position == 10:
        result.update(tenthScore=score, tenthGrade=result["rankGrade"])
    return result


def highest_qualifying_level(
    profile: Mapping[str, Any], mode: str, *, score_target: int = SSSPLUS_THRESHOLD,
) -> int | None:
    """Highest current same-mode level with five target achievements, over all history."""
    if mode not in MODES or type(score_target) is not int or score_target not in (SSS_THRESHOLD, SSSPLUS_THRESHOLD):
        raise ValueError("Highest-level classification requires Single/Double and an SSS or SSS+ target.")
    count_key = "sssCounts" if score_target == SSS_THRESHOLD else "sssplusCounts"
    levels = [level for (chart_mode, level), count in profile[count_key].items()
              if chart_mode == mode and count >= 5]
    return max(levels) if levels else None


def qualify_cohort(
    index: Mapping[str, Mapping[str, Any]],
    mode: str,
    baseline_level: int,
    *,
    minimum_scores: int = 200,
    same_mode_gate: bool = False,
    require_next_level_coverage: bool = False,
    score_target: int = SSS_THRESHOLD,
    cohort_rule: str = "reference-next",
    rank_position: int = RANK_POSITION,
) -> list[str]:
    """Select the fixed N/N+1 achievement cohort with the requested activity gate."""
    if mode not in MODES:
        raise ValueError("Grade transition cohorts support Single and Double only.")
    level = _positive_integer(baseline_level)
    if level is None:
        raise ValueError("Baseline level must be a positive integer.")
    if isinstance(minimum_scores, bool) or not isinstance(minimum_scores, int) or minimum_scores < 0:
        raise ValueError("Minimum submitted scores must be a nonnegative integer.")
    if type(score_target) is not int or score_target not in (SSS_THRESHOLD, SSSPLUS_THRESHOLD):
        raise ValueError("Score target must be 990000 (SSS) or 995000 (SSS+).")
    if cohort_rule not in ("reference-next", "highest-five"):
        raise ValueError("Cohort rule must be reference-next or highest-five.")
    if type(rank_position) is not int or rank_position not in (5, 10):
        raise ValueError("rank_position must be 5 or 10")
    count_key = "sssCounts" if score_target == SSS_THRESHOLD else "sssplusCounts"
    result = []
    for player, profile in index.items():
        submitted = (profile["sameModeScoreCounts"].get(mode, 0) if same_mode_gate
                     else profile["submittedScoreCount"])
        if submitted < minimum_scores:
            continue
        if cohort_rule == "highest-five":
            if highest_qualifying_level(profile, mode, score_target=score_target) != level:
                continue
        else:
            if profile[count_key].get((mode, level), 0) < 10:
                continue
            if profile[count_key].get((mode, level + 1), 0) >= 5:
                continue
        if require_next_level_coverage and len(profile["folders"].get((mode, level + 1), [])) < rank_position:
            continue
        result.append(player)
    return sorted(result)
