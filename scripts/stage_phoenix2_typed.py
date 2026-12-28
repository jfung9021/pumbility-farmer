"""Prepare a single Phoenix 2 candidate offline and register it during cutover.

The caller owns the connection, the outer transaction and the pointer swap.
Registration imports current score and consent rows, so a successful call must
be followed by the typed status and pointer changes in that same transaction.
Propagate any failure from cutover to roll back the entire transaction.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from analysis_runtime import (
    _canonical_json_sha256, _json_artifact_descriptor, _recommendation_source_identity,
    latest_blob_path,
)
from piu_misgrade_analyzer import AnalysisConfig, analyze_snapshot, build_web_payload, load_snapshot
from production_tiers import validate_current_tier_publication, validate_public_tiers
from pumbility_contract import (
    MODEL_ARTIFACT_SCHEMA_VERSION, RECOMMENDATION_SCHEMA_VERSION, combined_tier_blob_path,
    recommendation_blob_path, recommendation_generation_key, recommendation_index_path,
    recommendation_model_path, recommendation_score_model_path, require_current_index,
    require_current_tiers,
)
from pumbility_store import _assert_schema, _captured_snapshot_consent_guard, _parse_timestamp
from scripts.analyze_pumbility_supabase import (
    AnalysisOutput, _frame_records, _persist_analysis, _read_database_input, _sha256,
    _validate_output,
)
from scripts.backfill_pumbility_supabase import _import_mix
from scripts.populate_pumbility_production import _persist_model_generation
from scripts.rebuild_phoenix2 import CandidateStore, submitted_snapshot, validate_receipt


@dataclass(frozen=True, repr=False)
class PreparedTypedGeneration:
    """Private, in-memory facts for one verified generation."""

    manifest: dict
    snapshot: dict
    payload: dict
    config: AnalysisConfig
    baselines: list[dict]
    contributions: list[dict]
    chart_results: list[dict]
    model_metadata: dict
    raw_sha256: str
    compact_sha256: str

    @property
    def generation_key(self) -> str:
        return self.model_metadata["generationKey"]


def _analysis_rows(current: Path, raw: dict):
    # The local analyzer exports rounded CSVs and omits private contributions.
    # Replay its exact cache path before opening the publication transaction.
    config = AnalysisConfig(mix="phoenix2")
    charts, baselines, summary, contributions = analyze_snapshot(
        *load_snapshot(current, mix="phoenix2"), config
    )
    summary["generatedAtUtc"] = raw["generatedAtUtc"]
    if _sha256(build_web_payload(charts, summary)) != _sha256(raw):
        raise ValueError("The replayed Phoenix 2 analysis differs from the staged publication.")
    return config, _frame_records(baselines), _frame_records(contributions), _frame_records(charts)


def _model_registration(store, recommendation_dir, run_id, snapshot, timestamp):
    report = json.loads((recommendation_dir / "verification.json").read_bytes())
    manifest = json.loads((recommendation_dir / "hosted-manifest.json").read_bytes())
    generation = recommendation_generation_key(run_id)
    index_path = recommendation_index_path(generation)
    model_path = recommendation_model_path(generation)
    numeric_path = recommendation_score_model_path(generation)
    index = store.get_json(index_path)
    model = store.get_json(model_path)
    if not index or not model:
        raise ValueError("The immutable recommendation model and index are required.")
    require_current_index(index)
    if (report["runId"] != run_id or report["allPlayerDirectBuildParity"] is not True
            or report["submittedAtUtc"] != snapshot["generatedAtUtc"]
            or report["sourceScores"] != len(snapshot["scores"])
            or report["playersVerified"] != len(index["players"])
            or report["inputShards"] != index["inputShardCount"]
            or index != store.get_json(recommendation_blob_path())
            or any(item["generationKey"] != generation or item["generatedAtUtc"] != timestamp
                   for item in (index, model, report))
            or model["peerSourceAtUtc"] != snapshot["generatedAtUtc"]
            or model["artifactSchemaVersion"] != MODEL_ARTIFACT_SCHEMA_VERSION
            or model["recommendationSchemaVersion"] != RECOMMENDATION_SCHEMA_VERSION
            or model["pumbilityPeerModelPath"] != numeric_path
            or model["method"] != index["method"]):
        raise ValueError("The verified recommendation model belongs to a different generation.")
    sections = manifest["sections"]
    with store.path(numeric_path).open("rb") as stream:
        numeric_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    if (manifest["schemaVersion"] != 1 or manifest["generationKey"] != generation
            or manifest["sha256"] != _canonical_json_sha256(sections)
            or sections["index"] != _json_artifact_descriptor(index_path, index)
            or sections["model"] != _json_artifact_descriptor(model_path, model)
            or sections["scoreModel"] != {"pathname": numeric_path, "sha256": numeric_hash,
                                           "byteSize": store.path(numeric_path).stat().st_size}
            or sections["phoenix2Shards"]["count"] != index["inputShardCount"]):
        raise ValueError("The staged model differs from the verified artifact manifest.")
    sources, snapshots, inputs = _recommendation_source_identity(snapshot, phoenix2_source_sha256=None)
    return {
        "generationKey": generation,
        "modelArtifactSchemaVersion": MODEL_ARTIFACT_SCHEMA_VERSION,
        "playerCount": len(index["players"]),
        "phoenix2ShardCount": index["inputShardCount"],
        "sourceHashes": sources, "snapshotHashes": snapshots, "inputSha256": inputs,
        "outputSha256": _canonical_json_sha256(
            {"index": index, "model": model, "numericModelSha256": numeric_hash}
        ),
        "artifactManifest": manifest,
    }


def prepare_typed_generation(run: Path, candidate: Path) -> PreparedTypedGeneration:
    """Read the validated capture and local candidate without database access."""
    run, candidate = Path(run).resolve(strict=True), Path(candidate).resolve(strict=True)
    validate_receipt(run)
    current = run / "piu-scores/phoenix2/current"
    manifest = json.loads((current / "snapshot_manifest.json").read_bytes())
    store = CandidateStore(candidate / "objects")
    compact = store.get_json(combined_tier_blob_path())
    raw = store.get_json(latest_blob_path())
    if not raw or not compact or compact != json.loads((candidate / "compact.json").read_bytes()):
        raise ValueError("The staged raw and compact tier publications are required.")
    require_current_tiers(compact)
    validate_current_tier_publication(compact)
    validate_public_tiers(compact)
    timestamp = compact["generatedAtUtc"]
    if (compact.get("tierListView", {}).get("kind") != "list"
            or _parse_timestamp(timestamp) is None or raw["generatedAtUtc"] != timestamp
            or raw["mix"] != compact["mix"] or manifest.get("mix") != "Phoenix2"):
        raise ValueError("The candidate does not contain matching Phoenix 2 analysis and tier results.")
    config, baselines, contributions, charts = _analysis_rows(current, raw)
    snapshot = submitted_snapshot(run)
    metadata = _model_registration(
        store, candidate / "piu-scores/recommendations", run.name, snapshot, timestamp
    )
    provenance = compact["summary"]["method"]["productionTierPublication"]["inputs"]
    if (metadata["snapshotHashes"]["phoenix2"] != provenance["phoenix2"]
            or manifest["captureCompletedAtUtc"] != snapshot["generatedAtUtc"]
            or [manifest["players"], manifest["charts"], manifest["scoreRows"]]
            != [len(snapshot[key]) for key in ("players", "charts", "scores")]):
        raise ValueError("The candidate tiers differ from the submitted Phoenix 2 snapshot.")
    return PreparedTypedGeneration(manifest, snapshot, raw, config, baselines, contributions,
                                   charts, metadata, _sha256(raw), _sha256(compact))


def _lock_sources(cursor, prepared, expected_source_revision):
    _assert_schema(cursor)
    cursor.execute("select current_setting('lock_timeout'), current_setting('statement_timeout')")
    lock_timeout, statement_timeout = cursor.fetchone()
    _captured_snapshot_consent_guard(
        cursor, prepared.manifest["captureStartedAtUtc"], expected_revision=expected_source_revision
    )
    cursor.execute(
        "select set_config('lock_timeout', %s, true), set_config('statement_timeout', %s, true)",
        (lock_timeout, statement_timeout),
    )


def _verify_registration(cursor, prepared, analysis_id, model_id):
    # Check the foreign-key binding even when an immutable generation key was
    # already present. An already promoted generation cannot be staged again.
    cursor.execute("""
        select ar.id,
            (select count(*) from pumbility.analysis_mode_results where analysis_run_id=ar.id),
            (select count(*) from pumbility.player_mode_features where analysis_run_id=ar.id),
            (select count(*) from pumbility.chart_contributions where analysis_run_id=ar.id),
            (select count(*) from pumbility.chart_results where analysis_run_id=ar.id)
        from pumbility.analysis_runs ar
        join pumbility.model_generations mg on mg.analysis_run_id=ar.id
        where ar.id=%s and mg.id=%s and mg.generation_key=%s
          and ar.status='shadow' and mg.status='shadow'
          and ar.output_hash=%s and mg.output_hash=%s
        for update of ar, mg
    """, (analysis_id, model_id, prepared.generation_key, prepared.raw_sha256,
          prepared.model_metadata["outputSha256"]))
    result = cursor.fetchone()
    expected = (analysis_id, 2, len(prepared.baselines), len(prepared.contributions), len(prepared.chart_results))
    if result is None or tuple(result) != expected:
        raise RuntimeError("The typed Phoenix 2 analysis and recommendation rows are incomplete or stale.")


def register_typed_generation(connection, prepared: PreparedTypedGeneration, *,
                              expected_source_revision: Mapping[str, Any]) -> dict[str, Any]:
    """Import the canonical inputs and register shadow rows in the caller's transaction.

    Call only after staging immutable model artifacts. The PumbilityArtifactStore
    convenience methods own separate connections, so use their underlying
    operations on the caller's connection. A nested transaction gives this
    group a savepoint even if the calling code handles a registration error.
    """
    from psycopg.pq import TransactionStatus

    if connection.info.transaction_status != TransactionStatus.INTRANS:
        raise RuntimeError("Phoenix 2 registration requires an active caller-owned transaction.")
    if not expected_source_revision:
        raise ValueError("A pinned Phoenix 2 source revision is required.")
    if prepared.raw_sha256 != _sha256(prepared.payload):
        raise ValueError("The prepared analysis changed before registration.")
    with connection.transaction():
        with connection.cursor() as cursor:
            _lock_sources(cursor, prepared, expected_source_revision)
        counts = _import_mix(connection, "phoenix2", prepared.manifest, prepared.snapshot)
        database = _read_database_input(connection, "phoenix2")
        # The canonical relational representation omits only the capture clock.
        source_hash = _sha256(database.snapshot)
        if source_hash != prepared.model_metadata["sourceHashes"]["phoenix2"]:
            raise RuntimeError("The imported Phoenix 2 scores or consent population differ from the candidate.")
        output = AnalysisOutput(
            database_input=database, config=prepared.config,
            started_at=_parse_timestamp(prepared.payload["generatedAtUtc"]),
            payload=prepared.payload, baselines=prepared.baselines,
            contributions=prepared.contributions, chart_results=prepared.chart_results,
            source_hash=source_hash, output_hash=prepared.raw_sha256,
        )
        _validate_output(output)
        analysis_id = _persist_analysis(connection, output, run_key_prefix="phoenix2-cutover")
        model_id = _persist_model_generation(
            connection, analysis_run_id=analysis_id, metadata=prepared.model_metadata
        )
        with connection.cursor() as cursor:
            _verify_registration(cursor, prepared, analysis_id, model_id)
    return {"analysisRunId": str(analysis_id), "modelGenerationId": str(model_id),
            "generationKey": prepared.generation_key, "counts": counts}
