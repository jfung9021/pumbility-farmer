"""Aggregate-only exports for the submitted SSS grade-transition research."""
from __future__ import annotations

import csv
import io
import json
from collections import Counter
from typing import Any, Mapping

from phoenix2_pumbility import GRADE_BANDS


SENSITIVITY_LABELS = {
    "same_mode_200": "200 scores in the same mode",
    "next_level_coverage": "At least ten N+1 records",
}


def _cohort_description(configuration: Mapping[str, Any]) -> str:
    grade = configuration.get("baselineGrade", "SSS")
    threshold = configuration.get("sssThreshold", 990000)
    if configuration.get("cohortRule") == "highest-five":
        return (f"Each player is assigned to the highest same-mode difficulty with at least five "
                f"distinct {grade}-or-better charts ({threshold:,} points). Classification considers "
                "all current levels, including levels outside the displayed 16–23 range.")
    return (f"The cohort requires at least ten {grade}-or-better charts ({threshold:,} points) at N "
            "and fewer than five at N+1.")


def combined_median(cell: Mapping[str, Any]) -> dict[str, Any]:
    """Presentation median: counts below the rank, then F..SSS+, across all players."""
    players = cell["cohortPlayers"]
    if not players:
        return {"kind": "empty-cohort", "label": "No qualifying players", "grade": None, "clears": None}
    if not cell["catalogTargetCharts"]:
        return {"kind": "no-charts", "label": "No charts", "grade": None, "clears": 0}
    bins = [("clear-count", count, cell["clearCountHistogram"].get(str(count), 0))
            for count in range(cell.get("rankPosition", 10))]
    bins += [("grade", grade, cell["gradeCounts"].get(grade, 0)) for _, grade, _ in reversed(GRADE_BANDS)]
    if sum(count for _, _, count in bins) != players:
        raise ValueError("Combined median requires one grade or clear-count result per cohort player.")
    position = (players + 1) // 2
    cumulative = 0
    for kind, value, count in bins:
        cumulative += count
        if cumulative >= position:
            if kind == "grade":
                return {"kind": kind, "label": value, "grade": value, "clears": None}
            label = "No clears" if value == 0 else f"{value} {'clear' if value == 1 else 'clears'}"
            return {"kind": kind, "label": label, "grade": None, "clears": value}
    raise ValueError("Combined median has no populated result.")


def render_median_tables(payload: Mapping[str, Any]) -> str:
    baseline_grade = payload["configuration"].get("baselineGrade", "SSS")
    minimum_scores = payload["configuration"].get("minimumSubmittedScores", 200)
    rank_position = payload["configuration"].get("rankPosition", 10)
    rank_name = "fifth" if rank_position == 5 else "tenth"
    cells = payload["primary"]["cells"]
    lines = [f"# {baseline_grade} baseline whole-cohort median tables", "",
             _cohort_description(payload["configuration"]), "",
             f"Accounts need at least {minimum_scores} distinct Singles and Doubles chart scores "
             "across all levels. Each account contributes its best Phoenix 2 score per chart.", "",
             f"Each player's result is their {rank_name}-highest grade, or their recorded clear count "
             f"when they have fewer than {rank_position} scores at the target level. Each cell is one median "
             f"across the complete cohort. Outcomes are ordered from zero through {rank_position - 1} recorded "
             "clears, then F through SSS+. Even cohorts use the lower median. "
             "No clears means zero recorded clears; No charts means the catalog has no charts at that level. "
             "Rows with fewer than ten players are descriptive small samples.", ""]
    for mode, prefix, title in (("Single", "S", "Singles"), ("Double", "D", "Doubles")):
        lookup = {(c["baselineLevel"], c["offset"]): c for c in cells if c["mode"] == mode}
        lines += [f"## {title}", "", "| N | Players | N+1 | N+2 | N+3 | N+4 | N+5 |",
                  "|---|---:|---|---|---|---|---|"]
        for level in range(16, 24):
            values = [combined_median(lookup[level, k])["label"] for k in range(1, 6)]
            lines.append(f"| {prefix}{level} | {lookup[level, 1]['cohortPlayers']} | " + " | ".join(values) + " |")
        lines.append("")
    return "\n".join(lines)


def render_median_csv(payload: Mapping[str, Any]) -> str:
    stream = io.StringIO(newline="")
    fields = ("mode", "baselineLevel", "offset", "targetLevel", "cohortPlayers", "baselineGrade",
              "baselineScoreThreshold", "rankPosition", "medianResultKind", "medianLabel", "medianGrade", "medianRecordedClears")
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    for cell in payload["primary"]["cells"]:
        result = combined_median(cell)
        writer.writerow({**{key: cell[key] for key in fields[:5]},
                         "baselineGrade": payload["configuration"].get("baselineGrade", "SSS"),
                         "baselineScoreThreshold": payload["configuration"].get("sssThreshold", 990000),
                         "rankPosition": cell.get("rankPosition", 10),
                         "medianResultKind": result["kind"], "medianLabel": result["label"],
                         "medianGrade": result["grade"], "medianRecordedClears": result["clears"]})
    return stream.getvalue()


def cell_label(cell: Mapping[str, Any]) -> str:
    """Keep grades and clear counts visibly separate, including sparse groups."""
    if not cell["cohortPlayers"]:
        return "No qualifying players"
    parts = []
    grades = cell.get("modalGrades")
    if cell["gradeResultPlayers"]:
        if grades:
            label = " / ".join(grades)
            if cell["gradeResultPlayers"] < 30:
                label += " (provisional)"
            parts.append(f"{label}; G={cell['gradeResultPlayers']}")
        else:
            parts.append(f"Grade insufficient; G={cell['gradeResultPlayers']}")
    if cell["clearCountResultPlayers"]:
        median = cell.get("medianClearCount")
        parts.append(f"{median} clears; C={cell['clearCountResultPlayers']}")
    if not cell["catalogTargetCharts"]:
        parts.append("no charts at this level")
    return "<br>".join(parts)


def _matrix(cells: list[dict], mode: str, *, counts: bool = False) -> list[str]:
    lookup = {(c["baselineLevel"], c["offset"]): c for c in cells if c["mode"] == mode}
    lines = ["| N | N+1 | N+2 | N+3 | N+4 | N+5 |", "|---:|---|---|---|---|---|"]
    for level in range(16, 24):
        values = []
        for offset in range(1, 6):
            cell = lookup[level, offset]
            value = (f"{cell['gradeResultPlayers']} G / {cell['clearCountResultPlayers']} C"
                     if counts else cell_label(cell))
            values.append(value)
        lines.append(f"| {level} | " + " | ".join(values) + " |")
    return lines


def render_report(payload: Mapping[str, Any]) -> str:
    """Render the two requested matrices, coverage and fixed sensitivity results."""
    primary = payload["primary"]
    cells = primary["cells"]
    summary = primary["summary"]
    provenance = payload["provenance"]
    baseline_grade = payload["configuration"].get("baselineGrade", "SSS")
    score_target = payload["configuration"].get("sssThreshold", 990000)
    minimum_scores = payload["configuration"].get("minimumSubmittedScores", 200)
    highest_five = payload["configuration"].get("cohortRule") == "highest-five"
    rank_position = payload["configuration"].get("rankPosition", 10)
    rank_name = "fifth" if rank_position == 5 else "tenth"
    folder_sizes = {(c["mode"], c["targetLevel"]): c["catalogTargetCharts"] for c in cells}
    sparse_folders = ", ".join(
        f"{label} ({folder_sizes[mode, level]} charts)"
        for mode, level, label in (("Single", 26, "S26"), ("Single", 27, "S27"),
                                   ("Single", 28, "S28"), ("Double", 28, "D28"))
        if folder_sizes[mode, level] < rank_position
    )
    lines = [
        f"# {baseline_grade} grade transitions from submitted player histories", "",
        _cohort_description(payload["configuration"]), "",
        f"These tables summarize each player's {rank_name}-highest grade at each harder level. "
        f"Players with fewer than {rank_position} target scores contribute their recorded clear count.", "",
        f"Generated {payload['generatedAtUtc']}. Method identity: `{payload['methodIdentity']}`.", "",
        "## Data and interpretation", "",
        f"The primary analysis has **{summary['eligibleAccounts']:,} eligible accounts**. "
        f"Eligibility requires {minimum_scores} distinct Singles or Doubles chart scores across the account, "
        "including levels below 16. Each current chart counts once per account.", "",
        f"{baseline_grade}-or-better means a score of at least **{score_target:,}**, including perfect scores.", "",
        "Only Phoenix 2 PIUScores submissions contribute. Each account contributes its best eligible score per chart.", "",
        "| Submitted source | Capture completed UTC | Raw score rows |", "|---|---|---:|",
    ]
    for source, manifest in provenance["submittedCaptures"].items():
        lines.append(f"| {source} | {manifest.get('captureCompletedAtUtc', 'unknown')} | "
                     f"{manifest.get('scoreRows', 'unknown')} |")
    lines += [
        "", "These are successful recorded personal bests from the pinned snapshot. "
        "They describe the observed submitting players, with their differing chart choices and practice. "
        "They do not estimate one-attempt grades or clear probabilities. Zero clears means zero "
        "recorded clears in the declared dataset. Record-write times do not establish play chronology.", "",
        ("The highest-level assignment is fixed across all five offsets and is unique within each mode. "
         f"Every higher level has fewer than five {baseline_grade}-or-better charts, so a defined {rank_name}-highest "
         f"grade must be lower than {baseline_grade}."
         if highest_five else
         "The N+1 condition is fixed across all five offsets. It mechanically makes any defined N+1 "
         f"{rank_name}-highest grade lower than {baseline_grade}. Higher-offset grades are allowed to increase."), "",
        "## Reading the tables", "",
        f"G is the number of players with at least {rank_position} target scores; C is the number with zero through "
        f"{rank_position - 1}, whose results are clear counts. Grade percentages use G and count percentages use C. "
        "Each player has one vote. The grade shown is the most common grade, with ties retained. "
        "A clear-count value is the median within C; it is not a grade.", "",
        "Grades with 10–29 contributors are provisional. Fewer than ten grade contributors have no "
        "headline likely grade; their descriptive distribution remains in the JSON/CSV. Clear counts "
        "remain descriptive even for small groups. All detailed results include the median, central "
        "80% range, support, probability intervals and bootstrap usability.", "",
        "## Singles", "", *_matrix(cells, "Single"), "",
        "## Doubles", "", *_matrix(cells, "Double"), "",
        "## Contribution counts", "", "### Singles", "", *_matrix(cells, "Single", counts=True), "",
        "### Doubles", "", *_matrix(cells, "Double", counts=True), "",
        "## Evidence and uncertainty", "",
        f"There are {sum(c['gradeResultPlayers'] >= 30 for c in cells)} cells with at least 30 grade "
        f"contributors and {sum(10 <= c['gradeResultPlayers'] < 30 for c in cells)} with 10–29. "
        f"{sum(c['gradeResultPlayers'] == 0 and c['clearCountResultPlayers'] > 0 for c in cells)} "
        "cells contain clear-count results only. " +
        ("Baseline cohorts are disjoint within each mode. An account can appear in both modes and "
         "contributes to all five offsets in its assigned cohort."
         if highest_five else
         "These overlapping cohorts do not represent independent sets of players across cells."), "",
        f"The analysis uses {payload['configuration']['bootstrapSamples']:,} fixed-seed bootstrap draws "
        "of complete account histories, shared across both modes and all cells. A sampled account's "
        "multiplicity affects its weight without creating additional chart achievements. Intervals require "
        "at least 95% usable draws. The 95% probability intervals describe sampling uncertainty; "
        "the 80% grade/count ranges describe variation among observed players.", "",
        (f"Folders with fewer than {rank_position} charts in this catalog: {sparse_folders}. "
         if sparse_folders else f"The named high-level folders all have at least {rank_position} catalog charts. ") +
        f"Folders with fewer than {rank_position} charts use clear counts. A folder with {rank_position} or more catalog charts can also require the fallback when "
        f"players have fewer than {rank_position} submitted scores. No chart or score is manufactured to fill a rank.", "",
        "## Fixed sensitivities", "",
        "Primary counts and results remain separate from the following analyses.", "",
        "| Analysis | Eligible accounts | Cells with changed cohort size | Cells with changed grade share |",
        "|---|---:|---:|---:|",
    ]
    for name, run in payload["sensitivities"].items():
        changes = [c["sensitivitySummary"][name] for c in cells]
        label = (f"{minimum_scores} scores in the same mode" if name.startswith("same_mode_")
                 else f"At least {rank_position} N+1 records" if name == "next_level_coverage"
                 else SENSITIVITY_LABELS[name])
        lines.append(f"| {label} | {run['summary']['eligibleAccounts']} | "
                     f"{sum(c['cohortPlayersDelta'] != 0 for c in changes)} | "
                     f"{sum(any(v is not None and abs(v) > 1e-12 for v in c['gradeProbabilityDelta'].values()) for c in changes)} |")
    lines += [
        "", f"The same-mode analysis requires {minimum_scores} charts in the analyzed mode. The N+1 coverage "
        f"analysis requires {rank_position} next-level submissions for the cohort, even when displaying a farther "
        f"target. Both analyses keep the {rank_name}-highest rank and the {baseline_grade}-count definition.", "",
        "## Detailed outputs", "",
        "- [Whole-cohort median tables](median-tables.md): one median per cell, including all grade and clear-count results.",
        "- [Whole-cohort median CSV](median-tables.csv): the same 80 combined median results.",
        "- [Complete aggregate JSON](results.json): primary cells, intervals, evidence, provenance and all sensitivity cells.",
        "- [Primary cell CSV](results.csv): all 80 cells with separate grade/count columns and distributions.",
        "- [Sensitivity cell CSV](sensitivities.csv): the same fields for each declared sensitivity.", "",
        "Raw records, account identities, per-player ranks and bootstrap reproduction details stay "
        "in the private analysis directory. No website or tier/recommendation generation is changed by this analysis.", "",
    ]
    return "\n".join(lines)


CSV_FIELDS = (
    "variant", "mode", "baselineLevel", "offset", "targetLevel", "rankPosition", "rankScoreSummary", "cohortPlayers",
    "gradeResultPlayers", "clearCountResultPlayers", "modalGrades", "modalProbability",
    "medianGrade", "central80GradeRange", "medianClearCount", "central80ClearCountRange",
    "gradeCounts", "gradeProbabilities", "thresholdProbabilities", "probabilityCi95",
    "clearCountHistogram", "clearCountCi95", "catalogTargetCharts", "populationObservedTargetCharts",
    "nextLevelCoverageCounts", "targetHistoryCountSummary", "bootstrapRequested", "bootstrapUsable",
    "modalStability", "evidenceStatus", "status", "reasons", "sensitivitySummary",
)


def render_csv(cells: list[dict], *, variant: str = "primary") -> str:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
    writer.writeheader()
    for cell in cells:
        row = {key: cell.get(key) for key in CSV_FIELDS}
        row["variant"] = variant
        for key, value in row.items():
            if isinstance(value, (dict, list)):
                row[key] = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        writer.writerow(row)
    return stream.getvalue()


def render_sensitivity_csv(sensitivities: Mapping[str, Any]) -> str:
    parts = []
    for name, run in sensitivities.items():
        text = render_csv(run["cells"], variant=name)
        parts.append(text if not parts else text.split("\n", 1)[1])
    return "".join(parts)
