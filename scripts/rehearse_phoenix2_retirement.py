"""Exercise the retirement migration on a disposable, loopback-only owner schema."""
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations/20261228010000_phoenix2_only.sql"


def rehearse(connection):
    if connection.info.host not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("A disposable loopback database is required")
    sql = MIGRATION.read_text(encoding="utf8")
    def versions():
        return connection.execute("select mix_key from pumbility.mixes order by mix_key").fetchall()

    if versions() != [("phoenix1",), ("phoenix2",)]:
        raise ValueError("Load an empty copy of the owner schema first")
    with connection.transaction(force_rollback=True):
        connection.execute(sql)
        assert versions() == [("phoenix2",)]
        try:
            with connection.transaction():
                connection.execute("update pumbility.mixes set upstream_value='Phoenix'")
        except psycopg.errors.CheckViolation:
            pass
        else:
            raise AssertionError("The retired version could be restored")
    assert versions() == [("phoenix1",), ("phoenix2",)]
    with connection.transaction(force_rollback=True):
        connection.execute("""
          insert into pumbility.songs(mix_id,source_song_key,title)
            select id, 'test', mix_key from pumbility.mixes;
          insert into pumbility.methodologies(methodology_key, script_version,code_hash)
            values('test','1',repeat('1',64));
          insert into pumbility.analysis_runs(run_key,mix_id,methodology_id,status,
                                              source_hash,completed_at,validated_at)
          select mix_key,m.id,d.id,'published',repeat('a',64),statement_timestamp(),statement_timestamp()
          from pumbility.mixes m cross join pumbility.methodologies d;
          insert into pumbility.artifacts(object_key,media_type,payload_json,sha256,byte_size)
          select key,'application/json',body::jsonb,repeat('a',64),length(body) from (values
            ('analysis/recommendations/models/old.json','{"artifactSchemaVersion":9}'),
            ('analysis/recommendations/models/new.json','{"artifactSchemaVersion":10}'),
            ('analysis/recommendations/models/new.npz','{}'),
            ('analysis/recommendations/indexes/new.json','{}'),
            ('analysis/phoenix1/latest.json','{}'),
            ('analysis/phoenix2/latest.json','{}'),
            ('analysis/private/official/scoring/phoenix2/manifest.json','{}'),
            ('analysis/recommendations/phoenix2/latest.json',
              '{"generationKey":"new","schemaVersion":31,"modelArtifactSchemaVersion":10}'),
            ('analysis/tiers/phoenix2/latest.json',
              '{"schemaVersion":162,"tierContract":"phoenix2-tiers-v1","mix":{"key":"phoenix2"}}')
          ) as fixtures(key,body);
          insert into pumbility.model_generations(generation_key,analysis_run_id,artifact_id,status,
                                                    model_schema_version,input_hash,output_hash,completed_at)
          select g,r.id,a.id,'published',a.payload_json->>'artifactSchemaVersion',repeat('1',64),
                 repeat('2',64),statement_timestamp()
          from (values ('new'),('old')) generations(g) join pumbility.artifacts a
            on a.object_key='analysis/recommendations/models/'||g||'.json'
          join pumbility.analysis_runs r on r.run_key='phoenix2';
          create temporary table p2_keep on commit drop as select object_key,sha256 from pumbility.artifacts
            where object_key not in ('analysis/phoenix1/latest.json','analysis/recommendations/models/old.json');
          create temporary table p2_retire on commit drop as select object_key,sha256,storage_object_path
            from pumbility.artifacts where object_key not in (select object_key from p2_keep);
          """)
        def rejected(message):
            try:
                with connection.transaction():
                    connection.execute(sql)
            except psycopg.Error as exc:
                if message not in str(exc):
                    raise
            else:
                raise AssertionError("An unsafe cleanup passed")
        rejected("rollback")
        connection.execute("set local pumbility.smoke_verified='new'; set local pumbility.rollback_verified='new'")
        rejected("manifest")
        connection.execute("""
          select set_config('pumbility.retire_sha256',encode(sha256(convert_to(
            string_agg(object_key||':'||sha256, chr(10) order by object_key collate "C"),'UTF8')),'hex'),true)
          from p2_retire
        """)
        with connection.transaction(force_rollback=True):
            connection.execute("update p2_retire set sha256=repeat('c',64)")
            rejected("inventory")
        with connection.transaction(force_rollback=True):
            connection.execute("insert into pumbility.jobs(external_key,kind) values ('stale','analysis')")
            rejected("pending jobs")
        connection.execute(sql)
        assert versions() == [("phoenix2",)]
        assert connection.execute("select generation_key from pumbility.model_generations").fetchall() == [("new",)]
        assert connection.execute("select title from pumbility.songs").fetchall() == [("phoenix2",)]
        assert connection.execute("select count(*) from pumbility.artifacts").fetchone() == (7,)
    assert versions() == [("phoenix1",), ("phoenix2",)]
    print("Passed fresh install, unsafe cleanup refusals, populated upgrade, shared-data retention and rollback.")


if __name__ == "__main__":
    import os
    url = os.environ["PUMBILITY_REHEARSAL_DATABASE_URL"]
    if conninfo_to_dict(url).get("host") not in ("127.0.0.1", "::1"):
        raise SystemExit("Use a disposable loopback database")
    with psycopg.connect(url, autocommit=True) as db:
        rehearse(db)
