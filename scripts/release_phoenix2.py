"""Transactional Phoenix 2 deployment helpers. The caller supplies a verified connection and transport."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.parse import quote

from analysis_runtime import current_snapshot_path, latest_blob_path
from official_player_comparison import comparison_blob_prefix
from pro_pumbility_runtime import pro_blob_prefix
from production_tiers import PREFIX, digest
from score_profile_cache import PREFIX as PROFILE_CACHE_PREFIX
from pumbility_contract import (combined_tier_blob_path, official_scoring_manifest_path,
                                 official_tier_snapshot_path, recommendation_blob_path)
from pumbility_store import (PumbilityArtifactStore, _canonical_json_bytes, _source_revision_path,
                              _assert_schema, TIER_PUBLICATION_LOCK)
from scripts.rebuild_phoenix2 import CandidateStore
from scripts.stage_phoenix2_typed import register_typed_generation

ROOT = Path(__file__).resolve().parents[1]
REVISION = _source_revision_path("phoenix2")


def inventory(connection):
    with connection.cursor() as cursor:
        _assert_schema(cursor)
        cursor.execute("select object_key,sha256,byte_size,storage_object_path,xmin::text "
                       "from pumbility.artifacts order by object_key")
        return {row[0]: tuple(row[1:]) for row in cursor.fetchall()}


def baseline(candidate):
    records = json.loads((candidate / "before.json").read_bytes())["artifacts"]
    return {row[0]: tuple(row[1:]) for row in records}


def source_revision(before):
    sha, size, _, revision = before[REVISION]
    return {"sha256": sha, "byteSize": size, "revision": revision}


def entries(candidate):
    """Only release inputs, final artifacts and reachable audit checkpoints."""
    objects = CandidateStore(candidate / "objects")
    compact = objects.get_json(combined_tier_blob_path())
    index = objects.get_json(recommendation_blob_path())
    publication = compact["summary"]["method"]["productionTierPublication"]
    report = json.loads((candidate / "reports/verify-fresh-phoenix2.json").read_bytes())
    if (report.get("scope") != "release" or report["runId"] != candidate.name
            or report["tiers"]["payloadSha256"] != digest(compact)
            or report["tiers"]["details"]["verified"] != sum(len(compact[k]) for k in ("singles","doubles","coop"))
            or compact["generatedAtUtc"] != index["generatedAtUtc"]):
        raise ValueError("Candidate verification report does not match the release")
    generation = digest(publication["inputs"])
    state_path = PREFIX + "generations/" + generation + "/state.json"
    state = objects.get_json(state_path)
    if state["ready"]["payloadSha256"] != digest(compact):
        raise ValueError("Unverified publication state")
    pointers = {latest_blob_path(), combined_tier_blob_path(), recommendation_blob_path(),
                official_tier_snapshot_path(), official_scoring_manifest_path()}
    required = {state_path, publication["fullArtifactPath"], state["ready"]["path"]}
    def references(value):
        if isinstance(value, dict):
            for item in value.values():
                references(item)
        elif isinstance(value, list):
            for item in value:
                references(item)
        elif isinstance(value, str) and value.startswith(PREFIX) and objects.path(value).is_file():
            required.add(value)
    references(state)
    for key in required:
        if not objects.path(key).is_file():
            raise ValueError("Missing immutable tier publication input")
    for path in objects.root.rglob("*"):
        if not path.is_file():
            continue
        key = path.relative_to(objects.root).as_posix()
        if key.startswith(PROFILE_CACHE_PREFIX):
            continue  # Optional mutable shards. Never stage over a previous build.
        if key == current_snapshot_path():
            continue  # Stored as canonical relational data by register_typed_generation.
        if key.startswith(PREFIX) and key not in required:
            continue
        if not key.startswith("analysis/") or "phoenix1" in key or key.endswith(".tmp"):
            raise ValueError("Unexpected item in release bundle")
        yield key, path, key in pointers
    data = candidate / "piu-scores"
    groups = [(pro_blob_prefix(), data / "pro-modes/current", True)]
    for policy in (None, "focal-v1"):
        groups.append((comparison_blob_prefix(policy), data / "official/comparison/current" / (policy or ""), False))
    for prefix, folder, pro in groups:
        location = folder / "index.json"
        ix = json.loads(location.read_bytes())
        base = "generations/" + ix["generation"] + "/"
        keys = {row["playerKey"] for row in ix["players"]}
        if keys != {path.stem for path in (folder / base / "players").glob("*.json")}:
            raise ValueError("Private player generation is incomplete")
        for key in sorted(keys):
            name = base + "players/" + key + ".json"
            path = folder / name
            row = json.loads(path.read_bytes())
            player = row["player"] if pro else row
            if player["playerKey"] != key or row["generation"] != ix["generation"]:
                raise ValueError("Player profile generation mismatch")
            yield prefix + "/" + name, path, False
        if pro:
            yield prefix + "/" + base + "index.json", location, False
        yield prefix + "/index.json", location, True


def file_bytes(path):
    raw = path.read_bytes()
    return _canonical_json_bytes(json.loads(raw)) if path.suffix == ".json" else raw


def bundle(candidate):
    files = {}
    for key, path, pointer in entries(candidate):
        if key in files:
            raise ValueError("Duplicate release key")
        body = file_bytes(path)
        files[key] = (path, pointer, hashlib.sha256(body).hexdigest(), len(body))
    return files


def binary_io(session, url, secret, key, *, body=None, remove=False):
    """Use the Storage API exclusively for private binary objects."""
    if not key.startswith("analysis/") or ".." in key.split("/") or "\\" in key:
        raise ValueError("Refusing invalid storage path")
    headers = {"apikey": secret, "Authorization": "Bearer " + secret}
    endpoint = url + "/storage/v1/object/pumbility-artifacts/" + quote(key, safe="/")
    if body is not None:
        headers.update({"Content-Type": "application/octet-stream", "x-upsert": "false"})
        result = session.post(endpoint, data=body, headers=headers, timeout=180)
        if result.status_code not in (200, 201, 400, 409):
            raise RuntimeError("Private upload failed")
    if remove:
        result = session.delete(endpoint, headers=headers, timeout=120)
        if result.status_code not in (200, 204):
            raise RuntimeError("Private storage retirement failed")
        return
    read_url = endpoint.replace("/storage/v1/object/", "/storage/v1/object/authenticated/", 1)
    response = session.get(read_url, headers=headers, timeout=180)
    if response.status_code != 200 or (body is not None and response.content != body):
        raise RuntimeError("Storage readback verification failed")
    return response.content


def stage_immutable(connection, files, before, upload):
    """Upload and register new keys. Never overwrite a previous release's data."""
    existing = inventory(connection)
    batches, size = [], 0

    def flush():
        nonlocal size
        if not batches:
            return
        with connection.transaction(), connection.cursor() as cur:
            with cur.copy("""copy pumbility.artifacts
                  (object_key,media_type,payload_json,storage_bucket,storage_object_path,
                   sha256,byte_size,validated_at) from stdin""") as sink:
                for row in batches:
                    sink.write_row(row)
        batches.clear()
        size = 0

    from datetime import datetime, timezone
    for key, (path, pointer, sha, length) in files.items():
        if pointer:
            continue
        if key in existing:
            if existing[key][:2] != (sha, length):
                raise ValueError("Immutable release key collision")
            continue
        body = file_bytes(path)
        if hashlib.sha256(body).hexdigest() != sha:
            raise ValueError("Candidate changed during staging")
        if path.suffix == ".json":
            values = ("application/json", body.decode("utf8"), None, None)
        else:
            upload(key, body)
            values = ("application/x-npz" if path.suffix == ".npz" else "application/octet-stream",
                      None, "pumbility-artifacts", key)
        batches.append((key, *values, sha, length, datetime.now(timezone.utc)))
        size += length
        if len(batches) >= 350 or size >= 8_000_000:
            flush()
    flush()
    verify_inventory(inventory(connection), files, before, promoted=False)


def stage_preview(connection, before, files):
    """Expose only previously absent, versioned keys to the unaliased build."""
    keys = {combined_tier_blob_path(), recommendation_blob_path()}
    if keys & before.keys():
        raise ValueError("The previous release already reads a candidate key")
    with connection.transaction(), connection.cursor() as cursor:
        freeze(cursor)
        verify_inventory(inventory(connection), files, before, promoted=False)
        for key in keys:
            path, _, sha, size = files[key]
            raw = file_bytes(path)
            if hashlib.sha256(raw).hexdigest() != sha:
                raise ValueError("Candidate changed before preview")
            PumbilityArtifactStore._put_json_row(cursor, key, json.loads(raw), metadata=(sha,size))


def verify_inventory(existing, files, before, *, promoted):
    preview = {combined_tier_blob_path(), recommendation_blob_path()} - before.keys()
    expected = {k for k, (_, pointer, _, _) in files.items()
                if promoted or not pointer or (k in preview and k in existing)}
    for key in expected:
        if existing.get(key, ())[:2] != files[key][2:]:
            raise ValueError("Published artifact digest differs from verified candidate")
    for key in set(before) - expected:
        if key != REVISION and not key.startswith("analysis/private/topology-diagnostic/"):
            if existing.get(key) != before[key]:
                raise ValueError("A previous pointer or rollback dependency changed")
    if not promoted and existing.get(REVISION) != before[REVISION]:
        raise ValueError("Canonical input revision changed during staging")
    if any(not key.startswith("analysis/private/topology-diagnostic/")
           for key in set(existing) - set(before) - expected):
        raise ValueError("Unrecognized artifacts were created during the release")


def freeze(cursor):
    cursor.execute("set local lock_timeout='5s'")
    cursor.execute("select pg_advisory_xact_lock(hashtextextended(%s,0))", (TIER_PUBLICATION_LOCK,))
    cursor.execute("""lock table pumbility.jobs, pumbility.job_heads, pumbility.artifacts,
        pumbility.analysis_runs, pumbility.model_generations, pumbility.player_consents in exclusive mode""")
    cursor.execute("select count(*) from pumbility.jobs where status in ('queued','running')")
    if cursor.fetchone()[0]:
        raise RuntimeError("Stop the cutover and drain workers first")


def activate(connection, before, files, prepared):
    """Run inside the caller's transaction, never before the rehearsal gate."""
    with connection.cursor() as cursor:
        freeze(cursor)
        verify_inventory(inventory(connection), files, before, promoted=False)
        if (prepared.raw_sha256 != files[latest_blob_path()][2]
                or prepared.compact_sha256 != files[combined_tier_blob_path()][2]):
            raise ValueError("Typed and hosted candidate mismatch")
        registration = register_typed_generation(connection, prepared, expected_source_revision=source_revision(before))
        for key, (path, pointer, sha, length) in files.items():
            if pointer:
                raw = file_bytes(path)
                if hashlib.sha256(raw).hexdigest() != sha:
                    raise ValueError("A verified release pointer changed")
                PumbilityArtifactStore._put_json_row(cursor, key, json.loads(raw), metadata=(sha,length))
        cursor.execute("""update pumbility.analysis_runs set status='published',updated_at=now()
                          where id=%s and status='shadow'""", (registration["analysisRunId"],))
        if cursor.rowcount != 1:
            raise RuntimeError("Analysis activation failed")
        cursor.execute("""update pumbility.model_generations set status='published', published_at=now()
                          where id=%s and status='shadow'""", (registration["modelGenerationId"],))
        if cursor.rowcount != 1:
            raise RuntimeError("Generation activation failed")
        verify_inventory(inventory(connection), files, before, promoted=True)
        return registration


def retirement_manifest(before, files):
    retired = {k: v for k, v in before.items() if k not in files and k not in {REVISION, 'analysis/private/bpm-metadata/phoenix2.json'}
               and not k.startswith("analysis/private/topology-diagnostic/")}
    checksum = hashlib.sha256("\n".join(k + ":" + retired[k][0] for k in sorted(retired)).encode()).hexdigest()
    return retired, checksum


def retire(connection, before, files, *, smoke_generation, rollback_generation, approved_sha):
    """Run only after live verification. The caller handles commit before deleting storage."""
    retired, checksum = retirement_manifest(before, files)
    if not retired or checksum != approved_sha:
        raise ValueError("Inventory approval differs from the dry run")
    with connection.cursor() as cursor:
        freeze(cursor)
        verify_inventory(inventory(connection), files, before, promoted=True)
        cursor.execute("create temp table p2_keep(object_key text primary key, sha256 text not null) on commit drop")
        cursor.execute("""create temp table p2_retire(object_key text primary key, sha256 text not null,
                           storage_object_path text) on commit drop""")
        with cursor.copy("copy p2_keep from stdin") as sink:
            for key, (_, _, sha, _) in files.items():
                sink.write_row((key, sha))
        with cursor.copy("copy p2_retire from stdin") as sink:
            for key, (sha, _, storage, _) in retired.items():
                sink.write_row((key, sha, storage))
        cursor.execute("""select set_config('pumbility.smoke_verified',%s,true),
                          set_config('pumbility.rollback_verified',%s,true),
                          set_config('pumbility.retire_sha256',%s,true)""",
                       (smoke_generation, rollback_generation, checksum))
        cursor.execute((ROOT / "migrations/20261228010000_phoenix2_only.sql").read_text(encoding="utf8"))
        remaining = inventory(connection)
        if set(remaining) & set(retired) or any(remaining.get(k, ())[:2] != v[2:] for k,v in files.items()):
            raise RuntimeError("Retirement changed current artifacts or left old references")
    return sorted(storage for _, _, storage, _ in retired.values() if storage)
