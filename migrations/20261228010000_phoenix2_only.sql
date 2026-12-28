-- Apply in one transaction after the deployment and its matching rollback have passed.
-- Empty installs need no receipt. Populated installs must supply exact artifact manifests
-- in the same session. Storage deletion is separate and follows a committed DB transaction.
do $migration$
declare
  old_mix uuid;
  live_mix uuid;
  live_generation text;
  live_run uuid;
  inventory_sha text;
begin
  lock table pumbility.jobs, pumbility.job_heads, pumbility.artifacts, pumbility.model_generations,
    pumbility.analysis_runs, pumbility.publications, pumbility.mixes, pumbility.sync_runs,
    pumbility.recommendation_refreshes, pumbility.player_recommendation_heads in exclusive mode;

  create temporary table if not exists p2_retire (
    object_key text primary key, sha256 text not null, storage_object_path text
  ) on commit drop;
  create temporary table if not exists p2_keep (
    object_key text primary key, sha256 text not null
  ) on commit drop;

  if (select value from pumbility.schema_metadata where key = 'migration_version')
        is distinct from '20260813010000' then
    raise exception 'Unexpected Pumbility schema version';
  end if;
  select id into strict old_mix from pumbility.mixes where mix_key='phoenix1' and archived;
  select id into strict live_mix from pumbility.mixes where mix_key='phoenix2' and not archived;
  if exists (select 1 from pumbility.jobs where status in ('queued','running'))
    or exists (select 1 from pumbility.model_generations where status='building')
    or exists (select 1 from pumbility.analysis_runs where status='building') then
    raise exception 'Drain pending jobs and builds before retiring data';
  end if;
  if exists (select 1 from pumbility.chart_videos v join pumbility.charts c on v.chart_id=c.id where c.mix_id=old_mix)
    or exists (select 1 from pumbility.song_aliases a join pumbility.songs s on s.id=a.song_id where s.mix_id=old_mix) then
    raise exception 'Shared media or aliases still reference retired charts';
  end if;
  if exists (select 1 from pumbility.artifacts)
    or exists (select 1 from pumbility.jobs)
    or exists (select 1 from pumbility.analysis_runs)
    or exists (select 1 from pumbility.sync_runs)
    or exists (select 1 from pumbility.charts)
    or exists (select 1 from pumbility.players)
    or exists (select 1 from pumbility.songs)
    or exists (select 1 from pumbility.score_overrides) then
    select a.payload_json->>'generationKey' into strict live_generation
      from pumbility.artifacts a where object_key='analysis/recommendations/phoenix2/latest.json'
      and payload_json->>'schemaVersion'='31' and payload_json->>'modelArtifactSchemaVersion'='10';
    select ar.id into strict live_run from pumbility.model_generations mg
      join pumbility.analysis_runs ar on mg.analysis_run_id=ar.id
      join pumbility.artifacts a on mg.artifact_id=a.id
      where mg.generation_key=live_generation and mg.status='published'
      and ar.status='published' and ar.mix_id=live_mix
      and a.payload_json->>'artifactSchemaVersion'='10';
    if live_generation is null or current_setting('pumbility.smoke_verified', true) is distinct from live_generation
      or current_setting('pumbility.rollback_verified', true) is distinct from live_generation
      or not exists (select 1 from pumbility.artifacts where object_key='analysis/tiers/phoenix2/latest.json'
                     and payload_json->>'tierContract'='phoenix2-tiers-v1'
                     and payload_json->'mix'->>'key'='phoenix2'
                     and payload_json->>'schemaVersion'='162') then
      raise exception 'Phoenix 2 release or rollback has not passed verification';
    end if;
    if exists (select 1 from pg_temp.p2_keep k left join pumbility.artifacts a using(object_key)
               where a.sha256 is distinct from k.sha256)
      or exists (select 1 from pg_temp.p2_retire r left join pumbility.artifacts a using(object_key)
               where a.sha256 is distinct from r.sha256 or a.storage_object_path is distinct from r.storage_object_path)
      or exists (select 1 from pg_temp.p2_retire r join pg_temp.p2_keep k using(object_key))
      or exists (select 1 from pg_temp.p2_retire where object_key <> 'analysis/private/source-revisions/phoenix1.json' and object_key !~ '^analysis/(private/)?(phoenix1|phoenix2|official|official-comparison|tier-details|tier-releases|combined|recommendations|recommendation-inputs|recommendation-computations|recommendation-model-refreshes|recommendation-player-state|source-aware-tiers|computation-cache|pro-recommendations)/')
      or exists (select 1 from pumbility.artifacts a left join pg_temp.p2_keep k using(object_key)
                 left join pg_temp.p2_retire r using(object_key) where k.object_key is null and r.object_key is null
                 and a.object_key not in ('analysis/private/source-revisions/phoenix2.json','analysis/private/bpm-metadata/phoenix2.json') and a.object_key !~ '^analysis/private/topology-diagnostic/')
      or (select count(*) from pg_temp.p2_keep where object_key in ('analysis/phoenix2/latest.json',
              'analysis/tiers/phoenix2/latest.json','analysis/recommendations/phoenix2/latest.json',
              'analysis/private/official/scoring/phoenix2/manifest.json',
              'analysis/recommendations/indexes/'||live_generation||'.json',
              'analysis/recommendations/models/'||live_generation||'.json',
              'analysis/recommendations/models/'||live_generation||'.npz')) <> 7 then
      raise exception 'Artifact inventory is incomplete, unsafe or has changed';
    end if;
    select encode(sha256(convert_to(string_agg(object_key||':'||sha256, E'\n' order by object_key collate "C"),'UTF8')),'hex')
      into inventory_sha from pg_temp.p2_retire;
    if inventory_sha is null or inventory_sha is distinct from current_setting('pumbility.retire_sha256',true) then
      raise exception 'Retirement manifest has not been verified';
    end if;
  end if;
  create temporary table p2_retired_models on commit drop as
    select mg.id,mg.analysis_run_id from pumbility.model_generations mg
    join pumbility.artifacts a on a.id=mg.artifact_id join pg_temp.p2_retire r using(object_key)
    where mg.generation_key <> live_generation and a.payload_json->>'artifactSchemaVersion' in ('3','4','5','6','7','8','9');
  create temporary table p2_retired_runs on commit drop as
    select id from pumbility.analysis_runs where mix_id=old_mix
      or (id<>live_run and summary::text ilike '%phoenix1%' and not exists
          (select 1 from pumbility.model_generations m where m.analysis_run_id=analysis_runs.id))
      or
      (id in (select analysis_run_id from pg_temp.p2_retired_models) and id<>live_run
       and not exists (select 1 from pumbility.model_generations mg where mg.analysis_run_id=analysis_runs.id
                       and mg.id not in (select id from pg_temp.p2_retired_models)));
  delete from pumbility.player_recommendation_heads where model_generation_id in (select id from pg_temp.p2_retired_models);
  delete from pumbility.recommendation_refreshes where model_generation_id in (select id from pg_temp.p2_retired_models);
  delete from pumbility.publications where model_generation_id in (select id from pg_temp.p2_retired_models)
    or analysis_run_id in (select id from pg_temp.p2_retired_runs);
  delete from pumbility.model_generations where id in (select id from pg_temp.p2_retired_models);
  delete from pumbility.artifacts a using pg_temp.p2_retire r where a.object_key=r.object_key and a.sha256=r.sha256;
  if exists (select 1 from pumbility.artifacts a join pg_temp.p2_retire r using(storage_object_path)) then
    raise exception 'A retained artifact still references retired storage';
  end if;
  delete from pumbility.analysis_run_inputs where analysis_run_id in (select id from pg_temp.p2_retired_runs);
  delete from pumbility.analysis_runs where id in (select id from pg_temp.p2_retired_runs);
  delete from pumbility.score_overrides where mix_id=old_mix;
  delete from pumbility.chart_rerates where source_chart_id in (select id from pumbility.charts where mix_id=old_mix)
    or target_chart_id in (select id from pumbility.charts where mix_id=old_mix);
  delete from pumbility.player_consents where mix_id=old_mix;
  delete from pumbility.player_mix_state where mix_id=old_mix;
  delete from pumbility.score_revisions where mix_id=old_mix;
  delete from pumbility.charts where mix_id=old_mix;
  delete from pumbility.songs where mix_id=old_mix;
  delete from pumbility.sync_runs where mix_id=old_mix;
  create temporary table p2_retired_jobs on commit drop as
    select id from pumbility.jobs where mix_key='phoenix1'
      or (status in ('completed','failed','cancelled') and (payload::text||progress::text) ilike '%phoenix1%');
  delete from pumbility.job_heads where job_id in (select id from pg_temp.p2_retired_jobs);
  delete from pumbility.jobs where id in (select id from pg_temp.p2_retired_jobs);
  delete from pumbility.methodologies where methodology_key in ('phoenix1-public-archive','phoenix1-score-overrides');
  delete from pumbility.mixes where id=old_mix;
  alter table pumbility.mixes add constraint phoenix2_only check(mix_key='phoenix2' and upstream_value='Phoenix2');
  update pumbility.schema_metadata set value='20261228010000',updated_at=statement_timestamp() where key='migration_version';
end $migration$;
