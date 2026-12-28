"""Publication boundary and failure recovery for latest-only cleanup."""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import requests
from celery.exceptions import Retry

import phoenix2_retention as retention
from pumbility_store import DATABASE_URL_ENV, PumbilityArtifactStore
from tests import test_phoenix2_retention_db as rehearsal
from worker import tasks


class RetentionDeliveryTests(unittest.TestCase):
    def test_only_completed_publications_enqueue_cleanup(self):
        self.enterContext(patch.dict(os.environ, {DATABASE_URL_ENV: "example"}))
        enqueue = self.enterContext(patch.object(tasks.retain_latest_snapshot, "apply_async"))
        self.enterContext(patch.object(tasks, "_begin_topology_worker_invocation", return_value=None))
        self.enterContext(patch.object(tasks, "_complete_topology_worker_invocation_best_effort"))
        again = self.enterContext(patch.object(tasks.refresh_analysis, "apply_async"))
        execute = self.enterContext(patch.object(tasks, "execute_analysis_job"))
        for status in ("running", "failed", "cancelled"):
            execute.return_value = {"status": status}
            tasks.refresh_analysis.run("job")
        execute.return_value = {"status": "completed", tasks.ANALYSIS_CONTINUATION_FIELD: "model"}
        tasks.refresh_analysis.run("job")
        again.assert_called_once()
        enqueue.assert_not_called()
        execute.return_value = {"status": "completed"}
        tasks.refresh_analysis.run("job")
        enqueue.assert_called_once_with(args=["analysis"], task_id="job-retain-latest-analysis",
                                        queue=tasks.QUEUE_NAME)
        enqueue.reset_mock()
        with patch("tier_publication_jobs.execute_tier_publication_job",
                   return_value={"status": "completed"}):
            tasks.publish_tiers.run("tier")
        enqueue.assert_called_once_with(args=["tiers"], task_id="tier-retain-latest-tiers",
                                        queue=tasks.QUEUE_NAME)

    def test_busy_worker_retains_delivery(self):
        with patch.object(tasks, "PrivateBlobStore"), patch.object(
            retention, "retain_latest", side_effect=retention.RetentionBusy
        ), self.assertRaises(Retry):
            tasks.retain_latest_snapshot.run("analysis")

    def test_preserve_unpublished_objects(self):
        stamps = {retention.combined_tier_blob_path(): 2, retention.recommendation_blob_path(): 4,
                  "analysis/private/tier-details/staged": 3, "analysis/old": 1, "analysis/new": 5}
        self.assertEqual(retention._through_publication(
            {"analysis/private/tier-details/staged", "analysis/old", "analysis/new"}, stamps),
            {"analysis/old"})


@unittest.skipUnless(rehearsal.URL, "Set PUMBILITY_REHEARSAL_DATABASE_URL for an isolated owner schema")
class RetentionTransactionTests(unittest.TestCase):
    setUp = rehearsal.RetentionDatabaseTests.setUp
    old = "analysis/recommendations/models/old.npz"
    revived = "analysis/recommendations/models/revived.npz"

    def store(self):
        return PumbilityArtifactStore(database_url=rehearsal.URL, supabase_url="https://storage.invalid",
                                      service_key="example", bucket="pumbility-artifacts")

    def binary(self, key, path=None):
        self.cursor.execute("""insert into pumbility.artifacts(object_key,media_type,storage_bucket,
           storage_object_path,sha256,byte_size,validated_at,updated_at)
           values (%s,'application/octet-stream',%s,%s,repeat('a',64),10,now(),now()-interval '2 days')""",
           (key, "pumbility-artifacts", path or key))

    def retire(self):
        obsolete = {"analysis/recommendations/models/old.json", self.old, self.revived}
        with patch.object(retention, "tier_retirements", return_value=set()), patch.object(
            retention, "player_retirements", side_effect=lambda keys, read: obsolete & keys
        ), self.cursor.connection.transaction():
            return retention._retire(self.cursor, self.store(), "analysis")

    def test_mismatched_path_rolls_back_typed_deletes(self):
        self.binary(self.old, "analysis/unrelated.npz")
        with self.assertRaisesRegex(ValueError, "metadata"):
            self.retire()
        self.cursor.execute("select count(*) from pumbility.score_revisions")
        self.assertEqual(self.cursor.fetchone(), (2,))
        self.assertEqual(retention._pending(self.cursor), set())

    def test_active_job_blocks_retirement(self):
        self.cursor.execute("""insert into pumbility.jobs(external_key,kind,status)
                               values ('pending','analysis','queued')""")
        with self.assertRaises(retention.RetentionBusy):
            self.retire()

    def test_retry_storage_after_failure_and_skip_reintroduced_references(self):
        self.binary(self.old)
        self.binary(self.revived)
        self.assertEqual(self.retire()["artifacts"], 3)
        store = self.store()
        db = self.cursor.connection
        with patch.object(requests, "delete", side_effect=requests.Timeout), self.assertRaises(requests.Timeout):
            retention._drain(db, store)
        self.assertEqual(retention._pending(self.cursor), {self.old, self.revived})
        self.binary(self.revived)
        with patch.object(requests, "delete") as delete:
            self.assertEqual(retention._drain(db, store), 1)
            self.assertEqual(retention._drain(db, store), 0)
            delete.assert_called_once()
            self.assertEqual(delete.call_args.kwargs["json"], {"prefixes": [self.old]})
        self.assertEqual(retention._pending(self.cursor), set())
