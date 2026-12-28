"""Retire superseded relational Phoenix 2 data in a verified publication transaction."""

from __future__ import annotations

import re

from pumbility_contract import (
    MODEL_ARTIFACT_SCHEMA_VERSION,
    RECOMMENDATION_SCHEMA_VERSION,
    recommendation_blob_path,
    recommendation_model_path,
)


def _active_snapshot(cursor, generation_key: str):
    # A recommendations-only publication reuses the base analysis. Its model
    # clock is the time of the refresh, not the time of the submitted import.
    # Full refreshes and cutovers use the submitted capture as peerSourceAtUtc.
    cursor.execute(
        """
        select m.id, g.id, r.id, s.id
        from pumbility.artifacts idx
        join pumbility.model_generations g on g.generation_key = idx.payload_json->>'generationKey'
        join pumbility.artifacts model on model.id = g.artifact_id
        join pumbility.analysis_runs r on r.id = g.analysis_run_id
        join pumbility.mixes m on m.id = r.mix_id
        join pumbility.artifacts raw on raw.object_key = 'analysis/phoenix2/latest.json'
        join lateral (
            select id, capture_completed_at, player_count, chart_count, score_count
            from pumbility.sync_runs
            where mix_id = m.id and kind in ('import', 'full', 'incremental') and status = 'ready'
            order by created_at desc, capture_completed_at desc, id desc limit 1
        ) s on true
        where m.mix_key = 'phoenix2' and not m.archived
          and idx.object_key = %s and idx.validated_at is not null
          and idx.payload_json->>'schemaVersion' = %s
          and idx.payload_json->>'modelArtifactSchemaVersion' = %s
          and g.generation_key = %s and g.status in ('published', 'shadow')
          and model.object_key = %s and model.validated_at is not null
          and model.payload_json->>'generationKey' = g.generation_key
          and model.payload_json->>'artifactSchemaVersion' = g.model_schema_version
          and g.model_schema_version = idx.payload_json->>'modelArtifactSchemaVersion'
          and r.status in ('published', 'shadow') and r.validated_at is not null
          and raw.validated_at is not null and raw.sha256 = r.output_hash
          and raw.payload_json->'mix'->>'key' = m.mix_key
          and (raw.payload_json->>'generatedAtUtc')::timestamptz = r.generated_at
          and case when idx.payload_json->>'publicationScope' = 'recommendations-only'
              then idx.payload_json->>'baseAnalysisRunId' = r.id::text
              else (model.payload_json->>'peerSourceAtUtc')::timestamptz = s.capture_completed_at
                and g.metadata->'sourceHashes'->>'phoenix2' = r.source_hash end
          and s.player_count = (
              select count(*) from pumbility.player_consents c
              join pumbility.consent_scopes scope on scope.id = c.consent_scope_id
              where c.mix_id = m.id and scope.scope_key = 'analysis'
                and c.valid_to is null and c.status = 'granted')
          and s.chart_count = (select count(*) from pumbility.charts
                               where mix_id = m.id and is_active)
          and s.score_count = (select count(*) from pumbility.score_revisions
                               where mix_id = m.id and valid_to is null)
        """,
        (recommendation_blob_path(), str(RECOMMENDATION_SCHEMA_VERSION),
         str(MODEL_ARTIFACT_SCHEMA_VERSION), generation_key, recommendation_model_path(generation_key)),
    )
    active = cursor.fetchone()
    if active is None:
        raise RuntimeError("Phoenix 2 retention requires the active typed generation, analysis and current sync.")
    return active


def prune_history(cursor, generation_key: str) -> dict[str, int]:
    """Prune after verification under the caller's publication and table locks.

    Roll back the entire transaction if this or subsequent artifact cleanup
    fails. Counts report direct deletes only. Foreign keys cascade result rows,
    model features, recommendation candidates and per-sync player progress.
    """
    from psycopg.pq import TransactionStatus

    if not isinstance(generation_key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", generation_key):
        raise ValueError("Invalid Phoenix 2 retention generation key.")
    if cursor.connection.info.transaction_status != TransactionStatus.INTRANS:
        raise RuntimeError("Phoenix 2 retention requires a locked publication transaction.")

    mix, model, analysis, sync = _active_snapshot(cursor, generation_key)
    counts = {}
    cursor.execute(
        """
        delete from pumbility.recommendation_refreshes f
        using pumbility.model_generations g, pumbility.analysis_runs r
        where f.model_generation_id = g.id and g.analysis_run_id = r.id and r.mix_id = %s
          and f.status <> 'building'
          and not exists (select 1 from pumbility.jobs j
                          where j.id = f.job_id and j.status in ('queued', 'running'))
          and not exists (select 1 from pumbility.player_recommendation_heads h
                          where h.recommendation_refresh_id = f.id)
        """,
        (mix,),
    )
    counts["recommendation_refreshes"] = cursor.rowcount
    cursor.execute(
        """
        delete from pumbility.model_generations g using pumbility.analysis_runs r
        where g.analysis_run_id = r.id and r.mix_id = %s and g.id <> %s
          and g.status <> 'building'
          and not exists (select 1 from pumbility.jobs j
                          where j.id in (g.job_id, r.job_id) and j.status in ('queued', 'running'))
          and not exists (select 1 from pumbility.recommendation_refreshes f where f.model_generation_id = g.id)
          and not exists (select 1 from pumbility.player_recommendation_heads h where h.model_generation_id = g.id)
          and not exists (select 1 from pumbility.publications p where p.model_generation_id = g.id)
        """,
        (mix, model),
    )
    counts["model_generations"] = cursor.rowcount

    # Retain every ancestor of a live analysis. Remove the old inputs first:
    # imported_analysis_run_id has ON DELETE RESTRICT, including within a
    # chain of runs all being retired by this transaction.
    cursor.execute(
        """
        with recursive retained(id) as (
            select r.id from pumbility.analysis_runs r
            where r.id = %s or r.mix_id <> %s or r.status = 'building'
               or exists (select 1 from pumbility.jobs j
                          where j.id = r.job_id and j.status in ('queued', 'running'))
               or exists (select 1 from pumbility.model_generations g where g.analysis_run_id = r.id)
               or exists (select 1 from pumbility.publications p where p.analysis_run_id = r.id)
               or exists (select 1 from pumbility.artifacts a where a.analysis_run_id = r.id)
            union
            select i.imported_analysis_run_id
            from pumbility.analysis_run_inputs i join retained live on live.id = i.analysis_run_id
            where i.imported_analysis_run_id is not null
        )
        select id from pumbility.analysis_runs where mix_id = %s and id not in (select id from retained)
        """,
        (analysis, mix, mix),
    )
    retired = [row[0] for row in cursor.fetchall()]
    cursor.execute("delete from pumbility.analysis_run_inputs where analysis_run_id = any(%s::uuid[])", (retired,))
    counts["analysis_run_inputs"] = cursor.rowcount
    cursor.execute("delete from pumbility.analysis_runs where id = any(%s::uuid[])", (retired,))
    counts["analysis_runs"] = cursor.rowcount

    cursor.execute("delete from pumbility.score_revisions where mix_id = %s and valid_to is not null", (mix,))
    counts["score_revisions"] = cursor.rowcount
    cursor.execute(
        """delete from pumbility.chart_revisions c using pumbility.charts chart
           where c.chart_id = chart.id and chart.mix_id = %s and c.valid_to is not null""",
        (mix,),
    )
    counts["chart_revisions"] = cursor.rowcount

    # Unchanged scores and charts retain their original source sync, as does
    # every grant and revocation. Never let ON DELETE SET NULL erase lineage.
    cursor.execute(
        """
        delete from pumbility.sync_runs s
        where s.mix_id = %s and s.id <> %s and s.status <> 'building'
          and not exists (select 1 from pumbility.jobs j
                          where j.id = s.job_id and j.status in ('queued', 'running'))
          and not exists (select 1 from pumbility.analysis_run_inputs i where i.sync_run_id = s.id)
          and not exists (select 1 from pumbility.player_consents c where c.source_sync_run_id = s.id)
          and not exists (select 1 from pumbility.chart_revisions c where c.source_sync_run_id = s.id)
          and not exists (select 1 from pumbility.score_revisions r where r.source_sync_run_id = s.id)
        """,
        (mix, sync),
    )
    counts["sync_runs"] = cursor.rowcount
    return counts
