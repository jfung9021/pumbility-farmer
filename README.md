# Pumbility Farmer

Pumbility Farmer estimates Phoenix 2 chart difficulty and ranks opportunities to improve Pumbility. Singles and Doubles use independent histories. Tier lists start at level 16, with lower-level results contributing to player baselines. Co-op has its own 2x–5x scoring analysis.

## Fresh Phoenix 2 rebuild

Set the PIUScores API key in the operator environment. Run the following from the repository root with the project's Python environment active.

```powershell
$env:OPENBLAS_NUM_THREADS = "1"
$env:OMP_NUM_THREADS = "1"
python scripts/pull_phoenix2.py
# Supply the run ID printed at the start of the pull.
$id = Read-Host "Fresh run ID"
$run = ".local-data/phoenix2-rebuild/$id"
$candidate = ".local-data/phoenix2-candidates/$id"
foreach ($phase in "verify-capture", "support", "tiers", "pro", "event") {
    python scripts/rebuild_phoenix2.py $id --stage $phase
    if ($LASTEXITCODE) { throw "Failed phase $phase" }
}
python scripts/build_fresh_recommendations.py --run $run --candidate $candidate
if ($LASTEXITCODE) { throw "Recommendation build failed" }
python scripts/rebuild_phoenix2.py $id --stage finish
if ($LASTEXITCODE) { throw "Candidate assembly failed" }
python scripts/verify_local_general_recommendations.py --run $run
if ($LASTEXITCODE) { throw "Player checks failed" }
python scripts/verify_fresh_phoenix2.py $id
```

The pull creates a new private directory under `.local-data/phoenix2-rebuild/` for each run. It requests every consented account's complete Phoenix 2 history, the full chart and song catalogs, unsupplemented official boards and rankings, and the Pro population. A separate RISE catalog supplies event exclusions. The receipt records source counts, times and file digests. No earlier snapshot or trained model is needed. Keep private files outside source control.

Rebuilding does not switch live pointers. Candidate outputs live under `.local-data/phoenix2-candidates/`. Each candidate uses only its own captures and fit checkpoints. See the [migration plan](docs/phoenix2-only-implementation-plan.md) for release checks, rollback and cleanup.

## Local event scoring

The preview starts from 80 provisional song variants and 592 pinned chart IDs from `config/phoenix2-event-songs.json`. The builder checks IDs and variants against the current Phoenix 2 catalog and excludes Premium songs and RISE families. Changing the roster requires a new input pack. Lower folders use submitted results and level 20+ uses official Phoenix 2 scores. The raw packs and local reports remain private. Run `python scripts/build_phoenix2_event_scoring.py --stage capture --allow-provisional-preview` with the current catalog, RISE exclusions, official boards and submitted directory, then run the same Python command with `--stage build` and `--stage report`.

## General Pumbility recommendations

General uses only submitted Phoenix 2 PIUScores results for player skill, peer
selection, targets, and gain baselines. Singles and Doubles independently sum
their highest 50 chart Pumbility contributions, including charts below level 16.
A mode requires 50 known unique nonbroken results. Valid zero-Pumbility results
remain known observations; missing results never become empty Top 50 slots.

For a mode total P, select every other account in [P,P+200]. If fewer than
20 peers qualify, backfill to 20 with the nearest lower totals, breaking
ties by stable PIUScores account ID. Each chart uses peers with both a valid raw
score and a recorded plate on that chart. The target uses the score median and
the lower ordinal median of their actual plates, ordered RG, FG, TG, MG, SG, EG,
UG, PG. Missing plates do not receive a substitute target observation. The score
target is the earned grade's lower boundary, except PG requires 1,000,000.
Sparse paired coverage is labeled.

Recommendations cover current S16+/D16+ charts with positive expected Top 50
gain, including charts without a fitted tier estimate. There is no converted
scoring-skill window or estimated-difficulty ceiling. Overall preserves each
mode's targets and recomputes gains against the combined Singles+Doubles Top 50.
Every viable list combines two competition ranks with equal weight: projected
gain descending and the number of eligible peer results meeting or exceeding
the target score descending. The smallest rank sum sorts first, before the
50-row display limit; difficulty filters preserve that order. General requires
neither an official account nor an official rank. Co-op retains its separate
goals and rating method, using other accounts' Phoenix 2 chart results for the
target-score support count and the same combined-rank ordering.

Refresh and test locally without rebuilding existing tier analyses:

```powershell
.venv/Scripts/python.exe scripts/capture_private_score_snapshot.py --mix phoenix2
.venv/Scripts/python.exe scripts/build_local_recommendations.py --recommendations-only
$env:PIU_LOCAL_ANALYSIS = "1"
npm run dev -- --hostname 127.0.0.1 --port 3000
```

The capture reads `PIU_SCORES_API_KEY` from the environment. Private inputs stay
under `.local-data/piu-scores/phoenix2/current`; generated shards and the peer
model remain under `.local-data/piu-scores/recommendations`. Existing tier
estimates are display annotations with their own source policy. The peer model
uses recorded Phoenix 2 scores.

To rebuild the production recommendation model from already published inputs,
use the password-protected `POST /api/jonathan/refresh?mode=recommendations`.
It reuses stored snapshots and current tier annotations, binds the model to the
existing published analysis run, and advances only the recommendation pointer.
See the [recommendations-only operator runbook](docs/recommendations-only-refresh.md)
for admission, cancellation, and verification steps.

## Pro Farming recommendations

Open `/recommendations?view=pro&mode=overall` for Phoenix 2 recommendations for
the official overall Pumbility top 500. Pro has Overall, Singles and Doubles
tabs. Singles uses its own mode Top 50 and recommends S23+; Doubles independently
uses its own mode Top 50 and recommends D24+. Each mode tries peers up to +100,
+150, then +200 mode Pumbility; when still below ten peers, it fills with the
nearest lower-mode-Pumbility players. Each chart uses the observed official peer
scores' linearly interpolated 50th percentile (median), truncated to its earned grade.
The raw percentile determines the
assumed plate: MG through 995,000, SG above 995,000, and PG at exactly 1,000,000.
Actual Phoenix 2 PIUScores results take precedence when they match or improve
the captured official score; missing results are filled from official placements
using the same MG/SG/PG guesses. A known better actual chart value is preserved.
Each mode has an inspectable Top 50 and source labels; at least 50 usable charts
are required. A mode total is not compared with the official combined total.
Missing observations are never treated as empty Top 50 slots.

Overall combines the finalized Singles/Doubles targets, then calculates expected
overall gains against the player's reconstructed combined Top 50. Its baseline
merges both modes' known chart values, keeps the strongest 50 and exposes the
50th cutoff. An existing Top 50 chart replaces its own contribution; other charts
replace the cutoff. Overall removes zero-gain targets and ranks the remaining
pool by the sum of overall-gain rank and target-score support rank. Singles and
Doubles use the same equal-weight ranking against their own mode gains. Support
counts selected peers' chart scores at or above the recommendation's target.
Targets, peer evidence and original mode gains are retained. Singles and Doubles
still show their own mode Top 50 gains. Reconstructed values can differ from the
game's official overall total, especially when plates are estimated. If one mode
is unavailable, the other remains usable.

Capture fresh real data and start the local UI:

```powershell
npm run pro:refresh
$env:PIU_LOCAL_ANALYSIS = "1"
npm run dev -- --hostname 127.0.0.1 --port 3000
```

The capture uses the existing `PIU_SCORES_API_KEY` configuration. Official boards,
rankings and personal scores are fetched from Phoenix 2 only. It matches readable
PIUScores profiles to the official ranking by exact full game tag, fetches fresh
personal scores where available, and captures all 1,000 ranked players' published
score histories across the current chart catalog to construct the peer population.
Only official overall top-500 recipients are eligible. Pro Farming offers players
with a usable personal or reconstructed baseline for testing. If neither source
provides a usable Top 50, it explains that the cutoff is unavailable.

Private inputs and generated local artifacts live in
`.local-data/piu-scores/pro-modes/current`. `npm run pro:build` rebuilds targets from
those inputs without another upstream fetch. A refresh resumes matching weekly
board and official player captures but always rereads the mapped players' personal scores. Immutable
player generations are written before the public index changes. Source dates,
adaptive cohort details and per-chart score coverage remain visible; ten cohort
members do not guarantee ten recorded scores on each chart. Production API
readers use the private `analysis/pro-recommendations/modes/current` artifact prefix;
these local commands do not deploy or publish production data.

Production releases can supply an ignored, private
`runtime_reference_data/pro-recommendations-bootstrap.json.gz` bundle and set
`PRO_RECOMMENDATIONS_PUBLISH_ON_BUILD=1` for that deployment. The backend build
validates one generation, stages its profiles, reads them back, then advances the
private Pro index. The bundle is excluded from Git and included only in the
private service upload. Builds without the explicit flag do not publish Pro data.
The Recommendations page remembers the last selected view in this browser; an
explicit `view` URL parameter takes precedence.


## Official leaderboard player comparison

Open `/official-leaderboard-comparison` to compare two official players' BPM
profiles and scores on every current S20+/D20+ chart. Both players remain side by
side on phones. The chart-type and difficulty controls filter the score list;
the radars always summarize all eligible 20+ records. Missing scores display
`--`, including charts with no score for either player.
Both player lists require at least 200 distinct recorded official chart scores,
counting Singles and Doubles together across the comparison's 20+ scope.

Build comparison artifacts from the existing private official Scoring manifest
and cached Phoenix 2 chart/BPM metadata, without fetching upstream data:

```powershell
npm run analyze:official-comparison
$env:PIU_LOCAL_ANALYSIS = "1"
npm run dev -- --hostname 127.0.0.1 --port 3000
```

The radar estimates Pumbility from each official score's Phoenix 2 grade and
current official level, assuming **SG below 1,000,000 and PG at exactly
1,000,000**. Each mode/BPM bucket uses its five highest estimates, padding sparse
buckets with zeros. The exact contributing charts, scores, assumed plates, and
Pumbility values are included in the profile so the selected BPM comparison can
show how each player's estimate was calculated. Ties are ordered by song name
then chart ID. Empty buckets remain unknown. Source dates and recorded
coverage are visible. Variable-tempo songs use their selected focal BPM; unknown
focal values exclude a chart only from the radar. The builder publishes an index last, after immutable per-player
generation files. Rerun it when the official captures or BPM metadata change.

Local artifacts live under `.local-data/piu-scores/official/comparison/current`.
Hosted readers use the equivalent private Blob prefix
`analysis/official-comparison/current`; generating local files does not publish
them or deploy the feature.

## Display BPM and focal BPM

Current Phoenix 2 chart labels retain the complete corrected `bpmMin`–`bpmMax`
interval, including decimal precision. Tier artwork shows it in the bottom left
of every square. Numerical filters use inclusive `bpmFocal` membership. Personal
Skill Radar and official comparison categories use the same focal value with
half-open categories (`<150`, `[150,160)`, …, `[210,220)`, `220+`). For example,
Transmission displays `100–225` and filters as `169`; The Devil displays
`130–240` and categorizes as `240`; Appassionata displays `160–210` and uses `210`.
Moment Day displays and uses `158`.

The four accepted source/override files in `config/phoenix2-song-*.json` compile
into `config/phoenix2-song-bpm-runtime.json`. Runtime readers do not require the
dated research outputs. Exact song names and song variants are preserved, and
New unmatched ranges stay visible with
unknown focal BPM until a decision is recorded. No request-time upper-bound
guess is made.

```powershell
npm run bpm:build
npm run bpm:check
.venv/Scripts/python.exe scripts/build_bpm_metadata_view.py --source PATH_TO_EXISTING_TIERS --output SEPARATE_STAGED_PATH --public
.venv/Scripts/python.exe scripts/build_local_skill_radar.py --bpm-policy focal-v1 --tiers SEPARATE_STAGED_PATH
.venv/Scripts/python.exe scripts/build_official_player_comparison.py --bpm-policy focal-v1
```

`bpmPolicy=focal-v1` explicitly selects the new API contract. Metadata views pin
`bpmMetadataVersion=1` and a deterministic `bpmMetadataRevision`, separately from
the numerical tier generation. The personal radar uses method 8/profile 13 and
official comparison schema 5. The interval view uses schema 4.
The builders stage complete generations and select them only after writing all
profiles. They reuse cached scores and tier fits without a score fetch or refit.
Python metadata views verify and re-sign a published public tier payload; local
TypeScript projections retain the original publication as base evidence and do
not claim its signature applies to the derived view.

For stored chart metadata, `scripts/backfill_song_bpm_metadata.py` provides a
separate pinned dry-run/apply migration and optional local snapshot staging.
Follow `--help`; apply requires the saved plan, rechecks active chart IDs and
revision hashes, and updates only chart metadata under the publication lock.
Do not use the full snapshot importer for this metadata-only change. Players,
consents and score history are preserved. Local artifact generation does not
publish artifacts, run this database migration, or deploy production.

The correction inventory, provenance and accepted focal values are recorded in
`output/bpm-semantics-plan-2026-10-24/metadata-baseline.json`; implementation and
verification results are in `output/bpm-implementation-2026-10-24/`.

## Analysis method

### Phoenix 2 evidence

`phoenix2` selects the current catalog and `Phoenix2` is its upstream API value. Every tier generation and chart-detail response declares `tierContract` as `phoenix2-tiers-v1`. The raw chart analysis has a separate contract. Unsupported game versions and unmarked tier results fail validation.

For level 16–19 scoring, submitted evidence retains one best record per account and chart. Official 20+ boards use the highest raw score for each Phoenix 2 player ID. Display names never determine player identity. Missing official evidence leaves a chart unrated. Each board retains its capture time, rank and truncation metadata.

Clearing uses same-mode histories, including charts below the display range. Submitted cross-level eligibility requires 100 distinct records and 30 unique clears. The 30 hardest clears set the skill estimate. The tenth percentile describes the qualified clearers of each chart. Official high-level Clearing uses the 20th percentile of other-chart ability with a separate capped-board policy.

The production release uses schema 162 and retains General and SSS+. A 0.75 width factor applies to all Singles and Doubles components. Scoring and Clearing center on the folder midpoint independently. Pumbility takes the maximum of the two unrounded values, then applies the entire upward or half the downward adjustment toward the folder midpoint. Missing components remain unrated. Fits and continuation checkpoints are bound to the current source, seed and code identities.

### Regular scoring and recommendation model

Each mode is processed separately:

1. Deduplicate to a player's best score per chart.
2. Exclude broken, non-finite, zero, and negative Pumbility rows, then rank the
   remaining scores within Singles or Doubles.
3. Require at least 50 positive-Pumbility scores in that mode for Phoenix 2.
4. Use the mean of ranks 11–30 as the player's mode-specific skill baseline.
5. Select both the top 20% of that player's valid scores by Pumbility and the
   most recent 20% by `recordedAt` within the mode. The two windows use the same
   rounded-up per-player limit and are deduplicated by player/chart before chart
   analysis. If their union contains fewer than 100 scores, use the player's top
   100 by Pumbility instead (or all available scores when the player has fewer
   than 100).
6. Calculate a signed residual between each retained chart and the player's baseline.
7. Within each mode, compare a chart only with measured charts at the exact same official level; the median chart residual is that folder's reference.
8. Estimate Pumbility per level independently for Singles and Doubles by comparing
   scores from the same player in narrow raw-score bands. Calibration never uses
   chart residuals and never silently falls back to the former `50` divisor. Its
   positive empirical scale comes from Phoenix 2 scores.
9. Estimate mode-wide empirical-Bayes shrinkage from within-chart noise and
   between-chart variance.
10. Anchor the typical official level `L` chart at `L + 0.5` and shrink
    low-evidence estimates toward that reference.

The displayed difference uses 40% of the calibrated residual conversion to keep
the estimated scoring-difficulty range from becoming overly wide:

```text
difficulty difference = -0.4 × shrunk Pumbility residual / Pumbility per level
estimated scoring difficulty = official level + 0.5 + difficulty difference
```

The Singles/Doubles estimator also weights each
observation by how closely the player's ranks 11–30 skill rating
matches the chart's official-level midpoint. For official level `L`, the
midpoint is `L + 0.5` and the smooth ability weight is:

```text
distance = abs(player skill rating - (official level + 0.5))
ability weight = 1 / (1 + distance²)
observation weight = ability weight
```

The weight is `1.0` at the midpoint, `0.5` one level away, `0.2` two levels
away, and remains positive while approaching zero for increasingly distant
players.
Adjacent-folder What-if estimates recalculate the same curve against the
hypothetical folder midpoint.

A negative value is easier to score than the typical chart in the same mode and official level. Continuous estimates are not hard-clamped to the official folder, but the `L + 0.5` center and evidence shrinkage mean that an estimate below `L` requires an unusually strong within-folder signal.

The tier-list What-if selector stores and displays only the adjacent official folders, one level
below and one level above the chart, with level 16 as the minimum. These are chart-only projections;
they do not rerank or regroup the tier list.

The analyzer does not use the chart catalog's existing `scoringLevel` or an existing tier list.

### Clearing and Pumbility tier difficulty

The Clearing list uses every available unique player with a nonbroken record for a chart
in Phoenix 2. Each chart counts once per player across repeated plays. Valid zero-Pumbility clears and charts below level 16 count toward player history.

**Clearing skill** requires at least 50 unique current-catalog clears in the relevant
mode. Sort those charts by their current official Phoenix 2 level, hardest first, and
average the entire top 50: exactly 50 charts. Ties use chart ID without expanding the
window. Singles and Doubles qualify separately; there is no Overall clearing skill.
Players with fewer than 50 clears remain in clear counts but not the skill sample.

**Chart-analysis scoring skill** uses up to 20 top Phoenix 2 Pumbility scores converted to an equivalent mode-specific chart level. Clearing skill does not set General targets or rankings.

For each chart, calculate the single 10th-percentile clearing skill using linear
interpolation across all eligible clearers' ratings. This is a percentile value, not
an average of a percentile range. If no eligible ratings are available, the chart is
Unrated. Center those percentile values within each exact mode/official-level folder:

```text
clearing difficulty = official level + 0.5
                      + 0.70 * (chart's 10th-percentile clearing skill
                                - median chart 10th-percentile clearing skill in the folder)
pumbility difficulty = max(scoring difficulty, clearing difficulty)
```

The fixed Clearing spread multiplier is `0.70`. On the cached September 26, 2026
population, 15 charts across Singles and Doubles have proposals two or more official
grades away: `estimate >= level + 2` or `estimate < level - 1`. This widens Clearing
deviations by about 7.7% from the previous `0.65` setting. Future data
can change the count; the scale is fixed rather than automatically fitted each run.

Calibration always uses the chart's official-level folder, even when an estimate
crosses a level boundary. For example, a D23 estimated at 22.9 remains 22.9 and uses
the D23 reference. The median estimate for S20 is 20.5 before display truncation.
Estimates are not clamped to an official level
or to the level-16 display minimum. Pumbility uses unrounded component estimates and
is Unrated if either component is missing. It is not recentered.

Clearing evidence is Published with at least 10 rated clearers, Provisional with
5–9, Insufficient with 1–4, and Unrated without an estimate. The existing limited-data
warning remains separate: it appears below 20 rated clearers, or when either
component has limited support in Pumbility. Details display each component's support.
These lists describe the observed successful-player population, not pass probability.

Select the metric on `/tier-list`, or link directly using
`/tier-list?metric=clearing&mode=singles` or `metric=pumbility`. The two new metrics support
Singles and Doubles; Co-op remains available under Scoring. Official labels and filters
retain the chart's official level. Confidence intervals and What-if remain Scoring-only.
Normal aggregate refresh regenerates all three lists together from the private snapshots.

In Tier Bands, charts within each band sort by the active metric's signed difference:
`estimated difficulty - (official level + 0.5)`, ascending. For example, an S20 estimated
at 21.5 has a difference of +1.0. Compact and detailed layouts use the same full-precision
order, with song name and chart ID breaking ties. Estimated Difficulty groups continue
to sort by the estimated difficulty itself.

### Co-op tier difficulty

Co-op difficulty is estimated independently from the Singles and Doubles residual models. The current
Phoenix 2 2x, 3x, 4x, and 5x charts share one catalog and one tier list. The model adjusts
miss points for player strength using all Phoenix 2 observations without trimming.
The conditional 75th percentile for a median-strength player determines the ranking.

The robust chart ordering is calibrated monotonically through continuous anchors at 10, 16, and
24.9. Published difficulties truncate those values to whole-number buckets from 10 through 24, so
the median measured chart is anchored at 16 while the hardest chart can retain a 24.9 internal
rating. This is a calibration of observed chart order, not a percentile quota: it does not force a
normal distribution, and any number of charts may share an integer difficulty.

Co-op recommendation letter grades follow the fixed whole-number difficulty ladder.
Higher difficulties receive progressively lower score targets. Every goal
uses a Fair Game plate, and one base-goal contribution from every current chart clears the 16,000
Co-op Rating `[CO-OP] Master` threshold with extra leeway. The raw per-chart q75 result remains
analysis provenance and is not used as the recommendation target.

## Magnitude bands and relative ranks

The primary scoring tiers use seven fixed absolute bands. Overrated and
Underrated begin beyond `±0.50`; the inner boundaries are `±0.30` and `±0.10`.

The bands are not filled by quota: a folder may contain several charts in a band
or none when its measured charts genuinely have similar scoring difficulty.

Larger folders naturally have more chances to contain a tail value, so the
centered differences for every chart in a folder are multiplied by
`min(1, expectedNormalMax(30) / expectedNormalMax(n))`, where `n` is the number
of measured charts in that folder. This normalizes the expected range to a
30-chart reference. The correction grows slowly with the expected extreme
(roughly with the square root of the log of chart count), never expands a
folder, and never assigns categories by quota. A genuinely strong point
estimate can therefore remain Overrated or Underrated regardless of its
publication status or confidence interval.

| Difficulty difference | Effect band |
| ---: | --- |
| `< −0.50` | Overrated |
| `−0.50 to −0.30` | Very Easy |
| `−0.30 to −0.10` | Easy |
| `−0.10 to +0.10` | Medium |
| `+0.10 to +0.30` | Hard |
| `+0.30 to +0.50` | Very Hard |
| `> +0.50` | Underrated |

Midpoint-percentile deciles remain available as a separate within-folder rank.
Their labels are deliberately descriptive rather than semantic:

| Within-level percentile | Group |
| ---: | --- |
| `0–10%` | Easiest 10% |
| `10–20%` | 10–20% percentile |
| `20–30%` | 20–30% percentile |
| `30–40%` | 30–40% percentile |
| `40–50%` | 40–50% percentile |
| `50–60%` | 50–60% percentile |
| `60–70%` | 60–70% percentile |
| `70–80%` | 70–80% percentile |
| `80–90%` | 80–90% percentile |
| `90–100%` | Hardest 10% |

The percentile and numerical effect answer different questions: percentile shows
placement in the folder, while the effect band preserves magnitude in level units.

## Python CLI

Install Python 3.12 dependencies:

```bash
python -m pip install -r requirements.txt
```

Run the controlled validation fixture:

```bash
python piu_misgrade_analyzer.py synthetic --output-dir ./synthetic_demo
```

Analyze a cached snapshot:

```bash
python piu_misgrade_analyzer.py cache \
  --mix phoenix2 \
  --raw-dir ./piu_phoenix_run/raw \
  --output-dir ./piu_analysis
```

Run against PIU Scores using a server-side environment variable:

```bash
export PIU_SCORES_API_KEY='piu_scores_live_...'
python piu_misgrade_analyzer.py live --output-dir ./piu_analysis
```

Primary outputs include:

- `web_results.json`: complete UI data contract with separate `singles` and `doubles` arrays.
- `singles_rankings.csv` and `doubles_rankings.csv`: independent mode rankings.
- `chart_tiers.csv`: combined export with an explicit mode column.
- `analysis_summary.json`: method and coverage diagnostics.
- `player_baselines_pseudonymous.csv`: separate player-mode baselines with hashed IDs.
- `folders/*.csv`: one export for every level-16+ folder found in the catalog.

## Private local snapshot and visual analysis

The approved local data root is `.local-data/piu-scores/`. The raw analysis file is `phoenix2/analysis/web_results.json`. Fitted tiers use `phoenix2/tiers/analysis/web_results.json`. The complete official Scoring manifest is `official/scoring/phoenix2/manifest.json`. Official Clearing reads `official/phoenix2/current.json`.

Use `npm run analyze:local` on an approved local generation. The independent `--tiers-only`, `--recommendations-only` and `--tier-scores-only` modes of `scripts/build_local_recommendations.py` leave unrelated outputs alone. Use the full fresh pull for a release rebuild. Private player inputs stay server-side. Set `PIU_LOCAL_ANALYSIS=1` for the development readers.

## Web application

Install frontend dependencies and build:

```bash
npm install
npm run typecheck
npm run build
```

The frontend is a Next.js application. `/` is the feature landing page, `/tier-list` contains the
Phoenix 2 rankings dashboard, and `/recommendations` contains the player-specific route.
The unlinked, `noindex` `/jonathan` page contains the password-protected operator refresh controls.
Omit the mix or request `phoenix2`. The Python function at `/api/analyze` supports:

- `GET /api/analyze?mix=phoenix2`: load the latest successful `AnalysisPayload`.
- `GET /api/analyze?mix=phoenix2&jobId=...`: load a matching 24-hour queue-job status.
- `POST /api/analyze?mix=phoenix2`: protected administrator trigger; requires `X-Analysis-Run-Secret` matching `CRON_SECRET` and queues or follows a Phoenix 2 refresh. Add `fullSync=true` to discard the incremental watermark and refetch every consented player's complete score history.
- `POST /api/jonathan/refresh?mode=incremental|full|reanalyze|recommendations|official`: protected operator trigger; requires `X-Jonathan-Password` matching `JONATHAN_PASSWORD`. Incremental refresh ignores the freshness cooldown but retains the score watermark; full refresh discards it. Reanalysis rebuilds results from the stored production snapshots without fetching upstream scores or replacing the snapshots. `recommendations` rebuilds only recommendation models and input shards from published snapshots and current tier annotations, retaining the published tier analysis run. With cross-level Scoring enabled, `official` captures current official leaderboards in private storage and advances the complete manifest only after validation. Run it before an incremental refresh or reanalysis to use fresh official evidence; it does not publish tiers itself.
- `POST /api/jonathan/cancel?jobId=...`: uses the same operator password to request cancellation of an analysis job. Cancellation acceptance does not prove a running invocation has drained; follow the [recommendations-only runbook](docs/recommendations-only-refresh.md) before starting replacement work.
- `POST /api/jonathan/refresh?mode=official-status`: uses the same operator password and returns only source dates and fetch timestamps from the last complete official manifest. This read-only check can confirm completion after a long capture connection disconnects.

Official capture runs in bounded batches and returns `official-sources-progress`
with aggregate board counts while incomplete. Repeat `mode=official` until it
returns `official-sources-refreshed`. Partial captures stay private; the complete
manifest advances atomically only after every Phoenix 2 board validates.
- `POST /api/deploy?mix=phoenix2`: validate and acknowledge a legacy signed deployment event without starting analysis.
- `GET /api/recommendations/players`: return consented usernames and mode eligibility without raw IDs; successful lists are cached for five minutes with stale revalidation.
- `GET /api/recommendations?playerKey=...&mode=overall|singles|doubles|coop`: return only the requested mode from the last cached recommendation for one player. Omitting `mode` retains the full compatibility response. The default Overall response includes canonical `difficultyOptions` but omits its large filter pool; add `difficulty=S16` (for example) to return only that exact Overall difficulty slice.
- `POST /api/recommendations/refresh?playerKey=...&mode=...`: synchronize only that player's new Phoenix 2 scores and queue a lightweight recommendation calculation; requests for the same player within 60 seconds are deduplicated. A fresh response honors the optional mode and Overall difficulty projection used by the GET endpoint.
- `GET /api/recommendations/refresh?jobId=...`: poll a player-refresh job.
- `GET /api/tier-list`: return the public Phoenix 2 tier aggregate.
- `GET /api/tier-list/scores?playerKey=...&mode=singles|doubles|coop`: return the selected player's retained Phoenix 2 score and plate code for charts in the current tier mode. The response contains only the public player key, mode, sync timestamp, and `{chartId, score, plateCode}` rows, with `Cache-Control: no-store`. Internal player IDs and raw score histories remain server-side.

The response contracts are:

```text
200 { outcome: "fresh", generatedAtUtc, nextAllowedAtUtc }
202 { outcome: "started" | "existing", job }
409 { outcome: "busy", activeMix, error }
```

The `fresh` response shape remains compatible for when the cooldown is restored, but it is not emitted while the successful-run freshness window is zero.

The browser polls active jobs every two seconds (ten seconds in a hidden tab), displays the synchronization stage and player progress, then reloads the latest rankings after completion. All responses are read as text before conditional JSON parsing so a platform-generated timeout page is shown as a useful message instead of a JSON syntax error.

The FastAPI publisher and Celery subscriber declared in `pyproject.toml` run as a private-data backend in Vercel Services; the Next.js UI remains the frontend service. The subscriber uses Vercel Queues through the `vercel://` broker. PostgreSQL stores durable jobs, snapshots, analysis and recommendation JSON, while private Supabase Storage holds binary model artifacts. The logical artifact keys include:

Population analysis is resumed through fresh-process continuations: `analysis`, `combined`,
`model-prepare`, `model-fit-singles`, `model-fit-doubles`, `model-assemble-overall`, `model`,
`snapshot`, database registration, and atomic publication. Singles and Doubles are fitted
independently; Overall is assembled from those two outputs and is never fitted as a third model.
Every continuation validates immutable generation and input digests before reusing committed work.

- `analysis/phoenix2/latest.json` — current Phoenix 2 aggregate.
- `analysis/tiers/phoenix2/latest.json` — current Phoenix 2 tier-list aggregate.
- `analysis/private/phoenix2-current.json` — private, privacy-minimized incremental snapshot.
- `analysis/recommendations/phoenix2/latest.json` — compact player index and atomic pointer to the current weekly model generation.
- `analysis/recommendations/indexes/<generation>.json` — immutable index for the active generation.
- `analysis/recommendations/models/<generation>.json` — weekly catalog, plate-population, recommendation-method, and score-model metadata.
- `analysis/recommendations/models/<generation>.npz` — compressed, non-pickle population score surfaces and chart-indexed all-score peer cohorts.
- `analysis/private/recommendation-inputs/<generation>/phoenix2/*.json` — private ten-player input shards used by player-only refreshes.
- `analysis/private/recommendation-player-state/phoenix2/<playerKey>.json` — newest incrementally merged Phoenix 2 state for one player.
- `analysis/recommendations/players/phoenix2/<playerKey>.json` — cached public-safe top-50 result and bounded mode-specific chart pools for one player; Overall stores ordered references to the canonical Singles and Doubles rows rather than duplicate chart objects. Each bounded Top 50 row includes its exact display score, while private IDs and complete raw score histories are not stored.
- `analysis/phoenix2/staging/<job>.json` — resumable 50-player checkpoints.
- `analysis/phoenix2/runs/*.json` — the current aggregate run, when published by a refresh.

Recommendation schema 31 uses model schema 10 and hosted storage schema 4. Each generation contains an index, a model description, a numeric peer model and one set of Phoenix 2 player input shards. Account eligibility, plate codes and live score updates use the current generation. Old cached responses need a fresh player refresh.

The population models and frozen per-player inputs are rebuilt once in the weekly background run.
Opening or selecting a player on `/recommendations` first renders any cached result for the active
mode, then requests
only that player's scores newer than the last successful player sync. The lightweight worker loads
the frozen model and the selected player's small input shard, recalculates the bounded filterable
chart pool plus up to 50 displayed recommendations, and replaces the page automatically. Other modes load lazily
when their tabs are opened and are cached by model generation and recommendation timestamp. Overall
loads its official-difficulty candidates one selected difficulty at a time. If the upstream request or worker
fails, the previous cached result remains visible with a warning. This keeps the interactive path
independent of the hundreds of player score endpoints and the population-wide model fitting.
Interactive refreshes have a rolling 60-second deduplication window and a queue concurrency cap
of four so independent workers cannot overwhelm the score API. Status reads do not cancel workers.
The browser shows a pending message after 30 seconds and stops active polling after five minutes;
the job continues independently. Worker logs include queue wait, model load, upstream fetch, merge, compute, publish, and
end-to-end timings for percentile monitoring.

### Latest verified snapshot

The weekly refresh fetches the current chart and consent lists and merges changed scores
into the complete Phoenix 2 snapshot. A full sync refetches every consenting player's
entire score history. The published snapshot stays available while its replacement builds.

After a completed publication, the worker queues cleanup independently. A full analysis
checks the active tier, score, recommendation and profile references before retiring
superseded runs, models, expired revisions, input shards, checkpoints and chart details.
Tier-only and independent Pro publications clean up their own data. Active jobs and
captured recovery defer cleanup. Shared players, consent history, videos, song aliases
and any source records still referenced by the live snapshot stay in place.

Private Storage objects are deleted in batches after the database commit. A durable
pending list allows retries and each batch skips objects that have become live again.
The worker logs counts under `phoenix2_retention`. A previous generation is unavailable
for rollback after retirement. Restore a verified backup or rebuild to recover it.

Rollback uses the same `CRON_SECRET` as the protected analysis trigger:

```powershell
curl.exe -X POST "https://<backend>/api/recommendations/rollback?generationKey=<generation>" `
  -H "X-Analysis-Run-Secret: <CRON_SECRET>"
```

The endpoint verifies the target index and every required model/input shard before replacing the
stable pointer. Only a complete Phoenix 2 model can be selected for rollback.

## Vercel configuration

The project is designed for the existing `pumbility-farmer.vercel.app` project using a standard Vercel deployment. It does not use a Sites workflow.

Configure these server-side variables:

- `PIU_SCORES_API_KEY` — required for live synchronization.
- `PUMBILITY_DATABASE_URL` — required transaction-pooler URL for PostgreSQL JSON, job, checkpoint, and publication state.
- `PUMBILITY_SUPABASE_URL` and `PUMBILITY_SUPABASE_SERVICE_ROLE_KEY` — required server-only access for private model artifacts; never expose either through `NEXT_PUBLIC_*`.
- `PUMBILITY_STORAGE_BUCKET` — private Supabase Storage bucket, normally `pumbility-artifacts`.
- `CRON_SECRET` — required; a sensitive random value of at least 16 characters used for the secured weekly schedule endpoint.
- `JONATHAN_PASSWORD` — required for the unlinked `/jonathan` operator page. It is validated only by the Python service and must not use a `NEXT_PUBLIC_` prefix.
- `ANALYSIS_BOOTSTRAP_SAMPLES` — optional; defaults to 500.
- `PLAYER_RECOMMENDATION_REFRESH_ENABLED` — optional rollout switch; defaults to false in source and is set to true for the validated production rollout.
- `VERCEL_DEPLOY_WEBHOOK_SECRET` — optional compatibility secret only if an old project-scoped deployment webhook still targets `/api/deploy`.

The `phoenix2-weekly` schedule in `vercel.json` starts the global Phoenix 2 refresh
every Saturday at 8 p.m. Eastern (`America/New_York`). Vercel sends an authenticated
GET to `/api/cron/phoenix2`. The timezone handles daylight saving automatically.
The site serves the last verified snapshot until the new one is published.
An explicit failure appears immediately. The age warning allows a 169-hour week
and two hours for processing. The protected administrator trigger starts the same global workflow. Deployments do not start analysis. The five-minute failed-retry rule remains in place, while the one-hour successful-run cooldown is temporarily disabled. The global worker has an 800-second function backstop.

### Cost controls

The global fit runs only once per day. Interactive work runs only when the rollout switch is enabled,
is deduplicated for 60 seconds per player, and is capped at four concurrent queue consumers.
The browser shows pending after 30 seconds and stops active polling after five minutes while the
job continues; status reads do not cancel workers. Failed player tasks return a cached-safe failure instead of
requesting queue redelivery. Artifacts use compressed numeric surfaces and bounded generation
retention to limit Supabase Storage and database usage.

Before enabling the interactive switch, review the project under **Dashboard → Usage** and configure
**Team Settings → Billing → Spend Management**. For a strict $20-plan budget, set a small on-demand
spend threshold (for example, $1) with notifications; enable automatic production pausing only if a
hard $21 total ceiling is preferable to availability. Disable the switch to return to weekly-only
global work. Deployment, environment activation, manual analysis triggers, and rollback are operator
actions and are never performed by the application automatically.

Old project-scoped Vercel account webhooks may still target `/api/deploy?mix=phoenix2`. The endpoint validates Vercel's HMAC-SHA1 `x-vercel-signature` and returns `202 ignored`; it never queues a model run.

Set the linked Vercel project's Framework Preset to **Services** and its Default Max Duration to **800 seconds**. The backend's generated Celery subscriber inherits that project default; `vercel.json` also applies 800 seconds explicitly to source-backed Python functions.

Never expose server-side secrets through a `NEXT_PUBLIC_` variable. The private snapshot allowlists
only player IDs, the consented Phoenix 2 username, analysis-required chart/score fields, and
per-player sync timestamps. It never stores game tags, API credentials, or other profile fields,
and no raw snapshot route exists. Recommendation responses use an opaque player key and never
return raw player IDs or complete score histories.

## Synchronization behavior

The weekly global worker fetches the consented `/api/v2/players` list and the complete Phoenix 2 catalog. Six score workers share a 125 ms request-start limiter and any `Retry-After` backoff. Known players use their last successful app-sync checkpoint (`lastSyncedAtUtc`) minus seven days as the `recordedAfter` cutoff; the newest cached score does not determine this cutoff. Per the [PIUScores v2 API documentation](https://piuscores.arroweclip.se/swagger/index.html), `recordedAt` is when PIUScores wrote the record, not the play time. Newly imported old plays therefore qualify by their PIUScores write time. The overlap also recovers records with delayed visibility within seven days; older omissions require a full refresh or a complete selected-player refresh. New players receive a full fetch, and previously empty players are rechecked only after 24 hours. Revoked players are removed immediately. It then fits and serializes the population models once; it no longer computes every player's full recommendation candidate list.

Interactive player work is sent to the separate `player-recommendations` queue. Each job calls only
`/api/v2/players/<id>/scores`, fetches that player's complete best-score history so older omissions are repaired, merges best scores,
and evaluates that player against the current frozen model. The API returns a result immediately
when the same player and model were refreshed less than 60 seconds ago, so repeated opens and
browser refreshes do not create duplicate upstream work. Upstream `Retry-After` delays are honored;
those explicit rate-limit waits are outside the healthy-path latency target.

Valid rows are merged deterministically by player/chart within the selected version, retaining the best Pumbility/score. Players with no rows for that version are excluded. Phoenix 2 players need at least 50 valid Singles or 50 valid Doubles scores before that mode can influence scoring-difficulty analysis. Calibration and shrinkage are recalculated independently for each mode. No `minLevel` score filter is used.

## Verification

```bash
python -m unittest discover -s tests -v
npm run test:frontend
npm run typecheck
npm run build
```

After creating an immutable staged Production deployment with `--prod --skip-domain`, smoke the
deployment without exposing the selected player key or response bodies. The fallback refresh is
explicitly authorized by the switch and is used only when every listed player cache returns 404:

```powershell
.\scripts\smoke_recommendation_deployment.ps1 `
  -Deployment "<deployment-id-or-immutable-url>" `
  -Label staged `
  -AllowRefreshFallback
```

The script emits only aggregate HTTP status, decoded/wire byte counts, and response-shape counts.
Omit `-AllowRefreshFallback` for a strictly read-only smoke.

The suite includes incremental merge/pruning/recheck/checkpoint tests, recommendation catalog and
Phoenix 2 precedence tests, serialized model round-trip and player-only refresh tests, shared
rate-limit tests, queue-state and cron tests, eager Celery
execution, optimized/full payload equivalence, JSON fallback handling, and a mocked 809-player
bounded-concurrency benchmark.

`tests/fixtures/production-chart-aggregates-20260807.json` contains all 1,294 chart-level aggregates captured from the public production API for the within-level methodology regression. Its schema is allowlisted and contains no player identifiers, raw scores, usernames, game tags, or credentials. Refresh it explicitly with:

```bash
python scripts/capture_public_analysis_fixture.py
```

For an authorized in-memory end-to-end check against the private current snapshot, run `scripts/validate_private_snapshot.py` through `vercel env run -e production`. The validator prints aggregate counts only and never persists raw rows.

## Limited-data presentation

The public Tier List and Recommendations UI count chart observations after deduplicating by player
name. A chart with fewer than 20 contributing players receives a **Limited data** warning; a chart
with 20 or more contributors has no evidence mark. This is a presentation-only rule. Stored payloads
retain the legacy `evidenceStatus` field for compatibility, and the Evidence filter is no longer
shown. Local one-player sample snapshots therefore display the limited-data warning.
