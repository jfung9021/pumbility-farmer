"""Retention checks including a rollback-only rehearsal against the empty owner schema."""

import os
from pathlib import Path
import unittest
from unittest.mock import MagicMock

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.pq import TransactionStatus

from phoenix2_retention_db import prune_history
from pumbility_store import TIER_PUBLICATION_LOCK


class RetentionGuards(unittest.TestCase):
    def test_invalid_key_or_missing_transaction_never_queries(self):
        cursor = MagicMock()
        with self.assertRaises(ValueError):
            prune_history(cursor, "../wrong")
        cursor.connection.info.transaction_status = TransactionStatus.IDLE
        with self.assertRaisesRegex(RuntimeError, "transaction"):
            prune_history(cursor, "valid")
        cursor.execute.assert_not_called()

    def test_failed_publication_guard_precedes_all_deletes(self):
        cursor = MagicMock()
        cursor.connection.info.transaction_status = TransactionStatus.INTRANS
        cursor.fetchone.return_value = None
        with self.assertRaisesRegex(RuntimeError, "active typed generation"):
            prune_history(cursor, "mismatched")
        cursor.execute.assert_called_once()
        self.assertTrue(cursor.execute.call_args.args[0].strip().startswith("select"))


URL = os.environ.get("PUMBILITY_REHEARSAL_DATABASE_URL", "").strip()
MIGRATION = Path(__file__).resolve().parents[1] / "migrations/20261228010000_phoenix2_only.sql"

# Unchanged rows keep their original source sync. The newest import has no
# inbound references at all, and only the superseded sync may be deleted.
FIXTURE = """
insert into pumbility.jobs(external_key,kind,status,completed_at)
values ('job','analysis','completed',now());
insert into pumbility.players(data_source_id,upstream_player_id,public_key,username)
select data_source_id,'player','player','user' from pumbility.mixes;
insert into pumbility.songs(mix_id,source_song_key,title) select id,'song','Song' from pumbility.mixes;
insert into pumbility.charts(mix_id,upstream_chart_id,song_id,chart_type)
select mix_id,'chart',id,'Single' from pumbility.songs;
insert into pumbility.chart_videos(chart_id,video_id,video_url,matching_method)
select id,'video','example','test' from pumbility.charts;
insert into pumbility.song_aliases(song_id,alias,normalized_alias) select id,'a','a' from pumbility.songs;
insert into pumbility.sync_runs(mix_id,run_key,kind,status,capture_started_at,capture_completed_at,
    player_count,chart_count,score_count,content_hash,created_at)
select id,k,'import','ready','2026-01-01','2026-01-01',1,1,1,repeat('a',64),
    case when k = 'current' then now() else now()-interval '1 day' end
from pumbility.mixes cross join (values ('current'),('score'),('chart'),('grant'),('ancestor'),('old')) v(k);
insert into pumbility.consent_scopes(scope_key,description) values ('analysis','test');
insert into pumbility.player_consents(player_id,mix_id,consent_scope_id,status,valid_from,source_sync_run_id)
select p.id,s.mix_id,c.id,'granted',now(),s.id from pumbility.players p
cross join pumbility.sync_runs s cross join pumbility.consent_scopes c where s.run_key='grant';
insert into pumbility.score_revisions(mix_id,player_id,chart_id,pumbility,row_hash,
    valid_from,valid_to,source_sync_run_id)
select s.mix_id,p.id,c.id,10,repeat('a',64),now()-interval '1 day',
    case when s.run_key='old' then now() end,s.id from pumbility.players p
cross join pumbility.charts c cross join pumbility.sync_runs s where s.run_key in ('old','score');
insert into pumbility.chart_revisions(chart_id,revision_number,content_hash,valid_from,valid_to,source_sync_run_id)
select c.id,case when s.run_key='old' then 1 else 2 end,repeat('a',64),now()-interval '1 day',
    case when s.run_key='old' then now() end,s.id from pumbility.charts c
cross join pumbility.sync_runs s where s.run_key in ('old','chart');
insert into pumbility.methodologies(methodology_key,script_version,code_hash) values ('test','1',repeat('a',64));
insert into pumbility.analysis_runs(run_key,mix_id,methodology_id,status,source_hash,output_hash,
    generated_at,completed_at,validated_at)
select k,m.id,d.id,'published',repeat('b',64),repeat('a',64),'2026-01-02',statement_timestamp(),statement_timestamp()
from pumbility.mixes m cross join pumbility.methodologies d
cross join (values ('active'),('parent'),('ancestor'),('head'),('old'),('old-parent')) v(k);
insert into pumbility.analysis_mode_results(analysis_run_id,mode,metrics)
select id,'Singles','{}' from pumbility.analysis_runs;
insert into pumbility.analysis_run_inputs(analysis_run_id,imported_analysis_run_id,input_role,content_hash)
select r.id,parent.id,'analysis',repeat('b',64)
from (values ('active','parent'),('parent','ancestor'),('old','old-parent')) v(k,p)
join pumbility.analysis_runs r on r.run_key=k join pumbility.analysis_runs parent on parent.run_key=p;
insert into pumbility.analysis_run_inputs(analysis_run_id,sync_run_id,input_role,content_hash)
select r.id,s.id,'sync',repeat('b',64) from pumbility.analysis_runs r
join pumbility.sync_runs s on r.run_key=s.run_key where s.run_key in ('ancestor','old');
insert into pumbility.artifacts(object_key,media_type,payload_json,sha256,byte_size,validated_at)
select key,'application/json',body::jsonb,repeat('a',64),length(body),now() from (values
    ('analysis/phoenix2/latest.json','{"mix":{"key":"phoenix2"},"generatedAtUtc":"2026-01-02T00:00:00Z"}'),
    ('analysis/recommendations/phoenix2/latest.json',
        '{"generationKey":"active","schemaVersion":31,"modelArtifactSchemaVersion":10}'),
    ('analysis/recommendations/models/active.json',
        '{"generationKey":"active","artifactSchemaVersion":10,"peerSourceAtUtc":"2026-01-01T00:00:00Z"}'),
    ('analysis/recommendations/models/head.json','{}'),
    ('analysis/recommendations/models/old.json','{}')) fixtures(key,body);
insert into pumbility.model_generations(generation_key,analysis_run_id,artifact_id,status,model_schema_version,
    input_hash,output_hash,metadata,completed_at)
select r.run_key,r.id,a.id,'published','10',repeat('a',64),repeat('a',64),
    jsonb_build_object('sourceHashes',jsonb_build_object('phoenix2',r.source_hash)),now()
from pumbility.analysis_runs r join pumbility.artifacts a
on a.object_key='analysis/recommendations/models/'||r.run_key||'.json';
insert into pumbility.model_player_features(model_generation_id,player_id,mode,eligible)
select g.id,p.id,'Singles',true from pumbility.model_generations g cross join pumbility.players p;
insert into pumbility.recommendation_refreshes(refresh_key,player_id,model_generation_id,status,output_hash,completed_at)
select g.generation_key,p.id,g.id,'completed',repeat('a',64),statement_timestamp()
from pumbility.model_generations g cross join pumbility.players p where g.generation_key in ('head','old');
insert into pumbility.player_recommendation_heads(player_id,model_generation_id,recommendation_refresh_id,job_id)
select f.player_id,f.model_generation_id,f.id,j.id from pumbility.recommendation_refreshes f
cross join pumbility.jobs j where f.refresh_key='head';
"""


@unittest.skipUnless(URL, "Set PUMBILITY_REHEARSAL_DATABASE_URL for a disposable local owner schema")
class RetentionDatabaseTests(unittest.TestCase):
    def setUp(self):
        target = conninfo_to_dict(URL)
        host = target.get("host")
        if host not in {"127.0.0.1", "::1"} or target.get("hostaddr", host) != host or "service" in target:
            self.fail("Retention rehearsal requires a loopback database.")
        db = self.enterContext(psycopg.connect(URL, hostaddr=host, autocommit=True))
        self.enterContext(db.transaction(force_rollback=True))
        self.cursor = cursor = self.enterContext(db.cursor())
        cursor.execute("set local timezone='UTC'; set local lock_timeout='5s'")
        cursor.execute("select count(*) from pumbility.artifacts")
        self.assertEqual(cursor.fetchone(), (0,), "Use an empty owner schema")
        cursor.execute(MIGRATION.read_text(encoding="utf-8"))
        cursor.execute("set local role pumbility_worker; set local search_path=''")
        cursor.execute("select pg_advisory_xact_lock(hashtextextended(%s,0))", (TIER_PUBLICATION_LOCK,))
        cursor.execute("""lock table pumbility.jobs, pumbility.job_heads, pumbility.artifacts,
            pumbility.analysis_runs, pumbility.analysis_run_inputs, pumbility.model_generations,
            pumbility.publications, pumbility.player_recommendation_heads, pumbility.recommendation_refreshes,
            pumbility.player_consents, pumbility.sync_runs, pumbility.chart_revisions,
            pumbility.score_revisions in exclusive mode""")
        cursor.execute(FIXTURE)

    def test_current_generation_lineage_and_idempotence(self):
        cursor = self.cursor
        self.assertEqual(prune_history(cursor, "active"), {
            "recommendation_refreshes": 1, "model_generations": 1, "analysis_run_inputs": 2,
            "analysis_runs": 2, "score_revisions": 1, "chart_revisions": 1, "sync_runs": 1,
        })
        self.assertFalse(any(prune_history(cursor, "active").values()))
        cursor.execute("select run_key from pumbility.sync_runs order by run_key")
        self.assertEqual([row[0] for row in cursor], ["ancestor", "chart", "current", "grant", "score"])
        cursor.execute("select run_key from pumbility.analysis_runs order by run_key")
        self.assertEqual([row[0] for row in cursor], ["active", "ancestor", "head", "parent"])
        cursor.execute("""select (select count(*) from pumbility.analysis_mode_results),
            (select count(*) from pumbility.model_player_features), (select count(*) from pumbility.artifacts),
            (select count(*) from pumbility.player_recommendation_heads), (select count(*) from pumbility.jobs),
            (select count(*) from pumbility.chart_videos), (select count(*) from pumbility.song_aliases),
            (select count(*) from pumbility.player_consents where source_sync_run_id is not null),
            (select count(*) from pumbility.score_revisions where valid_to is null and source_sync_run_id is not null),
            (select count(*) from pumbility.chart_revisions where valid_to is null and source_sync_run_id is not null)""")
        self.assertEqual(cursor.fetchone(), (4, 2, 5, 1, 1, 1, 1, 1, 1, 1))

    def test_stale_generation_raw_binding_or_sync_refuses_before_deletes(self):
        cursor = self.cursor
        for change, key in [
            ("select 1", "old"),
            ("update pumbility.analysis_runs set output_hash=repeat('c',64) where run_key='active'", "active"),
            ("update pumbility.sync_runs set score_count=2 where run_key='current'", "active"),
            ("update pumbility.model_generations set status='failed' where generation_key='active'", "active"),
        ]:
            with self.subTest(change=change), cursor.connection.transaction(force_rollback=True):
                cursor.execute(change)
                with self.assertRaisesRegex(RuntimeError, "active typed generation"):
                    prune_history(cursor, key)
                cursor.execute("select count(*) from pumbility.recommendation_refreshes")
                self.assertEqual(cursor.fetchone(), (2,))

    def test_recommendation_only_preserves_published_analysis_and_other_publication(self):
        cursor = self.cursor
        cursor.execute("""
            update pumbility.artifacts a set payload_json=payload_json ||
                jsonb_build_object('publicationScope','recommendations-only','baseAnalysisRunId',r.id)
            from pumbility.analysis_runs r where r.run_key='active'
              and object_key='analysis/recommendations/phoenix2/latest.json';
            update pumbility.model_generations set status='shadow' where generation_key='active';
            update pumbility.artifacts set payload_json=payload_json-'peerSourceAtUtc'
            where object_key='analysis/recommendations/models/active.json';
            insert into pumbility.publications(publication_key,model_generation_id,published_by_job_id)
            select 'other',g.id,j.id from pumbility.model_generations g cross join pumbility.jobs j
            where g.generation_key='old';
        """)
        counts = prune_history(cursor, "active")
        self.assertEqual(counts["model_generations"], 0)
        self.assertEqual(counts["analysis_runs"], 0)
        self.assertEqual(counts["sync_runs"], 0)
