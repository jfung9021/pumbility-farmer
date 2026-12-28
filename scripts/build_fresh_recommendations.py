"""Stage and verify both Phoenix 2 recommendation formats from one new local capture."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from analysis_runtime import (
    MemoryBlobStore, _artifact_group, _canonical_json_sha256, _json_artifact_descriptor,
    _recommendation_artifact_manifest, publish_recommendation_model_artifacts,
)
from general_pumbility import GeneralPumbilityModel, METHOD
from phoenix2_sync import parse_utc
from piu_recommendations import (
    RECOMMENDATION_CHART_FIELDS, build_combined_chart_results,
    build_recommendation_index, public_player_key,
)
from pumbility_contract import (
    cached_player_is_fresh, recommendation_blob_path, recommendation_generation_key,
    recommendation_index_path, recommendation_model_path, recommendation_phoenix2_shard_path,
    recommendation_player_path, recommendation_player_state_path, recommendation_score_model_path,
    require_current_index,
)
from recommendation_artifacts import materialize_player_recommendation_cache
from recommendation_refresh import build_recommendation_model_artifacts, refresh_player_recommendations
from scripts.rebuild_phoenix2 import CandidateStore, submitted_snapshot, validate_receipt
from scripts.verify_local_general_recommendations import verify_ranking


def require(valid, message):
    if not valid:
        raise ValueError(message)


def capture_timestamp(run, candidate):
    boards = json.loads((run / "boards.json").read_bytes())
    official = json.loads((candidate / "piu-scores/official/phoenix2/current.json").read_bytes())
    stamp = official["fetchedAtUtc"]
    require(official["mix"] == "Phoenix2" and parse_utc(stamp) is not None
            and stamp == max(row["fetchedAtUtc"] for row in boards.values()),
            "The candidate official timestamp differs from this capture.")
    return stamp


def stage_hosted(store, snapshot, charts, generation, stamp):
    index, model, numeric, shards = build_recommendation_model_artifacts(
        snapshot, combined_charts=charts, generated_at_utc=stamp, generation_key=generation,
    )
    require_current_index(index)
    require((index["schemaVersion"], model["artifactSchemaVersion"], index["storageSchemaVersion"])
            == (31, 10, 4) and index["method"]["id"] == METHOD and model["method"] == index["method"],
            "Unexpected hosted recommendation contract.")
    require(index["inputShardCount"] == len(shards) > 0, "Hosted input shard count differs.")
    manifest = _recommendation_artifact_manifest(
        index=index, model=model, score_model_bytes=numeric, phoenix2_shards=shards,
    )
    # Concurrent JSON and NPZ writes share a directory. Create it before
    # either writer resolves a path under the candidate's containment guard.
    store.path(recommendation_model_path(generation)).parent.mkdir(parents=True, exist_ok=True)
    store.path(recommendation_phoenix2_shard_path(generation, 0)).parent.mkdir(parents=True, exist_ok=True)
    publish_recommendation_model_artifacts(
        store, index=index, model=model, score_model_bytes=numeric, phoenix2_shards=shards,
        index_path=recommendation_blob_path(), publish_index=False, artifact_manifest=manifest,
    )
    parts = manifest["sections"]
    require(set(parts) == {"index", "model", "scoreModel", "phoenix2Shards"}
            and manifest["sha256"] == _canonical_json_sha256(parts)
            and manifest["byteSize"] == sum(item["byteSize"] for item in parts.values())
            and manifest["artifactCount"] == 3 + len(shards), "Invalid hosted manifest.")
    for kind, path in (("index", recommendation_index_path(generation)),
                       ("model", recommendation_model_path(generation))):
        payload = store.get_json(path)
        require(payload["generationKey"] == generation and payload["generatedAtUtc"] == stamp
                and _json_artifact_descriptor(path, payload) == parts[kind], "Hosted JSON mismatch.")
    model_path = recommendation_score_model_path(generation)
    binary = store.get_bytes(model_path)
    require(parts["scoreModel"] == {"pathname": model_path, "byteSize": len(binary),
            "sha256": hashlib.sha256(binary).hexdigest()}, "Hosted numerical artifact mismatch.")
    expected = defaultdict(list)
    for player in index["players"]:
        expected[player["inputShard"]].append(player["internalPlayerId"])
    require(set(expected) == set(range(len(shards))), "Hosted player assignments are incomplete.")
    items = []
    for number in range(len(shards)):
        path = recommendation_phoenix2_shard_path(generation, number)
        shard = store.get_json(path)
        require(shard["generationKey"] == generation
                and [row["playerId"] for row in shard["players"]] == expected[number],
                "Hosted input shard membership mismatch.")
        items.append(_json_artifact_descriptor(path, shard))
    require(parts["phoenix2Shards"] == _artifact_group(items), "Hosted shard descriptors differ.")
    peers = GeneralPumbilityModel.from_npz_bytes(binary)
    require(peers.source_timestamp == snapshot["generatedAtUtc"]
            and peers.metadata == model["scoreProjectionMetadata"], "The peer model has stale metadata.")
    return index, model, binary, manifest, peers


def check_refresh(store, snapshot, scores, index, model, binary, peers, stamp):
    """Replay selected submitted histories entirely in memory. No player cache is promoted."""
    generated = parse_utc(stamp)
    memory = MemoryBlobStore()
    generation = index["generationKey"]
    memory.put_json(recommendation_blob_path(), index)
    memory.put_json(recommendation_model_path(generation), model)
    memory.put_bytes(recommendation_score_model_path(generation), binary, content_type="application/x-npz")
    examples = {}
    for row in index["players"]:
        readiness = tuple(row["eligibility"][mode] for mode in ("singles", "doubles"))
        examples.setdefault(readiness, row)
    for player in examples.values():
        pid, key = player["internalPlayerId"], player["playerKey"]
        path = recommendation_phoenix2_shard_path(generation, player["inputShard"])
        memory.put_json(path, store.get_json(path))

        class CapturedScores:
            def fetch_page_collection(self, endpoint, params):
                require(endpoint == f"api/v2/players/{pid}/scores"
                        and params == {"mix": "Phoenix2", "limit": 100},
                        "Unexpected refresh request during offline verification.")
                return scores[pid]

        result = refresh_player_recommendations(
            memory, CapturedScores(), index_path=recommendation_blob_path(),
            player_key=key, now=lambda: generated,
        )
        cached = memory.get_json(recommendation_player_path(key))
        state = memory.get_json(recommendation_player_state_path(key))
        require(state["playerId"] == pid and cached_player_is_fresh(cached, index, now=generated),
                "The refreshed player cache is stale.")
        # The cache reports each source's displayed top list size. The full
        # General response instead counts the complete candidate pools.
        modes = result["player"]["modes"]
        public_overall = {**modes["overall"], "sourceRecommendationCounts": {
            mode: len(modes[mode]["topRecommendations"]) for mode in ("singles", "doubles")
        }}
        public = {**result["player"], "modes": {**modes, "overall": public_overall}}
        require(materialize_player_recommendation_cache(cached)["player"] == public,
                "The compact cache does not round-trip.")
        expected = peers.build_player(
            pid, scores=scores[pid], chart_annotations=model["recommendationCharts"],
            chart_catalog=snapshot["charts"], include_candidates=True,
            player_synced_at_utc=result["playerSyncedAtUtc"],
        )
        require(all(result["player"]["modes"][mode] == value for mode, value in expected["modes"].items()),
                "The offline refresh disagrees with the current peer model.")
    return len(examples)


def stage_local(local, snapshot, scores, charts, hosted, binary, peers, stamp):
    generation = hosted["generationKey"]
    base = f"generations/{generation}"
    fresh = GeneralPumbilityModel.from_snapshot(snapshot)
    local.put_bytes(f"{base}/peer-model.npz", fresh.to_npz_bytes())
    local.put_json(f"{base}/peer-model-metadata.json", fresh.metadata)
    require(local.get_bytes(f"{base}/peer-model.npz") == binary
            and local.get_json(f"{base}/peer-model-metadata.json") == peers.metadata,
            "Fresh local and hosted peer models differ.")
    accounts = {public_player_key(p["playerId"]): p for p in snapshot["players"] if p.get("username", "").strip()}
    assignments, ready, candidates = {}, Counter(), Counter()

    def write_shard(number, payload):
        path = f"{base}/shards/{number:04d}.json"
        local.put_json(path, payload)
        shard = local.get_json(path)
        require(shard["storageSchemaVersion"] == 2 and shard["generationKey"] == generation
                and shard["generatedAtUtc"] == stamp, "Wrong local shard identity.")
        for player in shard["players"]:
            key = player["playerKey"]
            require(key not in assignments and key in accounts, "Unexpected local player assignment.")
            assignments[key] = number
            account = accounts[key]
            pid = account["playerId"]
            expected = peers.build_player(
                pid, scores=scores[pid], chart_annotations=charts, chart_catalog=snapshot["charts"],
                include_candidates=True, player_synced_at_utc=account.get("lastSyncedAtUtc"),
            )["modes"]
            for mode in ("singles", "doubles", "overall", "coop"):
                actual = player["modes"][mode]
                if mode != "coop":
                    require(actual == expected[mode] and actual["skillMethod"] == METHOD,
                            f"Direct General parity failed in {mode}.")
                    ready[mode] += bool(actual["eligible"])
                else:
                    require(all(row["scoreAtOrAboveTargetCount"] == peers.count_scores_at_least(
                        pid, row["chartId"], row["projectedScore"]) for row in actual["filterCandidates"]),
                        "Co-op support counts differ from submitted scores.")
                verify_ranking(actual)
                candidates[mode] += len(actual["filterCandidates"])
        if number % 10 == 0:
            print(f"Verified {len(assignments)} local players", flush=True)

    index = build_recommendation_index(
        snapshot, combined_charts=charts, generation_key=generation, generated_at_utc=stamp,
        shard_writer=write_shard, pumbility_model=fresh,
    )
    require(index["schemaVersion"] == 31 and index["storageSchemaVersion"] == 2
            and index["method"] == hosted["method"] and index["generatedAtUtc"] == stamp
            and index["generationKey"] == generation, "Wrong local recommendation contract.")
    require(set(assignments) == set(accounts) == {row["playerKey"] for row in hosted["players"]}
            and len(assignments) == len(index["players"]) == len(hosted["players"])
            and assignments == {row["playerKey"]: row["shard"] for row in index["players"]}
            and set(assignments.values()) == set(range(index["shardCount"])),
            "Local player assignments differ from the current submitted population.")
    index["charts"] = [{name: row.get(name) for name in RECOMMENDATION_CHART_FIELDS} for row in charts
                       if isinstance(row.get("estimatedDifficulty"), (int, float))
                       and math.isfinite(row["estimatedDifficulty"])]
    return index, dict(ready), dict(candidates)


def build(run, candidate):
    run, candidate = run.resolve(), candidate.resolve()
    require(run.parent.name == "phoenix2-rebuild"
            and re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{12}", run.name)
            and candidate == ROOT / ".local-data" / "phoenix2-candidates" / run.name,
            "Candidate and capture must identify the same isolated run.")
    require(__debug__, "Ranking checks require an unoptimized Python interpreter.")
    if (run / "capture.json").exists():
        validate_receipt(run)
    stamp = capture_timestamp(run, candidate)
    snapshot = submitted_snapshot(run)
    print("Computing current chart annotations from submitted Phoenix 2 scores", flush=True)
    charts, _, _ = build_combined_chart_results(snapshot)
    store = CandidateStore(candidate / "objects")
    local = CandidateStore(candidate / "piu-scores/recommendations")
    generation = recommendation_generation_key(run.name)
    print("Building hosted model and verifying input shards", flush=True)
    hosted, model, binary, manifest, peers = stage_hosted(store, snapshot, charts, generation, stamp)
    scores = defaultdict(list)
    for row in snapshot["scores"]:
        scores[row["playerId"]].append(row)
    checked = check_refresh(store, snapshot, scores, hosted, model, binary, peers, stamp)
    print(f"Verified {checked} offline player refreshes. Building local recommendations", flush=True)
    index, ready, candidates = stage_local(local, snapshot, scores, charts, hosted, binary, peers, stamp)
    report = {
        "runId": run.name, "generationKey": generation, "generatedAtUtc": stamp,
        "submittedAtUtc": snapshot["generatedAtUtc"], "method": METHOD,
        "schemaVersion": hosted["schemaVersion"], "modelArtifactSchemaVersion": model["artifactSchemaVersion"],
        "hostedStorageSchemaVersion": hosted["storageSchemaVersion"],
        "localStorageSchemaVersion": index["storageSchemaVersion"],
        "sourceScores": len(snapshot["scores"]), "sourceCharts": len(snapshot["charts"]),
        "hostedDescriptorsVerified": manifest["artifactCount"], "inputShards": hosted["inputShardCount"],
        "offlineRefreshesVerified": checked, "localShards": index["shardCount"],
        "playersVerified": len(index["players"]), "allPlayerDirectBuildParity": True,
        "readyPlayers": ready, "recommendations": candidates,
    }
    local.put_json("hosted-manifest.json", manifest)
    local.put_json("latest.json", index)
    store.put_json(recommendation_blob_path(), hosted)
    require(store.get_json(recommendation_blob_path()) == hosted and local.get_json("latest.json") == index
            and local.get_json("hosted-manifest.json") == manifest,
            "The staged recommendation pointers differ from their verified generations.")
    local.put_json("verification.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.run, args.candidate), sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
