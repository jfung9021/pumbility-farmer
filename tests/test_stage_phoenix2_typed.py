"""Offline preparation and caller-owned typed cutover, without a database."""
from __future__ import annotations

import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
from psycopg.pq import TransactionStatus

from analysis_runtime import _recommendation_artifact_manifest
from pumbility_contract import (
    TIER_CONTRACT, TIER_MIX, combined_tier_blob_path, recommendation_blob_path,
    recommendation_generation_key, recommendation_index_path, recommendation_model_path,
    recommendation_score_model_path,
)
from scripts import stage_phoenix2_typed as stage
from scripts.analyze_pumbility_supabase import DatabaseInput
from scripts.rebuild_phoenix2 import CandidateStore


class StageTypedTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.run = root / "capture"
        self.candidate = root / "candidate"
        current = self.run / "piu-scores/phoenix2/current"
        current.mkdir(parents=True)
        self.stamp = "2026-12-12T03:00:00Z"
        self.snapshot = {"mix": "Phoenix2", "generatedAtUtc": "2026-12-12T02:00:00Z",
                         "charts": [{"id": "c"}], "players": [{"playerId": "p"}],
                         "scores": [{"playerId": "p", "chartId": "c", "score": 920000}]}
        self.manifest = {"mix": "Phoenix2", "players": 1, "charts": 1, "scoreRows": 1,
                         "captureStartedAtUtc": "2026-12-12T01:00:00Z",
                         "captureCompletedAtUtc": self.snapshot["generatedAtUtc"]}
        (current / "snapshot_manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        self.generation = recommendation_generation_key(self.run.name)
        store = self.store = CandidateStore(self.candidate / "objects")
        recs = CandidateStore(self.candidate / "piu-scores/recommendations")
        method = {"mix": "Phoenix2"}
        self.index = {"schemaVersion": 31, "modelArtifactSchemaVersion": 10,
                      "storageSchemaVersion": 4, "generationKey": self.generation,
                      "generatedAtUtc": self.stamp, "players": [{"inputShard": 0}],
                      "inputShardCount": 1, "method": method}
        numeric_path = recommendation_score_model_path(self.generation)
        model = {"artifactSchemaVersion": 10, "recommendationSchemaVersion": 31,
                 "generationKey": self.generation, "generatedAtUtc": self.stamp,
                 "peerSourceAtUtc": self.snapshot["generatedAtUtc"],
                 "method": method, "pumbilityPeerModelPath": numeric_path}
        self.artifacts = _recommendation_artifact_manifest(
            index=self.index, model=model, score_model_bytes=b"numeric", phoenix2_shards=[{"players": []}]
        )
        recs.put_json("hosted-manifest.json", self.artifacts)
        recs.put_json("verification.json", {
            "runId": self.run.name, "allPlayerDirectBuildParity": True,
            "submittedAtUtc": self.snapshot["generatedAtUtc"], "sourceScores": 1,
            "generationKey": self.generation, "generatedAtUtc": self.stamp,
            "playersVerified": 1, "inputShards": 1,
        })
        store.put_json(recommendation_blob_path(), self.index)
        store.put_json(recommendation_index_path(self.generation), self.index)
        store.put_json(recommendation_model_path(self.generation), model)
        store.put_bytes(numeric_path, b"numeric")
        self.compact = {
            "schemaVersion": 162, "mix": TIER_MIX, "tierContract": TIER_CONTRACT,
            "tierListView": {"kind": "list"}, "generatedAtUtc": self.stamp,
            "summary": {"method": {
                "retainedGoalProducer": {"producer": "retained-goals-v1"},
                "productionTierPublication": {"method": "6.28.0-half-downward-pumbility",
                    "inputs": {"phoenix2": stage._sha256(self.snapshot), "producer": "retained-goals-v1"}},
            }},
        }
        self.save_compact()
        chart = pd.DataFrame([{"chartId": "c", "mode": "Singles", "estimatedDifficulty": 20.123456789}])
        summary = {"mix": TIER_MIX, "generatedAtUtc": self.stamp}
        raw = stage.build_web_payload(chart, summary)
        store.put_json(stage.latest_blob_path(), raw)
        for name, value in (("validate_receipt", {}), ("validate_public_tiers", None),
                            ("submitted_snapshot", self.snapshot), ("load_snapshot", ([], [], [])),
                            ("analyze_snapshot", (chart, pd.DataFrame([{"playerHash": "p"}]),
                                {**summary, "generatedAtUtc": "runtime"},
                                pd.DataFrame([{"playerHash": "p", "chartId": "c"}])))):
            self.stack.enter_context(patch.object(stage, name, return_value=value))

    def save_compact(self):
        self.store.put_json(combined_tier_blob_path(), self.compact)
        (self.candidate / "compact.json").write_text(json.dumps(self.compact), encoding="utf-8")

    def prepare(self):
        return stage.prepare_typed_generation(self.run, self.candidate)

    def test_replay_preserves_full_precision_and_checks_the_staged_raw_result(self):
        prepared = self.prepare()
        self.assertEqual(prepared.chart_results[0]["estimatedDifficulty"], 20.123456789)
        self.assertEqual(prepared.payload["singles"][0]["estimatedDifficulty"], 20.123457)
        changed = {**prepared.payload, "singles": []}
        self.store.put_json(stage.latest_blob_path(), changed)
        with self.assertRaisesRegex(ValueError, "replayed"):
            self.prepare()

    def test_other_run_or_modified_model_fails_before_registration(self):
        self.compact["summary"]["method"]["productionTierPublication"]["inputs"]["phoenix2"] = "bad"
        self.save_compact()
        with self.assertRaisesRegex(ValueError, "snapshot"):
            self.prepare()
        self.store.put_bytes(recommendation_score_model_path(self.generation), b"altered")
        with self.assertRaisesRegex(ValueError, "artifact manifest"):
            self.prepare()

    def registration(self):
        self.conn = MagicMock()
        self.conn.info.transaction_status = TransactionStatus.INTRANS
        self.cursor = self.conn.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.side_effect = [("5s", "10min"), ("model",), ("analysis", 2, 1, 1, 1)]
        sections = self.artifacts["sections"]
        records = [sections[name] for name in ("model", "scoreModel", "index")]
        records.extend(sections["phoenix2Shards"]["items"])
        self.cursor.fetchall.return_value = [(str(i), r["pathname"], r["sha256"], r["byteSize"])
                                               for i, r in enumerate(records)]
        self.stack.enter_context(patch.object(stage, "_assert_schema"))
        self.guard = self.stack.enter_context(patch.object(stage, "_captured_snapshot_consent_guard"))
        self.importer = self.stack.enter_context(patch.object(stage, "_import_mix", return_value={"scores": 1}))
        database = DatabaseInput("phoenix2", "mix", {**self.snapshot, "generatedAtUtc": ""},
                                 {"p": ("db-player", "hash")}, {"c": "db-chart"})
        self.reader = self.stack.enter_context(patch.object(stage, "_read_database_input", return_value=database))
        self.persist = self.stack.enter_context(patch.object(stage, "_persist_analysis", return_value="analysis"))
        self.prepared = self.prepare()
        self.revision = {"sha256": "a" * 64, "byteSize": 51, "revision": "43"}

    def register(self):
        return stage.register_typed_generation(self.conn, self.prepared, expected_source_revision=self.revision)

    def test_same_transaction_checks_artifacts_and_leaves_activation_to_the_caller(self):
        self.registration()
        self.assertEqual(self.register(), {"analysisRunId": "analysis", "modelGenerationId": "model",
                                          "generationKey": self.generation, "counts": {"scores": 1}})
        self.guard.assert_called_once_with(self.cursor, self.manifest["captureStartedAtUtc"],
                                           expected_revision=self.revision)
        self.importer.assert_called_once_with(self.conn, "phoenix2", self.manifest, self.snapshot)
        self.assertIs(self.persist.call_args.args[0], self.conn)
        self.assertEqual(self.persist.call_args.args[1].output_hash, self.prepared.raw_sha256)
        self.conn.commit.assert_not_called()
        self.conn.close.assert_not_called()

    def test_no_outer_transaction_or_revoked_consent_cannot_import(self):
        self.registration()
        self.conn.info.transaction_status = TransactionStatus.IDLE
        with self.assertRaisesRegex(RuntimeError, "caller-owned"):
            self.register()
        self.conn.info.transaction_status = TransactionStatus.INTRANS
        self.guard.side_effect = RuntimeError("consent changed")
        with self.assertRaisesRegex(RuntimeError, "consent changed"):
            self.register()
        self.importer.assert_not_called()

    def test_missing_immutable_shard_rolls_back_import_and_analysis_savepoint(self):
        self.registration()
        self.cursor.fetchall.return_value.pop()
        with self.assertRaisesRegex(RuntimeError, "artifact set"):
            self.register()
        self.persist.assert_called_once()
        self.assertIs(self.conn.transaction.return_value.__exit__.call_args.args[0], RuntimeError)
        self.conn.commit.assert_not_called()

    def test_registration_rejects_different_database_source_or_generation_binding(self):
        self.registration()
        self.reader.return_value.snapshot["players"] = []
        with self.assertRaisesRegex(RuntimeError, "consent population"):
            self.register()
        self.persist.assert_not_called()
        self.registration()
        self.cursor.fetchone.side_effect = [("5s", "10min"), ("model",), None]
        with self.assertRaisesRegex(RuntimeError, "incomplete or stale"):
            self.register()
