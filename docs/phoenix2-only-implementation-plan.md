# Phoenix 2 only

Implementation plan for Pumbility Farmer · 28 December 2026

**Pull all Phoenix 2 data fresh, rebuild every output, verify the cutover, then remove the old data.** The migration must never reuse an existing snapshot, including a verified Phoenix 2 snapshot. The old release stays available for rollback until the new generation is verified.

[The removal inventory](phoenix2-only-removal-inventory.md) records the dependencies identified before implementation. The findings below describe the starting point.

## Release scope confirmed during implementation

Production is ahead of the local checkout. Apply the change on both branches. Keep the production release based on `origin/main` at `bbd60cc` separate from the local checkout based on `6fb2485` with uncommitted work. Never deploy the older checkout over production.

| Area | Workspace | Production |
| --- | --- | --- |
| Tiers | Schema 58 with local experimental variants 59 to 62, General, SSS and SSS+, eight fits | Schema 162, General and SSS+, four fits, centered maximum with 0.75 half-downward width |
| Submitted Clearing | 200 records in one mode | 100 records in one mode |
| Additional work | Best Four, Overall scoring and cross-mode pairs | Retained goals, captured runs and current worker recovery |

Use the same new capture for both builds. Create an empty private directory through `scripts/pull_phoenix2.py`. Retrieve the complete catalog, songs, all opted-in players and their full histories, every official target board, Pro rankings, histories and linked profiles. Retrieve RISE only as an exclusion list for the event. Hash the inputs in `capture.json`. Build under separate isolated candidate directories with `scripts/rebuild_phoenix2.py` and `scripts/build_fresh_recommendations.py`. Only files created within this run qualify as inputs. If a fit overlaps the pull, verify that its inputs still match the completed receipt before release. Do not import prior snapshots, older fit checkpoints, cache keys, player results, prepared contexts or reviewed component adoptions.

Keep the production policy and the workspace experiments separate throughout verification. Run a complete rebuild for each. Apply the numerical gates below to the corresponding policy, including the four retained fits on production. Stage the verified replacement and its matching rollback, then switch readers and workers. Delete old data only after live checks pass.

## What completion means

- The current Phoenix 2 catalog defines every playable chart. Submitted scores, official leaderboards, clearing histories, personal bests, calibration, recommendation inputs and event scores all come from Phoenix 2. No reads, writes, background fetches, seed steps, dummy snapshots or empty shards for the retired version.
- Keep the distinction between **submitted and official** data. Preserve Singles and Doubles independence, Overall Top 50, Co-op, General, SSS, SSS+, Clearing, Pumbility, Pro, Skill Radar, official comparison, local tools and exports. Existing rules for combining modes or metrics still apply.
- A clean install, a weekly sync, an individual refresh, a resumed job and a tier-only publication all work without historical files. Old mixed artifacts cannot be served, resumed, restored through the app or silently relabeled.
- No version chooser, old archive, rerate annotations, paired source counts, comparison policies or instructions to provision the old version remain in the application. Historical release records and negative test inputs can identify what was retired. No rewrite of version-control history is needed.

**Recommended event decision.** Keep the local preview's 80 provisional song variants and 592 playable Phoenix 2 chart IDs. Replace the historical debut test with a pinned roster validated against the Phoenix 2 catalog. Keep the RISE and current Premium exclusions, qualifier marks and preview warning. A Phoenix 2 *debut-only* event would have 27 variants and 200 charts, removing 53 variants and 392 charts. That is a separate change to the competition. Apply no debut filter to the normal app.

## Findings that determine the order

| Evidence in this checkout | Consequence |
| --- | --- |
| [Global analysis](../analysis_runtime.py#L2826) returns early when the frozen snapshot is absent. [Mode fitting](../analysis_runtime.py#L3040) raises an error. [Typed publication](../analysis_runtime.py#L1284) requires analysis, tiers and a model together. | Replace the dependency in fresh, resumed and recovered jobs before removing any inputs. |
| [Local builds](../scripts/build_local_recommendations.py#L327) simulate one version with an empty old snapshot. [The advanced local builder](../scripts/build_local_source_aware_tiers.py#L48) can copy old Singles back over new results. [Tier-only release](../tier_release.py#L46) copies Co-op and summary data from the last publication. | A successful local preview or tier-only refresh cannot establish a clean first generation. Refit both modes and Co-op from raw inputs. |
| [General](../general_pumbility.py) already uses Phoenix 2 peers. [The shard builder](../recommendation_refresh.py#L362) still creates two sets and derives the count from the old one. [Co-op](../piu_recommendations.py#L4064) still raises targets using historical personal bests. | Preserve General's peer calculations. Replace Co-op inputs and the entire shard contract, including rollback and player refreshes. |
| [The local web loader](../lib/local-analysis.ts#L728) runs tier-specific checks under `expectedMix === "combined"`. [The tier page](../app/tier-list/page.tsx#L533) rejects a different key. | Give tiers their own validation entry point before changing their mix. Merely changing the argument can bypass validation. |
| [The backend build](../scripts/stage_pumbility_reference_inputs.py) copies three historical files and checks compiled BPM metadata. [The schema owner](../scripts/provision_pumbility_production.py#L20) seeds both mixes in a sibling repository. | Preserve the BPM check. Include deployment packaging and a separate database migration in the removal. |

### Local evidence and expected movement

These are aggregate counts from local captures of different ages. They do not measure production coverage or predict fitted ratings.

| Local evidence | Observed | Release implication |
| --- | --- | --- |
| Submitted Phoenix 2 snapshot completed 28 November 2026 | 1,064 players, 4,940 charts, 129,268 score rows. The frozen version holds 616,472 rows. | Recompute player eligibility, rating coverage and support from scratch. Row totals are not distinct eligible contributors. |
| Phoenix 2 chart IDs with fewer than 20 raw submitted rows, including zero | 622 of 1,372 S/D16–19 charts and 68 of 144 Co-op charts | Expect sparse charts. Report changes to Limited data, Unrated and intervals. Keep existing evidence thresholds. |
| Phoenix 2 official Scoring capture as of 11 October 2026 | 1,389 targets, including 75 marked not mirrored. The later submitted catalog has 1,423 S/D20+ IDs, 34 outside that capture. | Repin a complete current official capture and record explicit missing-board states. Do not borrow scores to fill gaps. |
| Official Phoenix 2 catalog metadata | 1,142 chart records say `originalMix = Phoenix`. All 592 event IDs also exist in the submitted Phoenix 2 catalog. | Validate the **source** mix. A chart's historical origin does not determine whether it is playable now. |

## Implementation order

Work in these reviewable changes on an isolated branch. Promote the resulting readers, writers, workers and data as one compatible release. Do not deploy intermediate combinations.

### 1. Define the contract and prove failure on contaminated inputs

1. In [the shared Python contracts](../pumbility_contract.py), [mix definitions](../lib/mixes.ts) and [web types](../lib/types.ts), use one identity with key `phoenix2`, upstream value `Phoenix2` and label `Phoenix 2`. Separate raw analysis from tier publications by artifact kind. Require explicit identity on persisted inputs and outputs, including nested predecessor records.
2. Keep public route URLs. Omitted request mix selects Phoenix 2. Keep the explicit public key and canonical upstream spelling where supported. Reject unsupported mixes, including bare `Phoenix`, with HTTP 400 on mix-taking routes after existing authorization. Return 404 for removed files. Never redirect to the old dataset or quietly substitute current results for an old request.
3. Make a versioned boundary shared by every producer and reader. Proposed changes below are implementation targets, not versions currently deployed.

| Contract | Proposed change |
| --- | --- |
| Raw analysis and tier list | Keep `analysis/phoenix2/latest.json` for raw results. Publish tiers separately at `analysis/tiers/phoenix2/latest.json`. Use `.local-data/piu-scores/phoenix2/tiers/` for the local tier tree. Require a new tier contract identifier and updated method identities in addition to numeric processing stages. |
| Official Scoring | Move manifest schema 1 to 2 in a fresh Phoenix 2 namespace, including pending captures. Pin one board collection, catalog digest, capture digest, as-of and fetch timestamps. |
| Recommendations | Move public schema 30 to 31, model 9 to 10 and hosted refresh storage 3 → 4. Keep separate local result shards. Version player caches, generation keys and private model metadata together. |
| Jobs and tiers | Replace typed checkpoint 5 and its combined subrecord 3 with checkpoint 6 and single-input record 4. Version the publication state, fit identities, cached phase inputs, detail shards and model parts. Reject prior and unmarked generations. |
| Other consumers | Version official comparison indexes and profiles, event packs, local rankings, radar suggestions and any cached exports that encode changed facts. Preserve independent BPM policy and revision checks. |

4. Add a test store that fails on any old snapshot, archive, shard or mixed pointer access. Add transport assertions for versioned upstream requests and fixtures with distinct scores, changed note counts, same tags on different accounts, an old-only chart, a current returning chart, an empty board and a capped board.

**Gate** — Both API stacks reject unsupported requests. Tests distinguish raw analysis from a valid tier publication and reject a mixed legacy payload even if its top-level label is changed.

### 2. Replace the inputs

**Mandatory first pull.** Start in a new, empty private directory with a unique run identifier. Fetch songs, charts, the complete consented player list and every player's full Phoenix 2 history without a date cutoff, cached scores, previous empty-player exemptions or old staging data. Fetch fresh official rankings, unsupplemented boards and official player histories for all required features, including Pro, event scoring, comparisons and rankings. Rebuild the event inputs and every dependent index, model, profile, detail shard and report from this run. Keep curated policies, IDs and metadata overrides. Do not import prior research captures or precomputed fits.

Record capture start and finish times, source-specific counts and digests. Validate complete coverage, source and generation before publishing. Only checkpoints written by this new run may resume it. A failed or incomplete pull must leave existing pointers untouched. Incremental synchronization can resume after successful cutover.

- **Submitted.** Collapse the registry and synchronization wrappers. Validate explicit snapshot, row and resume metadata before sanitization drops fields. Verify manifests even with a CLI mix argument. Preserve consent pruning, incremental overlap, empty-player rechecks, complete player refreshes, rate limits and deterministic best per account/chart. Keep valid zero-Pumbility clears and full mode history below the display cutoff.
- **Official.** Replace the dual-capture loops, frozen-source reuse and mandatory dual-manifest hydration in [official_scoring_sources.py](../official_scoring_sources.py). Fetch the current Phoenix 2 catalog and unsupplemented boards for every relevant S/D20+ target. Preserve the 300-row/rank cap checks, missing, empty and truncated status, date checks and atomic publication. Keep the separate Phoenix 2-only [official tier snapshot](../official_scores.py) where enabled.
- **Identity.** Project each official player ID into a stable opaque key. Deduplicate within that account and chart. Treat names as display data. Delete cross-version tag matching, winner selection and note-change conversions. Pro's within-Phoenix-2 matching of personal and official results remains a separate feature.

**Gate** — A clean data root needs only current inputs. Conflicting source metadata or a mixed manifest fails before any pointer changes. No API request uses the retired filter, including retries and capture resumes.

### 3. Rebuild scoring, clearing and the tier pipeline

1. Replace the dual-snapshot entry points in [piu_recommendations.py](../piu_recommendations.py#L2319), [scoring_percentile.py](../scoring_percentile.py) and [cross_level_clearing.py](../cross_level_clearing.py) with one submitted snapshot and its current catalog. Remove overlap arbitration, rerating, old conversion factors, per-version priors, source weights and clear unions. Retain the 50-score analyzer floor, ranks 11–30, ability weighting, empirical slopes used by tiers, and existing per-mode cutoffs.
2. Preserve submitted General scoring at levels 16–19 and official General scoring at 20+ under the full policy. Keep missing official scores unrated. Retain the submitted Clearing requirement of 200 same-mode records and 30 unique clears for its top-30 metric. Keep personal skill calculations separate.
3. Refit both modes and all **eight** SSS/SSS+ cohorts across two goals, two evidence types and two modes. Preserve submitted training history from level 16 up, official history from 20 up and the current display switch. Remove duplicate per-version boards, source-removal refits and comparisons. Retain outcome support, cutoff and truncation handling, calibration, uncertainty and sparse-data rules.
4. Keep the Phoenix 2 D26+ calculation already performed by [refined_tiers.py](../refined_tiers.py#L53). Remove the later schema-55 two-version overlay. Move shared ranking and composite helpers first. Make the width stage recover its actual spread predecessor, currently 54. Update Python and TypeScript predecessor hashes, validation, stage counts and recovery together. Preserve downstream submitted calibration and local observed-cap, width, centering and maximum variants.
5. Use the Phoenix 2 official clearer calculation for S24 with S22+ history, D25 and D26+ with D23+ history. Keep the top 25 **other** clears, 20th percentile, Phoenix 2 cap behavior, folder scaling and Pumbility recomposition. Preserve separate as-of dates when Scoring and Clearing use different Phoenix 2 captures.
6. Rebuild Co-op using only current observations and player ability. Remove the version indicator, reference term, coefficient and diagnostics together. Retain the conditional 75th-percentile model, sparse-player fallback, difficulty ladder, Fair Game plate and Phoenix 2 peer counts. Remove the historical personal-best goal floor.

**Gate** — Rebuild with all old experiment and fit directories unavailable. Check both modes, Co-op, chart IDs, contribution counts, cohort convergence, finite scales, cap behavior, recomputed ranks, intervals and exact predecessor recovery. If the smaller sample cannot sustain a required fit, identify the failing cohort and block that publication. Do not silently loosen thresholds.

### 4. Change recommendations, jobs and storage together

- Return an index, JSON model, peer-model NPZ and **one** sequence of Phoenix 2 player input shards. Derive `inputShardCount` from those shards. Require exactly `3 + N` model artifacts for N shards, with matching paths, checksums, byte sizes and player coverage. Preserve the public player-key namespace, input shard locator, sync timestamps and catalog extension.
- Update [recommendation_refresh.py](../recommendation_refresh.py), [analysis_runtime.py](../analysis_runtime.py), [pumbility_store.py](../pumbility_store.py) and [typed model registration](../scripts/populate_pumbility_production.py#L876) as one contract. Cover both whole-model and split-mode builds, source hashes, continuation, recovery after a partial write, registration from metadata or tuples, retention and rollback. Remove the old missing-snapshot skip and all paired counts. Update [worker continuation names](../worker/tasks.py#L151) if a stage changes.
- Keep General's peer windows, grade and plate medians, combined rank ordering, 50-result gates and Top 50 math. Remove the superseded projection model after its last consumers move to `GeneralPumbilityModel`. Invalidate old player results and private state before lazy refresh. On generation change mid-fetch, reload the new index, model and current shard together. Recheck consent before publishing.
- Rework [tier release](../tier_release.py#L135) and [publication jobs](../tier_publication_jobs.py#L72) to pin one submitted snapshot, the official manifest, current catalog and code. Never inherit Co-op, modes or source dates from a mixed baseline. Preserve leases, source revision checks, candidate digest validation and atomic pointer writes. Scope official revision queries to the new evidence set.

**Gate** — A full refresh publishes all three compatible outputs. Uninterrupted and checkpoint-resumed runs agree for identical pinned inputs. A failed or stale candidate leaves pointers untouched. A subsequent tier-only run uses zero score fetches and zero recommendation fits and preserves the recommendation pointer.

### 5. Switch every consumer and remove the public archive

1. Update [FastAPI](../api_service.py) and [Next route handlers](../app/api) together. [Vercel](../vercel.json) sends hosted API requests to Python. Exercise local Next routes independently. Check the new contract on every read, including cached responses, chart details and operator status. Preserve 409 responses for generation and BPM revision conflicts.
2. Split raw and tier validators in [lib/local-analysis.ts](../lib/local-analysis.ts). Replace the combined discriminator, paired counts and method checks with exact Phoenix 2 evidence, calibration and privacy checks. Apply the same contract to compact lists and detail shards. Keep per-chart contributor totals based on distinct eligible contributors. Remove both version columns, rerate badges, legacy caveats, source-selection labels, example data and old operator messages.
3. Rebuild official comparison indexes and profiles, Best Four, Overall scoring, cross-mode pairs, grade transitions and event reports. Apply the comparison's 200-chart gate to Phoenix 2 official records alone. Handle saved links to disappeared official profiles gracefully. Regenerate personal radar suggestions from the new SSS+ tiers. Verify player scores, Pro and Top 50 exports with current data.
4. Remove archive files, staging copies, scripts, CLI flags, test-only utilities, styles and dead model branches per the [inventory](phoenix2-only-removal-inventory.md). Change the backend build command to `python scripts/build_song_bpm_runtime.py --check --offline` before deleting the old staging script. Keep the Phoenix 2 cron. Update the README, package metadata, operator runbooks, local setup and generated reports. Retire historical procedures from active documentation.

**Gate** — The app builds from a clean checkout with no archived assets. All three former public data URLs are unavailable. The hosted and local UI display the same Phoenix 2 evidence from equivalent inputs. Inspect the built server bundle, exported images and lazy chart responses as well as the visible pages.

### 6. Rehearse and cut over

| Order | Action | Stop condition |
| --- | --- | --- |
| 1. Establish the baseline | Record app revision, schema version, flags, current pointers, code and input hashes, and aggregate counts. Record active readers, queued continuations and rollback dependencies. Keep private data outside Git and logs. | The active source or generation cannot be identified. |
| 2. Stage a clean generation | Use isolated storage and an immutable candidate build. Perform the mandatory full upstream pull in step 2. Run the full production policy, model, recommendations, detail shards and dependent builders. Include a representative player refresh and a separate tier-only rehearsal. | Any dependency on old data, missing required fit, invalid hash, or unexplained catalog gap. |
| 3. Measure the change | Compare coverage by mode, folder and goal, eligible accounts, sparse and unrated counts, cap defaults, intervals, rank shifts, Co-op goals and comparison roster. Compare already Phoenix 2-only General calculations using identical inputs and parameters. | Differences in preserved calculations or unexpected loss of playable chart IDs. Changes to formerly mixed results are expected. |
| 4. Promote | Quiesce old cron, admin and player writes. Drain or expire incompatible jobs. Recheck source revisions. Publish immutable artifacts first, then atomically activate matching analysis, tier and model pointers with their typed registrations. Switch web and worker traffic together. Invalidate old caches and public archive delivery. | A source, generation, lease or pointer changes during promotion. Abort without a partial switch. |
| 5. Verify and resume | Smoke-test the release, then resume scheduled and interactive work. Verify the next scheduled job uses only the new contracts. Retain a known-good Phoenix 2 generation for app rollback. | A reader serves an obsolete result or a worker needs historical data. |

**Rollback.** Before promotion, discard the candidate and keep current readers and pointers. During the transition, a full rollback restores the matched previous release, workers and pointers together under a write pause. Never let the new recommendation rollback endpoint select an old mixed generation. After permanent cleanup, roll back only to a verified Phoenix 2 release and matching data.

### 7. Retire stored data after cutover

The schema is owned by the adjacent `bite-open-card-draw` repository. Its `supabase/migrations/20260813010000_pumbility_schema.sql` seeds both mixes at lines 65–85. Foreign keys protect shared records. The application's [migration check](../pumbility_store.py#L558) expects an exact version. Use a forward migration and coordinate the accepted schema version with the app, provisioning tool and schema tests. Rehearse both a fresh install and an upgrade with existing data.

- Produce a dry-run inventory of database rows, private object paths, cached models and rollback references. Trace dependencies through publications and model generations. A mixed model can point at a run labeled Phoenix 2. A filter on `mix_id` alone will miss it.
- After validating the new generation and its rollback, retire superseded heads, publication references, refreshes, model generations and their unreferenced artifacts. Remove obsolete analysis inputs, runs, jobs, revisions, per-mix consent and sync state, rerates, overrides, catalog rows and finally the old mix seed. Check foreign keys before each step. Preserve shared player identities, current consent, current charts, videos, aliases and the common PIUScores data source.
- Clear old public data, storage objects, pending captures, tier checkpoints, model shards, player caches, local experiment outputs and staged deployment copies using the inventory. Reconcile DB and object-store counts and check for dangling references. Keep historical backups outside application access under the applicable retention policy. Do not blanket-delete private directories or unrelated worktrees.
- Update `supabase/tests/pumbility_schema_test.sql` and `supabase/tests/pumbility_rollback_rehearsal.sql`, which currently assert two mixes. Confirm that new installs and restored environments cannot seed or serve the old data.

**Gate** — The live schema has only the current game version, active pointers and rollback generations have verified Phoenix 2 lineage, and no public route, runtime query, build input or queued task accesses the retired version.

## Retention after cutover

Keep one verified Phoenix 2 snapshot. Continue serving it while the next refresh
runs. The initial cutover fetches all data from scratch. Routine weekly refreshes
merge score deltas into the current complete snapshot. A failed or cancelled
refresh must leave the published snapshot intact.

After successful publication, check the live model, tier, player and capture
references before retiring older runs, expired revisions and superseded objects.
Keep any inputs still required for serving, the original consent records, shared
accounts, videos and song aliases. Defer cleanup during active jobs or recovery.
Commit database cleanup first, then retry unreferenced private file deletion
from a durable pending list. Exercise rollback, overlapping jobs, duplicate
deliveries and storage failure on an isolated database before deployment.

## Verification checklist for implementation

| Area | Required proof |
| --- | --- |
| Fresh capture | Seed earlier snapshots, fitted artifacts and old resumable checkpoints outside the new run. Verify zero reads, full pagination for every source, no incremental cutoff and complete capture receipts. Simulate a failed source and confirm no promotion or cleanup. |
| Isolation | Start with only Phoenix 2 sources. Repeat with deliberately conflicting historical data in unreachable legacy paths. Identical pinned inputs produce identical numerical results and zero legacy I/O in both runs. Reject a deliberately relabeled mixed generation. |
| Data and models | Cover the 49/50 analyzer boundary, missing versus zero results, below-level history, consent removal, chart and mode deduplication, identical tags on distinct accounts, changed note counts, Mopemope D26, no history for Co-op, and missing, empty or capped boards. Check all eight fits, calibration and reversible stages. |
| Runtime | Exercise fresh, incremental, full, reanalysis, operator official capture, tier-only, job resume, duplicate delivery, partial publication, generation swap during player refresh and rollback. A missing current shard must fail validation. Check for unreferenced artifacts after cleanup. |
| UI and API | Check default and explicit mix, invalid mix, former archive URLs, raw analysis, tier list, details, scores, all recommendation modes, radar, comparison, local event and rankings, Top 50 output and operator screens. Inspect compact and full payloads for retired fields or private records. |
| Release | Compare clean local and staged hosted results from the same inputs. Replace fixed historical rating counts in verification scripts with counts derived from the pinned cohort alongside numerical assertions. Rehearse recovery before destructive cleanup. |

Run the project checks after implementation from a clean checkout with Python 3.12 and the project dependencies installed.

```powershell
.venv/Scripts/python.exe -m unittest discover -s tests -v
npm run test:frontend
npm run typecheck
npm run bpm:check
npm run build
```

With fresh private artifacts, also run the updated `scripts/verify_local_general_recommendations.py`. Against the isolated release use the revised `scripts/verify_tier_publication.py` and `scripts/smoke_recommendation_deployment.ps1` with explicit staging targets. Check the database migration and rollback in the schema-owner repository. Record gate results separately for the workspace and production candidate.
