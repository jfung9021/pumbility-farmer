"""Plan player artifact retirement from a locked, fully published inventory.

The caller fences active jobs, captured-recovery admission and newer writes.
Only indexes, the model descriptor, the analysis pointer and recovery intents
need reading. Profile bodies, model bytes and input shards stay in storage.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from types import SimpleNamespace

import official_player_comparison as comparison
import pro_pumbility_runtime as pro
from mix_registry import PHOENIX2
from phoenix2_sync import parse_utc
from pumbility_contract import (
    MODEL_ARTIFACT_SCHEMA_VERSION, RECOMMENDATION_SCHEMA_VERSION,
    recommendation_blob_path, recommendation_index_path, recommendation_model_path,
    recommendation_phoenix2_shard_path, recommendation_player_path,
    recommendation_player_state_path, recommendation_score_model_path,
    require_current_index,
)

Reader = Callable[[str], dict | None]
_PRIVATE = "analysis/private/"
_HANDOFF = _PRIVATE + "captured-run-handoffs/"
_RECOVERY = _PRIVATE + "captured-run-recovery/"
_COMPONENT = _PRIVATE + "recommendation-computations/"
_KEY = re.compile(r"[0-9a-f]{20}")
_HASH = re.compile(r"[0-9a-f]{64}")
_RECOMMENDATION = re.compile(
    r"analysis/(?:recommendations/(?:indexes/[^/]+\.json|models/[^/]+\.(?:json|npz)"
    r"|players/phoenix2/[^/]+\.json)"
    r"|private/(?:recommendation-inputs/[^/]+/phoenix2/\d+\.json"
    r"|recommendation-player-state/phoenix2/[^/]+\.json"
    r"|recommendation-computations/(?:modes/[^/]+\.(?:json|npz)|serving/[^/]+\.json)))"
)
_CHECKPOINTS = (
    "analysis/phoenix2/staging/",
    _PRIVATE + "recommendation-model-refreshes/",
    _PRIVATE + "runtime-checkpoints/phoenix2/",
    _PRIVATE + "runtime-checkpoint-shards/phoenix2/",
)


def _required(keys: set[str], read_json: Reader, key: str) -> dict:
    value = read_json(key) if key in keys else None
    if not isinstance(value, dict):
        raise ValueError("Required Phoenix 2 publication metadata is missing.")
    return value


def _profiles(keys: set[str], read_json: Reader, root: str, *, is_pro: bool, policy=None) -> set[str]:
    pointer = f"{root}/index.json"
    if pointer not in keys:
        # These datasets publish independently and can be absent.
        return set()
    index = _required(keys, read_json, pointer)
    store = SimpleNamespace(get_json={pointer: index}.get)
    try:
        if is_pro:
            pro.read_pro_index(store, prefix=root)
        else:
            comparison.read_comparison_index(store, prefix=root, bpm_policy=policy)
    except (pro.ProUnavailableError, comparison.ComparisonUnavailableError, TypeError) as exc:
        raise ValueError("Invalid Phoenix 2 profile index.") from exc

    # Use the stored list, including players filtered out of the public selector.
    prefix = f"{root}/generations/"
    base = prefix + index["generation"]
    pattern = pro.PLAYER_KEY if is_pro else comparison.PLAYER_KEY
    keep = set()
    for row in index["players"]:
        key = row.get("playerKey")
        if not isinstance(key, str) or not pattern.fullmatch(key):
            raise ValueError("Invalid Phoenix 2 profile key.")
        keep.add(f"{base}/players/{key}.json")
    if not keep or len(keep) != len(index["players"]) or not keep <= keys:
        raise ValueError("Phoenix 2 profile generation is incomplete or ambiguous.")
    if is_pro:
        immutable = f"{base}/index.json"
        if _required(keys, read_json, immutable) != index:
            raise ValueError("The Pro pointer and immutable index differ.")
        keep.add(immutable)
    return {k for k in keys - keep if k.startswith(prefix)
            and re.fullmatch(r"[^/]+/(?:index|players/[^/]+)\.json", k[len(prefix):])}


def pro_retirements(keys: set[str], read_json: Reader, *, prefix: str | None = None) -> set[str]:
    """Retire superseded Pro modes after its own pointer has been verified."""
    return _profiles(keys, read_json, prefix or pro.pro_blob_prefix(), is_pro=True)


def comparison_retirements(keys: set[str], read_json: Reader, *, bpm_policy=None,
                           prefix: str | None = None) -> set[str]:
    """Evaluate exactly one BPM policy, independent of the other pointer."""
    return _profiles(keys, read_json, prefix or comparison.comparison_blob_prefix(bpm_policy),
                     is_pro=False, policy=bpm_policy)


def _recommendations(keys: set[str], read_json: Reader) -> set[str]:
    index = _required(keys, read_json, recommendation_blob_path())
    if not isinstance(index.get("method"), dict):
        raise ValueError("Invalid Phoenix 2 recommendation method.")
    require_current_index(index)
    generation = index.get("generationKey")
    identity = index.get("numericalModelIdentity")
    if (not isinstance(generation, str) or not _KEY.fullmatch(generation)
            or not isinstance(identity, str) or not _HASH.fullmatch(identity)):
        raise ValueError("Invalid Phoenix 2 recommendation generation.")
    immutable = recommendation_index_path(generation)
    if _required(keys, read_json, immutable) != index:
        raise ValueError("The recommendation pointer and immutable index differ.")
    metadata = recommendation_model_path(generation)
    numeric = recommendation_score_model_path(generation)
    model = _required(keys, read_json, metadata)
    if (index.get("modelPath") != metadata or model.get("pumbilityPeerModelPath") != numeric
            or numeric not in keys or model.get("generationKey") != generation
            or model.get("numericalModelIdentity") != identity
            or model.get("artifactSchemaVersion") != MODEL_ARTIFACT_SCHEMA_VERSION
            or model.get("recommendationSchemaVersion") != RECOMMENDATION_SCHEMA_VERSION
            or model.get("method") != index["method"]):
        raise ValueError("Incomplete or inconsistent Phoenix 2 recommendation model.")

    rows = index.get("players")
    size, count = index.get("inputShardSize"), index.get("inputShardCount")
    if (not isinstance(rows, list) or not rows or type(size) is not int or size <= 0
            or type(count) is not int or count != (len(rows) + size - 1) // size):
        raise ValueError("Invalid Phoenix 2 player input shard counts.")
    keep = {recommendation_phoenix2_shard_path(generation, n) for n in range(count)}
    if not keep <= keys:
        raise ValueError("The active Phoenix 2 player input shards are missing.")
    keep.update((immutable, metadata, numeric, f"{_COMPONENT}serving/{identity}.json"))
    for position, row in enumerate(rows):
        player = row.get("playerKey") if isinstance(row, dict) else None
        if (not isinstance(player, str) or not _KEY.fullmatch(player)
                or type(row.get("inputShard")) is not int or row["inputShard"] != position // size
                or recommendation_player_path(player) in keep):
            raise ValueError("Invalid Phoenix 2 recommendation player list.")
        # Mutable state and cache are bounded to one object each per active player.
        # Freshness and model/input compatibility are checked at serving time.
        keep.update((recommendation_player_path(player), recommendation_player_state_path(player)))
    return {k for k in keys - keep if _RECOMMENDATION.fullmatch(k)}


def _runs(keys: set[str], read_json: Reader) -> set[str]:
    latest = _required(keys, read_json, "analysis/phoenix2/latest.json")
    created = parse_utc(latest.get("generatedAtUtc"))
    if (created is None or latest.get("mix") != PHOENIX2.as_payload()
            or any(not isinstance(latest.get(mode), list) or not latest[mode]
                   for mode in ("singles", "doubles"))):
        raise ValueError("The latest Phoenix 2 analysis is incomplete.")
    runs = {k for k in keys if re.fullmatch(r"analysis/phoenix2/runs/[^/]+\.json", k)}
    # Full publication names the run using the payload timestamp. Initial seed
    # releases may have only the authoritative pointer and no archival run.
    current = created.strftime("analysis/phoenix2/runs/%Y%m%dT%H%M%S%fZ-")
    for key in sorted(runs):
        if key.startswith(current) and _required(keys, read_json, key) == latest:
            runs.remove(key)
            break
    return runs


def _checkpoints(keys: set[str], read_json: Reader) -> set[str]:
    handoffs = {k for k in keys if k.startswith(_HANDOFF) and k.endswith(".json")}
    for key in handoffs:
        intent = _required(keys, read_json, key)
        # Prepared bundles are immutable binary copies with shared objects.
        # The caller excludes any active admitted job before planning cleanup.
        if intent.get("state") not in {"aborted", "admitted"}:
            return set()
    return handoffs | {k for k in keys if k.startswith((*_CHECKPOINTS, _RECOVERY))
                        and k.endswith((".json", ".npz", ".bin"))}


def player_retirements(keys: set[str], read_json: Reader) -> set[str]:
    """Return only superseded player artifacts, raising on incomplete publication."""
    return (_runs(keys, read_json) | _recommendations(keys, read_json)
            | pro_retirements(keys, read_json) | comparison_retirements(keys, read_json)
            | comparison_retirements(keys, read_json, bpm_policy="focal-v1")
            | _checkpoints(keys, read_json))
