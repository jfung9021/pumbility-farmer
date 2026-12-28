"""Retain one verified Phoenix 2 publication across PostgreSQL and private storage."""
from __future__ import annotations

from functools import lru_cache
from urllib.parse import quote

import requests

from official_player_comparison import comparison_blob_prefix
from phoenix2_retention_db import prune_history
from phoenix2_retention_players import player_retirements, pro_retirements
from phoenix2_retention_tiers import tier_retirements
from pro_pumbility_runtime import pro_blob_prefix
from pumbility_contract import combined_tier_blob_path, recommendation_blob_path
from pumbility_store import (
    EXPECTED_PUMBILITY_MIGRATION, TIER_PUBLICATION_LOCK, PumbilityArtifactStore, _connect,
)

_PENDING = "analysis/private/retention/phoenix2/pending.json"
_BATCH = 100


class RetentionBusy(RuntimeError):
    """The next delivery must wait for a writer or a captured recovery."""


def _lock(cursor, *, typed: bool):
    cursor.execute("set local lock_timeout='3s'")
    cursor.execute("set local statement_timeout='180s'")
    cursor.execute("select pg_advisory_xact_lock(hashtextextended(%s,0))", (TIER_PUBLICATION_LOCK,))
    cursor.execute("lock table pumbility.jobs, pumbility.job_heads, pumbility.artifacts in exclusive mode")
    cursor.execute("select value from pumbility.schema_metadata where key='migration_version'")
    if cursor.fetchone() != (EXPECTED_PUMBILITY_MIGRATION,):
        raise RuntimeError("Latest-only retention requires the Phoenix 2 schema.")
    cursor.execute("""select exists(select from pumbility.jobs where status in ('queued','running'))
                          or exists(select from pumbility.job_heads where name='active:captured-recovery')""")
    if cursor.fetchone()[0]:
        raise RetentionBusy("Another publication or recovery still needs its inputs.")
    if typed:
        cursor.execute("""lock table pumbility.analysis_runs, pumbility.analysis_run_inputs,
            pumbility.model_generations, pumbility.publications, pumbility.player_recommendation_heads,
            pumbility.recommendation_refreshes, pumbility.player_consents, pumbility.sync_runs,
            pumbility.chart_revisions, pumbility.score_revisions in exclusive mode""")


def _read(cursor, key):
    cursor.execute("""select payload_json from pumbility.artifacts
        where object_key=%s and validated_at is not null""", (key,))
    row = cursor.fetchone()
    return row[0] if row else None


def _path(key):
    if (not isinstance(key, str) or not key.startswith("analysis/")
            or "\\" in key or set(key.split("/")) & {"", ".", ".."}):
        raise ValueError("Invalid private retention path.")
    return key


def _pending(cursor):
    queued = _read(cursor, _PENDING)
    if queued is None:
        return set()
    if not isinstance(queued.get("paths"), list):
        raise ValueError("Invalid pending storage manifest.")
    return {_path(key) for key in queued["paths"]}


def _write_pending(cursor, paths):
    if paths:
        PumbilityArtifactStore._put_json_row(cursor, _PENDING, {"paths": sorted(paths)})
    else:
        cursor.execute("delete from pumbility.artifacts where object_key=%s", (_PENDING,))


def _through_publication(stale, stamps):
    # Each independent publisher writes the immutable files first, its pointer last.
    # Never retire files being staged for the next switch.
    latest = max(stamps[k] for k in (combined_tier_blob_path(), recommendation_blob_path()) if k in stamps)
    roots = (pro_blob_prefix(), comparison_blob_prefix("focal-v1"), comparison_blob_prefix())
    def ceiling(key):
        for prefix in roots:
            if key.startswith(prefix + "/generations/"):
                return stamps[prefix + "/index.json"]
        if key.startswith(("analysis/private/source-aware-tiers/", "analysis/private/tier-details/")):
            return stamps[combined_tier_blob_path()]
        return latest
    return {key for key in stale if stamps[key] <= ceiling(key)}


def _retire(cursor, store, scope):
    """Validate all live roots before the first deletion. Caller owns the transaction."""
    if scope not in ("analysis", "tiers", "pro"):
        raise ValueError("Unknown retention scope.")
    _lock(cursor, typed=scope == "analysis")
    cursor.execute("select object_key, updated_at from pumbility.artifacts")
    stamps = dict(cursor.fetchall())
    keys = set(stamps)

    @lru_cache(maxsize=None)
    def read(key):
        return _read(cursor, key)

    counts = {}
    if scope == "pro":
        root = pro_blob_prefix()
        obsolete = pro_retirements(keys, read)
        obsolete = {key for key in obsolete if stamps[key] <= stamps[root + "/index.json"]}
    else:
        obsolete = tier_retirements(keys, read)
        if scope == "analysis":
            obsolete |= player_retirements(keys, read)
            generation = read(recommendation_blob_path())["generationKey"]
            counts.update(prune_history(cursor, generation))
        obsolete = _through_publication(obsolete, stamps)

    if obsolete:
        cursor.execute("""delete from pumbility.artifacts a
            where object_key = any(%s)
              and not exists(select from pumbility.model_generations g where g.artifact_id=a.id)
              and not exists(select from pumbility.publications p where p.artifact_id=a.id)
            returning object_key, storage_bucket, storage_object_path""", (sorted(obsolete),))
        removed = cursor.fetchall()
        pending = _pending(cursor)
        for key, bucket, path in removed:
            if path is None:
                continue
            if bucket != store.bucket or path != key:
                raise ValueError("Obsolete storage metadata is inconsistent.")
            pending.add(_path(path))
        if pending:
            _write_pending(cursor, pending)
        counts["artifacts"] = len(removed)
    else:
        counts["artifacts"] = 0
    return counts


def _drain(connection, store):
    # Metadata retirement has committed. A failed DELETE or worker restart leaves
    # a durable list for the next delivery. Re-check references under the writer
    # lock for each bounded batch, including paths reintroduced since a retry.
    total = 0
    while True:
        with connection.transaction(), connection.cursor() as cursor:
            _lock(cursor, typed=False)
            pending = _pending(cursor)
            if not pending:
                return total
            batch = sorted(pending)[:_BATCH]
            cursor.execute("""select storage_object_path from pumbility.artifacts
                              where storage_object_path = any(%s)""", (batch,))
            targets = sorted(set(batch) - {row[0] for row in cursor.fetchall()})
            if targets:
                response = requests.delete(
                    f"{store.supabase_url}/storage/v1/object/{quote(store.bucket, safe='')}",
                    headers=store._storage_headers(content_type="application/json"),
                    json={"prefixes": targets}, timeout=store.timeout_seconds,
                )
                response.raise_for_status()
                total += len(targets)
            _write_pending(cursor, pending.difference(batch))


def retain_latest(store: PumbilityArtifactStore, *, scope: str) -> dict[str, int]:
    with _connect(store.database_url) as connection:
        with connection.transaction(), connection.cursor() as cursor:
            counts = _retire(cursor, store, scope)
        counts["objects"] = _drain(connection, store)
    return counts
