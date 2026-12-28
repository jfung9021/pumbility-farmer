from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


def _isolated_import(module: str) -> dict[str, object]:
    source = f"""
import json
import sys
import {module}

print(json.dumps({{
    "celery": "celery" in sys.modules,
    "numpy": "numpy" in sys.modules,
    "pandas": "pandas" in sys.modules,
    "analyzer": "piu_misgrade_analyzer" in sys.modules,
    "recommendations": "piu_recommendations" in sys.modules,
    "recommendationRefresh": "recommendation_refresh" in sys.modules,
    "workerTasks": "worker.tasks" in sys.modules,
    "workerCelery": "worker.celery" in sys.modules,
}}, sort_keys=True))
"""
    completed = subprocess.run(
        [sys.executable, "-c", source],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return json.loads(completed.stdout.strip())


class ApiColdStartTests(unittest.TestCase):
    def test_api_service_does_not_import_numeric_or_worker_modules(self) -> None:
        imported = _isolated_import("api_service")

        self.assertEqual(
            imported,
            {
                "analyzer": False,
                "celery": False,
                "numpy": False,
                "pandas": False,
                "recommendationRefresh": False,
                "recommendations": False,
                "workerTasks": False,
                "workerCelery": False,
            },
        )

    def test_read_only_routes_keep_numeric_modules_deferred(self) -> None:
        source = """
import json
import sys
from unittest.mock import patch

from fastapi.testclient import TestClient
from api_service import app

class Store:
    def get_json(self, pathname):
        from pumbility_contract import TIER_CONTRACT, TIER_MIX, combined_tier_blob_path, recommendation_blob_path
        if pathname == "analysis/phoenix2/latest.json":
            return {"mix": TIER_MIX, "summary": {}}
        if pathname == combined_tier_blob_path():
            return {"mix": TIER_MIX, "tierContract": TIER_CONTRACT, "singles": [], "doubles": []}
        if pathname == recommendation_blob_path():
            return {"schemaVersion": 31, "modelArtifactSchemaVersion": 10, "storageSchemaVersion": 4,
                    "players": [], "method": {"mix": "Phoenix2"}}
        return None

store = Store()
with (
    patch("api.analyze.PrivateBlobStore", return_value=store),
    patch("api.tier_list.PrivateBlobStore", return_value=store),
    patch("api.recommendations.PrivateBlobStore", return_value=store),
):
    client = TestClient(app)
    statuses = [
        client.get("/api/analyze?mix=phoenix2").status_code,
        client.get("/api/tier-list").status_code,
        client.get("/api/recommendations/players").status_code,
    ]

print(json.dumps({
    "celery": "celery" in sys.modules,
    "statuses": statuses,
    "numpy": "numpy" in sys.modules,
    "pandas": "pandas" in sys.modules,
    "analyzer": "piu_misgrade_analyzer" in sys.modules,
    "recommendations": "piu_recommendations" in sys.modules,
    "recommendationRefresh": "recommendation_refresh" in sys.modules,
    "workerTasks": "worker.tasks" in sys.modules,
    "workerCelery": "worker.celery" in sys.modules,
}, sort_keys=True))
"""
        completed = subprocess.run(
            [sys.executable, "-c", source],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        result = json.loads(completed.stdout.strip())

        self.assertEqual(result["statuses"], [200, 200, 200])
        self.assertFalse(result["numpy"])
        self.assertFalse(result["celery"])
        self.assertFalse(result["pandas"])
        self.assertFalse(result["analyzer"])
        self.assertFalse(result["recommendations"])
        self.assertFalse(result["recommendationRefresh"])
        self.assertFalse(result["workerTasks"])
        self.assertFalse(result["workerCelery"])

    def test_worker_entrypoints_register_tasks_without_eager_numeric_imports(self) -> None:
        imported = _isolated_import("worker.run")

        self.assertFalse(imported["numpy"])
        self.assertFalse(imported["pandas"])
        self.assertFalse(imported["analyzer"])
        self.assertFalse(imported["recommendations"])
        self.assertFalse(imported["recommendationRefresh"])
        self.assertTrue(imported["workerTasks"])
        self.assertTrue(imported["workerCelery"])
        self.assertTrue(imported["celery"])

    def test_queue_names_and_worker_routing_still_honor_environment(self) -> None:
        source = """
import json

from api._shared import QUEUE_NAME as api_queue
from api.recommendations import PLAYER_QUEUE_NAME as api_player_queue
from worker.celery import PLAYER_QUEUE_NAME, QUEUE_NAME, app

print(json.dumps({
    "apiQueue": api_queue,
    "apiPlayerQueue": api_player_queue,
    "workerQueue": QUEUE_NAME,
    "workerPlayerQueue": PLAYER_QUEUE_NAME,
    "defaultQueue": app.conf.task_default_queue,
}, sort_keys=True))
"""
        environment = {
            **os.environ,
            "CELERY_QUEUE_NAME": "analysis-test",
            "CELERY_PLAYER_QUEUE_NAME": "player-test",
        }
        completed = subprocess.run(
            [sys.executable, "-c", source],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )

        self.assertEqual(
            json.loads(completed.stdout.strip()),
            {
                "apiPlayerQueue": "player-test",
                "apiQueue": "analysis-test",
                "defaultQueue": "analysis-test",
                "workerPlayerQueue": "player-test",
                "workerQueue": "analysis-test",
            },
        )

    def test_lightweight_contract_matches_compatibility_exports(self) -> None:
        from piu_misgrade_analyzer import SCRIPT_VERSION as analyzer_version
        from pumbility_contract import (
            SCRIPT_VERSION, combined_tier_blob_path, recommendation_blob_path,
            recommendation_phoenix2_shard_path,
        )
        self.assertEqual(SCRIPT_VERSION, analyzer_version)
        self.assertEqual(combined_tier_blob_path(), "analysis/tiers/phoenix2/latest.json")
        self.assertEqual(recommendation_blob_path(), "analysis/recommendations/phoenix2/latest.json")
        self.assertEqual(recommendation_phoenix2_shard_path("generation", 3),
                         "analysis/private/recommendation-inputs/generation/phoenix2/0003.json")


if __name__ == "__main__":
    unittest.main()
