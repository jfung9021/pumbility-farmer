"""Verify staged Phoenix 2 data using only local artifacts and in-process FastAPI routes.

Run python -B scripts/verify_fresh_phoenix2.py RUN_ID. Use --analysis-only for
a partial smoke test while tier fitting is in progress. Comparisons read a saved
public tier-list response. No network connection or production store is used.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi import FastAPI
from fastapi.testclient import TestClient

from analysis_runtime import latest_blob_path
from api import analyze, tier_list
from bpm_metadata_overlay import legacy_bpm_payload
from production_tiers import PREFIX, digest, public_digest, validate_public_tiers
from pumbility_contract import TIER_MIX, combined_tier_blob_path, require_current_tiers
from scripts.rebuild_phoenix2 import CandidateStore
from song_bpm_metadata import BPM_POLICY, BpmMetadataView
from tier_pipeline_checkpoints import read_checkpoint
from tier_public import DETAIL_PREFIX, detail_shard_path, _without_baselines

EXPECTED_SCHEMA = 162
RETAINED = EXPECTED_SCHEMA == 162
MODES = {"singles": ("Single", "Singles"), "doubles": ("Double", "Doubles"), "coop": ("CoOp", "Co-op")}
GOALS = {"general", "sssplus"} if RETAINED else {"general", "sss", "sssplus"}
FORBIDDEN = {
    "playerId", "playerKey", "username", "gameTag", "accountId", "userId", "authorization",
    "token", "apiKey", "accessToken", "refreshToken", "password", "cookie", "email",
    "phoenix2Contributors", "phoenix2Observations", "phoenix2Rerate", "sourceSelection",
    "retainedSources", "sourceBoards", "sourceRemoval", "chartSourceExclusions",
    "effectivePolicySha256", "sourcePolicySemanticSha256", "sourcePolicySha256",
    "excludedCharts", "abilitySameSourceObservations", "abilityOppositeSourceObservations",
}
RETIRED = re.compile(r"phoenix[\s_-]*1\b|phoenix\+phoenix2|across-mixes|ability-combined-", re.I)
SECRET = re.compile(r"(?:piu_scores_live_|pst_live_)[0-9a-f]{16,}", re.I)


def need(ok, message):
    if not ok:
        raise ValueError(message)


def public_fields(value):
    """The chart's originalMix denotes catalog history, not a source of scores."""
    if isinstance(value, list):
        for item in value:
            public_fields(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            need(key not in FORBIDDEN and not key.endswith("Baseline")
                 and not key.lower().startswith("phoenix1") and key != "Phoenix",
                 "Private or retired field in a public payload: " + key)
            if key in ("players", "scores"):
                need(not isinstance(item, (list, dict)), "Raw records in a public payload")
            if key == "mix":
                need(item in (TIER_MIX, "Phoenix2", "phoenix2"), "Unexpected source mix")
            if key in ("sourceDates", "sourceStates", "scoringSourceStates", "sourceCounts"):
                need(isinstance(item, dict) and set(item) <= {"phoenix2", "Phoenix2"},
                     "Unexpected evidence source in " + key)
            if key in ("scoringVariants", "pumbilityVariants"):
                need(isinstance(item, dict) and set(item) == GOALS, "Incorrect scoring goals in " + key)
            public_fields(item)
    elif isinstance(value, str):
        need(not SECRET.search(value) and not RETIRED.search(value),
             "Credential or retired evidence reference in a public payload")
    elif isinstance(value, float):
        need(math.isfinite(value), "Non-finite aggregate value")


def catalog_for(candidate):
    charts = json.loads((candidate / "piu-scores/phoenix2/charts.json").read_bytes())
    # New songs may be absent from the runtime metadata bundle. Use their captured BPM range.
    submitted = json.loads((candidate / "piu-scores/phoenix2/current/charts.json").read_bytes())
    bpm = {r["id"]: {k: r.get(k) for k in ("bpmMin", "bpmMax", "bpmFocal")} for r in submitted}
    need(len(charts) == len(bpm) == len(submitted), "Current catalog sizes differ")
    catalog = {}
    for chart in charts:
        if chart["type"] != "CoOp" and chart["level"] < 16:
            continue
        cid = chart["id"]
        need(cid and cid not in catalog, "Missing or duplicate chart in Phoenix 2 catalog")
        catalog[cid] = {**chart, **bpm[cid]}
    need(all(any(r["type"] == kind for r in catalog.values()) for kind, _ in MODES.values()),
         "Phoenix 2 chart catalog is missing a mode")
    return catalog


def rows_by_id(payload, catalog, *, raw=False, view=None):
    """Match each folder, ID and chart attribute against the independent catalog."""
    rows = {}
    for mode, (kind, label) in MODES.items():
        expected = {cid for cid, c in catalog.items() if c["type"] == kind}
        if raw and mode == "coop":
            expected = set()
        mode_rows = payload.get(mode, [])
        ids = {row["chartId"] for row in mode_rows}
        need(len(ids) == len(mode_rows) and ids == expected,
             f"{mode} coverage differs from catalog: {len(expected - ids)} missing, "
             f"{len(ids - expected)} extra, {len(mode_rows) - len(ids)} duplicate")
        for row in mode_rows:
            cid = row["chartId"]
            source = catalog[cid]
            level = source["level"]
            folder = f"{level}x" if kind == "CoOp" else f"{kind[0]}{level}"
            need(row["type"] == kind and row["mode"] == label and row["level"] == level
                 and row["difficulty"] == row["folder"] == folder, f"{cid} mode or folder mismatch")
            fields = ["songName", "stepArtist", "imageUrl", "noteCount"]
            if RETAINED and not raw:
                fields.append("originalMix")
            for key in fields:
                need(row.get(key) == source.get(key), f"{cid} catalog {key} mismatch")
            if view:
                enriched = view.enrich_chart(source)
                for key in ("songType", "bpmMin", "bpmMax", "bpmFocal"):
                    need(row.get(key) == enriched.get(key), f"{cid} focal {key} mismatch")
            else:
                need("songType" not in row and "bpmFocal" not in row, "Unexpected focal metadata")
            rows[cid] = row
    return rows


def coverage(rows):
    folders = defaultdict(list)
    modes = defaultdict(list)
    for cid, row in rows.items():
        folders[row["folder"]].append(cid)
        modes[row["mode"]].append(cid)

    def describe(groups):
        return {name: {"count": len(ids), "chartIdsSha256": digest(sorted(ids))}
                for name, ids in sorted(groups.items())}
    return {"total": len(rows), "modes": describe(modes), "folders": describe(folders)}


class OfflineReader:
    """Expose only this run's pointers and the one detail bucket under test."""
    def __init__(self, raw):
        self.responses = {latest_blob_path("phoenix2"): raw}

    def get_json(self, path):
        return self.responses[path]


def response(client, path, params, expected=200):
    result = client.get(path, params=params)
    need(result.status_code == expected, f"{path} expected {expected}, got {result.status_code}")
    if expected == 200:
        return result.json(), len(result.content)


def metadata(payload, view, timestamp):
    need(payload["generatedAtUtc"] == timestamp, "API generation mismatch")
    if view:
        meta = payload["bpmMetadata"]
        need(all(meta.get(k) == v for k, v in view.identity.items())
             and meta["baseGeneratedAtUtc"] == timestamp, "Focal BPM identity mismatch")
    else:
        need("bpmMetadata" not in payload, "Unexpected legacy BPM metadata")


def check_analysis(client, raw, catalog, view):
    path = "/api/analyze"
    timestamp = raw["generatedAtUtc"]
    need(datetime.fromisoformat(timestamp.replace("Z", "+00:00")).tzinfo is not None
         and raw["summary"]["generatedAtUtc"] == timestamp, "Invalid raw timestamp")
    public_fields(raw)
    report = {"generatedAtUtc": timestamp, "payloadSha256": digest(raw)}
    for focal in (None, view):
        params = {"mix": "phoenix2", "bpmPolicy": BPM_POLICY} if focal else {}
        payload, nbytes = response(client, path, params)
        need(payload["mix"] == payload["summary"]["mix"] == TIER_MIX and "tierContract" not in payload,
             "Raw analysis must have an explicit Phoenix 2 identity and no tier contract")
        metadata(payload, focal, timestamp)
        public_fields(payload)
        rows = rows_by_id(payload, catalog, raw=True, view=focal)
        for mode in ("singles", "doubles"):
            for original in raw[mode]:
                need(rows[original["chartId"]]["estimatedDifficulty"] == original["estimatedDifficulty"],
                     "Raw chart value changed during serialization")
        report["coverage"] = coverage(rows)
        report["focalBytes" if focal else "legacyBytes"] = nbytes
    response(client, path, {"mix": "unsupported"}, 400)
    response(client, path, {"bpmPolicy": "unsupported"}, 400)
    return report


def archived_hashes(store, compact, candidate):
    """Authenticate each detail against the verified private checkpoint, not its own shard."""
    from official_scoring_sources import canonical_scoring_manifest_sha256

    method = compact["summary"]["method"]
    pub = method["productionTierPublication"]
    inputs = pub["inputs"]
    generation = digest(inputs)
    key = PREFIX + "generations/" + generation + "/"
    state = store.get_json(key + "state.json")
    need(state and state["generation"] == generation and state["identity"] == inputs,
         "No matching staged tier generation")
    ready, archive = state["ready"], state["archive"]
    need(ready["path"] == key + "public.json" and ready["payloadSha256"] == digest(compact)
         and compact == store.get_json(ready["path"]), "Staged compact generation mismatch")
    need(ready["archivePath"] == pub["fullArtifactPath"] == archive["path"]
         and ready["archiveSha256"] == pub["fullArtifactSha256"] == archive["payloadSha256"],
         "Staged archive identity mismatch")
    prefix = DETAIL_PREFIX + hashlib.sha256(generation.encode()).hexdigest() + "/"
    need(compact["tierListView"]["detailsPrefix"] == prefix, "Unexpected lazy detail prefix")
    manifest = json.loads((candidate / "piu-scores/official/scoring/phoenix2/manifest.json").read_bytes())
    source = method["sourceAwareTiers"]["sourcePolicy"]
    capture = manifest["captures"]["Phoenix2"]
    need(set(manifest["captures"]) == {"Phoenix2"}
         and inputs["officialManifest"] == canonical_scoring_manifest_sha256(manifest)
         and source["sourceDates"] == {"Phoenix2": capture["asOf"]}
         and inputs["generationTimestamp"] == capture["fetchedAtUtc"] == compact["generatedAtUtc"],
         "Official evidence or generation timestamp differs from the staged capture")
    full = read_checkpoint(store, archive)
    require_current_tiers(full)
    need(full["schemaVersion"] == EXPECTED_SCHEMA and full["generatedAtUtc"] == compact["generatedAtUtc"],
         "Unexpected archived tier generation")
    hashes = {}
    for mode in MODES:
        for row in full[mode]:
            cid = row["chartId"]
            need(cid not in hashes, "Duplicate archived chart")
            hashes[cid] = digest(_without_baselines(row))
    return hashes


def points(row):
    result = {"scoring": row["estimatedDifficulty"]}
    if row["type"] != "CoOp":
        result["clearing"] = row["tierMetrics"]["clearing"]["estimatedDifficulty"]
        for key in ("scoringVariants", "pumbilityVariants"):
            for goal, metric in row[key].items():
                result[key + "." + goal] = metric["estimatedDifficulty"]
    return result


def verify_details(client, reader, store, compact, browser, hashes, view):
    path = "/api/tier-list/chart"
    timestamp = compact["generatedAtUtc"]
    revision = view.identity["bpmMetadataRevision"]
    params = {"generatedAtUtc": timestamp, "chartId": next(iter(browser)),
              "bpmPolicy": BPM_POLICY, "bpmMetadataRevision": revision}
    response(client, path, {**params, "generatedAtUtc": "obsolete"}, 409)
    response(client, path, {**params, "bpmMetadataRevision": "obsolete"}, 409)
    prefix = compact["tierListView"]["detailsPrefix"]
    need(hashes.keys() == browser.keys(), "Archive and browser chart IDs differ")
    folders = set()
    shard_hashes = {}
    verified = {}
    for index in range(32):
        key = f"{prefix}{index:02x}.json"
        shard = store.get_json(key)
        need(shard is not None and shard["schemaVersion"] == 1
             and shard["generatedAtUtc"] == timestamp, f"Missing or stale shard {index}")
        require_current_tiers(shard)
        reader.responses[key] = shard
        shard_hashes[f"{index:02x}"] = digest(shard)
        for cid, row in shard["charts"].items():
            need(detail_shard_path(prefix, cid) == key and cid == row["chartId"]
                 and cid not in verified and hashes.get(cid) == digest(row),
                 f"Chart shard hash or identity differs from archived chart {cid}")
            public_fields(row)
            detail, _ = response(client, path, {**params, "chartId": cid})
            require_current_tiers(detail)
            metadata(detail, view, timestamp)
            public_fields(detail)
            chart = detail["chart"]
            need(chart == view.enrich_chart(row) and points(chart) == points(browser[cid]),
                 f"Lazy detail differs from staged or displayed chart {cid}")
            for field in ("chartId", "type", "mode", "songName", "level", "difficulty", "folder",
                          "originalMix", "bpmMin", "bpmMax", "bpmFocal", "songType"):
                need(chart.get(field) == browser[cid].get(field), f"Lazy detail {field} differs on {cid}")
            verified[cid] = digest(chart)
            if chart["folder"] not in folders:
                legacy, _ = response(client, path, {"chartId": cid, "generatedAtUtc": timestamp})
                require_current_tiers(legacy)
                metadata(legacy, None, timestamp)
                need(legacy["chart"] == legacy_bpm_payload(row), f"Legacy chart detail differs on {cid}")
                folders.add(chart["folder"])
        del reader.responses[key]
    need(verified.keys() == hashes.keys(), "Missing lazy chart details")
    return {"verified": len(verified), "legacyFolders": len(folders), "shardSha256": shard_hashes,
            "archiveChartsSha256": digest(hashes), "focalChartsSha256": digest(verified)}


def compare_public(rows, live_file):
    """Only chart counts and score distributions leave the verifier."""
    live = json.loads(live_file.read_bytes())
    before = {r["chartId"]: r for mode in MODES for r in live[mode]}
    need(len(before) == sum(len(live[m]) for m in MODES) and live["schemaVersion"] == EXPECTED_SCHEMA,
         "Invalid public comparison snapshot")
    deltas = defaultdict(list)
    unavailable = defaultdict(int)
    for cid in rows.keys() & before.keys():
        new, old = rows[cid], before[cid]
        previous = points(old)
        for metric, value in points(new).items():
            prior = previous[metric]
            for group in (new["mode"], new["folder"]):
                tag = group + "/" + metric
                if prior is not None and value is not None:
                    deltas[tag].append(value - prior)
                elif prior != value:
                    unavailable[tag] += 1

    def summarize(numbers):
        return {"compared": len(numbers), "changed": sum(abs(x) > 1e-8 for x in numbers),
                "meanDelta": round(statistics.fmean(numbers), 6),
                "medianDelta": round(statistics.median(numbers), 6),
                "meanAbsoluteDelta": round(statistics.fmean(map(abs, numbers)), 6),
                "maxAbsoluteDelta": round(max(map(abs, numbers)), 6)}

    return {"generatedAtUtc": live["generatedAtUtc"], "coverage": coverage(before),
            "added": len(rows.keys() - before.keys()), "removed": len(before.keys() - rows.keys()),
            "availabilityChanges": dict(unavailable),
            "ratingChanges": {key: summarize(values) for key, values in sorted(deltas.items())}}


def check_tiers(client, reader, candidate, catalog, view, live_file):
    compact = json.loads((candidate / "compact.json").read_bytes())
    need(compact["schemaVersion"] == EXPECTED_SCHEMA, "Wrong tier schema for this release")
    require_current_tiers(compact)
    validate_public_tiers(compact)
    public_fields(compact)
    method = compact["summary"]["method"]
    if RETAINED:
        need(method["centeredMaximumPumbility"]["downwardAdjustmentScale"] == .5
             and method["scopedTierWidth"]["factor"] == .75, "Approved rating policy mismatch")
    store = CandidateStore(candidate / "objects")
    hashes = archived_hashes(store, compact, candidate)
    reader.responses[combined_tier_blob_path()] = compact
    path = "/api/tier-list"
    report = {"schemaVersion": EXPECTED_SCHEMA, "generatedAtUtc": compact["generatedAtUtc"],
              "payloadSha256": digest(compact)}
    base = {r["chartId"]: r for m in MODES for r in compact[m]}
    for focal in (None, view):
        params = {"bpmPolicy": BPM_POLICY, "fresh": "1"} if focal else {}
        payload, nbytes = response(client, path, params)
        require_current_tiers(payload)
        need(payload["schemaVersion"] == EXPECTED_SCHEMA and nbytes <= 12_000_000,
             "Unexpected browser tier version or payload over 12 MB")
        metadata(payload, focal, compact["generatedAtUtc"])
        public_fields(payload)
        pub = payload["summary"]["method"]["productionTierPublication"]
        need(pub["publicPayloadSha256"] == public_digest(payload), "Browser tier digest mismatch")
        browser = rows_by_id(payload, catalog, view=focal)
        need(all(points(row) == points(base[cid]) for cid, row in browser.items()),
             "Browser and compact chart estimates differ")
        report["focalBytes" if focal else "legacyBytes"] = nbytes
    response(client, path, {"bpmPolicy": "unsupported"}, 400)
    report["coverage"] = coverage(browser)
    if live_file:
        report["comparison"] = compare_public(browser, live_file)
    report["details"] = verify_details(client, reader, store, compact, browser, hashes, view)
    return report


def verify(candidate, *, analysis_only=False, live_file=None):
    catalog = catalog_for(candidate)
    view = BpmMetadataView()
    raw = json.loads((candidate / "piu-scores/phoenix2/analysis/web_results.json").read_bytes())
    reader = OfflineReader(raw)
    app = FastAPI()
    app.include_router(analyze.router)
    app.include_router(tier_list.router)
    report = {"runId": candidate.name, "bpm": view.identity, "scope": "analysis" if analysis_only else "release"}
    with patch.object(analyze, "PrivateBlobStore", return_value=reader), \
            patch.object(tier_list, "PrivateBlobStore", return_value=reader), TestClient(app) as client:
        report["analysis"] = check_analysis(client, raw, catalog, view)
        if not analysis_only:
            report["tiers"] = check_tiers(client, reader, candidate, catalog, view, live_file)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--analysis-only", action="store_true")
    parser.add_argument("--live-tier", type=Path, help="Saved public tier-list JSON for release comparisons")
    args = parser.parse_args()
    if not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{12}", args.run_id):
        parser.error("Expected a Phoenix 2 capture run ID")
    if args.live_tier and (not RETAINED or args.analysis_only):
        parser.error("Tier comparison requires a full release candidate")
    live = args.live_tier
    if RETAINED and not args.analysis_only and not live:
        saved = ROOT / ".local-data/phoenix2-comparisons" / (args.run_id + "-live.json")
        live = saved if saved.is_file() else None
    candidate = ROOT / ".local-data/phoenix2-candidates" / args.run_id
    if not candidate.is_dir():
        parser.error("No matching staged candidate")
    if not args.analysis_only and not (candidate / "compact.json").is_file():
        parser.error("Tier candidate is incomplete. Use --analysis-only to check raw analysis separately.")
    report = verify(candidate, analysis_only=args.analysis_only, live_file=live)
    name = "verify-raw-analysis.json" if args.analysis_only else "verify-fresh-phoenix2.json"
    destination = candidate / "reports" / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"Verified {report['analysis']['coverage']['total']} raw charts.")
    if "tiers" in report:
        tiers = report["tiers"]
        print(f"Verified schema {EXPECTED_SCHEMA} and {tiers['details']['verified']} chart details.")
        if "comparison" in tiers:
            diff = tiers["comparison"]
            print(f"Public comparison: {diff['added']} charts added and {diff['removed']} removed.")
    else:
        print("Analysis only. The tier release gate has not run.")
    print("Report", destination)


if __name__ == "__main__":
    main()
