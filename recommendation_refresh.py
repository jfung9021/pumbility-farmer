"""Weekly recommendation-model artifacts and lightweight player-only refreshes."""

from __future__ import annotations

import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from time import perf_counter
from typing import Any, Callable, Mapping, Protocol, Sequence

import pandas as pd

from recommendation_artifacts import compact_player_recommendation_cache
from pumbility_contract import (
    MODEL_ARTIFACT_SCHEMA_VERSION,
    PLAYER_REFRESH_STORAGE_SCHEMA_VERSION,
    PLAYER_REFRESH_FRESHNESS,
    cached_player_is_fresh,
    find_player_metadata,
    player_refresh_enabled,
    player_refresh_job_id,
    recommendation_index_path,
    recommendation_model_path,
    require_current_index,
    recommendation_phoenix2_shard_path,
    recommendation_player_path,
    recommendation_player_state_path,
    recommendation_score_model_path,
    with_staleness,
)

from general_pumbility import GeneralPumbilityModel
from phoenix2_sync import (
    attach_song_bpm_metadata,
    isoformat_utc,
    merge_best_scores,
    parse_utc,
    sanitize_chart,
    utc_now,
)
from piu_recommendations import (
    RECOMMENDATION_SCHEMA_VERSION,
    _clean_snapshot_frames,
    _recommendation_chart_rows,
    _omit_unavailable_bpm_fields,
    build_player_recommendation,
    general_recommendation_method,
    public_player_key,
)


PLAYER_ARTIFACT_SHARD_SIZE = 10
PLAYER_STATE_SCHEMA_VERSION = 1


class JsonStore(Protocol):
    def get_json(self, pathname: str) -> dict[str, Any] | None: ...
    def put_json(self, pathname: str, payload: Mapping[str, Any]) -> None: ...
    def get_bytes(self, pathname: str) -> bytes | None: ...
    def put_bytes(self, pathname: str, payload: bytes, *, content_type: str) -> None: ...


def _frame_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    if frame.empty:
        return []
    # pandas' JSON encoder normalizes NaN/NaT to null and numpy scalars to JSON values.
    import json

    return json.loads(frame.to_json(orient="records", double_precision=10))


def _model_catalog_records(
    phoenix2_snapshot: Mapping[str, Any], phoenix2_catalog: pd.DataFrame
) -> list[dict[str, Any]]:
    """Retain the S/D analysis catalog plus raw Co-op chart metadata."""
    catalog_fields = (
        "chartId",
        "songName",
        "type",
        "level",
        "difficulty",
        "imageUrl",
        "noteCount",
        "stepArtist",
        "bpmMin",
        "bpmMax",
        "bpmFocal",
        "songType",
    )
    standard_fields = [
        column for column in catalog_fields if column in phoenix2_catalog.columns
    ]
    records = [
        _omit_unavailable_bpm_fields(row)
        for row in _frame_records(phoenix2_catalog[standard_fields])
    ]
    retained_ids = {str(row.get("chartId") or "") for row in records}
    for chart in phoenix2_snapshot.get("charts", []):
        if not isinstance(chart, Mapping) or chart.get("type") != "CoOp":
            continue
        chart_id = str(chart.get("id") or chart.get("chartId") or "").strip()
        if not chart_id or chart_id in retained_ids:
            continue
        record = {
            field: chart.get("id" if field == "chartId" else field)
            for field in catalog_fields
        }
        record["chartId"] = chart_id
        records.append(_omit_unavailable_bpm_fields(record))
        retained_ids.add(chart_id)
    return records


def build_recommendation_model_artifacts(
    phoenix2_snapshot: Mapping[str, Any],
    *,
    combined_charts: Sequence[Mapping[str, Any]],
    generation_key: str,
    generated_at_utc: str,
    score_model_artifact: tuple[GeneralPumbilityModel, Mapping[str, Any]] | None = None,
    component_store: JsonStore | None = None,
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    bytes,
    list[dict[str, Any]],
]:
    """Build immutable submitted-score peers and private selected-player inputs."""
    charts_for_players = _recommendation_chart_rows(combined_charts)
    if score_model_artifact is None:
        score_model = GeneralPumbilityModel.from_snapshot(phoenix2_snapshot)
    else:
        score_model, _ = score_model_artifact
        if not isinstance(score_model, GeneralPumbilityModel):
            raise TypeError("General recommendations require a submitted Pumbility peer model.")
    peer_source_at = next((phoenix2_snapshot.get(key) for key in
        ("completedAtUtc", "generatedAtUtc", "fetchedAtUtc", "snapshotAt") if phoenix2_snapshot.get(key)), generated_at_utc)
    score_model.source_timestamp = peer_source_at
    score_metadata = score_model.metadata
    method = general_recommendation_method(score_model)
    phoenix2_catalog, _ = _clean_snapshot_frames(phoenix2_snapshot)
    model_catalog = _model_catalog_records(phoenix2_snapshot, phoenix2_catalog)
    valid_model_chart_ids = {str(row.get("chartId") or "") for row in model_catalog}
    p2_by_player = _raw_scores_by_player(phoenix2_snapshot, valid_model_chart_ids)
    model = {
        "artifactSchemaVersion": MODEL_ARTIFACT_SCHEMA_VERSION,
        "recommendationSchemaVersion": RECOMMENDATION_SCHEMA_VERSION,
        "generationKey": generation_key,
        "generatedAtUtc": generated_at_utc,
        "peerGenerationAtUtc": generated_at_utc,
        "peerSourceAtUtc": peer_source_at,
        "catalog": model_catalog,
        "recommendationCharts": [dict(row) for row in charts_for_players],
        "pumbilityPeerModelPath": recommendation_score_model_path(generation_key),
        "scoreProjectionMetadata": score_metadata,
        "method": method,
    }
    from copy import copy
    from recommendation_component_cache import player_input_identity, serving_computed_at, serving_identity

    numeric_model = copy(score_model)
    if component_store is not None:
        numeric_model.source_timestamp = None
    score_model_bytes = numeric_model.to_npz_bytes()
    numerical_identity = serving_identity(model, score_model_bytes)
    computed_at = serving_computed_at(component_store, numerical_identity,
        isoformat_utc(utc_now()) if component_store is not None else generated_at_utc)
    provenance = {"numericalModelIdentity": numerical_identity,
                  "modelComputedAtUtc": computed_at, "sourceCheckedAtUtc": generated_at_utc}
    model.update(provenance)

    metadata_by_player = {
        str(row.get("playerId") or row.get("userId")): row
        for row in phoenix2_snapshot.get("players", [])
        if isinstance(row, Mapping)
        and str(row.get("playerId") or row.get("userId") or "").strip()
    }
    named = [
        (player_id, row)
        for player_id, row in metadata_by_player.items()
        if str(row.get("username") or "").strip()
    ]
    named.sort(
        key=lambda item: (
            str(item[1].get("username") or "").strip().casefold(),
            public_player_key(item[0]),
        )
    )
    username_counts = Counter(
        str(row.get("username") or "").strip().casefold() for _, row in named
    )

    index_players: list[dict[str, Any]] = []
    p2_shards: list[dict[str, Any]] = []
    for shard_number, offset in enumerate(
        range(0, len(named), PLAYER_ARTIFACT_SHARD_SIZE)
    ):
        p2_players: list[dict[str, Any]] = []
        for player_id, row in named[offset : offset + PLAYER_ARTIFACT_SHARD_SIZE]:
            username = str(row.get("username") or "").strip()
            player_key = public_player_key(player_id)
            suffix = player_key[-4:]
            display_name = (
                f"{username} · {suffix}"
                if username_counts[username.casefold()] > 1
                else username
            )
            counts = score_model.player_counts(player_id)
            eligibility = {mode: counts.get(mode, 0) >= 50 for mode in ("singles", "doubles")}
            eligibility["coop"] = True
            score_progress = {
                mode: {"validScoreCount": counts.get(mode, 0), "requiredScoreCount": 50}
                for mode in ("singles", "doubles")
            }
            index_players.append(
                {
                    "playerKey": player_key,
                    "internalPlayerId": player_id,
                    "username": username,
                    "displayName": display_name,
                    "eligibility": eligibility,
                    "scoreProgress": score_progress,
                    "inputShard": shard_number,
                }
            )
            p2_players.append(
                {
                    "playerId": player_id,
                    "username": username,
                    "lastSyncedAtUtc": str(row.get("lastSyncedAtUtc") or generated_at_utc),
                    "lastScoreRecordedAtUtc": row.get("lastScoreRecordedAtUtc"),
                    "scores": p2_by_player.get(player_id, []),
                }
            )
            index_players[-1]["playerInputIdentity"] = player_input_identity(
                p2_players[-1], index_players[-1],
            )
        p2_shards.append(
            {
                "schemaVersion": PLAYER_STATE_SCHEMA_VERSION,
                "generationKey": generation_key,
                "players": p2_players,
            }
        )

    index = {
        "schemaVersion": RECOMMENDATION_SCHEMA_VERSION,
        "modelArtifactSchemaVersion": MODEL_ARTIFACT_SCHEMA_VERSION,
        "storageSchemaVersion": PLAYER_REFRESH_STORAGE_SCHEMA_VERSION,
        "generationKey": generation_key,
        "modelGeneratedAtUtc": generated_at_utc,
        "generatedAtUtc": generated_at_utc,
        "modelPath": recommendation_model_path(generation_key),
        "refreshSupported": True,
        "method": method,
        "players": index_players,
        "inputShardCount": len(p2_shards),
        "inputShardSize": PLAYER_ARTIFACT_SHARD_SIZE,
        **provenance,
    }
    return index, model, score_model_bytes, p2_shards



def build_recommendation_score_mode_artifact(
    phoenix2_snapshot: Mapping[str, Any],
    *,
    combined_charts: Sequence[Mapping[str, Any]],
    chart_type: str,
    consume_snapshots: bool = False,
    component_store: JsonStore | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """Reuse exact submitted-score peer indexes across unchanged publications."""
    from recommendation_component_cache import (
        InvalidComponentCache, general_mode_input_identity, load_mode, save_mode,
    )
    identity = None
    if component_store is not None:
        identity = general_mode_input_identity(phoenix2_snapshot, chart_type)
        try:
            cached = load_mode(component_store, identity)
        except InvalidComponentCache:
            cached = None
        if cached is not None:
            return cached
    peer_model = GeneralPumbilityModel.from_snapshot(phoenix2_snapshot, mode_types=(chart_type,))
    if component_store is not None:
        peer_model.source_timestamp = None
    payload, metadata = peer_model.to_npz_bytes(), peer_model.metadata
    if component_store is not None:
        save_mode(component_store, identity, payload, metadata)
    return payload, metadata


def _raw_scores_by_player(
    snapshot: Mapping[str, Any],
    valid_chart_ids: set[str],
) -> dict[str, list[dict[str, Any]]]:
    """Retain all valid best-score rows, including zero-Pumbility plate history."""
    result: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in snapshot.get("scores", []):
        if not isinstance(row, Mapping) or row.get("mix", "Phoenix2") != "Phoenix2":
            continue
        player_id = str(row.get("playerId") or "").strip()
        chart_id = str(row.get("chartId") or "").strip()
        if not player_id or chart_id not in valid_chart_ids or bool(row.get("isBroken")):
            continue
        result[player_id].append(dict(row))
    return dict(result)


def publish_recommendation_model_artifacts(
    store: JsonStore,
    *,
    index: Mapping[str, Any],
    model: Mapping[str, Any],
    score_model_bytes: bytes,
    phoenix2_shards: Sequence[Mapping[str, Any]],
    index_path: str,
    publish_index: bool = True,
) -> None:
    generation_key = str(index.get("generationKey") or "")
    if not generation_key:
        raise ValueError("A recommendation model generation key is required.")
    writes: list[tuple[Callable[..., None], tuple[Any, ...], dict[str, Any]]] = [
        (store.put_json, (recommendation_model_path(generation_key), model), {}),
        (
            store.put_bytes,
            (recommendation_score_model_path(generation_key), score_model_bytes),
            {"content_type": "application/x-npz"},
        ),
    ]
    writes.extend(
        (store.put_json, (recommendation_phoenix2_shard_path(generation_key, shard), payload), {})
        for shard, payload in enumerate(phoenix2_shards)
    )
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(function, *args, **kwargs) for function, args, kwargs in writes]
        for future in futures:
            future.result()
    # A versioned pointer makes every generation directly recoverable.
    store.put_json(recommendation_index_path(generation_key), index)
    if publish_index:
        # The index is the generation pointer and must be replaced last.
        store.put_json(index_path, index)


def _find_shard_player(
    shard: Mapping[str, Any] | None, player_id: str
) -> dict[str, Any] | None:
    if shard is None:
        return None
    return next(
        (
            dict(row)
            for row in shard.get("players", [])
            if isinstance(row, Mapping) and str(row.get("playerId")) == player_id
        ),
        None,
    )


def _merged_player_state(
    base: Mapping[str, Any], live: Mapping[str, Any] | None
) -> dict[str, Any]:
    if not isinstance(live, Mapping):
        return dict(base)
    base_time = parse_utc(base.get("lastSyncedAtUtc"))
    live_time = parse_utc(live.get("lastSyncedAtUtc"))
    newer = live if live_time is not None and (base_time is None or live_time >= base_time) else base
    result = dict(newer)
    player_id = str(base.get("playerId") or live.get("playerId") or "")
    result["scores"] = merge_best_scores(
        [row for row in base.get("scores", []) if isinstance(row, Mapping)],
        [row for row in live.get("scores", []) if isinstance(row, Mapping)],
        player_id=player_id or None,
    )
    # A newer weekly score shard does not include metadata discovered by a
    # selected-player refresh. Retain that metadata until the model catches up.
    for field in ("catalog", "catalogSyncedAtUtc", "pendingCatalogChartIds"):
        if field in live:
            result[field] = live[field]
    return result


def _actual_score_catalog(
    model: Mapping[str, Any], state: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Combine model metadata with privately retained new-chart metadata."""
    catalog = {
        str(row.get("chartId") or row.get("id") or ""): dict(row)
        for row in model.get("catalog", [])
        if isinstance(row, Mapping)
    }
    for row in state.get("catalog", []):
        if not isinstance(row, Mapping):
            continue
        chart_id = str(row.get("chartId") or row.get("id") or "")
        if chart_id and chart_id not in catalog:
            catalog[chart_id] = dict(row)
    return list(catalog.values())


def _resolve_score_catalog(
    client: Any,
    model: Mapping[str, Any],
    state: Mapping[str, Any],
    scores: Sequence[Mapping[str, Any]],
    *,
    synced_at: str,
) -> dict[str, Any]:
    """Resolve new scores without changing the immutable fitted model."""
    from piu_misgrade_analyzer import ApiError

    model_ids = {
        str(row.get("chartId") or row.get("id") or "")
        for row in model.get("catalog", [])
        if isinstance(row, Mapping)
    }
    catalog = {
        str(row.get("chartId") or row.get("id") or ""): dict(row)
        for row in _actual_score_catalog(model, state)
    }
    score_ids = {str(row["chartId"]) for row in scores}
    catalog_synced = state.get("catalogSyncedAtUtc")
    refresh_failed = False
    if score_ids - catalog.keys():
        try:
            songs = client.fetch_page_collection(
                "api/v2/songs", {"mix": "Phoenix2", "limit": 100}
            )
            charts = client.fetch_page_collection(
                "api/v2/charts", {"mix": "Phoenix2", "limit": 100}
            )
            for raw in attach_song_bpm_metadata(charts, songs):
                chart = sanitize_chart(raw)
                if chart is None or chart["id"] not in score_ids - model_ids:
                    continue
                catalog[chart["id"]] = {
                    **{key: value for key, value in chart.items() if key != "id"},
                    "chartId": chart["id"],
                }
            catalog_synced = synced_at
        except ApiError:
            # Keep pending rows privately so a transient catalog failure cannot
            # permanently lose scores already fetched successfully.
            refresh_failed = True
    return {
        "catalog": [catalog[key] for key in sorted(catalog.keys() - model_ids)],
        "catalogSyncedAtUtc": catalog_synced,
        "pendingCatalogChartIds": sorted(score_ids - catalog.keys()),
        "catalogRefreshFailed": refresh_failed,
    }


_MODEL_CACHE_LOCK = threading.RLock()
_MODEL_CACHE: dict[str, tuple[dict[str, Any], GeneralPumbilityModel]] = {}


def _load_model(
    store: JsonStore, generation: str
) -> tuple[dict[str, Any], GeneralPumbilityModel]:
    with _MODEL_CACHE_LOCK:
        cached = _MODEL_CACHE.get(generation)
        if cached is not None:
            return cached
    model = store.get_json(recommendation_model_path(generation))
    score_bytes = store.get_bytes(recommendation_score_model_path(generation))
    if model is None or score_bytes is None:
        raise RuntimeError("The current recommendation model artifacts are incomplete.")
    if (
        model.get("artifactSchemaVersion") != MODEL_ARTIFACT_SCHEMA_VERSION
        or model.get("recommendationSchemaVersion") != RECOMMENDATION_SCHEMA_VERSION
        or model.get("generationKey") != generation
        or model.get("method", {}).get("mix") != "Phoenix2"
    ):
        raise RuntimeError(
            "The recommendation model must be rebuilt from stored snapshots "
            "for the current skill calculation."
        )
    restored = GeneralPumbilityModel.from_npz_bytes(score_bytes)
    restored.source_timestamp = model.get("peerSourceAtUtc") or restored.source_timestamp or model.get("generatedAtUtc")
    value = (model, restored)
    with _MODEL_CACHE_LOCK:
        _MODEL_CACHE[generation] = value
        while len(_MODEL_CACHE) > 2:
            del _MODEL_CACHE[next(iter(_MODEL_CACHE))]
    return value


def player_recommendation_response(
    *,
    metadata: Mapping[str, Any],
    model: Mapping[str, Any],
    score_model: GeneralPumbilityModel,
    phoenix2_state: Mapping[str, Any],
    generated_at_utc: str,
) -> dict[str, Any]:
    player_id = str(metadata["internalPlayerId"])
    catalog_rows = _actual_score_catalog(model, phoenix2_state)
    catalog_ids = {
        str(row.get("chartId") or row.get("id") or "") for row in catalog_rows
    }
    resolved_scores = [
        row for row in phoenix2_state.get("scores", [])
        if isinstance(row, Mapping) and str(row.get("chartId") or "") in catalog_ids
    ]
    recommendation = build_player_recommendation(
        player_id,
        {
            "charts": [
                {
                    **dict(row),
                    "id": str(row.get("chartId") or row.get("id") or ""),
                }
                for row in catalog_rows
            ],
            "scores": [dict(row) for row in resolved_scores],
            "lastSyncedAtUtc": phoenix2_state.get("lastSyncedAtUtc"),
        },
        model.get("recommendationCharts", []),
        score_model,
        include_candidates=True,
    )
    recommendation.update(
        {
            "username": metadata.get("username"),
            "displayName": metadata.get("displayName"),
        }
    )
    model_generated = str(model.get("generatedAtUtc") or "")
    player_synced = str(phoenix2_state.get("lastSyncedAtUtc") or generated_at_utc)
    return {
        "schemaVersion": RECOMMENDATION_SCHEMA_VERSION,
        "generatedAtUtc": generated_at_utc,
        "recommendationsGeneratedAtUtc": generated_at_utc,
        "modelGeneratedAtUtc": model_generated,
        "playerSyncedAtUtc": player_synced,
        "modelGeneration": model.get("generationKey"),
        "peerGenerationAtUtc": model_generated,
        "numericalModelIdentity": model.get("numericalModelIdentity"),
        "playerInputIdentity": metadata.get("playerInputIdentity"),
        "modelComputedAtUtc": model.get("modelComputedAtUtc") or model_generated,
        "sourceCheckedAtUtc": model.get("sourceCheckedAtUtc") or model_generated,
        "stale": False,
        "method": model.get("method", {}),
        "player": recommendation,
    }


def refresh_player_recommendations(
    store: JsonStore,
    client: Any,
    *,
    index_path: str,
    player_key: str,
    now: Callable[[], datetime] = utc_now,
    timings: dict[str, float] | None = None,
    publish: Callable[[Mapping[str, Mapping[str, Any]]], None] | None = None,
) -> dict[str, Any]:
    """Synchronize one player's scores and publish a compact recommendation."""
    started = now()
    total_started = perf_counter()
    model_started = perf_counter()
    index = store.get_json(index_path)
    if index is None:
        raise ValueError("The weekly recommendation model is not available yet.")
    require_current_index(index)
    metadata = find_player_metadata(index, player_key)
    if metadata is None:
        raise ValueError("The selected recommendation player was not found.")
    generation = str(index.get("generationKey") or "")
    shard_number = int(metadata.get("inputShard"))
    model, score_model = _load_model(store, generation)
    p2_shard = store.get_json(
        recommendation_phoenix2_shard_path(generation, shard_number)
    )
    if p2_shard is None or p2_shard.get('generationKey') != generation:
        raise RuntimeError("The current recommendation model artifacts are incomplete.")
    if timings is not None:
        timings["modelLoadMs"] = round((perf_counter() - model_started) * 1000, 3)
    player_id = str(metadata["internalPlayerId"])
    base_state = _find_shard_player(p2_shard, player_id)
    if base_state is None:
        raise RuntimeError("The selected player's weekly score state is unavailable.")
    live_state = store.get_json(recommendation_player_state_path(player_key))
    state = _merged_player_state(base_state, live_state)
    # A selected-player refresh is deliberately complete. PIU Scores can expose
    # a best-score row after its recordedAt timestamp has already passed our
    # incremental watermark, so a narrow delta cannot repair an omitted row.
    params: dict[str, Any] = {"mix": "Phoenix2", "limit": 100}
    fetch_started = perf_counter()
    incoming = client.fetch_page_collection(
        f"api/v2/players/{player_id}/scores", params
    )
    if timings is not None:
        timings["upstreamFetchMs"] = round((perf_counter() - fetch_started) * 1000, 3)

    # If the weekly generation changed during the network request, switch all
    # selected-player inputs together once before merging and publishing.
    latest_index = store.get_json(index_path) or index
    if latest_index.get("generationKey") != generation:
        require_current_index(latest_index)
        latest_metadata = find_player_metadata(latest_index, player_key)
        if latest_metadata is not None:
            metadata = latest_metadata
            generation = str(latest_index.get("generationKey") or "")
            latest_shard = int(metadata.get("inputShard"))
            latest_model, latest_score_model = _load_model(store, generation)
            latest_p2 = store.get_json(
                recommendation_phoenix2_shard_path(generation, latest_shard)
            )
            latest_base = _find_shard_player(latest_p2, player_id)
            if latest_base is None or latest_p2.get("generationKey") != generation:
                raise RuntimeError(
                    "The current recommendation model artifacts are incomplete."
                )
            model = latest_model
            score_model = latest_score_model
            state = _merged_player_state(latest_base, state)

    merge_started = perf_counter()
    merged = merge_best_scores(
        [row for row in state.get("scores", []) if isinstance(row, Mapping)],
        [row for row in incoming if isinstance(row, Mapping)],
        player_id=player_id,
    )
    boundary = isoformat_utc(started)
    refreshed_state = {
        "schemaVersion": PLAYER_STATE_SCHEMA_VERSION,
        "playerId": player_id,
        "username": metadata.get("username"),
        "lastSyncedAtUtc": boundary,
        "scores": merged,
        **_resolve_score_catalog(client, model, state, merged, synced_at=boundary),
    }
    if timings is not None:
        timings["mergeMs"] = round((perf_counter() - merge_started) * 1000, 3)
    compute_started = perf_counter()
    response = player_recommendation_response(
        metadata=metadata,
        model=model,
        score_model=score_model,
        phoenix2_state=refreshed_state,
        generated_at_utc=isoformat_utc(now()),
    )
    if timings is not None:
        timings["computeMs"] = round((perf_counter() - compute_started) * 1000, 3)
    publish_started = perf_counter()
    payloads = {
        recommendation_player_state_path(player_key): refreshed_state,
        recommendation_player_path(player_key): compact_player_recommendation_cache(response),
    }
    if publish is not None:
        publish(payloads)
    else:
        for pathname, payload in payloads.items():
            store.put_json(pathname, payload)
    if timings is not None:
        timings["publishMs"] = round((perf_counter() - publish_started) * 1000, 3)
        timings["totalMs"] = round((perf_counter() - total_started) * 1000, 3)
    return response
