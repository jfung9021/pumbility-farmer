"""Isolated, Phoenix-2-only General scoring for a frozen event roster."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
import re
from statistics import median
from typing import Any, Mapping, Sequence
import unicodedata

import numpy as np

from official_player_scoring import fit_cross_level_player_comparisons
from official_scores import validate_official_snapshot

SCHEMA_VERSION = 2
METHOD_VERSION = "event-general-shared-player-q90-v2"
MODES = (("Single", "singles", 24), ("Double", "doubles", 26))
POLICY = {
    "method": METHOD_VERSION, "scoringGoal": "general", "minimumPlayerCharts": 4,
    "minimumContributors": 5, "supportedContributors": 10,
    "minimumReferenceChartsPerFolder": 3, "minimumReferenceFolders": 3,
    "minimumReferenceCharts": 10, "referenceQuantile": .9,
    "residualMultiplier": .8, "ordinaryWidthFactor": .75,
    "fullWidthScope": {"Single": [24], "Double": [25, 26]},
    "minimumPositiveScale": 1e-8, "intervalMethod": "unavailable-v1",
    "median": "arithmetic-middle-or-mean-of-middle-pair",
    "referenceWeighting": "one-vote-per-reference-chart",
    "sourcePolicy": "Phoenix2-submitted-below20-official20plus-eligible-only",
}


def _need(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def sha256(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _score(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or not 0 <= value <= 1_000_000 or value != int(value):
        return None
    return int(value)


def _in_scope(chart: Mapping[str, Any]) -> bool:
    mode, level = chart.get("type"), chart.get("level")
    return (type(level) is int and 10 <= level <= (24 if mode == "Single" else 26)
            and mode in ("Single", "Double"))


def normalize_song_name(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    value = re.sub(r"(?:\s*[-(\[]?\s*(?:full\s*song|shortcut|short\s*cut)\s*[-)\]]?\s*)$", "", value)
    return "".join(character for character in value if character.isalnum())


def _validate_video_url(url: Any, *, provisional: bool) -> None:
    if url is None and provisional:
        return
    _need(isinstance(url, str) and re.fullmatch(r"https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}", url),
          "Included songs require a valid official evidence URL.")


def resolve_event_charts(eligibility: Mapping[str, Any], catalog: Sequence[Mapping[str, Any]],
                         *, allow_provisional_preview: bool = False,
                         rise_catalog: Sequence[Mapping[str, Any]] = ()) -> tuple[list[dict], dict]:
    """Select explicit chart UUIDs; never infer song eligibility from chart origin."""
    _need(eligibility.get("schemaVersion") == SCHEMA_VERSION and isinstance(eligibility.get("songs"), list),
          "Event eligibility manifest schema is incompatible.")
    songs = eligibility["songs"]
    _need(all(isinstance(row, Mapping) for row in songs), "Eligibility song row is invalid.")
    provisional = bool(eligibility.get("previewOnly")) or any(row.get("decision") == "provisional-include" for row in songs)
    _need(allow_provisional_preview or not provisional,
          "Eligibility remains provisional; pass --allow-provisional-preview for a labeled research preview.")
    by_id = {}
    for chart in catalog:
        cid = chart.get("id")
        _need(isinstance(cid, str) and cid and cid not in by_id, "Catalog chart IDs are missing or duplicated.")
        _need(chart.get("mix") == "Phoenix2", "Event catalog must declare mix Phoenix2.")
        by_id[cid] = chart
    blocked_names = set(eligibility.get("premiumBlocklist", []))
    blocked_ids = set()
    for row in eligibility.get("premiumBlocklistEntries", []):
        blocked_names.add(row["canonicalSongName"])
        blocked_names.update(row.get("aliases", []))
        blocked_ids.update(row.get("scopedChartIds", []))
        blocked_ids.update(row.get("allChartIds", []))
    for row in songs:
        if row.get("decision") == "excluded":
            blocked_names.add(row.get("songName"))
            blocked_names.update(row.get("aliases", []))
            blocked_ids.update(row.get("scopedChartIds", []))
    normalized_blocklist = {normalize_song_name(name) for name in blocked_names if isinstance(name, str)}
    rise_names = {normalize_song_name(chart["songName"]) for chart in rise_catalog}
    selected, evidence, seen = [], {}, set()
    rise_excluded_songs = []
    for row in songs:
        decision = row.get("decision")
        _need(decision in ("include", "provisional-include", "excluded"), "Unknown eligibility decision.")
        if decision == "excluded":
            continue
        name = row.get("songName")
        _need(isinstance(name, str) and name and name not in blocked_names,
              "An included song conflicts with the Premium or excluded-song blocklist.")
        names = [name, *row.get("aliases", [])]
        _need(not any(normalize_song_name(alias) in normalized_blocklist for alias in names),
              "An included song alias/variant conflicts with the excluded-song blocklist.")
        rise_match = any(normalize_song_name(alias) in rise_names for alias in names)
        if rise_match:
            _need(allow_provisional_preview and decision == "provisional-include",
                  "An included song or alias is present in the captured RISE catalog.")
            rise_excluded_songs.append(name)
        ids = row.get("scopedChartIds")
        _need(isinstance(ids, list) and len(ids) == len(set(ids)), "Eligibility chart UUIDs are missing or duplicated.")
        provisional_song = decision == "provisional-include"
        url = row.get("officialVideoUrl")
        _validate_video_url(url, provisional=provisional_song)
        description = row.get("descriptionEvidence") or row.get("officialDescriptionExcerpt")
        if not isinstance(description, str) or not description.strip():
            description = ("This song is on the preview roster. Premium status and RISE aliases still need confirmation."
                           if provisional_song else "See the linked official video for this song.")
        for cid in ids:
            _need(cid in by_id and cid not in seen and cid not in blocked_ids,
                  "Eligibility chart UUID is absent, duplicated, or excluded.")
            chart = by_id[cid]
            _need(chart.get("songName") == name and chart.get("songType") == row.get("songType"),
                  "Eligibility song/variant does not match its chart UUID.")
            _need(_in_scope(chart), "Eligibility contains an out-of-scope mode or difficulty.")
            seen.add(cid)
            if rise_match:
                continue
            selected.append(dict(chart))
            evidence[cid] = {"decision": "included" if decision == "include" else decision,
                             "officialVideoUrl": url, "riseStatus": row.get("riseStatus", "unknown"),
                             "premiumStatus": row.get("premiumStatus", "unknown"),
                             "descriptionEvidence": description,
                             "reasons": list(row.get("reasons", []))}
    _need(bool(selected), "Event roster contains no eligible scoped charts.")
    selected.sort(key=lambda chart: (chart["type"], chart["level"], chart["songName"], chart["id"]))
    return selected, {"provisional": provisional, "evidence": evidence,
                      "riseExcludedSongs": rise_excluded_songs,
                      "cutoffJapanDate": eligibility.get("cutoffJapanDate"),
                      "eventId": eligibility.get("eventId")}


def prepare_observations(charts: Sequence[Mapping[str, Any]], submitted: Mapping[str, Any],
                         official: Mapping[str, Any]) -> tuple[dict[str, dict[str, int]], dict[str, dict]]:
    """Deduplicate only eligible observations and enforce the source switch at 20."""
    _need(submitted.get("mix") == "Phoenix2", "Submitted event snapshot must declare mix Phoenix2.")
    validate_official_snapshot(official)
    catalog = {chart["id"]: chart for chart in charts}
    source_catalog = {chart["id"]: chart for chart in submitted.get("charts", [])}
    boards = {cid: {} for cid in catalog}
    diagnostics = {cid: {"rawContributors": 0, "rawRecordCount": 0, "possiblyTruncated": False,
                         "cutoffScore": None, "rawRowCount": 0, "maxRank": 0,
                         "perfectScoreCount": 0, "boardStatus": "submitted"} for cid in catalog}
    for row in submitted.get("scores", []):
        cid = row.get("chartId")
        chart = catalog.get(cid)
        if not chart or chart["level"] >= 20:
            continue
        if (source_catalog.get(cid, {}).get("type") != chart["type"]
                or row.get("isBroken", False)):
            continue
        score, player = _score(row.get("score")), row.get("playerId")
        if score is None or isinstance(player, bool) or not isinstance(player, (str, int)) or not str(player).strip():
            continue
        if "mix" in row:
            _need(row["mix"] == "Phoenix2", "Submitted record has conflicting mix provenance.")
        player = str(player)
        diagnostics[cid]["rawRecordCount"] += 1
        boards[cid][player] = max(boards[cid].get(player, -1), score)
    official_boards = {board["chartId"]: board for board in official["boards"]}
    for cid, chart in catalog.items():
        if chart["level"] < 20:
            continue
        _need(cid in official_boards, "Official capture is incomplete for an eligible event chart.")
        board = official_boards[cid]
        if "supplemented" in board:
            _need(board["supplemented"] is False, "Supplemented official data cannot enter the event.")
        if "mix" in board:
            _need(board["mix"] == "Phoenix2", "Official board has conflicting mix provenance.")
        for entry in board["entries"]:
            if "isSupplemented" in entry:
                _need(entry["isSupplemented"] is False, "Supplemented official data cannot enter the event.")
            player, score = entry["playerId"], entry["score"]
            boards[cid][player] = max(boards[cid].get(player, -1), score)
        diagnostics[cid].update({key: board[key] for key in ("possiblyTruncated", "cutoffScore", "rawRowCount", "maxRank")})
        diagnostics[cid].update(rawRecordCount=len(board["entries"]),
                                boardStatus="nonempty" if board["entries"] else "empty")
    for cid, entries in boards.items():
        diagnostics[cid].update(rawContributors=len(entries),
                                perfectScoreCount=sum(score == 1_000_000 for score in entries.values()))
    return boards, diagnostics


def fit_event_charts(charts: Sequence[Mapping[str, Any]], boards: Mapping[str, Mapping[str, int]],
                     diagnostics: Mapping[str, Mapping[str, Any]]) -> dict:
    """Return aggregate-only costs, exact-centered ratings, folders and block diagnostics."""
    rows, blocks, folders = {}, {}, []
    for mode, key, maximum in MODES:
        for source, low, high in (("submitted", 10, 19), ("official", 20, maximum)):
            block_key = f"{mode}:{source}"
            scoped = {chart["id"]: boards.get(chart["id"], {}) for chart in charts
                      if chart["type"] == mode and low <= chart["level"] <= high}
            fit = fit_cross_level_player_comparisons(scoped, bootstrap_samples=0)
            # Identical observed columns are mathematically exchangeable. Preserve
            # their exact tie rather than displaying linear-solver roundoff as rank.
            equivalent = defaultdict(list)
            for cid, entries in scoped.items():
                if entries and fit["charts"][cid]["scoringUnratedReason"] is None:
                    equivalent[tuple(sorted(entries.items()))].append(cid)
            for ids in equivalent.values():
                if len(ids) > 1:
                    value = median([fit["charts"][cid]["scoringChartCost"] for cid in ids])
                    for cid in ids:
                        fit["charts"][cid]["scoringChartCost"] = value
            reference, rated = defaultdict(list), defaultdict(list)
            for chart in charts:
                cid = chart["id"]
                if cid not in scoped:
                    continue
                estimate = fit["charts"][cid]
                usable = estimate["scoringUnratedReason"] is None
                cost = estimate["scoringChartCost"] if usable else None
                if cost is not None:
                    rated[chart["level"]].append((cid, cost))
                    if estimate["scoringPlayerCount"] >= 10:
                        reference[chart["level"]].append((cid, cost))
                rows[cid] = {"source": source, "chartCost": cost, "rating": None,
                             "contributors": estimate["scoringPlayerCount"],
                             "componentSize": estimate["scoringComparisonCharts"],
                             "mainComponent": estimate["scoringMainComponent"],
                             "unratedReason": estimate["scoringUnratedReason"], "provisionalReasons": [],
                             "evidenceStatus": "Unrated", **diagnostics[cid]}
                if rows[cid]["unratedReason"]:
                    rows[cid]["unratedReason"] = rows[cid]["unratedReason"].replace("current level-20+ charts", "eligible event charts")
            refs = {level: values for level, values in reference.items() if len(values) >= 3}
            residuals = [abs(cost - median([value for _, value in values]))
                         for values in refs.values() for _, cost in values]
            scale = float(np.quantile(residuals, .9, method="linear")) if residuals else None
            supported = len(refs) >= 3 and len(residuals) >= 10 and scale is not None and scale > 1e-8
            blocks[block_key] = {"mode": mode, "source": source,
                                "chartCount": len(scoped), "eligiblePlayers": fit["eligiblePlayers"],
                                "componentSizes": fit["componentSizes"], "referenceFolders": sorted(refs),
                                "referenceChartCount": len(residuals), "q90": scale,
                                "scaleSupported": supported}
            for level in range(low, high + 1):
                all_ids = [chart["id"] for chart in charts if chart["type"] == mode and chart["level"] == level]
                values = rated[level]
                center = median([cost for _, cost in values]) if values else None
                factor = 1. if mode == "Single" and level == 24 or mode == "Double" and level >= 25 else .75
                for cid, cost in values:
                    row = rows[cid]
                    if not supported:
                        row["unratedReason"] = "Insufficient reference folders, reference charts, or positive residual scale."
                        continue
                    row["rating"] = level + .5 + .8 * factor * (cost - center) / scale
                    reasons = row["provisionalReasons"]
                    if row["contributors"] < 10:
                        reasons.append("Five to nine contributing players.")
                    if level not in refs:
                        reasons.append("Folder borrows its mode/source scale; fewer than three reference charts.")
                    if len(values) == 1:
                        reasons.append("Single eligible chart; midpoint fixed by convention.")
                    if row["possiblyTruncated"]:
                        reasons.append("Official board may be truncated; missing appearances remain unknown.")
                    row["evidenceStatus"] = "Provisional" if reasons else "Supported"
                finite = [rows[cid]["rating"] for cid in all_ids if rows[cid]["rating"] is not None]
                offset = level + .5 - median(finite) if finite else 0.
                for cid in all_ids:
                    if rows[cid]["rating"] is not None:
                        rows[cid]["rating"] += offset
                finite = [rows[cid]["rating"] for cid in all_ids if rows[cid]["rating"] is not None]
                final_median = median(finite) if finite else None
                _need(final_median is None or math.isclose(final_median, level + .5, abs_tol=1e-10),
                      "Event folder median differs from official level + 0.5.")
                folders.append({"mode": mode, "level": level, "chartCount": len(all_ids),
                                "ratedCount": len(finite), "median": final_median, "midpoint": level + .5,
                                "widthFactor": factor, "costMedian": center, "finalOffset": offset,
                                "referenceChartCount": len(reference[level])})
    return {"charts": rows, "blocks": blocks, "folders": folders}


def build_event_payload(eligibility: Mapping[str, Any], catalog: Sequence[Mapping[str, Any]],
                        submitted: Mapping[str, Any], official: Mapping[str, Any], *,
                        generation_id: str, generated_at_utc: str | None = None,
                        allow_provisional_preview: bool = False,
                        rise_catalog: Sequence[Mapping[str, Any]] = ()) -> dict:
    charts, identity = resolve_event_charts(eligibility, catalog,
        allow_provisional_preview=allow_provisional_preview, rise_catalog=rise_catalog)
    boards, diagnostics = prepare_observations(charts, submitted, official)
    fit = fit_event_charts(charts, boards, diagnostics)
    submitted_as_of = submitted.get("captureCompletedAtUtc")
    _need(isinstance(submitted_as_of, str), "Submitted snapshot capture date is missing.")
    sources = {"submitted": {"mix": "Phoenix2", "asOf": submitted_as_of, "fetchedAtUtc": submitted_as_of},
               "official": {"mix": "Phoenix2", "asOf": official["asOf"], "fetchedAtUtc": official["fetchedAtUtc"]}}
    source_catalog = {chart["id"]: chart for chart in submitted.get("charts", [])}
    public_charts = []
    for chart in charts:
        cid = chart["id"]
        row, evidence = fit["charts"][cid], identity["evidence"][cid]
        rating = row["rating"]
        bpm = source_catalog.get(cid, {})
        public_charts.append({
            "chartId": cid, "songName": chart["songName"], "mode": chart["type"],
            "level": chart["level"], "difficulty": f"{'S' if chart['type'] == 'Single' else 'D'}{chart['level']}",
            "imageUrl": chart.get("imageUrl"),
            **{key: bpm.get(key, chart.get(key)) for key in ("bpmMin", "bpmMax", "bpmFocal")},
            "source": row["source"], "sourceAsOf": sources[row["source"]]["asOf"],
            "sourceState": "nonempty" if row["rawContributors"] else "empty",
            "rawScoreCount": row["rawContributors"], "nContributors": row["contributors"],
            "comparisonCharts": row["componentSize"], "estimatedDifficulty": rating,
            "difficultyDelta": None if rating is None else rating - chart["level"] - .5,
            "chartCost": row["chartCost"], "evidenceStatus": row["evidenceStatus"],
            "provisionalReasons": row["provisionalReasons"], "unratedReason": row["unratedReason"],
            "possiblyTruncated": row["possiblyTruncated"],
            "eligibility": {key: evidence[key] for key in ("decision", "riseStatus", "premiumStatus", "officialVideoUrl", "descriptionEvidence")},
        })
    public_folders = [{"mode": row["mode"], "level": row["level"],
                       "eligibleCharts": row["chartCount"], "ratedCharts": row["ratedCount"],
                       "median": row["median"], "referenceCharts": row["referenceChartCount"],
                       "provisional": row["referenceChartCount"] < 3}
                      for row in fit["folders"]]
    public_blocks = [{"mode": row["mode"], "source": row["source"],
                      "eligiblePlayers": row["eligiblePlayers"], "eligibleCharts": row["chartCount"],
                      "ratedCharts": sum(chart["estimatedDifficulty"] is not None for chart in public_charts
                                         if chart["mode"] == row["mode"] and chart["source"] == row["source"]),
                      "componentSizes": row["componentSizes"], "referenceFolders": row["referenceFolders"],
                      "referenceCharts": row["referenceChartCount"], "scaleQ90": row["q90"],
                      "scaleSupported": row["scaleSupported"]} for row in fit["blocks"].values()]
    result = {
        "schemaVersion": SCHEMA_VERSION, "kind": "phoenix2-event-scoring", "generationId": generation_id,
        "generatedAtUtc": generated_at_utc or datetime.now(timezone.utc).isoformat(), "scoringGoal": "general",
        "eligibility": {"status": "provisional" if identity["provisional"] else "verified",
                        "cutoffJapanDate": identity["cutoffJapanDate"],
                        "songCount": len({chart["songName"] for chart in charts}),
                        "excludedSongCount": sum(row["decision"] == "excluded" for row in eligibility["songs"])
                                             + len(identity["riseExcludedSongs"]),
                        "riseExcludedSongs": identity["riseExcludedSongs"],
                        "unresolvedReasons": ["Current non-Premium status and RISE catalog/alias completeness require final verification."] if identity["provisional"] else []},
        "sources": sources,
        "method": {"version": METHOD_VERSION, "minimumPlayerCharts": 4, "minimumContributors": 5,
                   "minimumReferenceContributors": 10, "minimumReferenceFolderCharts": 3,
                   "minimumReferenceFolders": 3, "minimumReferenceCharts": 10, "residualQuantile": .9,
                   "residualMultiplier": .8, "ordinaryWidthFactor": .75, "upperWidthFactor": 1,
                   "intervalMethod": "unavailable", "scope": "eligible-event-charts-only"},
        "blocks": public_blocks, "folders": public_folders, "charts": public_charts,
    }
    validate_event_payload(result)
    return result


def validate_event_payload(payload: Mapping[str, Any]) -> None:
    _need(payload.get("schemaVersion") == SCHEMA_VERSION and payload.get("kind") == "phoenix2-event-scoring"
          and payload.get("scoringGoal") == "general", "Event payload identity is incompatible.")
    _need(bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,100}", payload.get("generationId", ""))),
          "Event generation ID is invalid.")
    encoded = canonical_bytes(payload).decode("utf-8")
    _need(not re.search(r"(?:piu_scores_live_|pst_live_)[0-9a-f]{16,}", encoded, re.I), "Event payload contains a credential.")
    forbidden = {"playerId", "username", "gameTag", "authorization", "apiKey", "token", "scores"}
    def inspect(value):
        if isinstance(value, dict):
            _need(not (set(value) & forbidden), "Event payload contains private identity or score histories.")
            for child in value.values():
                inspect(child)
        elif isinstance(value, list):
            for child in value:
                inspect(child)
    inspect(payload)
    status = payload["eligibility"]["status"]
    _need(status in ("provisional", "verified"), "Invalid event eligibility status.")
    seen = set()
    for chart in payload["charts"]:
        cid, level, mode = chart["chartId"], chart["level"], chart["mode"]
        _need(cid not in seen and _in_scope({"type": mode, "level": level}), "Event chart identity or scope is invalid.")
        seen.add(cid)
        _need(chart["source"] == ("submitted" if level < 20 else "official"), "Event chart uses the wrong score source.")
        evidence = chart["eligibility"]
        provisional = evidence["decision"] == "provisional-include"
        _need(evidence["decision"] == "included" or (provisional and status == "provisional"),
              "Unconfirmed song in a verified event.")
        _validate_video_url(evidence["officialVideoUrl"], provisional=provisional)
        _need(isinstance(evidence["descriptionEvidence"], str) and evidence["descriptionEvidence"].strip(),
              "Event evidence needs a description.")
        point = chart["estimatedDifficulty"]
        if point is None:
            _need(chart["evidenceStatus"] == "Unrated" and bool(chart["unratedReason"]), "Unrated event chart lacks its reason.")
        else:
            _need(math.isfinite(point) and chart["nContributors"] >= 5
                  and math.isclose(chart["difficultyDelta"], point - level - .5, abs_tol=1e-10),
                  "Event rating is nonfinite, unsupported, or has an inconsistent delta.")
    expected_folders = {(mode, level) for mode, _, maximum in MODES for level in range(10, maximum + 1)}
    _need({(folder["mode"], folder["level"]) for folder in payload["folders"]} == expected_folders
          and len(payload["folders"]) == len(expected_folders), "Event folder range is incomplete.")
    for folder in payload["folders"]:
        charts = [chart for chart in payload["charts"] if chart["mode"] == folder["mode"] and chart["level"] == folder["level"]]
        points = [chart["estimatedDifficulty"] for chart in charts if chart["estimatedDifficulty"] is not None]
        _need(folder["eligibleCharts"] == len(charts) and folder["ratedCharts"] == len(points), "Event folder counts differ.")
        actual = median(points) if points else None
        _need(folder["median"] == actual and (actual is None or math.isclose(actual, folder["level"] + .5, abs_tol=1e-10)),
              "Event final arithmetic folder median is not x.5.")
